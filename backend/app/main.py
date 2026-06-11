"""
app/main.py

The FastAPI application entry point.

This file:
  1. Creates the FastAPI app instance
  2. Configures CORS (allows the React frontend to call the API)
  3. Registers all route handlers
  4. Creates DB tables on startup (dev only — in prod use Alembic)
"""

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.core.config import settings
from app.db.session import engine
from app.models.models import Base  # noqa — needed to register models
from app.api import auth, users, sos, haven, circles, places, routing

# Create all tables on startup (dev convenience)
# In production, use: alembic upgrade head
Base.metadata.create_all(bind=engine)

app = FastAPI(
    title=settings.APP_NAME,
    version="1.0.0",
    description="GuardianGrid MVP — Personal Safety PWA",
)

# ── CORS ─────────────────────────────────────────────────────────────
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:5173",    # Vite dev server
        "http://localhost:80",      # Nginx
        "http://localhost",
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# ── Routes ────────────────────────────────────────────────────────────
app.include_router(auth.router)     # /auth/send-otp, /auth/verify-otp
app.include_router(users.router)    # /profile, /contacts
app.include_router(sos.router)
app.include_router(haven.router)    # /haven/*
app.include_router(circles.router)  # /circles/*
app.include_router(places.router)   # /places/nearby
app.include_router(routing.router)  # /routing/route


@app.get("/health")
def health_check():
    """Simple health check — Nginx/Docker uses this to verify the service is up."""
    return {"status": "ok", "service": "guardiangrid-backend"}


# ── Community Haven seed data ─────────────────────────────────────────
# Seeds a single test community helper so the Haven system works on
# first run. Institutions (hospitals, police, pharmacies) are fetched
# live from Overpass/OSM — do NOT seed them here.
@app.on_event("startup")
def seed_havens():
    from app.db.session import SessionLocal
    from app.models.models import (
        HavenLocation, HavenProvider, HavenType, HavenTier,
        ProviderStatus, User
    )

    db = SessionLocal()
    try:
        if db.query(HavenLocation).count() == 0:
            # ── Dev seed: Jorhat Engineering College area, Jorhat, Assam ──
            # Real locations within 5km of JEC for realistic demo

            havens = [
                HavenLocation(
                    name="Jorhat Engineering College Main Gate",
                    latitude=26.7476, longitude=94.2120,
                    type=HavenType.shop, tier=HavenTier.community,
                    address="JEC Campus, Jorhat, Assam",
                    is_active=True,
                    opens_at="06:00", closes_at="22:00",
                ),
                HavenLocation(
                    name="JEC Campus Medical Room",
                    latitude=26.7480, longitude=94.2135,
                    type=HavenType.pharmacy, tier=HavenTier.anchor,
                    address="Jorhat Engineering College, Assam",
                    is_active=True,
                    opens_at="08:00", closes_at="20:00",
                ),
                HavenLocation(
                    name="Jorhat Medical College & Hospital",
                    latitude=26.7612, longitude=94.2198,
                    type=HavenType.shop, tier=HavenTier.anchor,
                    address="Barbheta, Jorhat, Assam",
                    is_active=True,
                    opens_at="00:00", closes_at="23:59",
                ),
                HavenLocation(
                    name="Sarupathar Police Station",
                    latitude=26.7523, longitude=94.2089,
                    type=HavenType.shop, tier=HavenTier.anchor,
                    address="Sarupathar, Jorhat, Assam",
                    is_active=True,
                    opens_at="00:00", closes_at="23:59",
                ),
            ]
            db.add_all(havens)
            db.flush()

            # ── On-duty test provider at JEC Main Gate ──
            # Ensures community helpers always return at least 1 result
            test_user = db.query(User).filter(User.phone == "+919999999999").first()
            if not test_user:
                test_user = User(phone="+919999999999", name="GuardianGrid Test Helper")
                db.add(test_user)
                db.flush()

            db.add(HavenProvider(
                user_id=test_user.id,
                location_id=havens[0].id,
                status=ProviderStatus.active,
                badge="gold",
                is_on_duty=True,
            ))
            db.commit()

            print(f"[SEED] {len(havens)} havens seeded around Jorhat Engineering College")
            print(f"[SEED] Test provider ON DUTY at JEC Main Gate")
            print(f"[SEED] Dev coords: lat=26.7476, lon=94.2120")

    except Exception as e:
        db.rollback()
        print(f"[SEED] Error: {e}")
    finally:
        db.close()
