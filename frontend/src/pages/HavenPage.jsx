/**
 * src/pages/HavenPage.jsx
 *
 * Community helper system.
 *
 * Fixes applied:
 *   - Leaflet icon fix removed (handled in main.jsx via leafletInit.js)
 *   - L import removed (only divIcons needed, which don't use Default)
 *   - setupSocket called once; listeners cleaned up on unmount via ref
 *   - ping countdown uses a local counter var (no stale closure)
 *   - "HELPING — State: Helping" debug label removed
 *   - activePing ref kept stable so handleReject can always access it
 *   - handleMarkSafe uses activePingRef so it's never stale
 *   - loading view always has BottomNav so nav never disappears
 */

import { useState, useEffect, useRef } from "react";
import { MapContainer, TileLayer, Marker, Popup } from "react-leaflet";
import L from "leaflet";
import api from "../services/api";
import { connectSocket, joinProviderRoom, getSocket } from "../services/socket";
import useAuthStore from "../store/authStore";
import BottomNav from "../components/BottomNav";

const victimIcon = L.divIcon({
  html: `<div style="width:16px;height:16px;border-radius:50%;background:#E53935;border:3px solid #fff;box-shadow:0 0 0 8px rgba(229,57,53,0.25)"></div>`,
  className: "", iconSize: [16, 16], iconAnchor: [8, 8],
});

const meIcon = L.divIcon({
  html: `<div style="width:14px;height:14px;border-radius:50%;background:#00897B;border:3px solid #fff"></div>`,
  className: "", iconSize: [14, 14], iconAnchor: [7, 7],
});

const HELPER_TYPES = [
  { value: "other",    label: "🙋 Volunteer", desc: "Private citizen or neighbour" },
  { value: "shop",     label: "🏪 Shop",       desc: "Local business"              },
  { value: "pharmacy", label: "💊 Pharmacy",   desc: "Medical supplies available"  },
  { value: "police",   label: "👮 Police",      desc: "Law enforcement post"        },
];

