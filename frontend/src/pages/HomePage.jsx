/**
 * src/pages/HomePage.jsx
 *
 * Layout:
 *   Top:    Profile avatar → /profile
 *   Middle: Live Leaflet map with POI markers + filter chips
 *   Bottom: SOS button
 *
 * Fixes applied:
 *   - Socket listeners registered once on mount, cleaned up on unmount
 *   - SOS cancel calls backend endpoint
 *   - GPS watcher clears on unmount (single useEffect, stable dep)
 *   - MapRecenter only pans when user hasn't manually panned (hasMoved ref)
 *   - Places fetch debounced to ~300m grid, never fires while SOS active
 *   - trigger_type removed from SOS payload (schema doesn't accept it)
 *   - Countdown uses onPointerDown/Up (works for both mouse and touch)
 */

import { useState, useEffect, useRef, useCallback } from "react";
import { useNavigate } from "react-router-dom";
import { MapContainer, TileLayer, Marker, Popup, useMap, useMapEvents } from "react-leaflet";
import L from "leaflet";
import api from "../services/api";
import useAuthStore from "../store/authStore";
import { connectSocket, joinSOSRoom, sendLocationUpdate, getSocket } from "../services/socket";
import BottomNav from "../components/BottomNav";
import SOSOverlay from "../components/SOSOverlay";

// ── Marker icons ─────────────────────────────────────────────────────
function makeCategoryIcon(category) {
  const cfg = {
    police:   { color: "#1565C0", emoji: "👮" },
    hospital: { color: "#7B1FA2", emoji: "🏥" },
    pharmacy: { color: "#00897B", emoji: "💊" },
    shelter:  { color: "#E65100", emoji: "🚑" },
    helper:   { color: "#2E7D32", emoji: "🧑" },
  }[category] || { color: "#555", emoji: "📍" };

  return L.divIcon({
    html: `<div style="width:28px;height:28px;border-radius:50%;background:${cfg.color};
                border:2px solid #fff;box-shadow:0 2px 6px rgba(0,0,0,0.5);
                display:flex;align-items:center;justify-content:center;font-size:13px">
             ${cfg.emoji}
           </div>`,
    className: "", iconSize: [28, 28], iconAnchor: [14, 14],
  });
}

// Categories shown in the nearby-help info panel — module-level to avoid recreation
const PANEL_CATS = [
  { key: "police",   emoji: "👮" },
  { key: "hospital", emoji: "🏥" },
  { key: "helper",   emoji: "🧑" },
  { key: "pharmacy", emoji: "💊" },
  { key: "shelter",  emoji: "🚑" },
];

// User location marker — 22px dot with a single-fire pulse ring.
// Module-level: Leaflet never recreates the DOM element on GPS ticks.
// No inline opacity on the ring — the keyframe owns it for a clean fade.
const userMarkerIcon = L.divIcon({
  html: `
    <div style="position:relative;width:44px;height:44px;display:flex;align-items:center;justify-content:center">
      <div class="user-ping-ring" style="position:absolute;width:22px;height:22px;border-radius:50%;background:#E53935;"></div>
      <div style="position:relative;width:22px;height:22px;border-radius:50%;background:#E53935;border:3px solid #fff;box-shadow:0 2px 10px rgba(229,57,53,0.7);z-index:1;"></div>
    </div>
  `,
  className: "",
  iconSize: [44, 44],
  iconAnchor: [22, 22],
});

// Recenter map on GPS update — stops recentering once user drags the map
function MapController({ coords, userDragged }) {
  const map = useMap();

  // Detect user dragging
  useMapEvents({
    dragstart: () => { userDragged.current = true; },
  });

  useEffect(() => {
    if (coords && !userDragged.current) {
      map.setView([coords.lat, coords.lon], map.getZoom(), { animate: true });
    }
  }, [coords]);

  return null;
}

