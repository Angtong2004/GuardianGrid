"""
app/services/sms.py

SMS sending via Twilio.

In development (APP_ENV=development), messages are printed to console.
In production, they're sent via Twilio's API.

WHY SEPARATE THIS?
  Keeping Twilio code in a service file means:
  - Easy to swap providers (Twilio → MSG91)
  - Easy to mock in tests
  - API routes stay clean
"""

from typing import List
from app.core.config import settings


def send_otp_sms(phone: str, otp: str):
    """Send a one-time password via SMS."""
    message = f"Your GuardianGrid OTP is: {otp}. Valid for 5 minutes. Do not share this."

    if settings.APP_ENV == "development":
        print(f"[SMS → {phone}] {message}")
        return

    _send_via_twilio(phone, message)


def send_sos_sms(contacts: List, user_name: str, lat: float, lon: float, sos_id: int):
    """
    Send an SOS alert to all emergency contacts concurrently.

    Uses ThreadPoolExecutor so all contacts receive SMS simultaneously
    instead of sequentially. 5 contacts at 1s/each = 5s sequential vs
    ~1s concurrent. Critical in emergencies.

    Includes a Google Maps link so contacts can navigate to the user.
    """
    from concurrent.futures import ThreadPoolExecutor, as_completed

    # Use placeholder text when coordinates are unavailable
    if lat == 0.0 and lon == 0.0:
        location_text = "Location unavailable at time of alert — contact them directly."
    else:
        maps_url = f"https://maps.google.com/?q={lat},{lon}"
        location_text = f"Last known location: {maps_url}"

    message = (
        f"🚨 EMERGENCY ALERT from GuardianGrid\n"
        f"{user_name} has triggered an SOS.\n"
        f"{location_text}\n"
        f"SOS ID: #{sos_id}"
    )

    if settings.APP_ENV == "development":
        for contact in contacts:
            print(f"[SOS SMS → {contact.name} ({contact.phone})] {message}")
        return

    def _send_one(contact):
        try:
            _send_via_twilio(contact.phone, message)
            print(f"[SMS] Sent to {contact.name} ({contact.phone})")
        except Exception as e:
            print(f"[ERROR] SMS to {contact.phone} failed: {e}")

    # Send all contacts concurrently — max 10 threads (Twilio supports burst)
    with ThreadPoolExecutor(max_workers=min(len(contacts), 10)) as executor:
        futures = [executor.submit(_send_one, c) for c in contacts]
        for f in as_completed(futures):
            pass  # errors logged inside _send_one


def _send_via_twilio(to_phone: str, message: str):
    """Internal function — sends via Twilio API."""
    from twilio.rest import Client

    client = Client(settings.TWILIO_ACCOUNT_SID, settings.TWILIO_AUTH_TOKEN)
    client.messages.create(
        body=message,
        from_=settings.TWILIO_FROM_NUMBER,
        to=to_phone,
    )
