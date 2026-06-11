"""
app/api/circles.py

Safe Circles API — Sprint 2

WHAT ARE SAFE CIRCLES?
  A Safe Circle is a named group of trusted people. Instead of a flat list
  of 5 phone numbers, a user has structured communities:

    Personal Circle  — family and close friends (everyone has one)
    Campus Circle    — students, hostel staff, institution security
    Neighbourhood    — local shop owners, nearby volunteers
    Volunteer Circle — NGO members, trained community helpers

  When SOS fires, the SOS processor alerts all circles the user belongs to,
  prioritising by type (personal first) and member trust score.

ENDPOINTS:
  POST   /circles                        → create a new circle
  GET    /circles                        → list all my circles (owned + member)
  GET    /circles/{id}                   → circle detail with member list
  DELETE /circles/{id}                   → owner deletes a circle
  POST   /circles/{id}/invite            → generate/refresh invite code
  POST   /circles/join/{invite_code}     → join a circle via invite code
  DELETE /circles/{id}/members/{user_id} → remove a member (owner/admin only)
  PUT    /circles/{id}/availability      → toggle my availability in a circle
  GET    /circles/my-alert-list          → who gets alerted when I trigger SOS
  POST   /circles/seed-personal          → convert existing contacts into Personal Circle

HOW IT CONNECTS TO SOS:
  sos.py imports get_circle_alert_members() from this module.
  The SOS processor calls it to get the full list of phones to SMS,
  replacing the old flat emergency_contacts query.

  Old flow:  SOS → query emergency_contacts → SMS
  New flow:  SOS → query safe_circles → ranked members → SMS
"""

import random
import string
from datetime import datetime
from typing import List, Optional
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session
from pydantic import BaseModel

from app.core.security import get_current_user
from app.db.session import get_db
from app.models.models import (
    User, SafeCircle, CircleMember, CircleType,
    MemberRole, MemberAvailability, EmergencyContact
)

router = APIRouter(prefix="/circles", tags=["Safe Circles"])


# ── Schemas ───────────────────────────────────────────────────────────

class CreateCircleRequest(BaseModel):
    name: str
    type: CircleType = CircleType.personal
    description: Optional[str] = None


class CircleMemberResponse(BaseModel):
    user_id: int
    name: Optional[str]
    phone: str
    role: str
    availability: str
    trust_score: int
    response_rate: float
    joined_at: datetime

    class Config:
        from_attributes = True


class CircleResponse(BaseModel):
    id: int
    name: str
    type: str
    description: Optional[str]
    invite_code: Optional[str]
    is_active: bool
    member_count: int
    my_role: str
    created_at: datetime

    class Config:
        from_attributes = True


class CircleDetailResponse(BaseModel):
    id: int
    name: str
    type: str
    description: Optional[str]
    invite_code: Optional[str]
    owner_id: int
    members: List[CircleMemberResponse]
    created_at: datetime


class AvailabilityRequest(BaseModel):
    availability: MemberAvailability


# ── Helpers ───────────────────────────────────────────────────────────

def _generate_invite_code() -> str:
    """6-char alphanumeric code — easy to share verbally or via text."""
    return "".join(random.choices(string.ascii_uppercase + string.digits, k=6))


def _get_my_membership(circle: SafeCircle, user_id: int) -> Optional[CircleMember]:
    """Find a user's membership record in a circle."""
    for m in circle.members:
        if m.user_id == user_id:
            return m
    return None


def _assert_owner_or_admin(circle: SafeCircle, user_id: int):
    """Raise 403 if user is not owner or admin of the circle."""
    membership = _get_my_membership(circle, user_id)
    if not membership or membership.role not in (MemberRole.owner, MemberRole.admin):
        raise HTTPException(403, "Only the circle owner or admin can do this")


# ── Create a Circle ───────────────────────────────────────────────────

