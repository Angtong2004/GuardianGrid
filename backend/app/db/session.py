"""
app/db/session.py

Sets up the database connection pool.

SQLAlchemy gives us two things:
  - engine: the actual connection to PostgreSQL
  - SessionLocal: a factory that creates database sessions

A "session" is like a transaction — you open one, do your queries,
then close it. Using a context manager (with/finally) ensures the
session always closes even if an error occurs.
"""

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker, DeclarativeBase

from app.core.config import settings


# Create the engine
# For SQLite, we must set check_same_thread=False and disable pool_pre_ping.
if settings.DATABASE_URL.startswith("sqlite"):
    engine = create_engine(
        settings.DATABASE_URL,
        connect_args={"check_same_thread": False},
    )
else:
    engine = create_engine(
        settings.DATABASE_URL,
        pool_pre_ping=True,
    )

# SessionLocal is a class — calling SessionLocal() gives you a session
SessionLocal = sessionmaker(
    autocommit=False,   # we control commits manually
    autoflush=False,    # we control flushes manually
    bind=engine,
)


# Base class for all our database models
# All models inherit from this
class Base(DeclarativeBase):
    pass


def get_db():
    """
    FastAPI dependency — provides a database session per request.

    Usage in any endpoint:
        def my_endpoint(db: Session = Depends(get_db)):
            ...

    This ensures the session is always closed after the request,
    even if an exception occurs.
    """
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
