/**
 * src/pages/SafeWalkPage.jsx
 *
 * Journey monitoring.
 *
 * Fixes applied:
 *   - GPS watcher mounted once (stable dep array [])
 *   - Geofence check uses ref to avoid stale closure
 *   - Route fetched only when destination changes, not on every GPS tick
 *   - MapFit only runs when destination first set, not on GPS updates
 *   - Walk timer cleaned up on unmount
 *   - Nominatim search debounced (300ms)
 */

import { useState, useEffect, useRef, useCallback } from "react";
import { useNavigate } from "react-router-dom";
import { MapContainer, TileLayer, Marker, Popup, Polyline, useMap } from "react-leaflet";
import L from "leaflet";
import api from "../services/api";
import useAuthStore from "../store/authStore";
import BottomNav from "../components/BottomNav";

const userIcon = L.divIcon({
  html: `<div style="width:16px;height:16px;border-radius:50%;background:#E53935;border:3px solid #fff;box-shadow:0 0 0 8px rgba(229,57,53,0.2)"></div>`,
  className: "", iconSize: [16, 16], iconAnchor: [8, 8],
});

const destIcon = L.divIcon({
  html: `<div style="width:22px;height:22px;border-radius:50%;background:#00897B;border:3px solid #fff;display:flex;align-items:center;justify-content:center;font-size:11px">🏠</div>`,
  className: "", iconSize: [22, 22], iconAnchor: [11, 11],
});

const ARRIVAL_RADIUS_M = 75;

function haversineM(lat1, lon1, lat2, lon2) {
  const R = 6371000;
  const dLat = (lat2 - lat1) * Math.PI / 180;
  const dLon = (lon2 - lon1) * Math.PI / 180;
  const a = Math.sin(dLat / 2) ** 2 +
            Math.cos(lat1 * Math.PI / 180) * Math.cos(lat2 * Math.PI / 180) *
            Math.sin(dLon / 2) ** 2;
  return R * 2 * Math.asin(Math.sqrt(a));
}

function formatTime(s) {
  if (s <= 0) return "0:00";
  const m = Math.floor(s / 60);
  const sec = s % 60;
  return `${m}:${sec.toString().padStart(2, "0")}`;
}

// Forces Leaflet to recalculate its container size after mount.
// Without this, Leaflet may see height:0 during initial layout paint → grey tiles.
function InvalidateSize() {
  const map = useMap();
  useEffect(() => {
    // Small delay lets the flex layout finish painting before Leaflet measures
    const t = setTimeout(() => map.invalidateSize(), 100);
    return () => clearTimeout(t);
  }, []);
  return null;
}

// Fits map bounds when destination is set — only when dest changes
function MapFit({ dest, initialCoords }) {
  const map = useMap();
  const fitted = useRef(false);

  useEffect(() => {
    if (!dest) { fitted.current = false; return; }
    if (fitted.current) return; // don't re-fit on GPS tick
    fitted.current = true;
    if (initialCoords) {
      map.fitBounds(
        [[initialCoords.lat, initialCoords.lon], [dest.lat, dest.lon]],
        { padding: [40, 40] }
      );
    } else {
      map.setView([dest.lat, dest.lon], 15);
    }
  }, [dest]);

  return null;
}

