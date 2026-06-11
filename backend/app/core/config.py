"""
app/core/config.py

All environment variables are read HERE and only here.
Every other module imports from this file.

Why: If you need to change a setting, there is exactly one place to look.
"""

from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    # Database
    DATABASE_URL: str

    # Redis
    REDIS_URL: str

    # JWT
    JWT_SECRET: str
    JWT_ALGORITHM: str = "HS256"
    JWT_EXPIRE_MINUTES: int = 10080

    # SMS
    TWILIO_ACCOUNT_SID: str
    TWILIO_AUTH_TOKEN: str
    TWILIO_FROM_NUMBER: str

    # Internal services
    REALTIME_URL: str

    # External services — swappable without frontend changes
    # Routing: OSRM (default public demo). Replace with self-hosted or ORS/Mapbox URL.
    ROUTING_URL: str = "https://router.project-osrm.org"
    # Overpass: OpenStreetMap POI queries
    OVERPASS_URL: str = "https://overpass-api.de/api/interpreter"

    # Internal endpoint shared secret — prevents external callers from
    # triggering SOS or escalation via /api/internal/* routes.
    # Set to a long random string in production.
    INTERNAL_SECRET: str = "dev_internal_secret_replace_in_prod"

    # App
    APP_ENV: str = "development"
    APP_NAME: str = "GuardianGrid"

    class Config:
        env_file = ".env"


# Single instance — imported everywhere as:
#   from app.core.config import settings
settings = Settings()
