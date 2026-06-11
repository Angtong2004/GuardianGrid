"""
app/models/models.py

GuardianGrid — Full Haven Network Database Schema

THE CORE IDEA:
  A Safe Haven is not just a map pin. It is a living node in a
  community protection network. Every Haven has a real human provider
  behind it who receives a Sanctuary Ping, acknowledges it, and
  physically shelters the person in danger.

TABLE RELATIONSHIPS:
  User ──< EmergencyContact
  User ──< SOSEvent ──< SanctuaryPing >── HavenLocation
  User ──< HavenProvider >── HavenLocation
  SOSEvent ──< HavenRating

HAVEN NETWORK TIERS:
  ANCHOR    — Institutions (pharmacies, police, hospitals). Always on.
  COMMUNITY — Verified businesses (Aadhaar/phone). Rated by users.
  CIRCLE    — Trusted individuals (neighbours, volunteers). Vouched in.
"""

from datetime import datetime
from sqlalchemy import (
    Column, Integer, String, Float, Boolean,
    DateTime, ForeignKey, Enum, Text
)
from sqlalchemy.orm import relationship
import enum

from app.db.session import Base


# ═══════════════════════════════════════════════
#  ENUMERATIONS
# ═══════════════════════════════════════════════

class SOSStatus(str, enum.Enum):
    active    = "active"
    resolved  = "resolved"
    cancelled = "cancelled"


class HavenTier(str, enum.Enum):
    """
    The three trust tiers of the Haven Network.
    ANCHOR is highest trust, CIRCLE is most personal.
    """
    anchor    = "anchor"     # institutions — pharmacy, police, hospital
    community = "community"  # verified businesses — shopkeepers, dhabas
    circle    = "circle"     # trusted individuals — neighbours, volunteers


class HavenType(str, enum.Enum):
    pharmacy  = "pharmacy"
    police    = "police"
    hospital  = "hospital"
    shop      = "shop"
    volunteer = "volunteer"  # Community volunteer / neighbour
    home      = "home"       # Circle Haven — private residence
    other     = "other"


class PingStatus(str, enum.Enum):
    """
    Lifecycle of a single Sanctuary Ping to one Haven.

    sent → provider notified
    acked → provider confirmed they will help
    arrived → user confirmed safe arrival
    rerouted → provider didn't respond in 10s → next Haven pinged
    rejected → provider explicitly declined (rare, but possible)
    """
    sent     = "sent"
    acked    = "acked"
    arrived  = "arrived"
    rerouted = "rerouted"
    rejected = "rejected"


class ProviderStatus(str, enum.Enum):
    """Whether a Haven provider is currently accepting Sanctuary Pings."""
    active   = "active"    # accepting pings
    inactive = "inactive"  # temporarily offline
    pending  = "pending"   # registration under review


# ═══════════════════════════════════════════════
#  CORE USER TABLE
# ═══════════════════════════════════════════════

class User(Base):
    """
    One row = one registered user.
    A user can ALSO be a Haven provider (same account, different role).
    """
    __tablename__ = "users"

    id                  = Column(Integer, primary_key=True, index=True)
    phone               = Column(String(20), unique=True, nullable=False, index=True)
    name                = Column(String(100), nullable=True)
    created_at          = Column(DateTime, default=datetime.utcnow)
    onboarding_complete = Column(Boolean, default=False, nullable=False)
    home_address        = Column(String(200), nullable=True)
    home_lat            = Column(Float, nullable=True)
    home_lon            = Column(Float, nullable=True)

    # Relationships
    contacts      = relationship("EmergencyContact", back_populates="user",
                                 cascade="all, delete-orphan")
    sos_events    = relationship("SOSEvent", back_populates="user",
                                 cascade="all, delete-orphan")
    haven_profile = relationship("HavenProvider", back_populates="user",
                                 uselist=False)  # one user → one provider profile


# ═══════════════════════════════════════════════
#  EMERGENCY CONTACTS
# ═══════════════════════════════════════════════

class EmergencyContact(Base):
    """People who receive SMS when this user triggers SOS."""
    __tablename__ = "emergency_contacts"

    id         = Column(Integer, primary_key=True, index=True)
    user_id    = Column(Integer, ForeignKey("users.id"), nullable=False)
    name       = Column(String(100), nullable=False)
    phone      = Column(String(20), nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow)

    user = relationship("User", back_populates="contacts")