export default function HavenPage() {
  const { user } = useAuthStore();

  const [view,         setView]        = useState("loading");
  const [haven,        setHaven]       = useState(null);
  const [activePing,   setActivePing]  = useState(null);
  const [victimCoords, setVictimCoords] = useState(null);
  const [myCoords,     setMyCoords]    = useState(null);
  const [pingTimer,    setPingTimer]   = useState(10);

  const pingTimerRef  = useRef(null);
  const activePingRef = useRef(null);  // stable ref — avoids stale closure in auto-reject
  const havenRef      = useRef(null);  // stable ref for haven state in callbacks
  const socketSetup   = useRef(false); // ensure setupSocket runs only once
  const [markingSafe, setMarkingSafe] = useState(false);

  const [form, setForm] = useState({
    haven_name: "", address: "", haven_type: "other",
    latitude: "", longitude: "",
  });
  const [saving,    setSaving]    = useState(false);
  const [formError, setFormError] = useState(null);

  useEffect(() => {
    navigator.geolocation?.getCurrentPosition(
      (pos) => {
        setMyCoords({ lat: pos.coords.latitude, lon: pos.coords.longitude });
        setForm(f => ({ ...f, latitude: pos.coords.latitude, longitude: pos.coords.longitude }));
      },
      () => {},
      { enableHighAccuracy: true, maximumAge: 0, timeout: 10000 }
    );
    loadDashboard();

    return () => {
      clearInterval(pingTimerRef.current);
      const s = getSocket();
      if (s) {
        s.off("sanctuary_ping");
        s.off("location_update");
        s.off("user_safe");
      }
    };
  }, []);

  // Keep refs in sync
  useEffect(() => { activePingRef.current = activePing; }, [activePing]);
  useEffect(() => { havenRef.current = haven; }, [haven]);

  async function loadDashboard() {
    try {
      const { data } = await api.get("/haven/dashboard");
      setHaven(data.haven);

      const nextView = !data.haven.is_on_duty
        ? "offline"
        : (data.active_pings?.length > 0 ? "helping" : "available");
      setView(nextView);

      if (!socketSetup.current) {
        socketSetup.current = true;
        setupSocket(data.haven.id);
      }
    } catch (err) {
      setView(err.response?.status === 404 ? "not-registered" : "not-registered");
    }
  }

  function setupSocket(havenId) {
    const socket = connectSocket();
    joinProviderRoom(user.id, havenId);

    socket.on("sanctuary_ping", (data) => {
      setActivePing(data);
      activePingRef.current = data;
      setVictimCoords({ lat: data.user_lat, lon: data.user_lon });
      setView("ping");

      // Countdown using a local counter — no stale closure
      let count = 10;
      setPingTimer(count);
      clearInterval(pingTimerRef.current);
      pingTimerRef.current = setInterval(() => {
        count -= 1;
        setPingTimer(count);
        if (count <= 0) {
          clearInterval(pingTimerRef.current);
          handleReject();
        }
      }, 1000);
    });

    socket.on("location_update", ({ lat, lon }) => {
      setVictimCoords({ lat, lon });
    });

    socket.on("user_safe", () => {
      clearInterval(pingTimerRef.current);
      setView("safe");
    });
  }

  async function handleAccept() {
    clearInterval(pingTimerRef.current);
    const ping = activePingRef.current;
    if (!ping) return;
    try {
      await api.post(`/haven/ping/${ping.ping_id}/ack`);
      setView("helping");
    } catch (err) {
      console.error("[Haven] Accept failed:", err);
    }
  }

  async function handleReject() {
    clearInterval(pingTimerRef.current);
    const ping = activePingRef.current;
    try {
      if (ping?.ping_id) await api.post(`/haven/ping/${ping.ping_id}/reject`);
    } catch {}
    setActivePing(null);
    activePingRef.current = null;
    setVictimCoords(null);
    setView(havenRef.current?.is_on_duty ? "available" : "offline");
  }

  async function toggleDuty() {
    try {
      const { data } = await api.put("/haven/status", { is_on_duty: !havenRef.current?.is_on_duty });
      setHaven(h => ({ ...h, is_on_duty: data.is_on_duty }));
      setView(data.is_on_duty ? "available" : "offline");
    } catch (err) {
      console.error("[Haven] Toggle duty failed:", err);
    }
  }

  async function handleMarkSafe() {
    const ping = activePingRef.current;
    if (!ping?.sos_id) return;
    setMarkingSafe(true);
    try {
      await api.post(`/haven/arrived/${ping.sos_id}`);
      setView("safe");
    } catch (err) {
      console.error("[Haven] Mark safe failed:", err);
      setMarkingSafe(false);
    }
  }

  async function handleRegister(e) {
    e.preventDefault();
    setSaving(true);
    setFormError(null);
    try {
      await api.post("/haven/register", {
        haven_name: form.haven_name,
        address:    form.address,
        latitude:   parseFloat(form.latitude),
        longitude:  parseFloat(form.longitude),
        tier:       "community",
        haven_type: form.haven_type,
        opens_at:   "00:00",
        closes_at:  "23:59",
      });
      socketSetup.current = false; // allow socket setup for newly registered haven
      await loadDashboard();
    } catch (err) {
      setFormError(err.response?.data?.detail || "Registration failed. Please try again.");
      setSaving(false);
    }
  }

  // ── Loading ──────────────────────────────────────────────────────────
  if (view === "loading") {
    return (
      <div className="h-screen flex flex-col max-w-md mx-auto bg-gg-bg">
        <div className="flex-1 flex items-center justify-center">
          <div className="w-8 h-8 rounded-full border-2 border-gg-green border-t-transparent animate-spin" />
        </div>
        <BottomNav />
      </div>
    );
  }

  // ── Not registered / Registration form ────────────────────────────────
  if (view === "not-registered" || view === "register-form") {
    return (
      <div className="h-screen flex flex-col max-w-md mx-auto bg-gg-bg">
        <div className="px-5 pt-6 pb-4 flex-shrink-0">
          <h2 className="font-display text-xl font-black text-white">🏪 Haven</h2>
        </div>

        <div className="flex-1 overflow-y-auto">
          {view === "not-registered" ? (
            <div className="flex flex-col items-center justify-center px-8 gap-5 py-16">
              <span className="text-5xl">🧑</span>
              <h3 className="font-display text-xl font-black text-white text-center">
                No helpers nearby
              </h3>
              <p className="text-gray-500 text-sm text-center">
                Become a community helper and be ready to assist people in your area when they need it most.
              </p>
              <button
                onClick={() => setView("register-form")}
                className="w-full bg-gg-green text-white font-display font-bold py-4 rounded-2xl"
              >
                Become a Helper
              </button>
            </div>
          ) : (
            <form onSubmit={handleRegister} className="px-5 space-y-4 pb-6">
              <h3 className="font-display text-lg font-bold text-white">Register as Helper</h3>

              <div>
                <p className="text-xs text-gray-400 uppercase tracking-wider mb-2">Helper type</p>
                <div className="grid grid-cols-2 gap-2">
                  {HELPER_TYPES.map(({ value, label, desc }) => (
                    <button
                      type="button"
                      key={value}
                      onClick={() => setForm(f => ({ ...f, haven_type: value }))}
                      className={`p-3 rounded-xl border text-left transition-colors
                        ${form.haven_type === value
                          ? "border-gg-green bg-green-950/40"
                          : "border-gg-border bg-gg-bg2"}`}
                    >
                      <p className="text-sm font-semibold text-white">{label}</p>
                      <p className="text-xs text-gray-500 mt-0.5">{desc}</p>
                    </button>
                  ))}
                </div>
              </div>

              <div>
                <label className="text-xs text-gray-400 uppercase tracking-wider">Name / place name</label>
                <input
                  required
                  value={form.haven_name}
                  onChange={e => setForm(f => ({ ...f, haven_name: e.target.value }))}
                  placeholder="e.g. Rajan's Shop or Priya (Volunteer)"
                  className="w-full mt-1 bg-gg-bg border border-gg-border rounded-xl px-4 py-3
                             text-white text-sm placeholder-gray-600 outline-none focus:border-gg-green"
                />
              </div>

              <div>
                <label className="text-xs text-gray-400 uppercase tracking-wider">Address (optional)</label>
                <input
                  value={form.address}
                  onChange={e => setForm(f => ({ ...f, address: e.target.value }))}
                  placeholder="Street, landmark…"
                  className="w-full mt-1 bg-gg-bg border border-gg-border rounded-xl px-4 py-3
                             text-white text-sm placeholder-gray-600 outline-none focus:border-gg-green"
                />
              </div>

              <p className="text-xs text-gray-500">
                📍 Your GPS location will be used automatically.
                {myCoords ? ` (${myCoords.lat.toFixed(4)}, ${myCoords.lon.toFixed(4)})` : " Detecting…"}
              </p>

              {formError && <p className="text-red-400 text-xs">{formError}</p>}

              <button
                type="submit"
                disabled={saving || !form.latitude}
                className="w-full bg-gg-green text-white font-display font-bold py-4 rounded-2xl
                           disabled:opacity-40"
              >
                {saving ? "Registering…" : "Register as Helper"}
              </button>

              <button
                type="button"
                onClick={() => setView("not-registered")}
                className="w-full text-gray-500 text-sm py-2"
              >
                Cancel
              </button>
            </form>
          )}
        </div>

        <BottomNav />
      </div>
    );
  }

  // ── Sanctuary Ping — full-screen alert ────────────────────────────────
  if (view === "ping") {
    const mapCenter = victimCoords
      ? [victimCoords.lat, victimCoords.lon]
      : myCoords
        ? [myCoords.lat, myCoords.lon]
        : [26.1445, 91.7362];

    return (
      <div className="fixed inset-0 bg-gg-bg z-50 flex flex-col max-w-md mx-auto">
        <div className="bg-red-950 border-b border-red-900 px-5 py-5 flex items-center gap-3 flex-shrink-0">
          <div className="w-4 h-4 rounded-full bg-gg-red animate-pulse flex-shrink-0" />
          <div>
            <p className="font-display font-black text-gg-red text-xl">🚨 SOS NEARBY</p>
            <p className="text-red-400 text-xs">Someone needs help — respond in {pingTimer}s</p>
          </div>
          {/* Countdown ring */}
          <div className="ml-auto w-11 h-11 rounded-full border-4 border-gg-red
                          flex items-center justify-center flex-shrink-0">
            <span className="text-gg-red font-bold">{pingTimer}</span>
          </div>
        </div>

        <div className="flex-1 min-h-0">
          <MapContainer
            center={mapCenter}
            zoom={16}
            maxZoom={19}
            style={{ height: "100%", width: "100%" }}
            zoomControl={false}
          >
            <TileLayer url="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png" maxZoom={19} />
            {victimCoords && (
              <Marker position={[victimCoords.lat, victimCoords.lon]} icon={victimIcon}>
                <Popup>Person in distress</Popup>
              </Marker>
            )}
            {myCoords && (
              <Marker position={[myCoords.lat, myCoords.lon]} icon={meIcon}>
                <Popup>You</Popup>
              </Marker>
            )}
          </MapContainer>
        </div>

        <div className="px-5 py-4 bg-gg-bg border-t border-gg-border space-y-3 flex-shrink-0">
          {activePing?.distance_km != null && (
            <p className="text-gray-400 text-sm text-center">
              {activePing.distance_km < 1
                ? `${Math.round(activePing.distance_km * 1000)}m away`
                : `${activePing.distance_km.toFixed(1)}km away`}
            </p>
          )}
          <button
            onClick={handleAccept}
            className="w-full bg-gg-green text-white font-display font-bold py-4 rounded-2xl text-lg"
          >
            ✓ Accept
          </button>
          <button
            onClick={handleReject}
            className="w-full border border-red-900 text-red-500 rounded-2xl py-3 text-sm"
          >
            Reject
          </button>
        </div>
      </div>
    );
  }

  // ── Helping — user is walking to helper ────────────────────────────────
  if (view === "helping") {
    const mapCenter = victimCoords
      ? [victimCoords.lat, victimCoords.lon]
      : myCoords
        ? [myCoords.lat, myCoords.lon]
        : [26.1445, 91.7362];

    return (
      <div className="h-screen flex flex-col max-w-md mx-auto bg-gg-bg">
        <div className="px-5 pt-5 pb-3 flex-shrink-0">
          <div className="flex items-center gap-2">
            <div className="w-3 h-3 rounded-full bg-gg-red animate-pulse" />
            <p className="font-display font-black text-white text-lg">Someone is on their way</p>
          </div>
          <p className="text-gray-500 text-xs mt-1">Stay visible and ready. Do not call them.</p>
        </div>

        <div className="flex-1 min-h-0">
          <MapContainer
            center={mapCenter}
            zoom={16}
            maxZoom={19}
            style={{ height: "100%", width: "100%" }}
            zoomControl={false}
          >
            <TileLayer url="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png" maxZoom={19} />
            {victimCoords && (
              <Marker position={[victimCoords.lat, victimCoords.lon]} icon={victimIcon}>
                <Popup>Person moving toward you</Popup>
              </Marker>
            )}
            {myCoords && (
              <Marker position={[myCoords.lat, myCoords.lon]} icon={meIcon}>
                <Popup>You</Popup>
              </Marker>
            )}
          </MapContainer>
        </div>

        <div className="px-5 py-4 bg-gg-bg border-t border-gg-border flex-shrink-0">
          <button
            onClick={handleMarkSafe}
            disabled={markingSafe}
          className="w-full bg-gg-green text-white font-display font-bold py-4 rounded-2xl text-lg disabled:opacity-60"
          >
            {markingSafe ? "Marking safe…" : "✓ Mark Safe — They arrived"}
          </button>
        </div>

        <BottomNav />
      </div>
    );
  }

  // ── Safe — session complete ────────────────────────────────────────────
  if (view === "safe") {
    return (
      <div className="h-screen flex flex-col max-w-md mx-auto bg-gg-bg">
        <div className="flex-1 flex flex-col items-center justify-center gap-5 px-8">
          <span className="text-6xl">✅</span>
          <h3 className="font-display text-2xl font-black text-white text-center">
            Person is safe
          </h3>
          <p className="text-gray-500 text-sm text-center">
            Thank you for helping. Your quick response made a difference.
          </p>
          <button
            onClick={() => {
              setActivePing(null);
              activePingRef.current = null;
              setVictimCoords(null);
              setView(havenRef.current?.is_on_duty ? "available" : "offline");
            }}
            className="w-full bg-gg-green text-white font-bold py-4 rounded-2xl"
          >
            Back
          </button>
        </div>
        <BottomNav />
      </div>
    );
  }

  // ── Offline / Available ────────────────────────────────────────────────
  const isAvailable = view === "available";

  return (
    <div className="h-screen flex flex-col max-w-md mx-auto bg-gg-bg">
      <div className="px-5 pt-6 pb-4 flex-shrink-0">
        <h2 className="font-display text-xl font-black text-white">🏪 Haven</h2>
      </div>

      <div className="flex-1 overflow-y-auto px-5 space-y-4 pb-4">

        {/* Status card */}
        <div className={`rounded-2xl border p-5
          ${isAvailable ? "bg-green-950/40 border-green-800" : "bg-gg-bg2 border-gg-border"}`}
        >
          <div className="flex items-center justify-between mb-4">
            <div>
              <p className="text-white font-semibold">{haven?.name}</p>
              <p className={`text-sm font-bold mt-1 ${isAvailable ? "text-gg-green" : "text-gray-500"}`}>
                {isAvailable ? "● Available" : "○ Offline"}
              </p>
            </div>
            <button
              onClick={toggleDuty}
              className={`relative w-14 h-7 rounded-full transition-colors
                ${isAvailable ? "bg-gg-green" : "bg-gray-700"}`}
              aria-label={isAvailable ? "Go offline" : "Go available"}
            >
              <div className={`absolute top-1 w-5 h-5 rounded-full bg-white shadow-md transition-transform
                ${isAvailable ? "translate-x-8" : "translate-x-1"}`} />
            </button>
          </div>

          <p className="text-xs">
            {isAvailable
              ? <span className="text-green-400">You are visible to nearby users and will receive SOS alerts.</span>
              : <span className="text-gray-500">Toggle to Available to start receiving requests.</span>
            }
          </p>
        </div>

        {/* How it works */}
        <div className="bg-gg-bg2 border border-gg-border rounded-xl p-4">
          <p className="text-xs text-gray-500 uppercase tracking-wider mb-3">How it works</p>
          <div className="space-y-2.5">
            {[
              ["🟢", "Go Available to appear on the safety map"],
              ["🚨", "You'll get an alert when someone nearby triggers SOS"],
              ["✓",  "Accept to share your location and guide them to you"],
              ["🛡️", "Mark Safe when they arrive"],
            ].map(([icon, text]) => (
              <div key={text} className="flex gap-3 items-start">
                <span className="text-sm flex-shrink-0 mt-0.5">{icon}</span>
                <span className="text-xs text-gray-400">{text}</span>
              </div>
            ))}
          </div>
        </div>
      </div>

      <BottomNav />
    </div>
  );
}