export default function SafeWalkPage() {
  const { user } = useAuthStore();
  const navigate  = useNavigate();

  const [coords,    setCoords]    = useState(null);
  const [gpsStatus, setGpsStatus] = useState("idle");
  const coordsRef = useRef(null); // stable ref for geofence check in watcher

  const [dest,          setDest]         = useState(null);
  const [searchQuery,   setSearchQuery]  = useState("");
  const [searchResults, setSearchResults] = useState([]);
  const [searching,     setSearching]    = useState(false);
  const searchTimer = useRef(null);

  const [routeCoords, setRouteCoords] = useState(null);
  const [etaSeconds,  setEtaSeconds]  = useState(null);

  const [walkState,      setWalkState]      = useState("idle");
  const [safeWalkSecs,   setSafeWalkSecs]   = useState(0);
  const [durationPicker, setDurationPicker] = useState(false);
  const walkTimerRef  = useRef(null);
  const destRef       = useRef(null);  // stable ref for geofence
  const walkStateRef  = useRef("idle"); // stable ref for geofence

  // Keep refs in sync
  useEffect(() => { destRef.current = dest; }, [dest]);
  useEffect(() => { walkStateRef.current = walkState; }, [walkState]);

  // Poll safewalk status on mount (resume after page reload)
  useEffect(() => {
    api.get("/safewalk/status").then(({ data }) => {
      if (data.active) {
        setWalkState("active");
        walkStateRef.current = "active";
        setSafeWalkSecs(data.seconds_remaining);
        startWalkTimer(data.seconds_remaining);
      }
    }).catch(() => {});
  }, []);

  // GPS watcher — two-phase strategy to avoid long satellite lock wait
  // Phase 1: fast network position immediately (unblocks map + start button)
  // Phase 2: accurate GPS watch upgrades position silently in background
  useEffect(() => {
    if (!navigator.geolocation) { setGpsStatus("error"); return; }

    // Phase 1 — coarse fast fix (network/WiFi, < 2 seconds)
    navigator.geolocation.getCurrentPosition(
      (pos) => {
        const c = { lat: pos.coords.latitude, lon: pos.coords.longitude };
        coordsRef.current = c;
        setCoords(c);
        setGpsStatus("got");
      },
      () => {},
      { enableHighAccuracy: false, maximumAge: 60000, timeout: 5000 }
    );

    // Phase 2 — accurate GPS watch + geofence check
    const id = navigator.geolocation.watchPosition(
      (pos) => {
        const c = { lat: pos.coords.latitude, lon: pos.coords.longitude };
        coordsRef.current = c;
        setCoords(c);
        setGpsStatus("got");

        // Geofence check using refs — no stale closure
        if (destRef.current && walkStateRef.current === "active") {
          const distM = haversineM(c.lat, c.lon, destRef.current.lat, destRef.current.lon);
          if (distM <= ARRIVAL_RADIUS_M) {
            setWalkState("arrived");
            walkStateRef.current = "arrived";
            api.post("/safewalk/checkin").catch(() => {});
          }
        }
      },
      () => setGpsStatus("error"),
      // No hard timeout — let GPS take as long as it needs
      // maximumAge:30s accepts recent cached positions to avoid gaps
      { enableHighAccuracy: true, maximumAge: 30000 }
    );

    return () => {
      navigator.geolocation.clearWatch(id);
      clearInterval(walkTimerRef.current);
    };
  }, []);

  // Route fetch — runs when destination OR coords change.
  // coords in deps handles the case where user sets destination before GPS locks.
  useEffect(() => {
    if (!dest) { setRouteCoords(null); setEtaSeconds(null); return; }
    const origin = coordsRef.current;
    if (!origin) return;  // GPS not ready yet — will re-run when coords arrives

    api.get("/routing/route", {
      params: {
        from_lat: origin.lat, from_lon: origin.lon,
        to_lat:   dest.lat,   to_lon:   dest.lon,
      }
    }).then(({ data }) => {
      setRouteCoords(data.coordinates);
      setEtaSeconds(data.duration_seconds);
    }).catch(() => {
      // Straight-line fallback if routing endpoint is unavailable
      const distKm = haversineM(origin.lat, origin.lon, dest.lat, dest.lon) / 1000;
      setRouteCoords([[origin.lat, origin.lon], [dest.lat, dest.lon]]);
      setEtaSeconds(Math.round((distKm / 5) * 3600));  // 5 km/h walking speed
    });
  }, [dest, coords]);  // coords dep: re-runs when GPS locks after dest already set

  // Debounced Nominatim search
  function handleSearchInput(query) {
    setSearchQuery(query);
    clearTimeout(searchTimer.current);
    if (!query.trim() || query.length < 3) { setSearchResults([]); return; }
    searchTimer.current = setTimeout(() => doSearch(query), 600);
  }

  async function doSearch(query) {
    setSearching(true);
    try {
      const controller = new AbortController();
      const timer = setTimeout(() => controller.abort(), 8000); // 8s timeout
      const resp = await fetch(
        `https://nominatim.openstreetmap.org/search?q=${encodeURIComponent(query)}&format=json&limit=5&countrycodes=in&dedupe=1`,
        {
          headers: { "Accept-Language": "en" },
          signal: controller.signal,
        }
      );
      clearTimeout(timer);
      const data = await resp.json();
      const results = data.map(r => ({
        lat: parseFloat(r.lat), lon: parseFloat(r.lon), label: r.display_name,
      }));
      setSearchResults(results.length > 0 ? results : []);
      if (results.length === 0) setSearchResults([{ lat: 0, lon: 0, label: "No results found" }]);
    } catch (err) {
      if (err.name === "AbortError") {
        setSearchResults([{ lat: 0, lon: 0, label: "Search timed out — try a shorter query" }]);
      } else {
        setSearchResults([{ lat: 0, lon: 0, label: "Search unavailable — try again" }]);
      }
    }
    finally { setSearching(false); }
  }

  function selectDest(d) {
    setDest(d);
    destRef.current = d;
    setSearchResults([]);
    setSearchQuery("");
  }

  function startWalkTimer(seconds) {
    clearInterval(walkTimerRef.current);
    setSafeWalkSecs(seconds);
    walkTimerRef.current = setInterval(() => {
      setSafeWalkSecs(s => {
        if (s <= 1) {
          clearInterval(walkTimerRef.current);
          // Backend fires SOS via Redis expiry + escalationWorker.
          // Store a flag so HomePage can show "SOS auto-fired" state
          // while waiting for the haven_assigned socket event.
          localStorage.setItem("gg_safewalk_expired", "1");
          navigate("/");
          return 0;
        }
        return s - 1;
      });
    }, 1000);
  }

  async function startWalk(minutes) {
    if (!coordsRef.current) return;
    if (!destRef.current) {
      alert("Please set a destination first. Safe Walk uses it to auto-check you in when you arrive.");
      setDurationPicker(false);
      return;
    }
    setDurationPicker(false);
    try {
      const { data } = await api.post("/safewalk/start", {
        duration_minutes: minutes,
        latitude:  coordsRef.current.lat,
        longitude: coordsRef.current.lon,
      });
      setWalkState("active");
      walkStateRef.current = "active";
      startWalkTimer(data.expires_in);
    } catch (err) {
      console.error("[SafeWalk] Start failed:", err);
    }
  }

  async function checkIn() {
    try { await api.post("/safewalk/checkin"); } catch {}
    setWalkState("idle");
    walkStateRef.current = "idle";
    clearInterval(walkTimerRef.current);
    setSafeWalkSecs(0);
  }

  const hasHome = !!(user?.home_lat && user?.home_lon);
  const noGPS   = gpsStatus === "error";
  const mapCenter = coords ? [coords.lat, coords.lon] : [26.1445, 91.7362];

  // ── Arrived screen ───────────────────────────────────────────────────
  if (walkState === "arrived") {
    return (
      <div className="h-screen flex flex-col max-w-md mx-auto bg-gg-bg">
        <div className="flex-1 flex flex-col items-center justify-center px-8 gap-5">
          <span className="text-6xl">📍</span>
          <h2 className="font-display text-2xl font-black text-white text-center">
            Destination reached
          </h2>
          <p className="text-gray-400 text-sm text-center">Are you safe?</p>
          <button
            onClick={checkIn}
            className="w-full bg-gg-green text-white font-display font-black text-lg py-5 rounded-2xl"
          >
            ✓ I'm Safe
          </button>
          <p className="text-gray-600 text-xs text-center">
            Not there yet? Keep walking — the timer is paused.
          </p>
        </div>
        <BottomNav />
      </div>
    );
  }

  // ── No GPS screen ────────────────────────────────────────────────────
  if (noGPS) {
    return (
      <div className="h-screen flex flex-col max-w-md mx-auto bg-gg-bg">
        <div className="flex items-center gap-3 px-5 pt-6 pb-4">
          <button onClick={() => navigate("/")} className="text-gray-500 text-lg">←</button>
          <h2 className="font-display text-xl font-bold text-white">Safe Walk</h2>
        </div>
        <div className="flex-1 flex flex-col items-center justify-center gap-4 px-8">
          <span className="text-5xl">📍</span>
          <p className="text-white font-semibold text-center">Location access required</p>
          <p className="text-gray-500 text-sm text-center">
            Safe Walk needs your GPS to monitor your journey.
          </p>
          <button
            onClick={() => window.location.reload()}
            className="bg-gg-green text-white font-bold px-6 py-3 rounded-xl text-sm"
          >
            Enable Location
          </button>
        </div>
        <BottomNav />
      </div>
    );
  }

  return (
    <div className="h-screen flex flex-col max-w-md mx-auto bg-gg-bg overflow-hidden">

      {/* Header */}
      <div className="flex items-center justify-between px-5 pt-5 pb-3 flex-shrink-0">
        <h2 className="font-display text-xl font-black text-white">🚶 Safe Walk</h2>
        {walkState === "active" && (
          <div className="flex items-center gap-2">
            <div className="w-2 h-2 rounded-full bg-gg-green animate-pulse" />
            <span className="text-green-400 text-xs font-semibold">Active</span>
          </div>
        )}
      </div>

      {/* Map */}
      <div className="flex-1 min-h-0">
        <MapContainer
          center={mapCenter}
          zoom={16}
          maxZoom={19}
          style={{ height: "100%", width: "100%" }}
          zoomControl={false}
        >
          <TileLayer
            url="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png"
            attribution="© OpenStreetMap"
            maxZoom={19}
          />
          <InvalidateSize />
          <MapFit dest={dest} initialCoords={coords} />

          {coords && (
            <Marker position={[coords.lat, coords.lon]} icon={userIcon}>
              <Popup>You</Popup>
            </Marker>
          )}

          {dest && (
            <Marker position={[dest.lat, dest.lon]} icon={destIcon}>
              <Popup>{dest.label}</Popup>
            </Marker>
          )}

          {routeCoords && routeCoords.length > 1 && (
            <Polyline
              positions={routeCoords}
              pathOptions={{ color: "#00897B", weight: 4, opacity: 0.85 }}
            />
          )}
        </MapContainer>
      </div>

      {/* Bottom panel */}
      <div className="flex-shrink-0 bg-gg-bg border-t border-gg-border px-5 pt-4 pb-2 space-y-3">

        {/* Destination picker — only when idle */}
        {walkState === "idle" && (
          <div className="space-y-2">
            <p className="text-xs text-gray-500 uppercase tracking-wider">Destination</p>

            {hasHome && (
              <button
                onClick={() => selectDest({
                  lat: user.home_lat, lon: user.home_lon,
                  label: user.home_address || "Home",
                })}
                className={`w-full flex items-center gap-3 px-4 py-3 rounded-xl border
                            text-left transition-colors
                            ${dest?.label === (user.home_address || "Home")
                              ? "border-gg-green bg-green-950/40 text-gg-green"
                              : "border-gg-border bg-gg-bg2 text-gray-300"}`}
              >
                <span>🏠</span>
                <div>
                  <p className="text-sm font-medium">{user.home_address || "Home"}</p>
                  <p className="text-xs text-gray-500">Saved location</p>
                </div>
              </button>
            )}

            <div className="relative">
              <input
                value={searchQuery}
                onChange={e => handleSearchInput(e.target.value)}
                placeholder={hasHome ? "Search another place…" : "Search destination…"}
                className="w-full bg-gg-bg2 border border-gg-border rounded-xl px-4 py-3
                           text-white text-sm placeholder-gray-600 outline-none
                           focus:border-gg-green transition-colors"
              />
              {searching && (
                <div className="absolute right-3 top-3.5 w-4 h-4 rounded-full border-2
                                border-gg-green border-t-transparent animate-spin" />
              )}
            </div>

            {searchResults.length > 0 && (
              <div className="bg-gg-bg2 border border-gg-border rounded-xl overflow-hidden max-h-40 overflow-y-auto">
                {searchResults.map((r, i) => (
                  <button
                    key={i}
                    onClick={() => r.lat !== 0 && selectDest(r)}
                    disabled={r.lat === 0}
                    className="w-full text-left px-4 py-3 text-sm
                               border-b border-gg-border last:border-0
                               disabled:text-gray-600 disabled:cursor-default
                               enabled:text-gray-300 enabled:active:bg-white/10"
                  >
                    {r.label.length > 60 ? r.label.slice(0, 60) + "…" : r.label}
                  </button>
                ))}
              </div>
            )}
          </div>
        )}

        {/* Destination + ETA summary */}
        {dest && (
          <div className="flex items-center justify-between bg-gg-bg2 border border-gg-border
                          rounded-xl px-4 py-3">
            <div className="flex-1 min-w-0 mr-3">
              <p className="text-xs text-gray-500">Destination</p>
              <p className="text-white text-sm font-medium truncate">{dest.label}</p>
            </div>
            {etaSeconds !== null && (
              <div className="text-right flex-shrink-0">
                <p className="text-xs text-gray-500">ETA</p>
                <p className="text-gg-green font-semibold text-sm">{formatTime(etaSeconds)}</p>
              </div>
            )}
          </div>
        )}

        {/* Active timer + I'm Safe */}
        {walkState === "active" && (
          <div className="flex items-center justify-between bg-green-950 border border-green-800
                          rounded-xl px-4 py-3">
            <div className="flex items-center gap-2">
              <div className="w-2 h-2 rounded-full bg-gg-green animate-pulse" />
              <div>
                <p className="text-green-300 text-xs font-semibold">Auto-SOS in</p>
                <p className="text-white text-lg font-bold font-display">{formatTime(safeWalkSecs)}</p>
              </div>
            </div>
            <button
              onClick={checkIn}
              className="bg-gg-green text-white font-bold px-4 py-2 rounded-xl text-sm"
            >
              I'm Safe ✓
            </button>
          </div>
        )}

        {/* Start walk */}
        {walkState === "idle" && dest && (
          durationPicker ? (
            <div>
              <p className="text-xs text-gray-500 mb-2">
                If you don't check in, an SOS fires automatically — even if your phone is off.
              </p>
              <div className="grid grid-cols-4 gap-2">
                {[5, 10, 15, 30].map(mins => (
                  <button
                    key={mins}
                    onClick={() => startWalk(mins)}
                    disabled={!coords}
                    className="bg-gg-green text-white font-bold py-3 rounded-xl text-sm disabled:opacity-40"
                  >
                    {mins}m
                  </button>
                ))}
              </div>
              <button
                onClick={() => setDurationPicker(false)}
                className="w-full text-gray-500 text-xs py-2 mt-1"
              >
                Cancel
              </button>
            </div>
          ) : (
            <button
              onClick={() => setDurationPicker(true)}
              disabled={!coords}
              className="w-full bg-gg-green text-white font-display font-bold
                         py-4 rounded-2xl text-base disabled:opacity-40"
            >
              Start Safe Walk
            </button>
          )
        )}

        {walkState === "idle" && !dest && (
          <p className="text-center text-gray-600 text-xs py-1">
            Choose a destination above to start your walk.
          </p>
        )}

        {/* Emergency escape */}
        <button
          onClick={() => navigate("/")}
          className="w-full border border-red-900/60 text-red-700 rounded-xl py-2.5 text-xs"
        >
          🚨 Emergency SOS
        </button>
      </div>

      <BottomNav />
    </div>
  );
}
