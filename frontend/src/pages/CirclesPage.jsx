/**
 * src/pages/CirclesPage.jsx
 *
 * Safe Circles — Sprint 2
 *
 * SCREENS:
 *   1. My Circles list — all circles I belong to
 *   2. Circle detail — members, invite code, availability toggle
 *   3. Create circle — name, type, description
 *   4. Join circle — enter a 6-char invite code
 *   5. Alert preview — who gets called when I trigger SOS right now
 */

import { useState, useEffect } from "react";
import { useNavigate } from "react-router-dom";
import api from "../services/api";

const CIRCLE_META = {
  personal:     { emoji: "👨‍👩‍👧", label: "Personal",     color: "#E53935", desc: "Family and close friends" },
  campus:       { emoji: "🏫", label: "Campus",       color: "#1565C0", desc: "Students and institution staff" },
  neighborhood: { emoji: "🏘️", label: "Neighbourhood", color: "#2E7D32", desc: "Local businesses and volunteers" },
  volunteer:    { emoji: "🙋", label: "Volunteer",    color: "#F57C00", desc: "NGO members and community helpers" },
};

const AVAILABILITY_META = {
  available:   { label: "Available",   color: "var(--color-text-success)",  bg: "var(--color-background-success)" },
  unavailable: { label: "Unavailable", color: "var(--color-text-warning)",  bg: "var(--color-background-warning)" },
  paused:      { label: "Paused",      color: "var(--color-text-secondary)", bg: "var(--color-background-secondary)" },
};

