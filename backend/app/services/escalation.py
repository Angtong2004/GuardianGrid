"""
app/services/escalation.py

Progressive Escalation Engine — Sprint 5

PROBLEM SOLVED:
  Sending 3 simultaneous Sanctuary Pings causes "bystander effect" —
  each provider assumes another will respond, so none do.
  Progressive escalation pings 1 at a time, expanding on no-response.

ESCALATION WORKFLOW:
  SOS triggered
    ↓
  Rank ALL reachable candidates (Havens + circle members)
    ↓
  Ping candidate #1 (best: anchor + high trust + nearest)
    ↓
  Wait 10 seconds (Redis TTL key)
    ↓
  No ACK? → Ping candidate #2
    ↓
  Wait 10 seconds
    ↓
  No ACK? → Ping candidates #3 AND #4 simultaneously (urgency mode)
    ↓
  Wait 15 seconds
    ↓
  Still nothing? → Ping remaining candidates + notify all circles
    ↓
  Max 3 rounds, 9 candidates total

RANKING FORMULA:
  rank_score = (tier_weight * 40)
             + (trust_score * 0.30)
             + (distance_weight * 20)
             + (response_rate * 10)

  tier_weight:    community=1.0, circle=0.9, anchor=0.6
  distance_weight: 1.0 if <100m, 0.8 if <300m, 0.5 if <500m, 0.2 if >500m

CONNECTS TO:
  - haven.py  _run_sanctuary_pings  (replaced by this engine in Sprint 5)
  - Redis     TTL keys for 10s timeout tracking
  - trust_engine.py  for candidate scoring
  - sos.py    trigger (now calls escalation_engine.start_escalation)
"""

from datetime import datetime
from sqlalchemy.orm import Session
from typing import List, Tuple

from app.models.models import (
    HavenLocation, HavenTier, HavenProvider, ProviderStatus,
    SOSEvent, SOSStatus, SanctuaryPing, PingStatus,
)
from app.services.trust_engine import get_user_trust_score


# ── Ranking weights ───────────────────────────────────────────────────
#
# PRIORITY ORDER (matches user expectation):
#   1. Emergency contacts — SMS sent immediately (handled in sos.py)
#   2. Community helpers  — on-duty shopkeepers, volunteers (pinged first)
#   3. Emergency shelters — police, hospitals, pharmacies (pinged if helpers fail)
#
# Why community > anchor in rounds 1-2?
#   Helpers are real people who acknowledge personally and stay with the user.
#   Police/hospitals are institutions — impersonal, may have procedures.
#   Anchor havens serve as the guaranteed last-resort fallback (round 3+).
#
# Anchor havens still score well due to proximity + response_rate bonuses,
# so a pharmacy 50m away will still outrank a volunteer 2km away.
# The tier weight just ensures equal-distance helpers are preferred.

TIER_WEIGHT = {
    HavenTier.community:  1.0,   # helpers first — on-duty people who chose to help
    HavenTier.circle:     0.9,   # trusted personal network second
    HavenTier.anchor:     0.6,   # institutions third — last resort escalation
}


def _distance_weight(km: float) -> float:
    if km < 0.1:   return 1.0
    if km < 0.3:   return 0.8
    if km < 0.5:   return 0.5
    return 0.2


from app.utils import haversine_km as _km  # shared haversine — replaces local def


def _rank_score(haven: HavenLocation, dist_km: float, provider_trust: int = 50) -> float:
    """
    Composite ranking score — higher = ping this Haven first.

    Components:
      tier       → 0–40 pts  (anchor always first)
      trust      → 0–30 pts  (provider trust score from TrustRecord)
      distance   → 0–20 pts  (nearer = better)
      response   → 0–10 pts  (historical response rate)

    P1.2 FIX: provider_trust is now passed in from get_ranked_candidates()
    which pre-fetches TrustRecord scores in a single query, instead of
    using the non-existent trust_score_cache attribute.
    """
    tier_pts     = TIER_WEIGHT.get(haven.tier, 0.5) * 40
    trust_pts    = (provider_trust / 100) * 30
    dist_pts     = _distance_weight(dist_km) * 20
    response_pts = (haven.response_rate or 0.0) * 10

    return tier_pts + trust_pts + dist_pts + response_pts


# ── Availability check (reused from Sprint 3) ─────────────────────────