# ═══════════════════════════════════════════════
#  HAVEN NETWORK — THE CORE OF GUARDIANGRID
# ═══════════════════════════════════════════════

class HavenLocation(Base):
    """
    A physical Safe Haven — the actual place a person walks into.

    Each HavenLocation has one HavenProvider (the human behind it).
    Anchor Havens may have no provider (staffed institutions).
    """
    __tablename__ = "haven_locations"

    id          = Column(Integer, primary_key=True, index=True)
    name        = Column(String(200), nullable=False)
    latitude    = Column(Float, nullable=False)
    longitude   = Column(Float, nullable=False)
    address     = Column(String(300), nullable=True)
    tier        = Column(Enum(HavenTier), default=HavenTier.community, nullable=False)
    type        = Column(Enum(HavenType), default=HavenType.other)
    is_active   = Column(Boolean, default=True)   # provider toggled on/off
    opens_at    = Column(String(10), nullable=True)   # "08:00"
    closes_at   = Column(String(10), nullable=True)   # "22:00"
    created_at  = Column(DateTime, default=datetime.utcnow)

    # Trust metrics (computed from ratings)
    total_assists = Column(Integer, default=0)
    avg_rating    = Column(Float, default=0.0)

    # Sprint 3 — availability scheduling
    # max_radius_km: Circle Havens only respond to users within this range
    # days_open: comma-separated days e.g. "0,1,2,3,4" (Mon=0 … Sun=6)
    # capacity: max simultaneous SOS events this Haven can handle (default 1)
    # auto_deactivate_at: UTC datetime when Haven auto-goes-offline (provider shift end)
    max_radius_km     = Column(Float, nullable=True)          # None = unlimited
    days_open         = Column(String(20), default="0,1,2,3,4,5,6")  # all days
    capacity          = Column(Integer, default=1)
    active_sos_count  = Column(Integer, default=0)            # live counter
    response_rate     = Column(Float, default=0.0)            # fraction of pings acked

    # Relationships
    provider = relationship("HavenProvider", back_populates="location", uselist=False)
    pings    = relationship("SanctuaryPing", back_populates="haven")
    ratings  = relationship("HavenRating", back_populates="haven")


class HavenProvider(Base):
    """
    The human behind a Haven Location.

    This is who receives the Sanctuary Ping on their device.
    One provider → one Haven location (in MVP).

    TRUST TIERS:
      Bronze  — newly registered, <5 assists
      Silver  — 5–20 assists, avg rating ≥ 4.0
      Gold    — 20+ assists, avg rating ≥ 4.5
    """
    __tablename__ = "haven_providers"

    id          = Column(Integer, primary_key=True, index=True)
    user_id     = Column(Integer, ForeignKey("users.id"), nullable=False, unique=True)
    location_id = Column(Integer, ForeignKey("haven_locations.id"), nullable=True)
    status      = Column(Enum(ProviderStatus), default=ProviderStatus.active)  # auto-approved in MVP
    badge       = Column(String(20), default="bronze")  # bronze / silver / gold
    fcm_token   = Column(String(300), nullable=True)    # Firebase token for push alerts
    is_on_duty  = Column(Boolean, default=False)         # provider manually toggles
    joined_at   = Column(DateTime, default=datetime.utcnow)

    # Relationships
    user     = relationship("User", back_populates="haven_profile")
    location = relationship("HavenLocation", back_populates="provider")


# ═══════════════════════════════════════════════
#  SOS + HANDSHAKE PROTOCOL
# ═══════════════════════════════════════════════

class SOSEvent(Base):
    """
    One row = one SOS trigger by one user.
    Links to all the Sanctuary Pings sent for this emergency.
    """
    __tablename__ = "sos_events"

    id           = Column(Integer, primary_key=True, index=True)
    user_id      = Column(Integer, ForeignKey("users.id"), nullable=False)
    latitude     = Column(Float, nullable=False)
    longitude    = Column(Float, nullable=False)
    status       = Column(Enum(SOSStatus), default=SOSStatus.active)
    # Which haven finally helped (null until someone acks)
    assigned_haven_id = Column(Integer, ForeignKey("haven_locations.id"), nullable=True)
    created_at   = Column(DateTime, default=datetime.utcnow)
    resolved_at  = Column(DateTime, nullable=True)

    # Relationships
    user          = relationship("User", back_populates="sos_events")
    pings         = relationship("SanctuaryPing", back_populates="sos",
                                 order_by="SanctuaryPing.sent_at")
    rating        = relationship("HavenRating", back_populates="sos", uselist=False)
    assigned_haven = relationship("HavenLocation", foreign_keys=[assigned_haven_id])


