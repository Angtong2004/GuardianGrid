"""
app/api/users.py  — Profile + Emergency Contacts
"""

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session
from typing import List

from app.core.security import get_current_user
from app.db.session import get_db
from app.models.models import User, EmergencyContact
from app.schemas.schemas import (
    UserResponse, UpdateProfileRequest,
    CreateContactRequest, ContactResponse, MessageResponse
)

router = APIRouter(tags=["Users"])


@router.get("/profile", response_model=UserResponse)
def get_profile(current_user: User = Depends(get_current_user)):
    """Return the authenticated user's profile."""
    return current_user


@router.put("/profile", response_model=UserResponse)
def update_profile(
    request: UpdateProfileRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Update the user's profile fields (all optional)."""
    if request.name is not None:
        current_user.name = request.name
    if request.onboarding_complete is not None:
        current_user.onboarding_complete = request.onboarding_complete
    if request.home_address is not None:
        current_user.home_address = request.home_address
    if request.home_lat is not None:
        current_user.home_lat = request.home_lat
    if request.home_lon is not None:
        current_user.home_lon = request.home_lon
    db.commit()
    db.refresh(current_user)
    return current_user


# ── Emergency Contacts ────────────────────────

@router.post("/contacts", response_model=ContactResponse, status_code=201)
def add_contact(
    request: CreateContactRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Add an emergency contact for the current user."""
    # Limit to 5 contacts in MVP
    existing_count = db.query(EmergencyContact)\
        .filter(EmergencyContact.user_id == current_user.id).count()
    if existing_count >= 5:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Maximum 5 emergency contacts allowed",
        )

    contact = EmergencyContact(
        user_id=current_user.id,
        name=request.name,
        phone=request.phone,
    )
    db.add(contact)
    db.commit()
    db.refresh(contact)
    return contact


@router.get("/contacts", response_model=List[ContactResponse])
def list_contacts(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Return all emergency contacts for the current user."""
    return db.query(EmergencyContact)\
        .filter(EmergencyContact.user_id == current_user.id).all()


@router.delete("/contacts/{contact_id}", response_model=MessageResponse)
def delete_contact(
    contact_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Delete one emergency contact. Users can only delete their own contacts."""
    contact = db.query(EmergencyContact).filter(
        EmergencyContact.id == contact_id,
        EmergencyContact.user_id == current_user.id,   # security check!
    ).first()

    if not contact:
        raise HTTPException(status_code=404, detail="Contact not found")

    db.delete(contact)
    db.commit()
    return MessageResponse(message="Contact deleted")