def _is_reachable(haven: HavenLocation, dist_km: float) -> bool:
    from datetime import datetime as dt, timezone, timedelta

    # IST = UTC+5:30 — use stdlib only (pytz not required)
    IST = timezone(timedelta(hours=5, minutes=30))
    now_ist = dt.now(IST)
    t = now_ist.strftime("%H:%M")

    def in_hours():
        if not haven.opens_at or not haven.closes_at:
            return True
        return haven.opens_at <= t <= haven.closes_at

    # days_open / capacity / active_sos_count / max_radius_km are planned columns
    # not yet in the DB schema — use safe defaults until migrations add them
    def has_capacity():
        return True   # no capacity column yet — always assume available

    def open_today():
        return True   # no days_open column yet — always assume open

    if not has_capacity() or not open_today():
        return False

    if haven.tier == HavenTier.anchor:
        return in_hours()

    if haven.tier == HavenTier.community:
        on_duty = (haven.provider and haven.provider.is_on_duty
                   and haven.provider.status == ProviderStatus.active)
        return on_duty and in_hours()

    if haven.tier == HavenTier.circle:
        on_duty = (haven.provider and haven.provider.is_on_duty
                   and haven.provider.status == ProviderStatus.active)
        return on_duty and in_hours()

    return False


# ── Ranked candidate list ─────────────────────────────────────────────

def get_ranked_candidates(
    sos: SOSEvent,
    db: Session,
    exclude_haven_ids: List[int] = None,
) -> List[Tuple[HavenLocation, float, float]]:
    """
    Return all reachable Havens ranked by composite score.

    Returns list of (haven, dist_km, rank_score) sorted desc by rank_score.
    exclude_haven_ids: skip Havens already pinged for this SOS.

    P1.2 FIX: Pre-fetches TrustRecord scores for all providers in one query
    so _rank_score() gets real trust scores instead of always using 50.
    """
    from app.models.models import TrustRecord

    exclude = set(exclude_haven_ids or [])
    all_havens = db.query(HavenLocation).filter(
        HavenLocation.is_active == True,
    ).all()

    # Pre-fetch all provider user_ids from reachable havens
    provider_user_ids = [
        h.provider.user_id for h in all_havens
        if h.provider and h.provider.user_id
    ]

    # Single query for all trust scores (avoids N+1 queries)
    trust_scores = {}
    if provider_user_ids:
        records = db.query(TrustRecord).filter(
            TrustRecord.user_id.in_(provider_user_ids)
        ).all()
        trust_scores = {r.user_id: r.score for r in records}

    candidates = []
    for h in all_havens:
        if h.id in exclude:
            continue
        dist = _km(sos.latitude, sos.longitude, h.latitude, h.longitude)
        if _is_reachable(h, dist):
            # Look up real trust score; default 50 for new providers with no record
            provider_trust = 50
            if h.provider and h.provider.user_id:
                provider_trust = trust_scores.get(h.provider.user_id, 50)
            score = _rank_score(h, dist, provider_trust)
            candidates.append((h, dist, score))

    candidates.sort(key=lambda x: -x[2])   # highest rank first
    return candidates


# ── Ping single Haven ─────────────────────────────────────────────────

def _ping_single(haven: HavenLocation, sos: SOSEvent, dist: float,
                 ping_round: int, db: Session) -> int:
    """
    Create a SanctuaryPing row and fire the socket event.
    Returns the ping id.
    """
    from app.api.haven import _notify_realtime

    ping = SanctuaryPing(
        sos_id=sos.id,
        haven_id=haven.id,
        status=PingStatus.sent,
        ping_round=ping_round,
    )
    db.add(ping)
    db.flush()

    _notify_realtime("sanctuary-ping", {
        "ping_id":    ping.id,
        "sos_id":     sos.id,
        "haven_id":   haven.id,
        "user_lat":   sos.latitude,
        "user_lon":   sos.longitude,
        "distance_km": round(dist, 3),
        "ping_round": ping_round,
        "escalation_mode": True,
    })

    print(f"[ESCALATION] Round {ping_round} → Haven #{haven.id} "
          f"({haven.name}) tier={haven.tier.value} "
          f"dist={dist:.2f}km")
    return ping.id


# ── Main entry point ─────────────────────────────────────────────────

