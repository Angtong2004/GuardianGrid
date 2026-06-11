"""
app/api/haven.py

The Haven Network API — the core of GuardianGrid's physical protection system.

ENDPOINTS:
  POST /haven/register         → anyone registers as a Haven provider
  PUT  /haven/status           → provider toggles on-duty / off-duty
  GET  /haven/dashboard        → provider sees their stats + incoming pings
  POST /haven/ping/{ping_id}/ack    → provider acknowledges a Sanctuary Ping
  POST /haven/ping/{ping_id}/reject → provider declines (rare)
  POST /haven/arrived/{sos_id}      → user confirms they arrived safely
  POST /haven/rate/{sos_id}         → user rates the haven after assist
  GET  /haven/nearby           → list nearby havens with tier + status
  GET  /haven/leaderboard      → top-rated providers in the area
"""

import math
from datetime import datetime
from typing import List, Optional
from fastapi import APIRouter, Depends, HTTPException, status, BackgroundTasks
from sqlalchemy.orm import Session
from pydantic import BaseModel
import httpx
from app.utils import haversine_km

from app.core.config import settings
from app.core.security import get_current_user
from app.db.session import get_db
from app.models.models import (
    User, HavenLocation, HavenProvider, HavenTier, HavenType,
    SOSEvent, SOSStatus, SanctuaryPing, PingStatus, HavenRating,
    ProviderStatus
)

router = APIRouter(prefix="/haven", tags=["Haven Network"])


def _get_provider(current_user, db: Session) -> "HavenProvider":
    """
    Safe helper — raises 404 instead of AttributeError when user
    has no haven_profile. Replaces direct current_user.haven_profile access.
    """
    provider = getattr(current_user, "haven_profile", None)
    if not provider:
        provider = db.query(HavenProvider).filter(
            HavenProvider.user_id == current_user.id
        ).first()
    if not provider:
        raise HTTPException(404, "You are not a registered Haven provider")
    return provider


# ── Schemas (inline for clarity) ──────────────────────────────────────

class RegisterHavenRequest(BaseModel):
    haven_name: str
    address: str
    latitude: float
    longitude: float
    tier: HavenTier = HavenTier.community
    haven_type: HavenType = HavenType.shop
    opens_at: Optional[str] = "08:00"
    closes_at: Optional[str] = "22:00"
    fcm_token: Optional[str] = None   # Firebase token for push notifications


class ToggleStatusRequest(BaseModel):
    is_on_duty: bool
    fcm_token: Optional[str] = None   # update token if it changed


class RateHavenRequest(BaseModel):
    stars: int        # 1–5
    note: Optional[str] = None


class HavenDetailResponse(BaseModel):
    id: int
    name: str
    address: Optional[str]
    latitude: float
    longitude: float
    tier: str
    type: str
    is_active: bool
    total_assists: int
    avg_rating: float
    badge: Optional[str]
    distance_km: Optional[float] = None

    class Config:
        from_attributes = True


# ── Helpers ───────────────────────────────────────────────────────────

def _notify_realtime(event: str, payload: dict):
    """Fire-and-forget call to the Node.js realtime service."""
    try:
        httpx.post(f"{settings.REALTIME_URL}/internal/{event}", json=payload, timeout=3.0)
    except Exception as e:
        print(f"[WARN] Realtime notification failed ({event}): {e}")


def _update_haven_stats(haven: HavenLocation, db: Session):
    """Recompute avg_rating and total_assists from ratings table."""
    ratings = haven.ratings
    if ratings:
        haven.avg_rating = round(sum(r.stars for r in ratings) / len(ratings), 2)
        haven.total_assists = len(ratings)
    # Upgrade badge on provider
    if haven.provider:
        if haven.total_assists >= 20 and haven.avg_rating >= 4.5:
            haven.provider.badge = "gold"
        elif haven.total_assists >= 5 and haven.avg_rating >= 4.0:
            haven.provider.badge = "silver"
        else:
            haven.provider.badge = "bronze"
    db.commit()




# ── Provider Registration ─────────────────────────────────────────────

