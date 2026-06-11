"""
app/api/routing.py

Walking route between two GPS coordinates.

Uses the OSRM demo server (router.project-osrm.org) — free, no API key.
Falls back to a straight-line estimate if OSRM is unavailable.

OSRM returns:
  - Geometry: list of [lon, lat] waypoints along the actual road network
  - Duration: estimated walking time in seconds
  - Distance: route distance in metres

Why OSRM and not Google Maps?
  - Free, no API key, no billing
  - Open source, privacy respecting
  - Good coverage for Indian roads
  - Can be self-hosted later for production

Note: OSRM demo server has rate limits (~1 req/sec).
For production, self-host OSRM or use a paid provider.
"""

import httpx
from fastapi import APIRouter, Depends, HTTPException
from app.core.security import get_current_user
from app.models.models import User

router = APIRouter(prefix="/routing", tags=["Routing"])

OSRM_URL = "https://router.project-osrm.org/route/v1/foot/{lon1},{lat1};{lon2},{lat2}"


@router.get("/route")
def get_route(
    from_lat: float,
    from_lon: float,
    to_lat:   float,
    to_lon:   float,
    current_user: User = Depends(get_current_user),
):
    """
    Get a walking route between two coordinates.

    Returns:
      coordinates: list of [lat, lon] waypoints (for Leaflet Polyline)
      duration_seconds: estimated walking time
      distance_metres: route distance
    """
    import math

    def haversine_m(lat1, lon1, lat2, lon2):
        R = 6371000
        dlat = (lat2 - lat1) * math.pi / 180
        dlon = (lon2 - lon1) * math.pi / 180
        a = math.sin(dlat/2)**2 + math.cos(lat1*math.pi/180) * \
            math.cos(lat2*math.pi/180) * math.sin(dlon/2)**2
        return R * 2 * math.asin(math.sqrt(a))

    def straight_line_fallback():
        dist_m = haversine_m(from_lat, from_lon, to_lat, to_lon)
        return {
            "coordinates":      [[from_lat, from_lon], [to_lat, to_lon]],
            "duration_seconds": int((dist_m / 1000 / 5) * 3600),  # 5 km/h walking
            "distance_metres":  int(dist_m),
            "source":           "straight_line",
        }

    try:
        url = OSRM_URL.format(
            lon1=from_lon, lat1=from_lat,
            lon2=to_lon,   lat2=to_lat,
        )
        resp = httpx.get(
            url,
            params={"overview": "full", "geometries": "geojson", "steps": "false"},
            timeout=6.0,
            headers={"User-Agent": "GuardianGrid/1.0"},
        )
        resp.raise_for_status()
        data = resp.json()

        if data.get("code") != "Ok" or not data.get("routes"):
            return straight_line_fallback()

        route = data["routes"][0]

        # OSRM returns [lon, lat] — Leaflet needs [lat, lon]
        coords = [
            [pt[1], pt[0]]
            for pt in route["geometry"]["coordinates"]
        ]

        return {
            "coordinates":      coords,
            "duration_seconds": int(route["duration"]),
            "distance_metres":  int(route["distance"]),
            "source":           "osrm",
        }

    except httpx.TimeoutException:
        print("[Routing] OSRM timed out — using straight line")
        return straight_line_fallback()
    except Exception as e:
        print(f"[Routing] OSRM error: {e} — using straight line")
        return straight_line_fallback()