class SanctuaryPing(Base):
    """
    THE HANDSHAKE PROTOCOL — one row per ping sent to one Haven.

    When SOS fires, we ping the nearest 3 Havens simultaneously.
    The first to ACK becomes the assigned Haven.
    If none ACK within 10 seconds, we reroute to the next 3.

    Timeline:
      sent_at  → when we notified the provider
      acked_at → when the provider said "I will help"
      arrived_at → when the user physically arrived safe
    """
    __tablename__ = "sanctuary_pings"

    id          = Column(Integer, primary_key=True, index=True)
    sos_id      = Column(Integer, ForeignKey("sos_events.id"), nullable=False)
    haven_id    = Column(Integer, ForeignKey("haven_locations.id"), nullable=False)
    status      = Column(Enum(PingStatus), default=PingStatus.sent)
    ping_round  = Column(Integer, default=1)  # 1 = first 3 havens, 2 = rerouted, etc.
    sent_at     = Column(DateTime, default=datetime.utcnow)
    acked_at    = Column(DateTime, nullable=True)
    arrived_at  = Column(DateTime, nullable=True)

    # Relationships
    sos   = relationship("SOSEvent", back_populates="pings")
    haven = relationship("HavenLocation", back_populates="pings")


class HavenRating(Base):
    """
    User rates the Haven after each assist.
    This is the trust engine — bad Havens get flagged, good ones get badges.
    """
    __tablename__ = "haven_ratings"

    id       = Column(Integer, primary_key=True, index=True)
    sos_id   = Column(Integer, ForeignKey("sos_events.id"), nullable=False, unique=True)
    user_id  = Column(Integer, ForeignKey("users.id"), nullable=False)
    haven_id = Column(Integer, ForeignKey("haven_locations.id"), nullable=False)
    stars    = Column(Integer, nullable=False)   # 1–5
    note     = Column(Text, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)

    # Relationships
    sos   = relationship("SOSEvent", back_populates="rating")
    haven = relationship("HavenLocation", back_populates="ratings")

# ═══════════════════════════════════════════════
#  SPRINT 2 — SAFE CIRCLES
# ═══════════════════════════════════════════════

class CircleType(str, enum.Enum):
    """
    The four circle types mirror real community structures.

    personal    — family and close friends (replaces flat emergency contacts)
    campus      — students, hostel staff, security in an institution
    neighborhood— local businesses and nearby volunteers
    volunteer   — NGO members, trained community helpers
    """
    personal     = "personal"
    campus       = "campus"
    neighborhood = "neighborhood"
    volunteer    = "volunteer"


class MemberRole(str, enum.Enum):
    owner  = "owner"   # created the circle, can manage it
    admin  = "admin"   # can invite/remove members
    member = "member"  # standard circle member


class MemberAvailability(str, enum.Enum):
    available   = "available"    # will receive SOS alerts
    unavailable = "unavailable"  # temporarily opted out (e.g. travelling)
    paused      = "paused"       # system-paused (repeated no-response)


class SafeCircle(Base):
    """
    A named group of trusted people around a user.

    One user can own multiple circles and be a member of many others.
    When SOS fires, all circles the user belongs to are alerted —
    prioritised by circle type (personal first, then others).

    RELATIONSHIP MAP:
      User ──< SafeCircle (owner)
      SafeCircle ──< CircleMember >── User
    """
    __tablename__ = "safe_circles"

    id          = Column(Integer, primary_key=True, index=True)
    name        = Column(String(100), nullable=False)
    type        = Column(Enum(CircleType), nullable=False, default=CircleType.personal)
    owner_id    = Column(Integer, ForeignKey("users.id"), nullable=False)
    description = Column(String(300), nullable=True)
    # Invite code — 6-char alphanumeric, used for self-signup joins
    invite_code = Column(String(10), unique=True, nullable=True, index=True)
    is_active   = Column(Boolean, default=True)
    created_at  = Column(DateTime, default=datetime.utcnow)

    # Relationships
    owner   = relationship("User", foreign_keys=[owner_id], backref="owned_circles")
    members = relationship("CircleMember", back_populates="circle",
                           cascade="all, delete-orphan")