export default function HomePage() {
  const { user } = useAuthStore();
  const navigate  = useNavigate();

  // GPS
  const [coords,    setCoords]    = useState(null);
  const [gpsStatus, setGpsStatus] = useState("idle");
  const userDragged = useRef(false);

  // Places
  const [places, setPlaces] = useState([]);
  const lastFetchGrid = useRef(null); // "lat3,lon3" grid key

  // SOS
  const [sosActive,     setSosActive]     = useState(false);
  const [sosId,         setSosId]         = useState(null);
  const [countdown,     setCountdown]     = useState(5);
  const [countingDown,  setCountingDown]  = useState(false);
  const [assignedHaven, setAssignedHaven] = useState(null);
  const [pingsStatus,   setPingsStatus]   = useState("waiting");
  const [escalationMsg, setEscalationMsg] = useState("Contacting nearest helper…");

  const countdownRef        = useRef(null);
  const locationIntervalRef = useRef(null);
  const sosIdRef            = useRef(null); // stable ref for socket callbacks

  // ── GPS — two-phase strategy ─────────────────────────────────────
  // Phase 1: enableHighAccuracy:false → fast network/WiFi position in <2s
  //          unblocks map, SOS button, places fetch immediately
  // Phase 2: enableHighAccuracy:true  → accurate GPS lock in background
  //          silently upgrades position once satellite lock achieved
  // This prevents the 15-45s wait for GPS satellite lock indoors.
  useEffect(() => {
    if (!navigator.geolocation) { setGpsStatus("error"); return; }

    // Phase 1 — fast coarse position (network/WiFi, ~1-2 seconds)
    navigator.geolocation.getCurrentPosition(
      (pos) => {
        setCoords({ lat: pos.coords.latitude, lon: pos.coords.longitude });
        setGpsStatus("got");
      },
      () => {}, // ignore error — Phase 2 watcher will handle it
      { enableHighAccuracy: false, maximumAge: 60000, timeout: 5000 }
    );

    // Phase 2 — accurate GPS watch (upgrades position silently)
    const id = navigator.geolocation.watchPosition(
      (pos) => {
        setCoords({ lat: pos.coords.latitude, lon: pos.coords.longitude });
        setGpsStatus("got");
      },
      () => setGpsStatus("error"),
      { enableHighAccuracy: true, maximumAge: 30000, timeout: 30000 }
    );
    return () => navigator.geolocation.clearWatch(id);
  }, []);

  // ── Safe Walk expiry bridge ─────────────────────────────────────────
  // When Safe Walk timer hits 0, SafeWalkPage sets this localStorage flag
  // and navigates here. We show SOS active state immediately so the user
  // isn't left on a dead screen while the backend fires the auto-SOS.
  useEffect(() => {
    if (localStorage.getItem("gg_safewalk_expired") === "1") {
      localStorage.removeItem("gg_safewalk_expired");
      setSosActive(true);
      setPingsStatus("waiting");
      setEscalationMsg("Safe Walk expired — contacting nearby helpers…");
      // SOS ID will arrive via socket once backend escalation fires
      // The reconnect handler in the socket useEffect will pick it up
    }
  }, []);

  // ── Socket listeners — registered once on mount ──────────────────────
  useEffect(() => {
    const socket = connectSocket();

    socket.on("haven_assigned", (havenData) => {
      setAssignedHaven(havenData);
      setPingsStatus("assigned");
    });

    socket.on("escalation_round", ({ round, message }) => {
      setEscalationMsg(
        message ||
        (round === 1 ? "Contacting nearest helper…" :
         round === 2 ? "Expanding search…" :
         round === 3 ? "Contacting emergency services…" :
                       "Alerting all available helpers…")
      );
    });

    // All escalation rounds exhausted — no haven responded at all
    // Stop the spinner and show the 112 fallback — SOS stays active for location sharing
    socket.on("no_haven_found", () => {
      setPingsStatus("exhausted");
      setEscalationMsg("No helpers responded");
    });

    // On reconnect, re-join the SOS room and poll current status
    socket.on("connect", async () => {
      if (!sosIdRef.current) return;
      joinSOSRoom(sosIdRef.current, user.id);
      try {
        const { data } = await api.get(`/sos/${sosIdRef.current}/status`);
        if (data.assigned_haven) {
          setAssignedHaven(data.assigned_haven);
          setPingsStatus("assigned");
        }
      } catch {}
    });

    return () => {
      socket.off("haven_assigned");
      socket.off("escalation_round");
      socket.off("no_haven_found");
      socket.off("connect");
    };
  }, []); // ← registered once

  // ── Fetch places — throttled to ~300m grid movement ─────────────────
  useEffect(() => {
    if (!coords || sosActive) return;
    const gridKey = `${coords.lat.toFixed(3)},${coords.lon.toFixed(3)}`;
    if (gridKey === lastFetchGrid.current) return;
    lastFetchGrid.current = gridKey;

    api.get(`/places/nearby?lat=${coords.lat}&lon=${coords.lon}`)
      .then(({ data }) => setPlaces(data))
      .catch(() => {}); // silent — cache/fallback handled in backend
  }, [coords, sosActive]);

  // ── SOS countdown ────────────────────────────────────────────────────
  function startCountdown() {
    if (sosActive || countingDown) return;
    setCountingDown(true);
    setCountdown(5);
    // Haptic feedback — silently ignored on unsupported devices
    if (navigator.vibrate) navigator.vibrate([200, 100, 200]);
    countdownRef.current = setInterval(() => {
      setCountdown(c => {
        if (c <= 1) { clearInterval(countdownRef.current); fireSOS(); return 0; }
        return c - 1;
      });
    }, 1000);
  }

  function cancelCountdown() {
    if (!countingDown) return;
    clearInterval(countdownRef.current);
    setCountingDown(false);
    setCountdown(5);
  }

  async function fireSOS() {
    setCountingDown(false);

    // Block fire if GPS hasn't locked — never send 0,0 to backend
    if (!coords) {
      setSosActive(false);
      alert("GPS not ready yet. Please wait for location lock before triggering SOS.");
      return;
    }

    setSosActive(true);
    setPingsStatus("waiting");
    setEscalationMsg("Contacting nearest helper…");

    // Safety net: if no socket event arrives within 60s (all rounds ~45s total),
    // force the exhausted state so the spinner never stays forever.
    // The socket no_haven_found event will fire first in normal operation.
    const exhaustedTimeout = setTimeout(() => {
      setPingsStatus((current) => {
        if (current === "waiting") {
          setEscalationMsg("No helpers responded");
          return "exhausted";
        }
        return current; // already assigned or exhausted — don't overwrite
      });
    }, 60000);

    try {
      // Schema only accepts latitude + longitude — no extra fields
      const payload = {
        latitude:  coords?.lat ?? 0,
        longitude: coords?.lon ?? 0,
      };

      const { data } = await api.post("/sos", payload);
      setSosId(data.sos_id);

      // If backend responds quickly (no escalation needed / direct assign), clear safety timer
      clearTimeout(exhaustedTimeout);
      sosIdRef.current = data.sos_id;
      joinSOSRoom(data.sos_id, user.id);

      // Push live location every 5s
      if (coords) {
        locationIntervalRef.current = setInterval(() => {
          navigator.geolocation.getCurrentPosition((pos) => {
            const { latitude: lat, longitude: lon } = pos.coords;
            setCoords({ lat, lon });
            sendLocationUpdate(data.sos_id, lat, lon);
            api.post("/location/update", {
              sos_id: data.sos_id, latitude: lat, longitude: lon,
            }).catch(() => {});
          }, () => {}, { maximumAge: 15000 });
        }, 5000);
      }
    } catch (err) {
      console.error("[SOS] Fire failed:", err);
      const msg = err.response?.data?.detail || "SOS failed. Please call 112 directly.";
      alert(msg);
      setSosActive(false);
      sosIdRef.current = null;
    }
  }

  async function confirmArrival() {
    if (!sosId) return;
    try { await api.post(`/haven/arrived/${sosId}`); } catch {}
    resetSOS();
  }

  async function cancelSOS() {
    if (sosId) {
      try { await api.post(`/sos/${sosId}/cancel`); } catch {}
    }
    resetSOS();
  }

  function resetSOS() {
    clearInterval(locationIntervalRef.current);
    // Leave the old SOS room so stale haven_assigned events
    // from the previous escalation don't bleed into the next SOS
    const socket = getSocket();
    if (socket && sosIdRef.current) {
      socket.emit("leave_sos_room", { sos_id: sosIdRef.current });
    }
    setSosActive(false);
    setSosId(null);
    sosIdRef.current = null;
    setAssignedHaven(null);
    setPingsStatus("waiting");
    setEscalationMsg("Contacting nearest helper…");
  }


  // ── Render helpers ───────────────────────────────────────────────────
  const noGPS = gpsStatus === "error";
  const mapCenter = coords ? [coords.lat, coords.lon] : [26.1445, 91.7362];

  const initials = user?.name
    ? user.name.split(" ").map(w => w[0]).join("").slice(0, 2).toUpperCase()
    : "?";

  // Nearest per category — derived from existing places state, no new fetch

  const nearestByCategory = PANEL_CATS
    .map(cat => {
      const nearest = places
        .filter(p => p.category === cat.key)
        .sort((a, b) => a.distance_km - b.distance_km)[0];
      return nearest ? { ...cat, distance_km: nearest.distance_km } : null;
    })
    .filter(Boolean);


  function fmtDist(km) {
    return km < 1 ? `${Math.round(km * 1000)}m` : `${km.toFixed(1)}km`;
  }

  return (
    <div className="h-screen flex flex-col max-w-md mx-auto bg-gg-bg overflow-hidden">

      {/* SOS Active overlay — rendered above everything, no layout impact */}
      {sosActive && (
        <SOSOverlay
          sosId={sosId}
          pingsStatus={pingsStatus}
          escalationMsg={escalationMsg}
          assignedHaven={assignedHaven}
          onConfirmArrival={confirmArrival}
          onCancel={cancelSOS}
        />
      )}

      {/* ── Top bar — minimal, ~44px ─────────────────────────────────── */}
      <div className="flex-shrink-0 flex items-center justify-between px-4 pt-3 pb-2">
        <h1 className="font-display text-lg font-black tracking-tight">
          Guardian<span className="text-gg-red">Grid</span>
        </h1>
        <button
          onClick={() => navigate("/profile")}
          className="w-8 h-8 rounded-full bg-gg-bg2 border border-gg-border
                     flex items-center justify-center text-xs font-bold text-gray-300
                     active:opacity-70 transition-opacity"
        >
          {initials}
        </button>
      </div>

      {/* ── GPS loading pill — above map, not inside it ──────────────── */}
      {gpsStatus === "idle" && (
        <div className="flex-shrink-0 flex justify-center pb-1">
          <div className="inline-flex items-center gap-2 bg-gg-bg2 border border-gg-border
                          rounded-full px-3 py-1">
            <div className="w-1.5 h-1.5 rounded-full bg-amber-400 animate-pulse" />
            <span className="text-xs text-gray-400">Getting GPS…</span>
          </div>
        </div>
      )}

      {/* ── Map area — fixed 62vh, responsive across phone sizes ──────── */}
      <div className="flex-shrink-0 relative" style={{ height: "62vh" }}>
        {noGPS ? (
          <div className="absolute inset-0 bg-gg-bg2 rounded-none flex flex-col
                          items-center justify-center gap-3 px-8">
            <span className="text-4xl">📍</span>
            <p className="text-white font-semibold text-center text-sm">
              Location access required
            </p>
            <p className="text-gray-500 text-xs text-center">
              Enable location permissions so GuardianGrid can show nearby help.
            </p>
            <button
              onClick={() => window.location.reload()}
              className="mt-1 bg-gg-green text-white font-bold px-5 py-2.5 rounded-xl text-sm"
            >
              Enable Location
            </button>
          </div>
        ) : (
          <MapContainer
            center={mapCenter}
            zoom={16}
            maxZoom={19}
            style={{ height: "100%", width: "100%", background: "#0A0A0F" }}
            zoomControl={false}
          >
            <TileLayer
              url="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png"
              attribution="© OpenStreetMap"
              maxZoom={19}
            />
            <MapController coords={coords} userDragged={userDragged} />

            {/* User location — dominant marker with breathing pulse */}
            {coords && (
              <Marker position={[coords.lat, coords.lon]} icon={userMarkerIcon}>
                <Popup>You are here</Popup>
              </Marker>
            )}

            {/* Nearby places — visually secondary */}
            {places.map(place => (
              <Marker
                key={`${place.source || "osm"}_${place.id}`}
                position={[place.lat, place.lon]}
                icon={makeCategoryIcon(place.category)}
              >
                <Popup>
                  <strong>{place.name}</strong>
                  {place.address && (
                    <><br /><span style={{ fontSize: 11, color: "#888" }}>{place.address}</span></>
                  )}
                  <br />
                  <span style={{ fontSize: 11, color: "#888" }}>
                    {fmtDist(place.distance_km)} away
                  </span>
                </Popup>
              </Marker>
            ))}
          </MapContainer>
        )}
      </div>

      {/* ── Info panel — nearby help summary, fixed height ~80px ─────── */}
      <div className="flex-shrink-0 mx-4 my-2.5 bg-gg-bg2 border border-gg-border
                      rounded-2xl px-4 py-3">
        {gpsStatus === "idle" ? (
          <div className="flex items-center gap-2">
            <div className="w-1.5 h-1.5 rounded-full bg-amber-400 animate-pulse flex-shrink-0" />
            <span className="text-gray-500 text-xs">Locating…</span>
          </div>
        ) : nearestByCategory.length === 0 ? (
          <span className="text-gray-600 text-xs">No nearby information</span>
        ) : (
          <div className="flex flex-col gap-1.5">
            {/* Header row */}
            <div className="flex items-center gap-1.5">
              <div className="w-1.5 h-1.5 rounded-full bg-gg-green flex-shrink-0" />
              <span className="text-gray-400 text-xs font-medium">Help nearby</span>
            </div>
            {/* Category badges — horizontal, no scroll */}
            <div className="flex gap-3 flex-wrap">
              {nearestByCategory.map(({ key, emoji, label, distance_km }) => (
                <div key={key} className="flex items-center gap-1">
                  <span className="text-xs leading-none">{emoji}</span>
                  <span className="text-white text-xs font-medium">{fmtDist(distance_km)}</span>
                </div>
              ))}
            </div>
          </div>
        )}
      </div>

      {/* ── SOS zone — single dominant action, slightly tighter than before ── */}
      <div className="flex-shrink-0 px-4 pb-3">
        <div className="relative">
          {countingDown && (
            <div className="absolute inset-0 rounded-2xl bg-gg-red opacity-10 animate-ping
                            pointer-events-none" />
          )}
          <button
            onPointerDown={startCountdown}
            onPointerUp={cancelCountdown}
            onPointerLeave={cancelCountdown}
            className="w-full bg-gg-red font-display font-black text-white text-lg
                       py-4 rounded-2xl shadow-md shadow-red-900/40
                       active:scale-95 transition-transform select-none touch-none"
          >
            {countingDown ? (
              <span className="flex items-center justify-center gap-3">
                <span className="text-3xl tabular-nums">{countdown}</span>
                <span className="text-sm font-normal opacity-70">release to cancel</span>
              </span>
            ) : (
              "🚨 Emergency SOS"
            )}
          </button>
        </div>
      </div>

      <BottomNav />
    </div>
  );
}