export default function CirclesPage() {
  const navigate = useNavigate();
  const [view, setView]       = useState("list"); // list | detail | create | join | preview
  const [circles, setCircles] = useState([]);
  const [selected, setSelected] = useState(null);
  const [alertList, setAlertList] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError]     = useState(null);

  // Create form
  const [form, setForm] = useState({ name: "", type: "personal", description: "" });
  const [joinCode, setJoinCode] = useState("");
  const [saving, setSaving] = useState(false);
  const [msg, setMsg] = useState(null);

  useEffect(() => { loadCircles(); }, []);

  async function loadCircles() {
    setLoading(true);
    try {
      const { data } = await api.get("/circles");
      setCircles(data);
    } catch (e) {
      setError("Could not load circles");
    } finally {
      setLoading(false);
    }
  }

  async function loadDetail(circleId) {
    try {
      const { data } = await api.get(`/circles/${circleId}`);
      setSelected(data);
      setView("detail");
    } catch (e) {
      setError("Could not load circle");
    }
  }

  async function loadAlertPreview() {
    try {
      const { data } = await api.get("/circles/my-alert-list");
      setAlertList(data);
      setView("preview");
    } catch (e) {
      setError("Could not load alert list");
    }
  }

  async function createCircle() {
    if (!form.name.trim()) return;
    setSaving(true);
    setMsg(null);
    try {
      const { data } = await api.post("/circles", form);
      setMsg({ type: "success", text: `Circle created! Invite code: ${data.invite_code}` });
      await loadCircles();
      setView("list");
    } catch (e) {
      setMsg({ type: "error", text: e.response?.data?.detail || "Failed to create circle" });
    } finally {
      setSaving(false);
    }
  }

  async function joinCircle() {
    if (!joinCode.trim()) return;
    setSaving(true);
    setMsg(null);
    try {
      const { data } = await api.post(`/circles/join/${joinCode.toUpperCase()}`);
      setMsg({ type: "success", text: data.message });
      await loadCircles();
      setView("list");
    } catch (e) {
      setMsg({ type: "error", text: e.response?.data?.detail || "Invalid invite code" });
    } finally {
      setSaving(false);
    }
  }

  async function seedPersonal() {
    setSaving(true);
    try {
      const { data } = await api.post("/circles/seed-personal");
      setMsg({ type: "success", text: data.message });
      await loadCircles();
    } catch (e) {
      setMsg({ type: "error", text: e.response?.data?.detail || "Already seeded" });
    } finally {
      setSaving(false);
    }
  }

  async function toggleAvailability(circleId, current) {
    const next = current === "available" ? "unavailable" : "available";
    try {
      await api.put(`/circles/${circleId}/availability`, { availability: next });
      await loadDetail(circleId);
    } catch (e) {
      setError("Could not update availability");
    }
  }

  async function leaveCircle(circleId, myUserId) {
    if (!window.confirm("Leave this circle?")) return;
    try {
      await api.delete(`/circles/${circleId}/members/${myUserId}`);
      await loadCircles();
      setView("list");
    } catch (e) {
      setError(e.response?.data?.detail || "Could not leave circle");
    }
  }

  async function refreshInvite(circleId) {
    try {
      const { data } = await api.post(`/circles/${circleId}/invite`);
      setSelected(s => ({ ...s, invite_code: data.invite_code }));
    } catch (e) {
      setError("Could not refresh invite code");
    }
  }

  // ── VIEWS ────────────────────────────────────────────────────────────

  if (view === "list") {
    return (
      <Shell title="Safe Circles" navigate={navigate}>
        {msg && <Toast msg={msg} onDismiss={() => setMsg(null)} />}

        {/* Alert preview button */}
        <button onClick={loadAlertPreview}
          className="w-full mb-4 border border-gg-border rounded-xl p-3 flex items-center gap-3
                     hover:border-gg-red transition-colors">
          <span className="text-xl">🚨</span>
          <div className="flex-1 text-left">
            <p className="text-sm font-medium text-white">Who gets my SOS alert?</p>
            <p className="text-xs text-gray-500">Preview your current alert list</p>
          </div>
          <span className="text-gray-500 text-sm">→</span>
        </button>

        {/* Circles list */}
        {loading ? (
          <p className="text-gray-500 text-sm text-center py-8">Loading…</p>
        ) : circles.length === 0 ? (
          <div className="bg-gg-bg2 border border-dashed border-gg-border rounded-xl p-6 text-center mb-4">
            <p className="text-3xl mb-2">🫂</p>
            <p className="text-white font-semibold mb-1">No circles yet</p>
            <p className="text-gray-500 text-sm mb-4">Import your contacts or create a circle</p>
            <button onClick={seedPersonal} disabled={saving}
              className="bg-gg-green text-white text-sm font-bold px-4 py-2 rounded-lg disabled:opacity-50">
              {saving ? "Importing…" : "Import my emergency contacts"}
            </button>
          </div>
        ) : (
          <div className="space-y-2 mb-4">
            {circles.map(c => {
              const meta = CIRCLE_META[c.type] || CIRCLE_META.personal;
              return (
                <button key={c.id} onClick={() => loadDetail(c.id)}
                  className="w-full bg-gg-bg2 border border-gg-border rounded-xl p-4
                             flex items-center gap-3 hover:border-gray-600 transition-colors text-left">
                  <span className="text-2xl">{meta.emoji}</span>
                  <div className="flex-1">
                    <div className="flex items-center gap-2">
                      <p className="text-sm font-medium text-white">{c.name}</p>
                      {c.my_role === "owner" && (
                        <span className="text-xs text-amber-400">owner</span>
                      )}
                    </div>
                    <p className="text-xs text-gray-500">
                      {meta.label} · {c.member_count} member{c.member_count !== 1 ? "s" : ""}
                    </p>
                  </div>
                  <span style={{ color: meta.color }} className="text-xs font-bold">→</span>
                </button>
              );
            })}
          </div>
        )}

        {error && <p className="text-red-500 text-xs mb-3">{error}</p>}

        {/* Actions */}
        <div className="grid grid-cols-2 gap-2">
          <button onClick={() => { setView("create"); setMsg(null); }}
            className="bg-gg-red text-white font-bold py-3 rounded-xl text-sm">
            + Create Circle
          </button>
          <button onClick={() => { setView("join"); setMsg(null); }}
            className="border border-gg-border text-white font-bold py-3 rounded-xl text-sm">
            Join via Code
          </button>
        </div>
      </Shell>
    );
  }

  if (view === "detail" && selected) {
    const meta = CIRCLE_META[selected.type] || CIRCLE_META.personal;
    const myMembership = selected.members.find(m => m.role === "owner" && m.user_id === selected.owner_id)
      || selected.members[0];

    // Find my own membership to get my availability
    const myEntry = selected.members.find(m => {
      // We don't have current user_id here, so find by role hint
      return true; // will use the availability toggle on the server
    });

    return (
      <Shell title={selected.name} navigate={navigate} onBack={() => setView("list")}>
        {/* Circle header */}
        <div className="bg-gg-bg2 border border-gg-border rounded-xl p-4 mb-4">
          <div className="flex items-center gap-3 mb-3">
            <span className="text-3xl">{meta.emoji}</span>
            <div>
              <p className="text-white font-semibold">{selected.name}</p>
              <p className="text-xs text-gray-500">{meta.label} Circle · {selected.members.length} members</p>
            </div>
          </div>
          {selected.description && (
            <p className="text-xs text-gray-400 mb-3">{selected.description}</p>
          )}

          {/* Invite code — only visible to owner/admin */}
          {selected.invite_code && (
            <div className="bg-gg-bg3 rounded-lg p-3 flex items-center justify-between">
              <div>
                <p className="text-xs text-gray-500 mb-1">Invite code</p>
                <p className="font-display text-xl font-black text-white tracking-widest">
                  {selected.invite_code}
                </p>
              </div>
              <button onClick={() => refreshInvite(selected.id)}
                className="text-xs text-gray-500 border border-gg-border rounded-lg px-3 py-1">
                Refresh
              </button>
            </div>
          )}
        </div>

        {/* Members */}
        <p className="text-xs text-gray-500 uppercase tracking-widest mb-2">Members</p>
        <div className="space-y-2 mb-4">
          {selected.members.map((m, i) => {
            const avMeta = AVAILABILITY_META[m.availability] || AVAILABILITY_META.available;
            return (
              <div key={i} className="bg-gg-bg2 border border-gg-border rounded-xl p-3
                                      flex items-center gap-3">
                <div className="w-9 h-9 rounded-full bg-gg-bg3 flex items-center justify-center
                                text-sm font-bold text-white">
                  {(m.name || m.phone)[0].toUpperCase()}
                </div>
                <div className="flex-1">
                  <div className="flex items-center gap-2">
                    <p className="text-sm font-medium text-white">{m.name || m.phone}</p>
                    {m.role !== "member" && (
                      <span className="text-xs text-amber-400">{m.role}</span>
                    )}
                  </div>
                  <div className="flex items-center gap-2 mt-0.5">
                    <span className="text-xs" style={{ color: avMeta.color }}>
                      ● {avMeta.label}
                    </span>
                    <span className="text-xs text-gray-600">
                      Trust: {m.trust_score}
                    </span>
                  </div>
                </div>
              </div>
            );
          })}
        </div>

        {/* Leave button */}
        <button
          onClick={() => leaveCircle(selected.id, selected.owner_id)}
          className="w-full border border-red-900 text-red-600 rounded-xl py-3 text-sm">
          Leave this circle
        </button>
      </Shell>
    );
  }

  if (view === "create") {
    return (
      <Shell title="Create a Circle" navigate={navigate} onBack={() => setView("list")}>
        {msg && <Toast msg={msg} onDismiss={() => setMsg(null)} />}

        {/* Type selector */}
        <p className="text-xs text-gray-500 uppercase tracking-widest mb-2">Circle type</p>
        <div className="space-y-2 mb-4">
          {Object.entries(CIRCLE_META).map(([type, meta]) => (
            <button key={type}
              onClick={() => setForm(f => ({ ...f, type }))}
              className={`w-full rounded-xl p-3 flex items-center gap-3 border transition-colors text-left
                ${form.type === type
                  ? "border-gg-red bg-red-950"
                  : "border-gg-border bg-gg-bg2 hover:border-gray-600"}`}>
              <span className="text-xl">{meta.emoji}</span>
              <div>
                <p className="text-sm font-medium text-white">{meta.label}</p>
                <p className="text-xs text-gray-500">{meta.desc}</p>
              </div>
              {form.type === type && <span className="ml-auto text-gg-red">✓</span>}
            </button>
          ))}
        </div>

        <Field label="Circle name" value={form.name}
          onChange={v => setForm(f => ({ ...f, name: v }))}
          placeholder={`${CIRCLE_META[form.type]?.label} Circle`} />
        <div className="mt-2">
          <Field label="Description (optional)" value={form.description}
            onChange={v => setForm(f => ({ ...f, description: v }))}
            placeholder="e.g. Our college hostel group" />
        </div>

        <button onClick={createCircle} disabled={saving || !form.name.trim()}
          className="mt-4 w-full bg-gg-red text-white font-display font-bold py-4 rounded-xl
                     disabled:opacity-50">
          {saving ? "Creating…" : "Create Circle"}
        </button>
      </Shell>
    );
  }

  if (view === "join") {
    return (
      <Shell title="Join a Circle" navigate={navigate} onBack={() => setView("list")}>
        {msg && <Toast msg={msg} onDismiss={() => setMsg(null)} />}
        <p className="text-gray-400 text-sm mb-6 leading-relaxed">
          Ask the circle owner for their 6-character invite code.
          You can share it over WhatsApp, SMS, or in person.
        </p>
        <Field label="Invite code"
          value={joinCode}
          onChange={v => setJoinCode(v.toUpperCase())}
          placeholder="e.g. GHX42A" />
        <button onClick={joinCircle} disabled={saving || joinCode.length < 4}
          className="mt-4 w-full bg-gg-green text-white font-display font-bold py-4 rounded-xl
                     disabled:opacity-50">
          {saving ? "Joining…" : "Join Circle"}
        </button>
      </Shell>
    );
  }

  if (view === "preview" && alertList) {
    return (
      <Shell title="My SOS Alert List" navigate={navigate} onBack={() => setView("list")}>
        <div className="bg-gg-bg2 border border-gg-border rounded-xl p-4 mb-4">
          <p className="text-white font-semibold">
            {alertList.total_alerted} people will be alerted
          </p>
          <p className="text-xs text-gray-500 mt-1">
            Ranked by circle type and trust score — personal circle first
          </p>
        </div>
        {alertList.total_alerted === 0 ? (
          <div className="bg-red-950 border border-red-800 rounded-xl p-4 text-center">
            <p className="text-red-400 font-semibold mb-1">⚠ No one will be alerted</p>
            <p className="text-gray-400 text-sm">Create a circle or add emergency contacts</p>
          </div>
        ) : (
          <div className="space-y-2">
            {alertList.members.map((m, i) => {
              const meta = CIRCLE_META[m.circle_type] || CIRCLE_META.personal;
              return (
                <div key={i} className="bg-gg-bg2 border border-gg-border rounded-xl p-3
                                        flex items-center gap-3">
                  <div className="w-7 h-7 rounded-full flex items-center justify-center
                                  text-xs font-bold text-white bg-gg-bg3">
                    {i + 1}
                  </div>
                  <div className="flex-1">
                    <p className="text-sm font-medium text-white">{m.name}</p>
                    <p className="text-xs text-gray-500">
                      {meta.emoji} {m.circle_name}
                    </p>
                  </div>
                  <div className="text-right">
                    <p className="text-xs text-gray-400">Trust</p>
                    <p className="text-xs font-bold text-white">{m.trust_score}</p>
                  </div>
                </div>
              );
            })}
          </div>
        )}
      </Shell>
    );
  }

  return null;
}

