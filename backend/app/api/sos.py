"""
app/api/sos.py

SOS endpoint — the most critical part of GuardianGrid.

WHAT HAPPENS WHEN /sos IS CALLED:
  1. Validate the request (user is authenticated, has GPS coords)
  2. Save the SOS event to PostgreSQL
  3. Fetch the user's emergency contacts
  4. Send SMS to each contact via Twilio
  5. Find the 3 nearest Safe Havens
  6. Notify the realtime service (Node.js) to open a socket room
  7. Return the SOS ID + nearest havens to the frontend

All of steps 3-6 happen synchronously in MVP.
In a production system, steps 4-6 would be queued as background jobs.
"""

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request, status, BackgroundTasks
from sqlalchemy.orm import Session
from typing import List
import math

from app.core.security import get_current_user
from app.core.config import settings
from app.db.session import get_db
from app.models.models import User, SOSEvent, SOSStatus, EmergencyContact, HavenLocation
from app.schemas.schemas import (
    TriggerSOSRequest, SOSResponse,
    LocationUpdateRequest, HavenResponse, MessageResponse
)
from app.services.sms import send_sos_sms
from app.utils import haversine_km as _haversine_km


router = APIRouter(tags=["SOS"])


def _verify_internal_secret(request: "Request"):
    """
    Guard for /internal/* endpoints.
    Called by the Node.js escalation worker (inside Docker network).
    Rejects any call that doesn't carry the shared secret header.
    Prevents external callers from triggering SOS or escalation
    via /api/internal/* even if port 8000 is accidentally exposed.
    """
    from fastapi import Request as _Request
    secret = request.headers.get("X-Internal-Secret", "")
    if secret != settings.INTERNAL_SECRET:
        from fastapi import HTTPException as _HTTPException
        raise _HTTPException(403, "Forbidden — internal endpoint")


# haversine_km imported from app.utils


def _find_nearest_havens(lat: float, lon: float, db: Session, limit: int = 3):
    """
    Find the nearest Safe Havens using in-Python distance calculation.

    Note: In Phase 5 we'll add PostGIS for proper spatial indexing.
    For MVP with <1000 havens, this in-memory approach works fine.
    """
    havens = db.query(HavenLocation).all()

    # Calculate distance for each haven
    with_distances = []
    for haven in havens:
        dist = _haversine_km(lat, lon, haven.latitude, haven.longitude)
        with_distances.append((haven, dist))

    # Sort by distance, take the closest `limit`
    with_distances.sort(key=lambda x: x[1])
    result = []
    for haven, dist in with_distances[:limit]:
        h = HavenResponse(
            id=haven.id,
            name=haven.name,
            latitude=haven.latitude,
            longitude=haven.longitude,
            type=haven.type.value,
            address=haven.address,
            distance_km=round(dist, 3),
        )
        result.append(h)
    return result


def _notify_realtime_service(sos_id: int, user_id: int, lat: float, lon: float):
    """
    Tell the Node.js realtime service to open a socket room for this SOS.

    Uses an internal HTTP call (backend → realtime container).
    Fire-and-forget: if it fails, the SOS is still saved.
    """
    try:
        httpx.post(
            f"{settings.REALTIME_URL}/internal/sos-started",
            json={"sos_id": sos_id, "user_id": user_id, "lat": lat, "lon": lon},
            timeout=3.0,
        )
    except Exception as e:
        # Don't fail the SOS if realtime is down
        print(f"[WARNING] Realtime notification failed: {e}")


def _send_circle_alerts(
    alert_members: list,
    user_name: str,
    lat: float,
    lon: float,
    sos_id: int,
):
    """
    Send SOS SMS to all ranked Safe Circle members.

    Replaces the old send_sos_sms(contacts=...) call.
    alert_members is a pre-ranked list from get_circle_alert_members().

    Each member gets a single SMS regardless of how many circles
    they share with the user (deduplication happens upstream).

    P2.1: Creates an AssistEvent row per registered member notified
    so the Trust Engine has real response_rate data to compute from.
    """
    from app.services.sms import send_sos_sms
    from app.models.models import AssistEvent
    from app.db.session import SessionLocal
    from datetime import datetime

    class _PhoneEntry:
        def __init__(self, name, phone):
            self.name = name
            self.phone = phone

    adapted = [_PhoneEntry(m["name"], m["phone"]) for m in alert_members]

    # P2.1 — create AssistEvent for every registered circle member notified
    # Only registered users have a user_id; external SMS-only contacts skip this
    registered = [m for m in alert_members if m.get("user_id")]
    if registered:
        db = SessionLocal()
        try:
            for member in registered:
                db.add(AssistEvent(
                    sos_id=sos_id,
                    helper_id=member["user_id"],
                    status="notified",
                    notified_at=datetime.utcnow(),
                ))
            db.commit()
            print(f"[SOS #{sos_id}] AssistEvent created for {len(registered)} members")
        except Exception as e:
            db.rollback()
            print(f"[SOS #{sos_id}] AssistEvent creation failed: {e}")
        finally:
            db.close()

    if adapted:
        send_sos_sms(
            contacts=adapted,
            user_name=user_name,
            lat=lat,
            lon=lon,
            sos_id=sos_id,
        )
        print(f"[SOS #{sos_id}] Alerted {len(adapted)} circle members")
    else:
        print(f"[SOS #{sos_id}] No circle members or contacts to alert")