def start_escalation(sos_id: int):
    """
    Background-task entry point.

    Opens its own DB session (safe for FastAPI BackgroundTasks).
    Runs the full progressive escalation sequence using Redis timers.
    """
    from app.db.session import SessionLocal
    import redis as redis_lib
    import os
    import json

    db = SessionLocal()
    r  = redis_lib.from_url(os.getenv("REDIS_URL", "redis://redis:6379"))

    try:
        sos = db.query(SOSEvent).filter(SOSEvent.id == sos_id).first()
        if not sos or sos.status != SOSStatus.active:
            return

        already_pinged = []
        ping_round = 1

        # Round 1 — best single candidate
        candidates = get_ranked_candidates(sos, db, exclude_haven_ids=already_pinged)
        if not candidates:
            print(f"[ESCALATION] SOS #{sos_id}: no reachable Havens at round 1")
            # Tell frontend immediately — no point spinning with zero candidates
            try:
                import httpx, os
                httpx.post(
                    f"{os.getenv('REALTIME_URL', 'http://realtime:3001')}/internal/no-haven-found",
                    json={"sos_id": sos_id, "rounds_tried": 0},
                    timeout=3.0,
                )
            except Exception:
                pass
            db.close()
            return

        top = candidates[0]
        pid = _ping_single(top[0], sos, top[1], ping_round, db)
        db.commit()
        already_pinged.append(top[0].id)

        # Store escalation state in Redis for the ack-timeout worker to resume
        state = {
            "sos_id":          sos_id,
            "round":           ping_round,
            "already_pinged":  already_pinged,
            "last_ping_id":    pid,
        }
        # Primary key — expires in 10s, triggers the escalation worker
        r.setex(f"escalation:{sos_id}", 10, json.dumps(state))

        # Backup key — survives 60s so the worker can read state AFTER expiry
        # (expired keys lose their value — worker reads this instead)
        r.setex(f"escalation_state:{sos_id}", 60, json.dumps(state))

        print(f"[ESCALATION] SOS #{sos_id} round 1 sent. "
              f"Waiting 10s for ACK from Haven #{top[0].id}")

    except Exception as e:
        print(f"[ESCALATION ERROR] SOS #{sos_id}: {e}")
    finally:
        db.close()


def escalate_next_round(sos_id: int, current_state: dict):
    """
    Called by the Redis expiry worker when a ping TTL expires without ACK.
    Sends next candidate(s) based on round number.

    Round 1: 1 ping
    Round 2: 1 ping (second best)
    Round 3: 2 pings simultaneously (urgency — time is critical)
    Round 4+: notify all remaining + alert all circles
    """
    from app.db.session import SessionLocal
    import redis as redis_lib
    import os
    import json

    db = SessionLocal()
    r  = redis_lib.from_url(os.getenv("REDIS_URL", "redis://redis:6379"))

    try:
        sos = db.query(SOSEvent).filter(SOSEvent.id == sos_id).first()
        if not sos or sos.status != SOSStatus.active:
            print(f"[ESCALATION] SOS #{sos_id} already resolved — stopping")
            return

        # Check if an ACK arrived while we were waiting
        ack_exists = db.query(SanctuaryPing).filter(
            SanctuaryPing.sos_id == sos_id,
            SanctuaryPing.status == PingStatus.acked,
        ).first()
        if ack_exists:
            print(f"[ESCALATION] SOS #{sos_id} already acked — stopping escalation")
            return

        already_pinged = current_state.get("already_pinged", [])
        ping_round     = current_state.get("round", 1) + 1

        candidates = get_ranked_candidates(sos, db, exclude_haven_ids=already_pinged)
        if not candidates:
            print(f"[ESCALATION] SOS #{sos_id}: exhausted all Havens at round {ping_round}")
            # Tell the frontend — spinner must stop, show 112 fallback
            try:
                import httpx, os
                httpx.post(
                    f"{os.getenv('REALTIME_URL', 'http://realtime:3001')}/internal/no-haven-found",
                    json={"sos_id": sos_id, "rounds_tried": ping_round},
                    timeout=3.0,
                )
            except Exception:
                pass
            return

        # Round 3+ = urgency mode: ping 2 at once
        to_ping = candidates[:2] if ping_round >= 3 else candidates[:1]

        new_pings = []
        for haven, dist, score in to_ping:
            pid = _ping_single(haven, sos, dist, ping_round, db)
            already_pinged.append(haven.id)
            new_pings.append(pid)

        db.commit()

        # Set next escalation timer
        ttl = 15 if ping_round >= 3 else 10
        state = {
            "sos_id":         sos_id,
            "round":          ping_round,
            "already_pinged": already_pinged,
            "last_ping_ids":  new_pings,
        }
        # Update both keys for next round
        r.setex(f"escalation:{sos_id}", ttl, json.dumps(state))
        r.setex(f"escalation_state:{sos_id}", ttl + 60, json.dumps(state))

        # Notify frontend which round is running
        try:
            import httpx, os
            httpx.post(
                f"{os.getenv('REALTIME_URL', 'http://realtime:3001')}/internal/escalation-round",
                json={"sos_id": sos_id, "round": ping_round, "havens_tried": len(already_pinged)},
                timeout=3.0,
            )
        except Exception:
            pass  # realtime notification is non-critical

        print(f"[ESCALATION] SOS #{sos_id} round {ping_round}: "
              f"pinged {len(to_ping)} Haven(s), next check in {ttl}s")

    except Exception as e:
        print(f"[ESCALATION NEXT ERROR] SOS #{sos_id}: {e}")
    finally:
        db.close()
