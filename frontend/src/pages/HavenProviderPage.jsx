/**
 * src/pages/HavenProviderPage.jsx
 *
 * The HAVEN PROVIDER interface — the other half of GuardianGrid.
 *
 * This is what a shopkeeper / neighbour / pharmacist sees on their phone.
 * They keep this screen open. When a Sanctuary Ping arrives, it takes
 * over the screen like an incoming call.
 *
 * SCREENS:
 *   1. Not registered → Register as Haven
 *   2. Registered + off duty → Toggle on-duty
 *   3. On duty + waiting → Standby screen
 *   4. Sanctuary Ping received → PING ALERT (full screen)
 *   5. ACKed → "Person is coming" with live map
 *   6. Person arrived → Rating received, thank you screen
 */

import { useState, useEffect, useRef } from "react";
import { useNavigate } from "react-router-dom";
import { MapContainer, TileLayer, Marker, Popup } from "react-leaflet";
import L from "leaflet";
import api from "../services/api";
import { connectSocket, getSocket } from "../services/socket";
import useAuthStore from "../store/authStore";

// Fix Leaflet marker

const victimIcon = L.divIcon({
  html: `<div style="width:16px;height:16px;border-radius:50%;background:#E53935;border:3px solid #fff;box-shadow:0 0 0 6px rgba(229,57,53,0.3);animation:pulse 1.5s infinite"></div>`,
  className: "",
  iconSize: [16, 16],
  iconAnchor: [8, 8],
});

