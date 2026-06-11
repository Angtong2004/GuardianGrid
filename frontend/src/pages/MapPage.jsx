/**
 * src/pages/MapPage.jsx
 *
 * Interactive Leaflet map showing:
 *   - User's current position (red marker)
 *   - All nearby Safe Havens (coloured by type)
 *
 * react-leaflet wraps Leaflet in React components.
 * We import Leaflet CSS in index.html.
 */

import { useState, useEffect } from "react";
import { useNavigate } from "react-router-dom";
import { MapContainer, TileLayer, Marker, Popup, Circle } from "react-leaflet";
import L from "leaflet";
import api from "../services/api";

// Fix Leaflet default marker icon (broken in Vite by default)

const havenIcon = (type) => {
  const colors = { pharmacy: "#00897B", police: "#1565C0", hospital: "#7B1FA2", shop: "#F57C00" };
  const color = colors[type] || "#666";
  return L.divIcon({
    html: `<div style="width:14px;height:14px;border-radius:50%;background:${color};border:2px solid #fff;box-shadow:0 2px 6px rgba(0,0,0,0.4)"></div>`,
    className: "",
    iconSize: [14, 14],
    iconAnchor: [7, 7],
  });
};

const userIcon = L.divIcon({
  html: `<div style="width:16px;height:16px;border-radius:50%;background:#E53935;border:2px solid #fff;box-shadow:0 0 0 6px rgba(229,57,53,0.2)"></div>`,
  className: "",
  iconSize: [16, 16],
  iconAnchor: [8, 8],
});

export default function MapPage() {
  const navigate = useNavigate();
  const [coords, setCoords] = useState(null);
  const [havens, setHavens] = useState([]);

  useEffect(() => {
    navigator.geolocation?.getCurrentPosition((pos) => {
      const c = { lat: pos.coords.latitude, lon: pos.coords.longitude };
      setCoords(c);
      api.get(`/haven/nearby?lat=${c.lat}&lon=${c.lon}`)
        .then(({ data }) => setHavens(data))
        .catch(console.error);
    });
  }, []);

  const center = coords ? [coords.lat, coords.lon] : [26.1445, 91.7362]; // Default: Guwahati

  return (
    <div className="h-screen flex flex-col max-w-md mx-auto">
      <div className="flex items-center gap-4 px-5 pt-6 pb-4 bg-gg-bg z-10">
        <button onClick={() => navigate("/")} className="text-gray-500">←</button>
        <h2 className="font-display text-xl font-bold">Safe Havens Map</h2>
      </div>

      {/* Leaflet Map */}
      <div className="flex-1">
        <MapContainer
          center={center}
          zoom={15}
          style={{ height: "100%", width: "100%", background: "#0A0A0F" }}
        >
          <TileLayer
            url="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png"
            attribution='© OpenStreetMap'
          />

          {/* User position */}
          {coords && (
            <>
              <Marker position={[coords.lat, coords.lon]} icon={userIcon}>
                <Popup>You are here</Popup>
              </Marker>
              <Circle
                center={[coords.lat, coords.lon]}
                radius={500}
                color="#E53935"
                fillColor="#E53935"
                fillOpacity={0.05}
                weight={1}
              />
            </>
          )}

          {/* Havens */}
          {havens.map((h) => (
            <Marker key={h.id} position={[h.latitude, h.longitude]} icon={havenIcon(h.type)}>
              <Popup>
                <strong>{h.name}</strong><br />
                {h.address}<br />
                <span style={{ color: "#888", fontSize: "11px", textTransform: "capitalize" }}>
                  {h.tier} tier
                  {h.badge ? ` · ${h.badge} badge` : ""}
                  {h.avg_rating > 0 ? ` · ★ ${h.avg_rating}` : ""}
                </span><br />
                <span style={{ color: "#666", fontSize: "12px" }}>
                  {h.distance_km < 1
                    ? `${Math.round(h.distance_km * 1000)}m away`
                    : `${h.distance_km.toFixed(1)}km away`}
                </span>
              </Popup>
            </Marker>
          ))}
        </MapContainer>
      </div>

      {/* Haven legend */}
      <div className="bg-gg-bg2 border-t border-gg-border px-5 py-3 flex gap-4 text-xs text-gray-500 z-10">
        <span className="flex items-center gap-1.5"><span className="w-2.5 h-2.5 rounded-full bg-gg-green inline-block"/>Pharmacy</span>
        <span className="flex items-center gap-1.5"><span className="w-2.5 h-2.5 rounded-full bg-blue-700 inline-block"/>Police</span>
        <span className="flex items-center gap-1.5"><span className="w-2.5 h-2.5 rounded-full bg-purple-700 inline-block"/>Hospital</span>
        <span className="flex items-center gap-1.5"><span className="w-2.5 h-2.5 rounded-full bg-gg-red inline-block"/>You</span>
      </div>
    </div>
  );
}