@router.post("/register", status_code=201)
def register_as_provider(
    req: RegisterHavenRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    Any user can register their location as a Safe Haven.

    Flow:
      1. Create a HavenLocation (the physical place)
      2. Create a HavenProvider (the human contact, linked to this user)
      3. Status starts as 'pending' — active immediately in MVP for dev speed
    """
    # Prevent duplicate registration
    if current_user.haven_profile:
        raise HTTPException(400, "You are already a Haven provider")

    # Create the physical location
    location = HavenLocation(
        name=req.haven_name,
        address=req.address,
        latitude=req.latitude,
        longitude=req.longitude,
        tier=req.tier,
        type=req.haven_type,
        opens_at=req.opens_at,
        closes_at=req.closes_at,
        is_active=False,   # inactive until provider goes on-duty
    )
    db.add(location)
    db.flush()

    # Create the provider profile
    provider = HavenProvider(
        user_id=current_user.id,
        location_id=location.id,
        status=ProviderStatus.active,   # auto-approved in MVP
        badge="bronze",
        fcm_token=req.fcm_token,
        is_on_duty=False,
    )
    db.add(provider)
    db.commit()

    return {
        "message": "Registered as Haven provider",
        "haven_id": location.id,
        "status": "active",
        "badge": "bronze",
        "next_step": "Toggle 'On Duty' to start receiving Sanctuary Pings",
    }


# ── Provider: Toggle On-Duty ──────────────────────────────────────────

@router.put("/status")
def toggle_duty_status(
    req: ToggleStatusRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    Provider toggles whether they are currently accepting Sanctuary Pings.

    This is the ON/OFF switch of the Haven Network.
    When a provider goes on-duty, their location becomes active on the map.
    """
    provider = current_user.haven_profile
    if not provider:
        raise HTTPException(404, "You are not a Haven provider")

    provider.is_on_duty = req.is_on_duty
    if req.fcm_token:
        provider.fcm_token = req.fcm_token

    # Update the location's active flag
    if provider.location:
        provider.location.is_active = req.is_on_duty

    db.commit()

    return {
        "is_on_duty": req.is_on_duty,
        "message": "You are now ON DUTY — Sanctuary Pings will reach you" if req.is_on_duty
                   else "You are OFF DUTY — no pings will reach you",
    }


# ── Provider: Dashboard ───────────────────────────────────────────────

@router.get("/dashboard")
def get_provider_dashboard(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    Provider sees their stats, incoming pings, and history.
    This is the screen a Haven provider keeps open on their device.
    """
    provider = current_user.haven_profile
    if not provider:
        raise HTTPException(404, "You are not a Haven provider")

    haven = provider.location

    # Active pings waiting for acknowledgement
    active_pings = db.query(SanctuaryPing).filter(
        SanctuaryPing.haven_id == haven.id,
        SanctuaryPing.status == PingStatus.sent,
    ).order_by(SanctuaryPing.sent_at.desc()).limit(5).all()

    # Recent completed assists
    recent = db.query(SanctuaryPing).filter(
        SanctuaryPing.haven_id == haven.id,
        SanctuaryPing.status == PingStatus.arrived,
    ).order_by(SanctuaryPing.sent_at.desc()).limit(10).all()

    return {
        "haven": {
            "id": haven.id,
            "name": haven.name,
            "tier": haven.tier.value,
            "badge": provider.badge,
            "is_on_duty": provider.is_on_duty,
            "total_assists": haven.total_assists,
            "avg_rating": haven.avg_rating,
        },
        "active_pings": [
            {
                "ping_id": p.id,
                "sos_id": p.sos_id,
                "sent_at": p.sent_at.isoformat(),
                "seconds_ago": int((datetime.utcnow() - p.sent_at).total_seconds()),
            }
            for p in active_pings
        ],
        "recent_assists": len(recent),
    }


# ── Handshake: Provider ACKs a Ping ──────────────────────────────────

@router.post("/ping/{ping_id}/ack")
def acknowledge_ping(
    ping_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    THE MOST IMPORTANT ENDPOINT.

    Provider acknowledges the Sanctuary Ping — "I will help this person."

    What happens:
      1. Mark this ping as ACKed
      2. Reject all other pings for this SOS (first ACK wins)
      3. Assign this Haven to the SOS event
      4. Open a realtime Socket.io room between user ↔ provider
      5. User sees: stealth map pointing to this Haven
      6. Provider sees: "Someone is walking to you, ETA X minutes"
    """
    ping = db.query(SanctuaryPing).filter(SanctuaryPing.id == ping_id).first()
    if not ping:
        raise HTTPException(404, "Ping not found")

    # Verify this ping belongs to this provider's haven
    provider = _get_provider(current_user, db)
    if provider.location_id != ping.haven_id:
        raise HTTPException(403, "This ping was not sent to your haven")

    # Check the SOS is still active and unassigned
    sos = ping.sos
    if sos.status != SOSStatus.active:
        raise HTTPException(400, "This SOS is no longer active")
    if sos.assigned_haven_id:
        raise HTTPException(400, "Another Haven already acknowledged this SOS")

    # Mark this ping as acknowledged
    ping.status = PingStatus.acked
    ping.acked_at = datetime.utcnow()

    # Assign this Haven to the SOS
    sos.assigned_haven_id = ping.haven_id

    # Reject all other unacknowledged pings for this SOS
    db.query(SanctuaryPing).filter(
        SanctuaryPing.sos_id == sos.id,
        SanctuaryPing.id != ping.id,
        SanctuaryPing.status == PingStatus.sent,
    ).update({"status": PingStatus.rerouted})

    db.commit()

    haven = ping.haven

    # Notify realtime service to open the shared room
    _notify_realtime("ping-acked", {
        "sos_id": sos.id,
        "ping_id": ping.id,
        "haven_id": haven.id,
        "haven_lat": haven.latitude,
        "haven_lon": haven.longitude,
        "haven_name": haven.name,
        "provider_name": current_user.name or "Haven Provider",
    })

    print(f"[ACK] Haven #{haven.id} ({haven.name}) acknowledged SOS #{sos.id}")

    return {
        "message": "You have accepted this Sanctuary request",
        "sos_id": sos.id,
        "instruction": "The person is walking to you. Do NOT call them. Stay visible.",
        "haven_name": haven.name,
    }


@router.post("/ping/{ping_id}/reject")
def reject_ping(
    ping_id: int,
    background_tasks: BackgroundTasks,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    Provider declines. System immediately reroutes to next available Haven.
    """
    ping = db.query(SanctuaryPing).filter(SanctuaryPing.id == ping_id).first()
    if not ping:
        raise HTTPException(404, "Ping not found")

    provider = _get_provider(current_user, db)
    if provider.location_id != ping.haven_id:
        raise HTTPException(403, "This ping was not sent to your haven")

    current_round = ping.ping_round
    sos = ping.sos

    ping.status = PingStatus.rejected
    db.commit()

    # Guard: only reroute if SOS is still active and unassigned
    if sos.status != SOSStatus.active or sos.assigned_haven_id:
        return {"message": "Ping rejected — SOS already resolved"}

    # Count pings still waiting for a response in this round
    still_pending = db.query(SanctuaryPing).filter(
        SanctuaryPing.sos_id == sos.id,
        SanctuaryPing.ping_round == current_round,
        SanctuaryPing.status == PingStatus.sent,
    ).count()

    # Only escalate when every ping in this round is resolved (rejected/rerouted)
    # Cap at 3 rounds (9 havens total) to avoid infinite escalation
    MAX_ROUNDS = 3
    if still_pending == 0 and current_round < MAX_ROUNDS:
        print(f"[REROUTE] All round-{current_round} pings exhausted for SOS #{sos.id} "
              f"— escalating to round {current_round + 1} via escalation engine")
        # P1.1 FIX — use escalation engine (consistent with timeout path)
        # Build state dict matching what escalation.py expects
        from app.services.escalation import escalate_next_round
        already_pinged = [
            p.haven_id for p in sos.pings
            if p.status in (PingStatus.rejected, PingStatus.rerouted)
        ]
        state = {
            "sos_id":         sos.id,
            "round":          current_round,
            "already_pinged": already_pinged,
        }
        background_tasks.add_task(escalate_next_round, sos.id, state)
    elif still_pending == 0 and current_round >= MAX_ROUNDS:
        print(f"[WARN] SOS #{sos.id} exhausted all {MAX_ROUNDS} ping rounds — no Haven found")

    return {"message": "Ping rejected, rerouting to next haven"}


# ── User: Confirm Safe Arrival ────────────────────────────────────────

@router.post("/arrived/{sos_id}")
def confirm_arrival(
    sos_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    User physically arrived at the Haven and is safe.

    This is the happy ending of the Handshake Protocol.
    Resolves the SOS, notifies contacts, unlocks the rating screen.
    """
    sos = db.query(SOSEvent).filter(
        SOSEvent.id == sos_id,
        SOSEvent.user_id == current_user.id,
    ).first()
    if not sos:
        raise HTTPException(404, "SOS not found")

    # Mark the ACKed ping as arrived
    acked_ping = db.query(SanctuaryPing).filter(
        SanctuaryPing.sos_id == sos_id,
        SanctuaryPing.status == PingStatus.acked,
    ).first()
    if acked_ping:
        acked_ping.status = PingStatus.arrived
        acked_ping.arrived_at = datetime.utcnow()

    sos.status = SOSStatus.resolved
    sos.resolved_at = datetime.utcnow()

    # Sprint 3 — decrement capacity counter on the assigned Haven
    if sos.assigned_haven_id:
        assigned_haven = db.query(HavenLocation).filter(
            HavenLocation.id == sos.assigned_haven_id
        ).first()
        if assigned_haven and assigned_haven.active_sos_count > 0:
            assigned_haven.active_sos_count -= 1

    # Update Haven response_rate (pings_sent vs pings_acked)
    if sos.assigned_haven_id:
        haven_to_update = db.query(HavenLocation).filter(
            HavenLocation.id == sos.assigned_haven_id
        ).first()
        if haven_to_update:
            total_pings = db.query(SanctuaryPing).filter(
                SanctuaryPing.haven_id == sos.assigned_haven_id
            ).count()
            acked_pings = db.query(SanctuaryPing).filter(
                SanctuaryPing.haven_id == sos.assigned_haven_id,
                SanctuaryPing.status.in_([PingStatus.acked, PingStatus.arrived]),
            ).count()
            if total_pings > 0:
                haven_to_update.response_rate = round(acked_pings / total_pings, 3)

    db.commit()

    _notify_realtime("user-arrived", {
        "sos_id": sos_id,
        "haven_id": sos.assigned_haven_id,
    })

    return {
        "message": "You are marked as safe. Stay with the Haven until help arrives.",
        "sos_id": sos_id,
        "next": "Please rate your Haven to help the community",
    }


# ── User: Rate the Haven ──────────────────────────────────────────────

@router.post("/rate/{sos_id}")
def rate_haven(
    sos_id: int,
    req: RateHavenRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    User rates the Haven after being helped.
    This is the trust engine — ratings drive badge upgrades.
    """
    if not (1 <= req.stars <= 5):
        raise HTTPException(400, "Stars must be between 1 and 5")

    sos = db.query(SOSEvent).filter(
        SOSEvent.id == sos_id,
        SOSEvent.user_id == current_user.id,
    ).first()
    if not sos or not sos.assigned_haven_id:
        raise HTTPException(404, "No haven assist found for this SOS")

    # Prevent duplicate ratings
    existing = db.query(HavenRating).filter(HavenRating.sos_id == sos_id).first()
    if existing:
        raise HTTPException(400, "You have already rated this assist")

    rating = HavenRating(
        sos_id=sos_id,
        user_id=current_user.id,
        haven_id=sos.assigned_haven_id,
        stars=req.stars,
        note=req.note,
    )
    db.add(rating)
    db.commit()

    # Sprint 4 — Trust Engine recalculates Haven score + badge after every rating
    from app.services.trust_engine import recalculate_haven_trust, recalculate_user_trust
    trust_result = recalculate_haven_trust(sos.assigned_haven_id, db)

    # Also update the rater's own trust score
    recalculate_user_trust(current_user.id, db)

    return {
        "message":    "Thank you — your rating helps keep the community safe",
        "new_avg":    trust_result.get("avg_rating", 0),
        "badge":      trust_result.get("badge", "bronze"),
        "trust_score": trust_result.get("trust_score", 50),
    }


# ── Public: Nearby Havens ─────────────────────────────────────────────

@router.get("/nearby", response_model=List[HavenDetailResponse])
def get_nearby_havens(
    lat: float,
    lon: float,
    radius_km: float = 2.0,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    Return all active Havens within radius_km, sorted by distance.
    Used for the map screen and for the SOS flow.

    Includes tier, badge, ratings so the frontend can colour-code them.
    """
    all_havens = db.query(HavenLocation).filter(HavenLocation.is_active == True).all()

    result = []
    for h in all_havens:
        dist = haversine_km(lat, lon, h.latitude, h.longitude)
        if dist <= radius_km:
            result.append(HavenDetailResponse(
                id=h.id,
                name=h.name,
                address=h.address,
                latitude=h.latitude,
                longitude=h.longitude,
                tier=h.tier.value,
                type=h.type.value,
                is_active=h.is_active,
                total_assists=h.total_assists,
                avg_rating=h.avg_rating,
                badge=h.provider.badge if h.provider else None,
                distance_km=round(dist, 3),
            ))

    result.sort(key=lambda x: x.distance_km)
    return result


# ── Public: Leaderboard ───────────────────────────────────────────────

@router.get("/leaderboard")
def get_leaderboard(
    lat: float,
    lon: float,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Top 10 Haven providers by assists in the area — community recognition."""
    havens = db.query(HavenLocation).filter(
        HavenLocation.total_assists > 0
    ).order_by(HavenLocation.total_assists.desc()).limit(10).all()

    return [
        {
            "rank": i + 1,
            "name": h.name,
            "tier": h.tier.value,
            "badge": h.provider.badge if h.provider else None,
            "total_assists": h.total_assists,
            "avg_rating": h.avg_rating,
            "distance_km": round(haversine_km(lat, lon, h.latitude, h.longitude), 2),
        }
        for i, h in enumerate(havens)
    ]


# ═══════════════════════════════════════════════
#  SPRINT 3 — HAVEN SCHEDULE & CAPACITY MANAGEMENT
# ═══════════════════════════════════════════════

class UpdateScheduleRequest(BaseModel):
    opens_at:     Optional[str] = None    # "08:00"
    closes_at:    Optional[str] = None    # "22:00"
    days_open:    Optional[str] = None    # "0,1,2,3,4"
    capacity:     Optional[int] = None    # 1–5
    max_radius_km: Optional[float] = None # Circle tier only


@router.put("/schedule")
def update_schedule(
    req: UpdateScheduleRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    Update Haven operating schedule and capacity.

    Allows providers to set:
      - Business hours (opens_at / closes_at in HH:MM)
      - Days open (comma-separated weekday numbers, Mon=0)
      - Capacity (how many simultaneous SOS events to accept)
      - Max radius (Circle Havens only — how far to accept pings from)

    CONNECTS TO: _run_sanctuary_pings reads these fields during routing.
    """
    provider = db.query(HavenProvider).filter(
        HavenProvider.user_id == current_user.id
    ).first()
    if not provider or not provider.location:
        raise HTTPException(404, "You are not a registered Haven provider")

    haven = provider.location
    if req.opens_at is not None:
        haven.opens_at = req.opens_at
    if req.closes_at is not None:
        haven.closes_at = req.closes_at
    if req.days_open is not None:
        haven.days_open = req.days_open
    if req.capacity is not None:
        haven.capacity = max(1, min(5, req.capacity))  # clamp 1–5
    if req.max_radius_km is not None:
        if haven.tier == HavenTier.circle:
            haven.max_radius_km = req.max_radius_km
        else:
            raise HTTPException(400, "max_radius_km only applies to Circle tier Havens")

    db.commit()
    return {
        "message":     "Schedule updated",
        "opens_at":    haven.opens_at,
        "closes_at":   haven.closes_at,
        "days_open":   haven.days_open,
        "capacity":    haven.capacity,
        "max_radius_km": haven.max_radius_km,
    }


@router.get("/availability-check")
def check_my_availability(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    Provider self-check — am I currently reachable for Sanctuary Pings?

    Returns exactly what the routing engine would decide right now,
    so providers can debug why they're not receiving pings.
    """
    from datetime import datetime as dt
    import pytz

    provider = db.query(HavenProvider).filter(
        HavenProvider.user_id == current_user.id
    ).first()
    if not provider or not provider.location:
        raise HTTPException(404, "You are not a registered Haven provider")

    haven = provider.location
    now_ist = dt.now(pytz.timezone("Asia/Kolkata"))
    current_day  = str(now_ist.weekday())
    current_time = now_ist.strftime("%H:%M")

    checks = {
        "is_active":   haven.is_active,
        "is_on_duty":  provider.is_on_duty,
        "status":      provider.status.value,
        "within_hours": (
            not haven.opens_at or not haven.closes_at or
            haven.opens_at <= current_time <= haven.closes_at
        ),
        "open_today": (
            not haven.days_open or
            current_day in haven.days_open.split(",")
        ),
        "has_capacity": haven.active_sos_count < (haven.capacity or 1),
    }

    reachable = all(checks.values()) or haven.tier == HavenTier.anchor
    return {
        "reachable_now": reachable,
        "tier": haven.tier.value,
        "current_ist_time": current_time,
        "current_day_number": current_day,
        "active_sos_count": haven.active_sos_count,
        "capacity": haven.capacity,
        "response_rate": round(haven.response_rate or 0.0, 3),
        "checks": checks,
    }


# ═══════════════════════════════════════════════
#  SPRINT 4 — TRUST SCORE ENDPOINT
# ═══════════════════════════════════════════════

@router.get("/my-trust-score")
def get_my_trust_score(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    Return the current user's trust score and component breakdown.

    Used by the Profile page to show trust level and suggest
    how to improve it (verify ID, respond to more alerts, etc).

    CONNECTS TO: TrustEngine, TrustRecord table.
    """
    from app.models.models import TrustRecord, VerificationLevel
    from app.services.trust_engine import (
        recalculate_user_trust, VERIFICATION_BASE, calculate_score
    )

    record = db.query(TrustRecord).filter(
        TrustRecord.user_id == current_user.id
    ).first()

    if not record:
        # First access — create record
        score = recalculate_user_trust(current_user.id, db)
        record = db.query(TrustRecord).filter(
            TrustRecord.user_id == current_user.id
        ).first()

    # Suggestions to improve score
    suggestions = []
    if record.response_rate < 0.5:
        suggestions.append("Respond to SOS alerts from your circles faster")
    if record.successful_assists < 5:
        suggestions.append("Respond to more circle alerts to earn assist points")
    if record.days_since_active > 30:
        suggestions.append("You've been inactive — respond to an alert to prevent score decay")
    if record.verification_level.value < VerificationLevel.id_verified.value:
        suggestions.append("Verify your ID via DigiLocker to unlock the gold tier")

    return {
        "score":               record.score,
        "verification_level":  record.verification_level.value,
        "response_rate":       round(record.response_rate, 2),
        "successful_assists":  record.successful_assists,
        "days_since_active":   record.days_since_active,
        "last_calculated":     record.last_calculated_at.isoformat(),
        "tier": (
            "Gold"   if record.score >= 80 else
            "Silver" if record.score >= 55 else
            "Bronze"
        ),
        "suggestions": suggestions,
        "next_milestone": (
            f"{80 - record.score} points to Gold"   if record.score < 80 else
            f"{55 - record.score} points to Silver" if record.score < 55 else
            "Max tier reached"
        ),
    }
