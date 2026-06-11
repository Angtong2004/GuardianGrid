"""
app/services/trust_engine.py

Trust Engine v1 — Sprint 4

FORMULA (no AI, pure arithmetic as per spec):

  score = verification_base
        + response_bonus
        + assist_bonus
        - inactivity_penalty
        + community_bonus

  verification_base:
    unverified       = 0
    phone_verified   = 10
    email_verified   = 15   (phone + email)
    id_verified      = 35   (phone + ID — Haven providers)
    community_rated  = 50   (phone + ID + community trust)

  response_bonus    = min(response_rate * 30, 30)   → max +30
  assist_bonus      = min(successful_assists * 2, 20) → max +20
  inactivity_penalty = min(days_since_active // 30, 15) → max -15
  community_bonus   = min(avg_haven_rating * 2, 10)  → max +10 (providers only)

  Total max = 50 + 30 + 20 + 10 = 110, clamped to 100.

HOW IT CONNECTS:
  - Called from haven.py after every rating (recalculate_haven_trust)
  - Called from circles.py when building alert list (get_user_trust_score)
  - Called from sos.py after every SOS resolution
  - CircleMember.trust_score is updated here
  - Badge tier upgrades happen here (bronze → silver → gold)

DESIGN DECISION — why no AI:
  AI scoring requires training data we don't have at launch.
  This deterministic formula is transparent, debuggable, and
  produces sensible results on day 1 with zero data.
  Sprint 4+ can layer ML on top once we have 1000+ assist events.
"""

from datetime import datetime, timedelta
from sqlalchemy.orm import Session
from app.models.models import (
    TrustRecord, VerificationLevel,
    HavenProvider, HavenLocation,
    CircleMember, User,
)


# ── Verification base scores ──────────────────────────────────────────

VERIFICATION_BASE = {
    VerificationLevel.unverified:      0,
    VerificationLevel.phone_verified:  10,
    VerificationLevel.email_verified:  15,
    VerificationLevel.id_verified:     35,
    VerificationLevel.community_rated: 50,
}


# ── Core formula ──────────────────────────────────────────────────────

