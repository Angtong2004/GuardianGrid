"""
app/api/auth.py

Authentication endpoints:
  POST /auth/send-otp    → generate and send a 6-digit OTP via SMS
  POST /auth/verify-otp  → verify OTP, return JWT token

OTP FLOW:
  1. User enters phone number
  2. We generate a 6-digit code and store it in Redis with a 5-minute TTL
  3. We send the code via Twilio SMS
  4. User submits the code
  5. We check it against Redis — if match, create a JWT and return it
  6. Redis key is deleted so the OTP can't be reused

Redis key format:  otp:{phone}  →  "123456"  (expires in 5 minutes)
"""

import random
import string
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

import redis as redis_client

from app.core.config import settings
from app.core.security import create_access_token
from app.db.session import get_db
from app.models.models import User
from app.schemas.schemas import (
    SendOTPRequest, VerifyOTPRequest,
    TokenResponse, MessageResponse
)
from app.services.sms import send_otp_sms


router = APIRouter(prefix="/auth", tags=["Authentication"])

# Redis connection — used for OTP storage
r = redis_client.from_url(settings.REDIS_URL, decode_responses=True)

OTP_TTL_SECONDS = 300   # OTP expires in 5 minutes


def _generate_otp() -> str:
    """Generate a 6-digit numeric OTP."""
    return "".join(random.choices(string.digits, k=6))


def _redis_key(phone: str) -> str:
    """Redis key format for an OTP."""
    return f"otp:{phone}"


@router.post("/send-otp", response_model=MessageResponse)
def send_otp(request: SendOTPRequest, db: Session = Depends(get_db)):
    """
    Step 1 of login: send an OTP to the user's phone.

    - Generates a 6-digit code
    - Stores it in Redis for 5 minutes
    - Sends it via SMS
    - Does NOT create a user yet (that happens on verify)
    """
    # P3.1 — Rate limit: max 3 OTP requests per phone per 10 minutes
    # Prevents SMS bombing and Twilio cost abuse
    rate_key = f"otp_rate:{request.phone}"
    otp_attempts = r.get(rate_key)
    if otp_attempts and int(otp_attempts) >= 3:
        raise HTTPException(
            status_code=429,
            detail="Too many OTP requests. Please wait 10 minutes before trying again.",
        )
    pipe = r.pipeline()
    pipe.incr(rate_key)
    pipe.expire(rate_key, 600)   # 10-minute window
    pipe.execute()

    otp = _generate_otp()

    # Store in Redis with expiry
    r.setex(_redis_key(request.phone), OTP_TTL_SECONDS, otp)

    # In development, print the OTP to console instead of sending SMS
    if settings.APP_ENV == "development":
        print(f"[DEV] OTP for {request.phone}: {otp}")
    else:
        send_otp_sms(phone=request.phone, otp=otp)

    return MessageResponse(message="OTP sent successfully")


@router.post("/verify-otp", response_model=TokenResponse)
def verify_otp(request: VerifyOTPRequest, db: Session = Depends(get_db)):
    """
    Step 2 of login: verify the OTP and return a JWT.

    - Checks OTP against Redis
    - Deletes the OTP (single-use)
    - Creates user if first login (phone-based upsert)
    - Returns JWT token
    """
    # P3.1 — Brute-force guard: max 5 wrong attempts per phone
    attempt_key = f"otp_attempts:{request.phone}"
    attempts = r.get(attempt_key)
    if attempts and int(attempts) >= 5:
        raise HTTPException(
            status_code=429,
            detail="Too many incorrect attempts. Please request a new OTP.",
        )

    stored_otp = r.get(_redis_key(request.phone))

    if not stored_otp:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="OTP expired or not found. Please request a new one.",
        )

    if stored_otp != request.otp:
        # Increment failed attempt counter (TTL matches OTP TTL)
        pipe = r.pipeline()
        pipe.incr(attempt_key)
        pipe.expire(attempt_key, OTP_TTL_SECONDS)
        pipe.execute()
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Incorrect OTP",
        )

    # OTP verified — delete it and clear attempt counter
    r.delete(_redis_key(request.phone))
    r.delete(attempt_key)

    # Get or create user (first login creates the account)
    user = db.query(User).filter(User.phone == request.phone).first()
    if not user:
        user = User(phone=request.phone)
        db.add(user)
        db.commit()
        db.refresh(user)

    token = create_access_token(user_id=user.id)

    return TokenResponse(access_token=token, user_id=user.id)
