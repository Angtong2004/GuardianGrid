"""
app/core/security.py

JWT (JSON Web Token) authentication.

HOW JWT WORKS:
  1. User logs in → server creates a token containing user_id
  2. Token is signed with a secret key → tamper-proof
  3. Client stores the token (localStorage)
  4. Every request sends: Authorization: Bearer <token>
  5. Server verifies signature → extracts user_id → no DB lookup needed

Why no DB lookup? The token itself is the proof of identity.
This is called "stateless auth" — the server holds no session state.
"""

from datetime import datetime, timedelta
from typing import Optional

from jose import JWTError, jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from sqlalchemy.orm import Session

from app.core.config import settings
from app.db.session import get_db
from app.models.models import User


# HTTPBearer reads the "Authorization: Bearer <token>" header
bearer_scheme = HTTPBearer()


def create_access_token(user_id: int) -> str:
    """
    Create a signed JWT token containing the user's ID.

    The token expires after JWT_EXPIRE_MINUTES (default 7 days).
    """
    expire = datetime.utcnow() + timedelta(minutes=settings.JWT_EXPIRE_MINUTES)

    payload = {
        "sub": str(user_id),   # "sub" = subject (who this token is for)
        "exp": expire,          # expiry time
        "iat": datetime.utcnow(),  # issued at
    }

    return jwt.encode(payload, settings.JWT_SECRET, algorithm=settings.JWT_ALGORITHM)


def verify_token(token: str) -> Optional[int]:
    """
    Verify a JWT token and return the user_id inside it.
    Returns None if token is invalid or expired.
    """
    try:
        payload = jwt.decode(
            token,
            settings.JWT_SECRET,
            algorithms=[settings.JWT_ALGORITHM]
        )
        user_id = int(payload.get("sub"))
        return user_id
    except (JWTError, TypeError, ValueError):
        return None


def get_current_user(
    credentials: HTTPAuthorizationCredentials = Depends(bearer_scheme),
    db: Session = Depends(get_db),
) -> User:
    """
    FastAPI dependency — extracts and validates the current user.

    Usage in any protected endpoint:
        def my_endpoint(current_user: User = Depends(get_current_user)):
            # current_user is the authenticated User object
            ...

    Raises 401 if token is missing, invalid, or user doesn't exist.
    """
    token = credentials.credentials
    user_id = verify_token(token)

    if not user_id:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired token",
            headers={"WWW-Authenticate": "Bearer"},
        )

    user = db.query(User).filter(User.id == user_id).first()
    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User not found",
        )

    return user