def calculate_score(
    verification_level: VerificationLevel,
    response_rate: float,        # 0.0–1.0
    successful_assists: int,
    days_since_active: int,
    avg_haven_rating: float = 0.0,  # providers only, 0–5
) -> int:
    """
    Pure function — no DB access. Takes metrics, returns integer score 0–100.
    Call recalculate_user_trust() or recalculate_haven_trust() for DB updates.
    """
    base     = VERIFICATION_BASE.get(verification_level, 10)
    response = min(response_rate * 30, 30)
    assists  = min(successful_assists * 2, 20)
    inactive = min(days_since_active // 30, 15)
    community = min(avg_haven_rating * 2, 10) if avg_haven_rating else 0

    raw = base + response + assists - inactive + community
    return max(0, min(100, int(raw)))


# ── User trust recalculation ──────────────────────────────────────────

def recalculate_user_trust(user_id: int, db: Session) -> int:
    """
    Recalculate and persist TrustRecord for a regular user.
    Creates the record if it doesn't exist yet.

    Call this after:
      - User responds to (or ignores) an SOS alert
      - A Haven rating is submitted by this user
      - Verification level changes

    Returns the new score.
    """
    from app.models.models import AssistEvent

    # Get or create trust record
    record = db.query(TrustRecord).filter(
        TrustRecord.user_id == user_id
    ).first()

    if not record:
        record = TrustRecord(
            user_id=user_id,
            verification_level=VerificationLevel.phone_verified,
        )
        db.add(record)
        db.flush()

    # Count assist events for this user
    from sqlalchemy import func
    total = db.query(func.count(AssistEvent.id)).filter(
        AssistEvent.helper_id == user_id,
    ).scalar() or 0

    responded = db.query(func.count(AssistEvent.id)).filter(
        AssistEvent.helper_id == user_id,
        AssistEvent.status == "responded",
    ).scalar() or 0

    assists = db.query(func.count(AssistEvent.id)).filter(
        AssistEvent.helper_id == user_id,
        AssistEvent.status == "responded",
    ).scalar() or 0

    response_rate = (responded / total) if total > 0 else 0.0

    # Days since any activity (SOS triggered or assist responded)
    user = db.query(User).filter(User.id == user_id).first()
    days_inactive = 0
    if user and user.created_at:
        last_assist = db.query(AssistEvent).filter(
            AssistEvent.helper_id == user_id,
            AssistEvent.status == "responded",
        ).order_by(AssistEvent.responded_at.desc()).first()

        last_activity = (
            last_assist.responded_at if last_assist
            else user.created_at
        )
        days_inactive = (datetime.utcnow() - last_activity).days

    new_score = calculate_score(
        verification_level=record.verification_level,
        response_rate=response_rate,
        successful_assists=assists,
        days_since_active=days_inactive,
    )

    # Persist
    record.score             = new_score
    record.response_rate     = round(response_rate, 3)
    record.successful_assists = assists
    record.total_alerts_sent  = total
    record.total_alerts_acked = responded
    record.days_since_active  = days_inactive
    record.last_calculated_at = datetime.utcnow()

    # Propagate to all CircleMember rows for this user
    memberships = db.query(CircleMember).filter(
        CircleMember.user_id == user_id
    ).all()
    for m in memberships:
        m.trust_score   = new_score
        m.response_rate = response_rate

    db.commit()
    print(f"[TRUST] User #{user_id} score: {new_score} "
          f"(response_rate={response_rate:.2f}, assists={assists}, "
          f"inactive_days={days_inactive})")
    return new_score


# ── Haven trust recalculation ─────────────────────────────────────────

def recalculate_haven_trust(haven_id: int, db: Session) -> dict:
    """
    Recalculate trust metrics for a Haven and upgrade provider badge.

    Call this after:
      - A haven_rating is submitted
      - An SOS is marked arrived at this Haven
      - A ping is rejected (affects response_rate)

    Returns dict with new score and badge.
    """
    from sqlalchemy import func
    from app.models.models import HavenRating, SanctuaryPing, PingStatus

    haven = db.query(HavenLocation).filter(
        HavenLocation.id == haven_id
    ).first()
    if not haven:
        return {}

    # Recompute avg_rating and total_assists from actual data
    rating_agg = db.query(
        func.avg(HavenRating.stars).label("avg"),
        func.count(HavenRating.id).label("total"),
    ).filter(HavenRating.haven_id == haven_id).first()

    haven.avg_rating   = round(float(rating_agg.avg or 0), 2)
    haven.total_assists = int(rating_agg.total or 0)

    # Response rate
    total_pings = db.query(func.count(SanctuaryPing.id)).filter(
        SanctuaryPing.haven_id == haven_id
    ).scalar() or 0

    acked_pings = db.query(func.count(SanctuaryPing.id)).filter(
        SanctuaryPing.haven_id == haven_id,
        SanctuaryPing.status.in_([PingStatus.acked, PingStatus.arrived]),
    ).scalar() or 0

    haven.response_rate = round(
        (acked_pings / total_pings) if total_pings > 0 else 0.0, 3
    )

    # Compute provider trust score
    provider = haven.provider
    verification = VerificationLevel.phone_verified
    if provider:
        # Check if DigiLocker verified (id_verified)
        # In MVP we use the badge as proxy; Sprint 5 will use DigiLocker API
        if provider.badge in ("silver", "gold"):
            verification = VerificationLevel.id_verified
        if haven.avg_rating >= 4.0 and haven.total_assists >= 3:
            verification = VerificationLevel.community_rated

    haven_score = calculate_score(
        verification_level=verification,
        response_rate=haven.response_rate,
        successful_assists=haven.total_assists,
        days_since_active=0,  # Havens don't decay while active
        avg_haven_rating=haven.avg_rating,
    )

    # Badge tier upgrade (matches original haven.py thresholds)
    new_badge = "bronze"
    if haven.total_assists >= 20 and haven.avg_rating >= 4.5:
        new_badge = "gold"
    elif haven.total_assists >= 5 and haven.avg_rating >= 4.0:
        new_badge = "silver"

    if provider:
        old_badge = provider.badge
        provider.badge = new_badge
        if old_badge != new_badge:
            print(f"[TRUST] Haven #{haven_id} badge upgraded: {old_badge} → {new_badge}")

    # Update TrustRecord for the provider user
    if provider:
        prov_record = db.query(TrustRecord).filter(
            TrustRecord.user_id == provider.user_id
        ).first()
        if not prov_record:
            prov_record = TrustRecord(
                user_id=provider.user_id,
                verification_level=verification,
            )
            db.add(prov_record)

        prov_record.score              = haven_score
        prov_record.verification_level = verification
        prov_record.response_rate      = haven.response_rate
        prov_record.successful_assists = haven.total_assists
        prov_record.last_calculated_at = datetime.utcnow()

    db.commit()
    print(f"[TRUST] Haven #{haven_id} → score={haven_score}, "
          f"badge={new_badge}, avg_rating={haven.avg_rating}, "
          f"assists={haven.total_assists}, response_rate={haven.response_rate}")

    return {
        "haven_id":       haven_id,
        "trust_score":    haven_score,
        "badge":          new_badge,
        "avg_rating":     haven.avg_rating,
        "total_assists":  haven.total_assists,
        "response_rate":  haven.response_rate,
    }


# ── Convenience: get score without recalculating ─────────────────────

def get_user_trust_score(user_id: int, db: Session) -> int:
    """Fast lookup — returns cached score or 50 (default) if no record."""
    record = db.query(TrustRecord).filter(
        TrustRecord.user_id == user_id
    ).first()
    return record.score if record else 50