@router.post("/sos", response_model=dict, status_code=201)
def trigger_sos(
    request: TriggerSOSRequest,
    background_tasks: BackgroundTasks,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    Trigger an SOS event.

    Returns:
      - sos_id: use this to push location updates
      - nearest_havens: up to 3 closest Safe Havens
    """
    # A3 — Rate limit: max 3 SOS events per user per hour
    # Prevents abuse while allowing genuine repeated emergencies
    import redis as redis_lib
    from app.core.config import settings
    r = redis_lib.from_url(settings.REDIS_URL)
    rate_key = f"sos_rate:{current_user.id}"
    sos_count = r.get(rate_key)
    if sos_count and int(sos_count) >= 3:
        raise HTTPException(
            status_code=429,
            detail="Too many SOS events. Please wait before triggering again, or call 112 directly."
        )
    # Increment counter; TTL resets to 1 hour on each SOS
    pipe = r.pipeline()
    pipe.incr(rate_key)
    pipe.expire(rate_key, 3600)
    pipe.execute()

    # 1. Save SOS event
    sos = SOSEvent(
        user_id=current_user.id,
        latitude=request.latitude,
        longitude=request.longitude,
        status=SOSStatus.active,
    )
    db.add(sos)
    db.commit()
    db.refresh(sos)

    # 2. Find nearest havens
    nearest = _find_nearest_havens(request.latitude, request.longitude, db)

    # 3. Build alert list — correct priority order:
    #    TIER 1: Emergency contacts (always — family/friends added directly)
    #    TIER 2: Safe Circle members (community layer, additive)
    #    Deduplicated by phone so no one gets double SMS
    from app.api.circles import get_circle_alert_members

    seen_phones = set()
    alert_members = []

    # Tier 1 — emergency contacts, unconditional, always first
    raw_contacts = db.query(EmergencyContact).filter(
        EmergencyContact.user_id == current_user.id
    ).all()

    for c in raw_contacts:
        if c.phone not in seen_phones:
            seen_phones.add(c.phone)
            alert_members.append({
                "name":          c.name,
                "phone":         c.phone,
                "circle_name":   "Emergency Contacts",
                "circle_type":   "personal",
                "type_priority": 0,
                "trust_score":   100,
                "response_rate": 1.0,
                "user_id":       None,
            })

    # Tier 2 — Safe Circle members, additive (not a replacement)
    for m in get_circle_alert_members(current_user.id, db):
        if m["phone"] not in seen_phones:
            seen_phones.add(m["phone"])
            alert_members.append(m)

    if not alert_members:
        print(f"[SOS #{sos.id}] WARNING: No emergency contacts or circle members — "
              f"add contacts in Profile so someone is alerted")

    background_tasks.add_task(
        _send_circle_alerts,
        alert_members=alert_members,
        user_name=current_user.name or current_user.phone,
        lat=request.latitude,
        lon=request.longitude,
        sos_id=sos.id,
    )

    # 4. Progressive Escalation — Sprint 5
    # Replaces simultaneous 3-ping blast with ranked sequential escalation.
    # Best candidate (anchor + high trust + nearest) gets pinged first.
    # Falls back to expanding rounds if no ACK within 10 seconds.
    from app.services.escalation import start_escalation
    background_tasks.add_task(start_escalation, sos.id)

    # 5. Notify realtime service to open SOS socket room
    background_tasks.add_task(
        _notify_realtime_service,
        sos_id=sos.id,
        user_id=current_user.id,
        lat=request.latitude,
        lon=request.longitude,
    )

    return {
        "sos_id": sos.id,
        "status": sos.status.value,
        "nearest_havens": [h.model_dump() for h in nearest],
        "message": "Sanctuary Pings sent to nearest 3 Havens",
    }


@router.get("/sos/{sos_id}", response_model=SOSResponse)
def get_sos(
    sos_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Get details of a specific SOS event. Only the owner can view it."""
    sos = db.query(SOSEvent).filter(
        SOSEvent.id == sos_id,
        SOSEvent.user_id == current_user.id,
    ).first()

    if not sos:
        raise HTTPException(status_code=404, detail="SOS event not found")
    return sos


@router.get("/sos/{sos_id}/status")
def get_sos_status(
    sos_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    Lightweight SOS status poll — used by the frontend to resync after
    a socket reconnect or app backgrounding.

    Returns current SOS status + assigned haven if the handshake completed.
    The frontend calls this on socket reconnect to restore lost state.
    """
    from app.models.models import HavenLocation, SanctuaryPing, PingStatus
    sos = db.query(SOSEvent).filter(
        SOSEvent.id == sos_id,
        SOSEvent.user_id == current_user.id,
    ).first()

    if not sos:
        raise HTTPException(status_code=404, detail="SOS not found")

    # Check if a Haven has been assigned
    assigned_haven = None
    if sos.assigned_haven_id:
        h = db.query(HavenLocation).filter(
            HavenLocation.id == sos.assigned_haven_id
        ).first()
        if h:
            # Also get the acked ping to find provider name
            acked_ping = db.query(SanctuaryPing).filter(
                SanctuaryPing.sos_id == sos_id,
                SanctuaryPing.status == PingStatus.acked,
            ).first()
            assigned_haven = {
                "haven_id": h.id,
                "haven_name": h.name,
                "haven_lat": h.latitude,
                "haven_lon": h.longitude,
                "provider_name": (
                    h.provider.user.name if h.provider and h.provider.user
                    else "Haven Provider"
                ),
            }

    return {
        "sos_id": sos.id,
        "status": sos.status.value,
        "created_at": sos.created_at.isoformat(),
        "assigned_haven": assigned_haven,  # null until handshake completes
        "pings_sent": len(sos.pings),
    }


@router.post("/sos/{sos_id}/cancel")
def cancel_sos(
    sos_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Cancel an active SOS — user confirms they are safe."""
    sos = db.query(SOSEvent).filter(
        SOSEvent.id == sos_id,
        SOSEvent.user_id == current_user.id,
    ).first()
    if not sos:
        raise HTTPException(404, "SOS not found")
    if sos.status != SOSStatus.active:
        return {"message": "SOS already resolved", "sos_id": sos_id}
    sos.status = SOSStatus.resolved
    db.commit()
    return {"message": "SOS cancelled", "sos_id": sos_id}


@router.post("/location/update", response_model=MessageResponse)
def update_location(
    request: LocationUpdateRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    Push a live location update for an active SOS.

    This forwards to the realtime service which broadcasts
    to all watchers in the SOS socket room.
    """
    # Verify this SOS belongs to the current user
    sos = db.query(SOSEvent).filter(
        SOSEvent.id == request.sos_id,
        SOSEvent.user_id == current_user.id,
        SOSEvent.status == SOSStatus.active,
    ).first()

    if not sos:
        raise HTTPException(status_code=404, detail="Active SOS not found")

    # Forward to realtime service
    try:
        httpx.post(
            f"{settings.REALTIME_URL}/internal/location-update",
            json={
                "sos_id": request.sos_id,
                "lat": request.latitude,
                "lon": request.longitude,
            },
            timeout=3.0,
        )
    except Exception as e:
        print(f"[WARNING] Location update to realtime failed: {e}")

    return MessageResponse(message="Location updated")


@router.get("/havens/nearby", response_model=List[HavenResponse])
def get_nearby_havens(
    lat: float,
    lon: float,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    Return the 5 nearest Safe Havens to the given coordinates.
    Called on map screen load and after SOS triggers.
    """
    return _find_nearest_havens(lat, lon, db, limit=5)


# ── Safe Walk — Cloud Timer (dead-man switch) ────────────────────────

@router.post("/safewalk/start")
def start_safe_walk(
    payload: dict,
    background_tasks: BackgroundTasks,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    Start a Safe Walk timer — the server-side dead-man switch.

    User sets a duration (minutes). If they don't check in before
    the timer expires, the server fires a full SOS automatically.
    Works even if the phone is snatched and turned off.

    Redis key: safewalk:{user_id}
    Value: JSON with sos coords + contact info
    TTL: duration_minutes * 60 seconds

    FLOW:
      POST /safewalk/start { duration_minutes, latitude, longitude }
        → Redis key set with TTL
        → Returns safewalk_id (= user_id, one per user at a time)

      POST /safewalk/checkin
        → Deletes Redis key (timer cancelled, user is safe)

      Redis key expires naturally
        → escalationWorker.js detects safewalk:{id} expiry
        → Calls POST /internal/safewalk-expired
        → Server fires SOS automatically
    """
    import redis as redis_lib, json
    from app.api.circles import get_circle_alert_members

    duration = int(payload.get("duration_minutes", 10))
    lat      = float(payload.get("latitude", 0))
    lon      = float(payload.get("longitude", 0))

    if duration < 1 or duration > 120:
        raise HTTPException(400, "Duration must be between 1 and 120 minutes")
    if lat == 0 and lon == 0:
        raise HTTPException(400, "Valid coordinates required")

    r = redis_lib.from_url(settings.REDIS_URL)

    # Get alert members now (circle membership might change before timer fires)
    alert_members = get_circle_alert_members(current_user.id, db)

    state = {
        "user_id":       current_user.id,
        "user_name":     current_user.name or current_user.phone,
        "latitude":      lat,
        "longitude":     lon,
        "alert_members": alert_members,
        "duration_minutes": duration,
    }

    key = f"safewalk:{current_user.id}"
    r.setex(key, duration * 60, json.dumps(state))

    # Backup state key — survives expiry so worker can read it
    r.setex(f"safewalk_state:{current_user.id}", duration * 60 + 120, json.dumps(state))

    print(f"[SAFEWALK] User #{current_user.id} — {duration}min timer started")
    return {
        "safewalk_id":      current_user.id,
        "duration_minutes": duration,
        "expires_in":       duration * 60,
        "message":          f"Safe Walk active for {duration} minutes. Check in before it expires.",
    }


@router.post("/safewalk/checkin")
def checkin_safe_walk(
    current_user: User = Depends(get_current_user),
):
    """
    Cancel the Safe Walk timer — user arrived safely.
    Deletes the Redis key, preventing automatic SOS.
    """
    import redis as redis_lib
    r = redis_lib.from_url(settings.REDIS_URL)

    key = f"safewalk:{current_user.id}"
    existed = r.delete(key)
    r.delete(f"safewalk_state:{current_user.id}")

    if existed:
        print(f"[SAFEWALK] User #{current_user.id} — checked in safely")
        return {"message": "You're marked safe. Safe Walk cancelled.", "was_active": True}
    else:
        return {"message": "No active Safe Walk found.", "was_active": False}


@router.get("/safewalk/status")
def get_safe_walk_status(
    current_user: User = Depends(get_current_user),
):
    """Check if Safe Walk is active and how many seconds remain."""
    import redis as redis_lib
    r = redis_lib.from_url(settings.REDIS_URL)

    key = f"safewalk:{current_user.id}"
    ttl = r.ttl(key)   # -2 = key doesn't exist, -1 = no expiry, N = seconds left

    if ttl <= 0:
        return {"active": False, "seconds_remaining": 0}

    return {
        "active":            True,
        "seconds_remaining": ttl,
        "minutes_remaining": round(ttl / 60, 1),
    }


# ── Internal endpoint — called by the escalation worker (Node.js) ─────
# NOT exposed via Nginx — only reachable inside Docker network

@router.post("/internal/escalate-next")
def internal_escalate_next(payload: dict, request: Request, db: Session = Depends(get_db)):
    _verify_internal_secret(request)
    """
    Called by the Node.js escalation worker when an escalation:{sos_id}
    Redis key expires (meaning no Haven ACKed within 10 seconds).

    Checks if the SOS is still active and unassigned, then fires
    the next escalation round via escalate_next_round().

    This is an INTERNAL endpoint — not authenticated with JWT.
    It is only reachable from within the Docker network (not via Nginx).
    """
    from app.services.escalation import escalate_next_round
    from app.models.models import SanctuaryPing, PingStatus

    sos_id = payload.get("sos_id")
    state  = payload.get("state", {})

    if not sos_id:
        return {"escalated": False, "reason": "missing sos_id"}

    sos = db.query(SOSEvent).filter(SOSEvent.id == sos_id).first()

    if not sos:
        return {"escalated": False, "reason": "sos_not_found"}

    if sos.status != SOSStatus.active:
        return {"escalated": False, "reason": f"sos_status_is_{sos.status.value}"}

    # Check if an ACK arrived while the timer was running
    ack = db.query(SanctuaryPing).filter(
        SanctuaryPing.sos_id == sos_id,
        SanctuaryPing.status == PingStatus.acked,
    ).first()

    if ack:
        return {"escalated": False, "reason": "already_acked"}

    # All clear — fire next round
    current_round = state.get("round", 1)
    next_round    = current_round + 1
    max_rounds    = 3

    if current_round >= max_rounds:
        print(f"[ESCALATE-NEXT] SOS #{sos_id} exhausted all {max_rounds} rounds")
        return {"escalated": False, "reason": "max_rounds_exhausted"}

    escalate_next_round(sos_id, state)
    return {
        "escalated": True,
        "round":     next_round,
        "sos_id":    sos_id,
    }


@router.post("/internal/safewalk-expired")
def internal_safewalk_expired(payload: dict, request: Request, db: Session = Depends(get_db)):
    _verify_internal_secret(request)
    """
    Called by the Node.js escalation worker when a safewalk:{user_id}
    Redis key expires (user didn't check in on time).

    Fires a full SOS on behalf of the user using their last known
    coordinates and alert members stored at Safe Walk start time.

    INTERNAL — only reachable inside Docker network, not via Nginx.
    """
    import json
    from app.services.escalation import start_escalation
    from app.api.circles import get_circle_alert_members

    user_id    = payload.get("user_id")
    state_json = payload.get("state")

    if not user_id or not state_json:
        return {"fired": False, "reason": "missing_data"}

    state = state_json if isinstance(state_json, dict) else json.loads(state_json)

    lat  = state.get("latitude", 0)
    lon  = state.get("longitude", 0)
    name = state.get("user_name", "Unknown")
    alert_members = state.get("alert_members", [])

    if lat == 0 and lon == 0:
        return {"fired": False, "reason": "no_coordinates"}

    # Create SOS event for this user
    user = db.query(User).filter(User.id == user_id).first()
    if not user:
        return {"fired": False, "reason": "user_not_found"}

    sos = SOSEvent(
        user_id=user_id,
        latitude=lat,
        longitude=lon,
        status=SOSStatus.active,
    )
    db.add(sos)
    db.commit()
    db.refresh(sos)

    print(f"[SAFEWALK EXPIRED] User #{user_id} — Auto-SOS #{sos.id} fired at ({lat}, {lon})")

    # Alert circle members with last-known membership list
    from app.api.sos import _send_circle_alerts
    _send_circle_alerts(
        alert_members=alert_members,
        user_name=f"{name} (Safe Walk expired)",
        lat=lat,
        lon=lon,
        sos_id=sos.id,
    )

    # Start Haven escalation
    import threading
    t = threading.Thread(target=start_escalation, args=(sos.id,))
    t.daemon = True
    t.start()

    return {"fired": True, "sos_id": sos.id, "user_id": user_id}


# ── Routing proxy ────────────────────────────────────────────────────────────
# Proxies foot-routing requests to the configured ROUTING_URL (OSRM by default).
# Frontend always calls /routing/route — never OSRM directly.
# To switch provider (self-hosted OSRM, ORS, Mapbox): update ROUTING_URL in .env.

@router.get("/routing/route")
def get_route(
    from_lat: float,
    from_lon: float,
    to_lat:   float,
    to_lon:   float,
    current_user: User = Depends(get_current_user),
):
    """
    Fetch foot-routing geometry between two points.

    Returns:
      { coordinates: [[lat,lon],...], duration_seconds: int, distance_m: float }

    The ROUTING_URL in settings determines the provider:
      dev default  → https://router.project-osrm.org  (public OSRM demo)
      production   → self-hosted OSRM / OpenRouteService / Mapbox (swap in .env)
    """
    import json as _json
    url = (
        f"{settings.ROUTING_URL}/route/v1/foot/"
        f"{from_lon},{from_lat};{to_lon},{to_lat}"
        f"?overview=full&geometries=geojson"
    )
    try:
        resp = httpx.get(url, timeout=8.0)
        resp.raise_for_status()
        data = resp.json()

        if data.get("code") != "Ok" or not data.get("routes"):
            raise HTTPException(502, "Routing provider returned no route")

        route = data["routes"][0]
        # GeoJSON coordinates are [lon, lat] — flip to [lat, lon] for Leaflet
        coords = [[c[1], c[0]] for c in route["geometry"]["coordinates"]]

        return {
            "coordinates":      coords,
            "duration_seconds": int(route["duration"]),
            "distance_m":       round(route["distance"], 1),
        }

    except HTTPException:
        raise
    except Exception as e:
        print(f"[Routing] Provider error: {e}")
        raise HTTPException(502, f"Routing service unavailable: {str(e)}")
