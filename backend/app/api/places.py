"""
app/api/places.py

GET /places/nearby?lat=&lon=

Returns a unified list of nearby places for the Home map:
  - Police stations, hospitals, pharmacies, shelters → Overpass API (OpenStreetMap)
  - Community Haven helpers → database

Architecture:
  Frontend calls only this endpoint — never Overpass directly.
  OVERPASS_URL is configured in settings so it can be swapped without
  touching any frontend code (e.g. dev → prod mirror, or API change).

Caching strategy:
  1. Query Overpass with a 3-second timeout.
  2. On success → store result in Redis (TTL 30 minutes) as the place cache.
  3. On failure → return cached result from Redis if available.
  4. If no cache → return community helpers only (never a blank map).
"""

import json
import httpx
import redis as redis_lib

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.security import get_current_user
from app.db.session import get_db
from app.models.models import User, HavenLocation, HavenProvider, ProviderStatus
from app.utils import haversine_km

router = APIRouter(tags=["Places"])

CACHE_TTL_SECONDS = 1800   # 30 minutes
SEARCH_RADIUS_M   = 5000   # 5 km — covers Jorhat city from JEC campus


# ── Overpass query ────────────────────────────────────────────────────

def _build_overpass_query(lat: float, lon: float, radius_m: int) -> str:
    """
    Overpass QL query — fetches nodes/ways for safety-relevant amenities.
    Returns JSON. Timeout set inside query (Overpass server-side timeout).
    """
    return f"""
[out:json][timeout:15];
(
  node["amenity"="hospital"](around:{radius_m},{lat},{lon});
  way["amenity"="hospital"](around:{radius_m},{lat},{lon});
  node["amenity"="police"](around:{radius_m},{lat},{lon});
  way["amenity"="police"](around:{radius_m},{lat},{lon});
  node["amenity"="pharmacy"](around:{radius_m},{lat},{lon});
  way["amenity"="pharmacy"](around:{radius_m},{lat},{lon});
  node["amenity"="shelter"](around:{radius_m},{lat},{lon});
  node["amenity"="social_facility"]["social_facility"="shelter"](around:{radius_m},{lat},{lon});
);
out center;
"""


def _amenity_to_category(amenity: str) -> str:
    return {
        "hospital":       "hospital",
        "police":         "police",
        "pharmacy":       "pharmacy",
        "shelter":        "shelter",
        "social_facility": "shelter",
    }.get(amenity, "other")


def _parse_overpass_elements(elements: list, user_lat: float, user_lon: float) -> list:
    """Convert Overpass elements into unified place dicts."""
    places = []
    for el in elements:
        tags = el.get("tags", {})
        name = tags.get("name") or tags.get("name:en") or tags.get("amenity", "Unknown")
        amenity = tags.get("amenity", "")
        category = _amenity_to_category(amenity)

        # nodes have lat/lon directly; ways have a "center" object
        if el["type"] == "node":
            lat, lon = el.get("lat"), el.get("lon")
        else:
            center = el.get("center", {})
            lat, lon = center.get("lat"), center.get("lon")

        if lat is None or lon is None:
            continue

        places.append({
            "id":          f"osm-{el['type']}-{el['id']}",
            "name":        name,
            "category":    category,
            "lat":         lat,
            "lon":         lon,
            "distance_km": round(haversine_km(user_lat, user_lon, lat, lon), 2),
            "source":      "osm",
            "address":     tags.get("addr:street", ""),
        })
    return places


# ── DB helpers ────────────────────────────────────────────────────────