class CircleMember(Base):
    """
    One row = one user's membership in one circle.

    The same user can be in many circles with different roles.
    availability lets a member pause alerts without leaving the circle.

    trust_score is set by the Trust Engine (Sprint 4) — starts at 50.
    response_rate is updated every time this member receives an SOS alert.
    """
    __tablename__ = "circle_members"

    id           = Column(Integer, primary_key=True, index=True)
    circle_id    = Column(Integer, ForeignKey("safe_circles.id"), nullable=False)
    user_id      = Column(Integer, ForeignKey("users.id"), nullable=False)
    role         = Column(Enum(MemberRole), default=MemberRole.member)
    availability = Column(Enum(MemberAvailability), default=MemberAvailability.available)
    trust_score  = Column(Integer, default=50)    # 0–100, updated by Trust Engine
    response_rate = Column(Float, default=0.0)    # 0.0–1.0, fraction of alerts responded to
    joined_at    = Column(DateTime, default=datetime.utcnow)

    # Relationships
    circle = relationship("SafeCircle", back_populates="members")
    user   = relationship("User", foreign_keys=[user_id], backref="circle_memberships")


# ═══════════════════════════════════════════════
#  SPRINT 4 — TRUST ENGINE
# ═══════════════════════════════════════════════

class VerificationLevel(int, enum.Enum):
    """
    Each step adds to the base trust score.
      phone_verified  = +10  (everyone starts here)
      email_verified  = +5   (optional)
      id_verified     = +20  (DigiLocker eKYC — Haven providers)
      community_rated = +15  (has ≥3 ratings with avg ≥ 4.0)
    """
    unverified      = 0
    phone_verified  = 1
    email_verified  = 2
    id_verified     = 3
    community_rated = 4


class TrustRecord(Base):
    """
    One row per user — computed and cached trust metrics.

    The TrustEngine recalculates this after every:
      - SOS assist (successful or failed)
      - Haven rating received
      - Verification level change
      - Inactivity period (score decays)

    FORMULA (matches spec):
      score = (verification_base
               + response_bonus
               + assist_bonus
               - inactivity_penalty
               + community_bonus)

    Clamped to 0–100.

    CONNECTS TO:
      - CircleMember.trust_score  (Sprint 2 — member ranking)
      - HavenLocation routing     (Sprint 3 — routing priority)
      - Progressive Escalation    (Sprint 5 — candidate ranking)
    """
    __tablename__ = "trust_records"

    id                 = Column(Integer, primary_key=True, index=True)
    user_id            = Column(Integer, ForeignKey("users.id"), nullable=False, unique=True)
    score              = Column(Integer, default=50)       # 0–100
    verification_level = Column(
        Enum(VerificationLevel), default=VerificationLevel.phone_verified
    )
    response_rate      = Column(Float, default=0.0)        # fraction of alerts responded to
    successful_assists = Column(Integer, default=0)        # times marked arrived
    total_alerts_sent  = Column(Integer, default=0)        # total SOS alerts received
    total_alerts_acked = Column(Integer, default=0)        # alerts the user responded to
    days_since_active  = Column(Integer, default=0)        # updated daily by background job
    last_calculated_at = Column(DateTime, default=datetime.utcnow)
    created_at         = Column(DateTime, default=datetime.utcnow)

    # Relationship
    user = relationship("User", foreign_keys=[user_id], backref="trust_record")


class AssistEvent(Base):
    """
    One row = one time a user responded to an SOS alert as a circle member.

    Distinct from SanctuaryPing (Haven handshake) —
    this tracks circle-member responses (Sprint 2 alert list).

    status:
      notified  — SMS sent to this person
      viewed    — they opened the app in response
      responded — they took action (called 112, went to scene)
      ignored   — no action within 10 minutes
    """
    __tablename__ = "assist_events"

    id            = Column(Integer, primary_key=True, index=True)
    sos_id        = Column(Integer, ForeignKey("sos_events.id"), nullable=False)
    helper_id     = Column(Integer, ForeignKey("users.id"), nullable=False)
    status        = Column(String(20), default="notified")
    notified_at   = Column(DateTime, default=datetime.utcnow)
    responded_at  = Column(DateTime, nullable=True)
    response_time_seconds = Column(Integer, nullable=True)

    # Relationships
    sos    = relationship("SOSEvent", foreign_keys=[sos_id])
    helper = relationship("User", foreign_keys=[helper_id])