export default function HavenProviderPage() {
  const { user } = useAuthStore();
  const navigate = useNavigate();

  const [view, setView] = useState("loading");
  // loading | not-registered | register-form | off-duty | on-duty | ping | incoming | safe

  const [dashboard, setDashboard] = useState(null);
  const [activePing, setActivePing] = useState(null);   // current Sanctuary Ping
  const [victimCoords, setVictimCoords] = useState(null);
  const [myCoords, setMyCoords] = useState(null);
  const [pingTimer, setPingTimer] = useState(10);
  const pingTimerRef = useRef(null);

  // Register form state
  const [form, setForm] = useState({
    haven_name: "", address: "", latitude: "", longitude: "",
    tier: "community", haven_type: "shop",
    opens_at: "08:00", closes_at: "22:00",
  });
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    navigator.geolocation?.getCurrentPosition((pos) => {
      setMyCoords({ lat: pos.coords.latitude, lon: pos.coords.longitude });
      setForm(f => ({ ...f, latitude: pos.coords.latitude, longitude: pos.coords.longitude }));
    });
    loadDashboard();
  }, []);

  async function loadDashboard() {
    try {
      const { data } = await api.get("/haven/dashboard");
      setDashboard(data);
      setView(data.haven.is_on_duty ? "on-duty" : "off-duty");
      setupSocket(data.haven.id);
    } catch (err) {
      if (err.response?.status === 404) {
        setView("not-registered");
      } else {
        setView("not-registered");
      }
    }
  }

  function setupSocket(haven_id) {
    const socket = connectSocket();
    socket.emit("join_provider_room", { user_id: user.id, haven_id });

    // SANCTUARY PING — the big moment
    socket.on("sanctuary_ping", (data) => {
      console.log("[PING RECEIVED]", data);
      setActivePing(data);
      setVictimCoords({ lat: data.user_lat, lon: data.user_lon });
      setView("ping");

      // 10-second countdown — if provider doesn't ACK, system auto-reroutes
      let count = 10;
      setPingTimer(count);
      pingTimerRef.current = setInterval(() => {
        count--;
        setPingTimer(count);
        if (count <= 0) {
          clearInterval(pingTimerRef.current);
          setView("on-duty");  // ping expired, back to standby
          setActivePing(null);
        }
      }, 1000);
    });

    // Person is now walking to this haven
    socket.on("sos_incoming", (data) => {
      setView("incoming");
      // Join the SOS room to receive live location updates
      socket.emit("join_sos_as_provider", {
        sos_id: data.sos_id,
        haven_id,
      });
    });

    // Receive live location from victim
    socket.on("location_update", ({ lat, lon }) => {
      setVictimCoords({ lat, lon });
    });

    // Person arrived safely
    socket.on("user_safe", () => {
      setView("safe");
    });
  }

  async function goOnDuty(on) {
    try {
      await api.put("/haven/status", { is_on_duty: on });
      setDashboard(d => ({ ...d, haven: { ...d.haven, is_on_duty: on } }));
      setView(on ? "on-duty" : "off-duty");
    } catch (err) {
      console.error(err);
    }
  }

  async function acknowledgePin() {
    if (!activePing) return;
    clearInterval(pingTimerRef.current);
    try {
      await api.post(`/haven/ping/${activePing.ping_id}/ack`);
      setView("incoming");
    } catch (err) {
      alert(err.response?.data?.detail || "Failed to acknowledge");
      setView("on-duty");
    }
  }

  async function rejectPing() {
    if (!activePing) return;
    clearInterval(pingTimerRef.current);
    await api.post(`/haven/ping/${activePing.ping_id}/reject`).catch(console.error);
    setActivePing(null);
    setView("on-duty");
  }

  async function registerHaven(e) {
    e.preventDefault();
    setSaving(true);
    try {
      await api.post("/haven/register", {
        ...form,
        latitude: parseFloat(form.latitude),
        longitude: parseFloat(form.longitude),
      });
      loadDashboard();
    } catch (err) {
      alert(err.response?.data?.detail || "Registration failed");
    } finally {
      setSaving(false);
    }
  }

  // ── VIEWS ──────────────────────────────────────────────────────────

  if (view === "loading") {
    return <Screen><p className="text-gray-500">Loading…</p></Screen>;
  }

  if (view === "not-registered") {
    return (
      <Screen title="Become a Safe Haven">
        <p className="text-gray-400 text-sm mb-6 leading-relaxed px-1">
          Register your location as a Safe Haven. When someone nearby triggers SOS,
          you'll receive a Sanctuary Ping. Your help could be the difference.
        </p>
        <div className="space-y-2 mb-4">
          {[
            ["🏥", "anchor", "Anchor Haven", "Pharmacies, hospitals, police (institutions)"],
            ["🏪", "community", "Community Haven", "Shopkeepers, businesses (Aadhaar verified)"],
            ["🏠", "circle", "Circle Haven", "Private citizens, neighbours, volunteers"],
          ].map(([emoji, val, label, sub]) => (
            <button key={val}
              onClick={() => { setForm(f => ({ ...f, tier: val })); setView("register-form"); }}
              className="w-full bg-gg-bg2 border border-gg-border rounded-xl p-4 flex items-center gap-4 text-left hover:border-gg-red transition-colors">
              <span className="text-2xl">{emoji}</span>
              <div>
                <p className="text-white text-sm font-semibold">{label}</p>
                <p className="text-gray-500 text-xs">{sub}</p>
              </div>
            </button>
          ))}
        </div>
        <button onClick={() => navigate("/")} className="w-full text-gray-600 text-sm py-2">
          ← Back to Home
        </button>
      </Screen>
    );
  }

  if (view === "register-form") {
    return (
      <Screen title="Register Your Haven">
        <form onSubmit={registerHaven} className="space-y-3">
          <Field label="Haven Name" value={form.haven_name}
            onChange={v => setForm(f => ({ ...f, haven_name: v }))}
            placeholder="Apollo Pharmacy / Rahul's Shop / My Home" />
          <Field label="Address" value={form.address}
            onChange={v => setForm(f => ({ ...f, address: v }))}
            placeholder="Fancy Bazar, Guwahati" />
          <div className="grid grid-cols-2 gap-2">
            <Field label="Opens At" value={form.opens_at} type="time"
              onChange={v => setForm(f => ({ ...f, opens_at: v }))} />
            <Field label="Closes At" value={form.closes_at} type="time"
              onChange={v => setForm(f => ({ ...f, closes_at: v }))} />
          </div>
          <div className="bg-gg-bg3 border border-gg-border rounded-xl p-3 text-xs text-gray-500">
            📍 Location will be set to your current GPS position
            {myCoords && ` (${myCoords.lat.toFixed(4)}, ${myCoords.lon.toFixed(4)})`}
          </div>
          <button type="submit" disabled={saving}
            className="w-full bg-gg-green text-white font-display font-bold py-4 rounded-xl disabled:opacity-50">
            {saving ? "Registering…" : "Register as Safe Haven"}
          </button>
          <button type="button" onClick={() => setView("not-registered")}
            className="w-full text-gray-600 text-sm py-2">← Back</button>
        </form>
      </Screen>
    );
  }

  if (view === "off-duty") {
    return (
      <Screen title="Haven Dashboard">
        {dashboard && <StatsBar haven={dashboard.haven} />}
        <div className="bg-gg-bg2 border border-dashed border-gg-border rounded-xl p-6 text-center mb-4">
          <p className="text-3xl mb-2">😴</p>
          <p className="text-white font-semibold mb-1">You are OFF DUTY</p>
          <p className="text-gray-500 text-sm">No Sanctuary Pings will reach you</p>
        </div>
        <button onClick={() => goOnDuty(true)}
          className="w-full bg-gg-green text-white font-display font-bold py-4 rounded-xl">
          Go ON DUTY — Start Accepting Pings
        </button>
        <button onClick={() => navigate("/")} className="w-full text-gray-600 text-sm py-3 mt-1">
          ← Back to Home
        </button>
      </Screen>
    );
  }

  if (view === "on-duty") {
    return (
      <Screen title="Haven Dashboard">
        {dashboard && <StatsBar haven={dashboard.haven} />}
        <div className="bg-green-950 border border-green-800 rounded-xl p-5 mb-4 text-center">
          <div className="flex items-center justify-center gap-2 mb-2">
            <div className="w-3 h-3 rounded-full bg-gg-green animate-pulse" />
            <p className="text-gg-green font-bold">ON DUTY — Accepting Pings</p>
          </div>
          <p className="text-gray-400 text-sm">
            Stay in or near your Haven location.<br />
            A Sanctuary Ping can arrive at any time.
          </p>
        </div>
        <div className="bg-gg-bg2 border border-gg-border rounded-xl p-4 mb-3">
          <p className="text-xs text-gray-500 uppercase tracking-widest mb-2">What to do when a Ping arrives</p>
          <div className="space-y-2 text-sm text-gray-300">
            <p>1. A full-screen alert will appear on your phone</p>
            <p>2. You have <span className="text-white font-semibold">10 seconds</span> to tap ACK</p>
            <p>3. The person will walk to you quietly</p>
            <p>4. <span className="text-gg-red font-semibold">Do NOT call them</span> — they may be watched</p>
            <p>5. Keep them safe until help arrives or they feel safe</p>
          </div>
        </div>
        <button onClick={() => goOnDuty(false)}
          className="w-full border border-gg-border text-gray-400 rounded-xl py-3 text-sm">
          Go Off Duty
        </button>
      </Screen>
    );
  }

  // ── SANCTUARY PING — FULL SCREEN ALERT ────────────────────────────
  if (view === "ping") {
    return (
      <div className="fixed inset-0 bg-red-950 flex flex-col items-center justify-center px-6 z-50">
        <div className="absolute top-0 left-0 right-0 h-1 bg-red-900">
          <div className="h-full bg-gg-red transition-all duration-1000"
               style={{ width: `${(pingTimer / 10) * 100}%` }} />
        </div>

        <div className="text-6xl mb-4 animate-bounce">🆘</div>
        <h1 className="font-display text-3xl font-black text-white mb-2 text-center">
          SANCTUARY PING
        </h1>
        <p className="text-red-300 text-center mb-1 text-sm">Someone needs your help</p>
        {activePing && (
          <p className="text-red-400 text-center text-xs mb-6">
            {activePing.distance_km < 1
              ? `${Math.round(activePing.distance_km * 1000)}m away`
              : `${activePing.distance_km.toFixed(1)}km away`}
            {" · "}Round {activePing.ping_round}
          </p>
        )}

        <div className="text-4xl font-display font-black text-white mb-2">{pingTimer}</div>
        <p className="text-red-400 text-xs mb-8">seconds to acknowledge</p>

        <div className="w-full space-y-3">
          <button onClick={acknowledgePin}
            className="w-full bg-white text-red-900 font-display font-black text-xl py-5 rounded-2xl
                       active:scale-95 transition-transform shadow-lg">
            ✓ I WILL HELP
          </button>
          <button onClick={rejectPing}
            className="w-full border border-red-800 text-red-400 py-3 rounded-xl text-sm">
            I cannot help right now
          </button>
        </div>

        {activePing && victimCoords && (
          <div className="mt-4 w-full rounded-xl overflow-hidden border border-red-800" style={{ height: 140 }}>
            <MapContainer center={[victimCoords.lat, victimCoords.lon]} zoom={15}
              style={{ height: "100%" }} zoomControl={false} attributionControl={false}>
              <TileLayer url="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png" />
              <Marker position={[victimCoords.lat, victimCoords.lon]} icon={victimIcon}>
                <Popup>Person needs help here</Popup>
              </Marker>
            </MapContainer>
          </div>
        )}
      </div>
    );
  }

  // ── INCOMING — Person is walking to the Haven ──────────────────────
  if (view === "incoming") {
    return (
      <div className="fixed inset-0 bg-gg-bg flex flex-col max-w-md mx-auto">
        <div className="px-5 pt-6 pb-4 bg-green-950 border-b border-green-800">
          <div className="flex items-center gap-2 mb-1">
            <div className="w-3 h-3 rounded-full bg-gg-green animate-pulse" />
            <span className="text-gg-green font-bold text-sm">PERSON IS ON THE WAY</span>
          </div>
          <p className="text-gray-300 text-xs">
            Stay visible. Do NOT call them. They will find you.
          </p>
        </div>

        <div className="flex-1">
          {victimCoords ? (
            <MapContainer center={[victimCoords.lat, victimCoords.lon]} zoom={16}
              style={{ height: "100%" }} zoomControl={false}>
              <TileLayer url="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png" />
              <Marker position={[victimCoords.lat, victimCoords.lon]} icon={victimIcon}>
                <Popup>Moving toward you</Popup>
              </Marker>
            </MapContainer>
          ) : (
            <div className="h-full flex items-center justify-center">
              <p className="text-gray-500">Waiting for their location…</p>
            </div>
          )}
        </div>

        <div className="bg-gg-bg2 border-t border-gg-border p-5 space-y-3">
          <div className="bg-amber-950 border border-amber-800 rounded-xl p-4 text-xs text-amber-300 space-y-1">
            <p className="font-bold text-sm text-amber-200">Provider Instructions</p>
            <p>• Stay at or near your Haven entrance</p>
            <p>• Make eye contact naturally — do not rush toward them</p>
            <p>• Do NOT ask them what happened in public</p>
            <p>• Offer water, a chair, a quiet space</p>
            <p>• Let them decide when to call for further help</p>
          </div>
        </div>
      </div>
    );
  }

  // ── SAFE — Person arrived ──────────────────────────────────────────
  if (view === "safe") {
    return (
      <Screen title="">
        <div className="flex flex-col items-center text-center py-8">
          <div className="text-6xl mb-4">🙏</div>
          <h2 className="font-display text-2xl font-black text-white mb-2">They Arrived Safely</h2>
          <p className="text-gray-400 text-sm mb-6">
            You helped someone in their moment of need.<br />
            That is what GuardianGrid is built on.
          </p>
          {dashboard && (
            <div className="bg-gg-bg2 border border-gg-border rounded-xl p-4 w-full mb-4">
              <p className="text-xs text-gray-500 mb-2">Your impact</p>
              <p className="font-display text-4xl font-black text-gg-green">
                {(dashboard.haven.total_assists || 0) + 1}
              </p>
              <p className="text-gray-400 text-sm">total assists</p>
            </div>
          )}
          <button onClick={() => { setView("on-duty"); loadDashboard(); }}
            className="w-full bg-gg-green text-white font-display font-bold py-4 rounded-xl">
            Back to Standby
          </button>
        </div>
      </Screen>
    );
  }

  return null;
}