def _get_community_helpers(lat: float, lon: float, db: Session, radius_km: float = 5.0) -> list:
    """
    Return on-duty community Haven helpers within radius_km.
    Always included regardless of Overpass success/failure.
    """
    havens = (
        db.query(HavenLocation, HavenProvider)
        .join(HavenProvider, HavenProvider.location_id == HavenLocation.id)
        .filter(
            HavenLocation.is_active == True,
            HavenProvider.is_on_duty == True,
            HavenProvider.status    == ProviderStatus.active,
        )
        .all()
    )

    helpers = []
    for location, provider in havens:
        dist = haversine_km(lat, lon, location.latitude, location.longitude)
        if dist <= radius_km:
            helpers.append({
                "id":          f"helper-{location.id}",
                "name":        location.name,
                "category":    "helper",
                "lat":         location.latitude,
                "lon":         location.longitude,
                "distance_km": round(dist, 2),
                "source":      "community",
                "address":     location.address or "",
            })

    helpers.sort(key=lambda x: x["distance_km"])
    return helpers


# ── Redis cache ───────────────────────────────────────────────────────

def _cache_key(lat: float, lon: float) -> str:
    # Round to ~300m grid so nearby queries share a cache bucket
    return f"places:{round(lat, 2)}:{round(lon, 2)}"


def _get_cache(r, key: str):
    try:
        raw = r.get(key)
        return json.loads(raw) if raw else None
    except Exception:
        return None


def _set_cache(r, key: str, data: list):
    try:
        r.setex(key, CACHE_TTL_SECONDS, json.dumps(data))
    except Exception:
        pass


# ── Endpoint ──────────────────────────────────────────────────────────

@router.get("/places/nearby")
def get_nearby_places(
    lat: float = Query(..., description="User latitude"),
    lon: float = Query(..., description="User longitude"),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    Unified nearby places for the Home map.

    Response shape (list of):
      {
        id:          str   — unique (osm-node-123 or helper-45)
        name:        str
        category:    "police"|"hospital"|"pharmacy"|"shelter"|"helper"
        lat:         float
        lon:         float
        distance_km: float
        source:      "osm"|"community"
        address:     str
      }
    """
    # Reject clearly invalid coordinates — GPS not ready or device at null island.
    # Prevents caching an empty Overpass result for the ocean that would then
    # be served to the user for 30 minutes after GPS becomes available.
    if abs(lat) < 0.5 and abs(lon) < 0.5:
        raise HTTPException(
            status_code=400,
            detail="Invalid coordinates. Wait for GPS to be ready before requesting places."
        )

    r = redis_lib.from_url(settings.REDIS_URL, decode_responses=True)
    cache_key = _cache_key(lat, lon)

    # Always fetch community helpers from DB (fast, always fresh)
    helpers = _get_community_helpers(lat, lon, db)

    # Attempt Overpass for real POIs
    osm_places = None
    try:
        query = _build_overpass_query(lat, lon, SEARCH_RADIUS_M)
        resp = httpx.post(
            settings.OVERPASS_URL,
            data={"data": query},
            timeout=12.0,         # increased — Overpass cold queries from Docker need headroom
            headers={"User-Agent": "GuardianGrid/1.0 (safety app; contact@guardiangrid.in)"},
        )
        resp.raise_for_status()
        elements = resp.json().get("elements", [])
        osm_places = _parse_overpass_elements(elements, lat, lon)

        # Only cache non-empty results — an empty response (ocean coords, Overpass down)
        # must not poison the cache for valid nearby queries.
        if osm_places:
            _set_cache(r, cache_key, osm_places)
            print(f"[Places] Overpass OK — {len(osm_places)} POIs, cache refreshed")
        else:
            print("[Places] Overpass returned 0 POIs — not caching (may be wrong coords or sparse area)")

    except Exception as e:
        print(f"[Places] Overpass failed ({e}) — trying cache")
        osm_places = _get_cache(r, cache_key)
        if osm_places is not None:
            print(f"[Places] Using cached {len(osm_places)} POIs")
        else:
            print("[Places] No cache — returning community helpers only")
            osm_places = []

    # Merge: OSM POIs + community helpers, sort by distance
    merged = osm_places + helpers
    merged.sort(key=lambda x: x["distance_km"])

    return merged