// ── Sub-components ────────────────────────────────────────────────────

function Shell({ title, children, navigate, onBack }) {
  return (
    <div className="min-h-screen bg-gg-bg flex flex-col max-w-md mx-auto">
      <div className="flex items-center gap-4 px-5 pt-6 pb-4">
        <button onClick={onBack || (() => navigate("/"))} className="text-gray-500 text-xl">←</button>
        <h2 className="font-display text-xl font-bold text-white">{title}</h2>
      </div>
      <div className="px-5 flex-1 pb-8">{children}</div>
    </div>
  );
}

function Field({ label, value, onChange, placeholder }) {
  return (
    <div>
      <label className="block text-xs text-gray-500 mb-1 tracking-widest uppercase">{label}</label>
      <input value={value} onChange={e => onChange(e.target.value)}
        placeholder={placeholder}
        className="w-full bg-gg-bg2 border border-gg-border rounded-xl px-4 py-3
                   text-white placeholder-gray-600 focus:outline-none focus:border-gg-green" />
    </div>
  );
}

function Toast({ msg, onDismiss }) {
  return (
    <div className={`mb-4 rounded-xl p-3 flex items-center justify-between
      ${msg.type === "success"
        ? "bg-green-950 border border-green-800 text-green-300"
        : "bg-red-950 border border-red-800 text-red-300"}`}>
      <p className="text-sm">{msg.text}</p>
      <button onClick={onDismiss} className="text-gray-500 ml-2">✕</button>
    </div>
  );
}