// ── Sub-components ────────────────────────────────────────────────────

function Screen({ title, children }) {
  const navigate = useNavigate();
  return (
    <div className="min-h-screen bg-gg-bg flex flex-col max-w-md mx-auto">
      <div className="flex items-center gap-4 px-5 pt-6 pb-4">
        <button onClick={() => navigate("/")} className="text-gray-500">←</button>
        <h2 className="font-display text-xl font-bold">{title}</h2>
      </div>
      <div className="px-5 flex-1">{children}</div>
    </div>
  );
}

function StatsBar({ haven }) {
  const badgeColor = { gold: "text-yellow-400", silver: "text-gray-300", bronze: "text-amber-600" };
  return (
    <div className="bg-gg-bg2 border border-gg-border rounded-xl p-4 mb-4">
      <div className="flex items-center justify-between mb-2">
        <p className="text-white font-semibold text-sm">{haven.name || "Your Haven"}</p>
        <span className={`text-xs font-bold ${badgeColor[haven.badge] || "text-gray-400"}`}>
          {(haven.badge || "bronze").toUpperCase()} HAVEN
        </span>
      </div>
      <div className="grid grid-cols-3 gap-2 text-center">
        <div>
          <p className="font-display text-xl font-black text-white">{haven.total_assists}</p>
          <p className="text-xs text-gray-500">Assists</p>
        </div>
        <div>
          <p className="font-display text-xl font-black text-white">
            {haven.avg_rating > 0 ? haven.avg_rating.toFixed(1) : "—"}
          </p>
          <p className="text-xs text-gray-500">Rating</p>
        </div>
        <div>
          <p className="font-display text-xl font-black text-gg-green">
            {haven.tier?.toUpperCase() || "COMMUNITY"}
          </p>
          <p className="text-xs text-gray-500">Tier</p>
        </div>
      </div>
    </div>
  );
}

function Field({ label, value, onChange, placeholder, type = "text" }) {
  return (
    <div>
      <label className="block text-xs text-gray-500 mb-1 tracking-widest uppercase">{label}</label>
      <input type={type} value={value} onChange={e => onChange(e.target.value)}
        placeholder={placeholder} required
        className="w-full bg-gg-bg2 border border-gg-border rounded-xl px-4 py-3
                   text-white placeholder-gray-600 focus:outline-none focus:border-gg-green" />
    </div>
  );
}