@router.post("", status_code=201)
def create_circle(
    req: CreateCircleRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    Create a new Safe Circle.

    The creator automatically becomes the owner and first member.
    An invite code is generated immediately so the creator can share it.

    One user can own up to 5 circles (prevents spam).
    """
    owned = db.query(SafeCircle).filter(
        SafeCircle.owner_id == current_user.id,
        SafeCircle.is_active == True,
    ).count()
    if owned >= 5:
        raise HTTPException(400, "You can own a maximum of 5 circles")

    # Generate a unique invite code
    invite_code = _generate_invite_code()
    while db.query(SafeCircle).filter(SafeCircle.invite_code == invite_code).first():
        invite_code = _generate_invite_code()  # retry on collision (extremely rare)

    circle = SafeCircle(
        name=req.name,
        type=req.type,
        owner_id=current_user.id,
        description=req.description,
        invite_code=invite_code,
    )
    db.add(circle)
    db.flush()  # get circle.id

    # Creator joins as owner automatically
    membership = CircleMember(
        circle_id=circle.id,
        user_id=current_user.id,
        role=MemberRole.owner,
        availability=MemberAvailability.available,
        trust_score=75,  # owner starts with higher trust
    )
    db.add(membership)
    db.commit()

    return {
        "id": circle.id,
        "name": circle.name,
        "type": circle.type.value,
        "invite_code": invite_code,
        "message": f"Circle '{circle.name}' created. Share invite code: {invite_code}",
    }


# ── List My Circles ───────────────────────────────────────────────────

@router.get("", response_model=List[CircleResponse])
def list_my_circles(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    Return all circles I belong to — both owned and joined.
    Sorted: personal first, then by member count descending.
    """
    memberships = db.query(CircleMember).filter(
        CircleMember.user_id == current_user.id,
    ).all()

    result = []
    for m in memberships:
        c = m.circle
        if not c.is_active:
            continue
        result.append(CircleResponse(
            id=c.id,
            name=c.name,
            type=c.type.value,
            description=c.description,
            invite_code=c.invite_code if m.role in (MemberRole.owner, MemberRole.admin) else None,
            is_active=c.is_active,
            member_count=len(c.members),
            my_role=m.role.value,
            created_at=c.created_at,
        ))

    # Personal circles first, then sorted by member count
    result.sort(key=lambda x: (x.type != "personal", -x.member_count))
    return result


# ── Circle Detail ─────────────────────────────────────────────────────

@router.get("/{circle_id}")
def get_circle(
    circle_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    Full circle detail including all members.
    Only visible to circle members.
    """
    circle = db.query(SafeCircle).filter(SafeCircle.id == circle_id).first()
    if not circle:
        raise HTTPException(404, "Circle not found")

    membership = _get_my_membership(circle, current_user.id)
    if not membership:
        raise HTTPException(403, "You are not a member of this circle")

    members = []
    for m in circle.members:
        members.append({
            "user_id": m.user_id,
            "name": m.user.name,
            "phone": m.user.phone,
            "role": m.role.value,
            "availability": m.availability.value,
            "trust_score": m.trust_score,
            "response_rate": round(m.response_rate, 2),
            "joined_at": m.joined_at.isoformat(),
        })

    return {
        "id": circle.id,
        "name": circle.name,
        "type": circle.type.value,
        "description": circle.description,
        "invite_code": circle.invite_code if membership.role in (MemberRole.owner, MemberRole.admin) else None,
        "owner_id": circle.owner_id,
        "my_role": membership.role.value,
        "members": members,
        "created_at": circle.created_at.isoformat(),
    }


# ── Delete a Circle ───────────────────────────────────────────────────

@router.delete("/{circle_id}")
def delete_circle(
    circle_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Only the owner can delete a circle. Soft-delete (is_active=False)."""
    circle = db.query(SafeCircle).filter(SafeCircle.id == circle_id).first()
    if not circle:
        raise HTTPException(404, "Circle not found")
    if circle.owner_id != current_user.id:
        raise HTTPException(403, "Only the circle owner can delete it")

    circle.is_active = False
    db.commit()
    return {"message": f"Circle '{circle.name}' deleted"}


# ── Generate / Refresh Invite Code ───────────────────────────────────

@router.post("/{circle_id}/invite")
def refresh_invite_code(
    circle_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    Generate a new invite code for a circle (invalidates the old one).
    Useful if the code was shared too broadly.
    Owner/admin only.
    """
    circle = db.query(SafeCircle).filter(SafeCircle.id == circle_id).first()
    if not circle:
        raise HTTPException(404, "Circle not found")
    _assert_owner_or_admin(circle, current_user.id)

    new_code = _generate_invite_code()
    while db.query(SafeCircle).filter(SafeCircle.invite_code == new_code).first():
        new_code = _generate_invite_code()

    circle.invite_code = new_code
    db.commit()
    return {
        "invite_code": new_code,
        "message": "Invite code refreshed. Old code is now invalid.",
    }


# ── Join a Circle via Invite Code ─────────────────────────────────────

@router.post("/join/{invite_code}", status_code=201)
def join_circle(
    invite_code: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    Join a circle using its 6-character invite code.

    This is the primary onboarding flow for non-personal circles.
    A user shares the code via WhatsApp/SMS and their contact joins
    directly from the app.

    Limit: a user can be a member of at most 10 circles total.
    """
    circle = db.query(SafeCircle).filter(
        SafeCircle.invite_code == invite_code.upper(),
        SafeCircle.is_active == True,
    ).first()
    if not circle:
        raise HTTPException(404, "Invalid or expired invite code")

    # Already a member?
    existing = _get_my_membership(circle, current_user.id)
    if existing:
        raise HTTPException(400, "You are already a member of this circle")

    # Membership cap
    total_memberships = db.query(CircleMember).filter(
        CircleMember.user_id == current_user.id,
    ).count()
    if total_memberships >= 10:
        raise HTTPException(400, "You can be a member of at most 10 circles")

    membership = CircleMember(
        circle_id=circle.id,
        user_id=current_user.id,
        role=MemberRole.member,
        availability=MemberAvailability.available,
        trust_score=50,
    )
    db.add(membership)
    db.commit()

    return {
        "message": f"Joined '{circle.name}' ({circle.type.value} circle)",
        "circle_id": circle.id,
        "circle_name": circle.name,
        "circle_type": circle.type.value,
        "member_count": len(circle.members),
    }


# ── Remove a Member ───────────────────────────────────────────────────

@router.delete("/{circle_id}/members/{target_user_id}")
def remove_member(
    circle_id: int,
    target_user_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    Remove a member from a circle.
    Owner/admin can remove anyone. A member can remove themselves (leave).
    The owner cannot be removed (must delete the circle instead).
    """
    circle = db.query(SafeCircle).filter(SafeCircle.id == circle_id).first()
    if not circle:
        raise HTTPException(404, "Circle not found")

    # Allow self-removal (leaving) OR owner/admin removal
    if target_user_id != current_user.id:
        _assert_owner_or_admin(circle, current_user.id)

    if target_user_id == circle.owner_id:
        raise HTTPException(400, "The owner cannot be removed. Delete the circle instead.")

    target = db.query(CircleMember).filter(
        CircleMember.circle_id == circle_id,
        CircleMember.user_id == target_user_id,
    ).first()
    if not target:
        raise HTTPException(404, "Member not found in this circle")

    db.delete(target)
    db.commit()

    action = "Left" if target_user_id == current_user.id else "Removed member from"
    return {"message": f"{action} circle '{circle.name}'"}


# ── Toggle Availability ───────────────────────────────────────────────

@router.put("/{circle_id}/availability")
def set_availability(
    circle_id: int,
    req: AvailabilityRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    Toggle whether I receive SOS alerts from this circle.

    Use case: travelling, sleeping, or temporarily unavailable.
    Setting unavailable does NOT remove you from the circle.
    """
    membership = db.query(CircleMember).filter(
        CircleMember.circle_id == circle_id,
        CircleMember.user_id == current_user.id,
    ).first()
    if not membership:
        raise HTTPException(404, "You are not in this circle")

    membership.availability = req.availability
    db.commit()

    return {
        "availability": req.availability.value,
        "message": {
            "available":   "You will receive SOS alerts from this circle",
            "unavailable": "You won't receive alerts until you set yourself available again",
            "paused":      "Alerts paused",
        }.get(req.availability.value, "Updated"),
    }


# ── My Alert List (who gets called when I trigger SOS) ────────────────

@router.get("/my-alert-list")
def get_my_alert_list(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    Preview exactly who will be contacted if this user triggers SOS right now.

    Shows members ranked by: circle type priority → trust score → response rate.
    This is what the SOS processor uses — exposing it here lets the user
    audit and adjust before an emergency happens.
    """
    alert_members = get_circle_alert_members(current_user.id, db)
    return {
        "total_alerted": len(alert_members),
        "members": [
            {
                "name": m["name"],
                "phone": m["phone"],
                "circle_name": m["circle_name"],
                "circle_type": m["circle_type"],
                "trust_score": m["trust_score"],
            }
            for m in alert_members
        ],
    }


# ── Seed Personal Circle from Existing Contacts ───────────────────────

@router.post("/seed-personal", status_code=201)
def seed_personal_circle(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    One-time migration: convert the user's existing emergency_contacts
    into a Personal Safe Circle.

    This bridges Sprint 1 (flat contacts) → Sprint 2 (circles).
    Idempotent — safe to call multiple times.

    Note: contacts are stored by phone number, not user_id. If the
    contact is not a registered GuardianGrid user, they are stored as
    an external phone in the circle description for SMS-only alerting.
    """
    # Check if user already has a personal circle
    memberships = db.query(CircleMember).filter(
        CircleMember.user_id == current_user.id,
    ).all()
    for m in memberships:
        if m.circle.type == CircleType.personal and m.role == MemberRole.owner:
            return {
                "message": "Personal circle already exists",
                "circle_id": m.circle_id,
            }

    # Get existing emergency contacts
    contacts = db.query(EmergencyContact).filter(
        EmergencyContact.user_id == current_user.id,
    ).all()

    # Create the personal circle
    invite_code = _generate_invite_code()
    circle = SafeCircle(
        name=f"{current_user.name or 'My'} Personal Circle",
        type=CircleType.personal,
        owner_id=current_user.id,
        description="Auto-created from emergency contacts",
        invite_code=invite_code,
    )
    db.add(circle)
    db.flush()

    # Owner joins as owner
    db.add(CircleMember(
        circle_id=circle.id,
        user_id=current_user.id,
        role=MemberRole.owner,
        availability=MemberAvailability.available,
        trust_score=75,
    ))

    # For each contact, check if they're a registered user
    migrated = 0
    external_phones = []
    for contact in contacts:
        registered_user = db.query(User).filter(
            User.phone == contact.phone
        ).first()

        if registered_user and registered_user.id != current_user.id:
            # They're on GuardianGrid — add as circle member
            db.add(CircleMember(
                circle_id=circle.id,
                user_id=registered_user.id,
                role=MemberRole.member,
                availability=MemberAvailability.available,
                trust_score=60,
            ))
            migrated += 1
        else:
            # Not registered — store phone for SMS-only alerting
            external_phones.append(f"{contact.name}: {contact.phone}")

    if external_phones:
        circle.description = (
            f"Auto-created from emergency contacts. "
            f"External (SMS-only): {', '.join(external_phones)}"
        )

    db.commit()
    return {
        "message": "Personal circle created from your emergency contacts",
        "circle_id": circle.id,
        "invite_code": invite_code,
        "members_migrated": migrated,
        "external_sms_contacts": len(external_phones),
    }


# ═══════════════════════════════════════════════
#  SHARED UTILITY — used by SOS processor
# ═══════════════════════════════════════════════

def get_circle_alert_members(user_id: int, db: Session) -> List[dict]:
    """
    Return the ranked list of people to alert when user_id triggers SOS.

    Called by sos.py instead of the old emergency_contacts query.

    Ranking priority:
      1. Circle type: personal > campus > neighborhood > volunteer
      2. Within same type: trust_score descending
      3. Within same score: response_rate descending

    Only includes members who are:
      - In an active circle
      - Currently available
      - Not the SOS user themselves

    Deduplicates by phone number (a person in 2 circles only gets 1 SMS).

    Falls back to raw emergency_contacts if user has no circles yet,
    ensuring backward compatibility with pre-Sprint-2 users.
    """
    TYPE_PRIORITY = {
        CircleType.personal:     0,
        CircleType.campus:       1,
        CircleType.neighborhood: 2,
        CircleType.volunteer:    3,
    }

    # Get all circles this user belongs to
    memberships = db.query(CircleMember).filter(
        CircleMember.user_id == user_id,
    ).all()

    seen_phones = set()
    alert_list = []

    for my_membership in memberships:
        circle = my_membership.circle
        if not circle.is_active:
            continue

        for m in circle.members:
            if m.user_id == user_id:
                continue  # skip self
            if m.availability != MemberAvailability.available:
                continue  # skip unavailable members

            phone = m.user.phone
            if phone in seen_phones:
                continue  # deduplicate
            seen_phones.add(phone)

            alert_list.append({
                "user_id":      m.user_id,        # P2.1 — needed for AssistEvent creation
                "name":         m.user.name or phone,
                "phone":        phone,
                "circle_name":  circle.name,
                "circle_type":  circle.type.value,
                "type_priority": TYPE_PRIORITY.get(circle.type, 99),
                "trust_score":  m.trust_score,
                "response_rate": m.response_rate,
            })

    # Sort: personal first, then trust, then response rate
    alert_list.sort(key=lambda x: (
        x["type_priority"],
        -x["trust_score"],
        -x["response_rate"],
    ))

    # Fallback: if no circles, use raw emergency_contacts (backward compat)
    if not alert_list:
        contacts = db.query(EmergencyContact).filter(
            EmergencyContact.user_id == user_id
        ).all()
        for c in contacts:
            alert_list.append({
                "name":          c.name,
                "phone":         c.phone,
                "circle_name":   "Emergency Contacts (legacy)",
                "circle_type":   "personal",
                "type_priority": 0,
                "trust_score":   50,
                "response_rate": 0.0,
            })

    return alert_list
