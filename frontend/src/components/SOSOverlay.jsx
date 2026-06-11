/**
 * src/components/SOSOverlay.jsx
 *
 * Full-screen overlay shown during an active SOS event.
 *
 * Fixes:
 *   - Leaflet icon block removed (handled globally in leafletInit.js)
 *   - MapContainer only rendered once when assigned — never remounts
 *   - haven_phone removed (not in payload); shows haven address instead
 *   - "waiting" and "assigned" share one stable DOM tree to avoid z-index flicker
 */

import { useEffect, useRef } from "react";
import { MapContainer, TileLayer, Marker, Popup, useMap } from "react-leaflet";
import L from "leaflet";

const havenMarker = L.divIcon({
  html: `<div style="width:18px;height:18px;border-radius:50%;background:#00897B;border:3px solid #fff;box-shadow:0 0 0 8px rgba(0,137,123,0.25)"></div>`,
  className: "", iconSize: [18, 18], iconAnchor: [9, 9],
});

// Pans the mini-map when haven coords are first known
function MiniMapPan({ lat, lon }) {
  const map   = useMap();
  const panned = useRef(false);
  useEffect(() => {
    if (lat && lon && !panned.current) {
      panned.current = true;
      map.setView([lat, lon], 16);
    }
  }, [lat, lon]);
  return null;
}

export default function SOSOverlay({
  sosId,
  pingsStatus,
  escalationMsg,
  assignedHaven,
  onConfirmArrival,
  onCancel,
}) {
  // Fallback map center — Guwahati; replaced once assignedHaven arrives
  const mapCenter = assignedHaven
    ? [assignedHaven.haven_lat, assignedHaven.haven_lon]
    : [26.1445, 91.7362];

  return (
    <div className="fixed inset-0 bg-gg-bg z-40 flex flex-col max-w-md mx-auto">

      {/* Header — always visible */}
      <div className="flex-shrink-0 flex items-center gap-3 px-5 pt-8 pb-4
                      bg-red-950 border-b border-red-900">
        <div className="w-3 h-3 rounded-full bg-gg-red animate-pulse flex-shrink-0" />
        <div className="flex-1 min-w-0">
          <p className="font-display font-black text-gg-red text-lg tracking-wide">SOS ACTIVE</p>
          <p className="text-red-400 text-xs truncate">
            #{sosId} · SMS alerts sent · Location sharing on
          </p>
        </div>
      </div>

      {/* Scrollable body */}
      <div className="flex-1 overflow-y-auto px-5 py-4 space-y-4">

        {/* ── Phase 1: always shown — contacts were alerted ── */}
        <div className="bg-gg-bg2 border border-gg-border rounded-2xl px-4 py-3
                        flex items-center gap-3">
          <span className="text-gg-green text-lg flex-shrink-0">✓</span>
          <div>
            <p className="text-white text-sm font-semibold">
              Emergency contacts alerted
            </p>
            <p className="text-gray-500 text-xs mt-0.5">
              SMS sent to your saved contacts with your location.
            </p>
          </div>
        </div>

        {/* ── Phase 2: waiting for helper ACK ── */}
        {pingsStatus === "waiting" && (
          <div className="bg-gg-bg2 border border-gg-border rounded-2xl p-4">
            <div className="flex items-center gap-3">
              <div className="w-8 h-8 rounded-full border-2 border-gg-green
                              border-t-transparent animate-spin flex-shrink-0" />
              <div>
                <p className="text-white text-sm font-semibold">
                  {escalationMsg}
                </p>
                <p className="text-gray-500 text-xs mt-0.5">
                  Nearest community helpers are being contacted.
                  If no response, emergency services are next.
                </p>
              </div>
            </div>
          </div>
        )}

        {/* ── Terminal state: all rounds exhausted, no one responded ── */}
        {pingsStatus === "exhausted" && (
          <div className="bg-gg-bg2 border border-red-900 rounded-2xl p-4 space-y-4">
            <div className="flex items-center gap-3">
              <span className="text-2xl flex-shrink-0">⚠️</span>
              <div>
                <p className="text-white text-sm font-semibold">
                  No nearby helpers responded
                </p>
                <p className="text-gray-500 text-xs mt-0.5">
                  Your location is still being shared with your contacts.
                </p>
              </div>
            </div>

            {/* Primary action — call 112 */}
            <a
              href="tel:112"
              className="flex items-center justify-center gap-3 w-full
                         bg-gg-red text-white font-display font-black
                         py-4 rounded-xl text-lg tracking-wide"
            >
              📞 Call 112 — Emergency Services
            </a>

            <div className="bg-gg-bg border border-gg-border rounded-xl p-3 space-y-1">
              <p className="text-xs text-gray-500 uppercase tracking-widest mb-2">
                Nearest emergency locations
              </p>
              <p className="text-gray-300 text-xs">🏥 Jorhat Medical College — ~3.5km</p>
              <p className="text-gray-300 text-xs">👮 Sarupathar Police Station — ~1.2km</p>
              <p className="text-gray-300 text-xs">💊 JEC Medical Room — on campus</p>
            </div>

            <p className="text-gray-600 text-xs text-center">
              SOS is still active — your contacts can see your location.
            </p>
          </div>
        )}

        {/* ── Phase 3: haven assigned — walk to safety ── */}
        {pingsStatus === "assigned" && assignedHaven && (
          <div className="bg-green-950 border-2 border-gg-green rounded-2xl p-4">
            <div className="flex items-center gap-2 mb-3">
              <span className="text-gg-green text-lg">✓</span>
              <p className="text-gg-green font-bold text-sm">HELPER ACCEPTED</p>
            </div>

            <p className="text-white font-semibold mb-0.5">{assignedHaven.haven_name}</p>
            <p className="text-gray-400 text-xs mb-4">
              {assignedHaven.provider_name} is ready and waiting for you.
            </p>

            {/* Mini-map — rendered once, panned via MiniMapPan */}
            <div className="rounded-xl overflow-hidden mb-3" style={{ height: 200 }}>
              <MapContainer
                center={mapCenter}
                zoom={16}
                maxZoom={19}
                style={{ height: "100%", width: "100%" }}
                zoomControl={false}
                attributionControl={false}
              >
                <TileLayer url="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png" maxZoom={19} />
                <MiniMapPan lat={assignedHaven.haven_lat} lon={assignedHaven.haven_lon} />
                <Marker
                  position={[assignedHaven.haven_lat, assignedHaven.haven_lon]}
                  icon={havenMarker}
                >
                  <Popup>{assignedHaven.haven_name}</Popup>
                </Marker>
              </MapContainer>
            </div>

            <div className="bg-amber-950 border border-amber-800 rounded-xl p-3 mb-4">
              <p className="text-amber-300 text-xs">
                Walk to the <span className="font-bold text-white">green dot</span> on the map.
                Stay calm — they are expecting you.
              </p>
            </div>

            <button
              onClick={onConfirmArrival}
              className="w-full bg-gg-green text-white font-display font-bold
                         py-4 rounded-xl text-sm"
            >
              ✓ I have arrived safely
            </button>
          </div>
        )}

        {/* Cancel */}
        <button
          onClick={onCancel}
          className="w-full border border-red-900 text-red-500 rounded-xl py-3 text-sm"
        >
          Cancel SOS
        </button>
      </div>
    </div>
  );
}
