/**
 * src/pages/ProfilePage.jsx
 *
 * User profile — clean, minimal.
 *
 * Sections:
 *   Avatar (initials)
 *   Name + Phone (edit name, phone read-only)
 *   Home Location (for Safe Walk Point B)
 *   Emergency Contacts (list, add, delete — up to 5)
 *   Logout
 *
 * Removed: trust score, tier badge, seed personal circle, circles nav.
 */

import { useState, useEffect } from "react";
import { useNavigate } from "react-router-dom";
import api from "../services/api";
import useAuthStore from "../store/authStore";
import BottomNav from "../components/BottomNav";

export default function ProfilePage() {
  const navigate = useNavigate();
  const { user, updateUser, logout } = useAuthStore();

  // ── Name ────────────────────────────────────────────────────────────
  const [name,        setName]        = useState(user?.name || "");
  const [nameSaving,  setNameSaving]  = useState(false);
  const [nameSaved,   setNameSaved]   = useState(false);

  // ── Home location ───────────────────────────────────────────────────
  const [homeAddress, setHomeAddress] = useState(user?.home_address || "");
  const [homeSearch,  setHomeSearch]  = useState("");
  const [homeResults, setHomeResults] = useState([]);
  const [homeSearching, setHomeSearching] = useState(false);
  const [homeSaving,  setHomeSaving]  = useState(false);
  const [homeSaved,   setHomeSaved]   = useState(false);

  // ── Emergency contacts ──────────────────────────────────────────────
  const [contacts,       setContacts]      = useState([]);
  const [contactsLoading, setContactsLoading] = useState(true);
  const [addingContact,  setAddingContact] = useState(false);
  const [newName,        setNewName]       = useState("");
  const [newPhone,       setNewPhone]      = useState("");
  const [contactSaving,  setContactSaving] = useState(false);
  const [contactError,   setContactError]  = useState(null);
  const [deletingId,     setDeletingId]    = useState(null);

  useEffect(() => {
    loadContacts();
  }, []);

  async function loadContacts() {
    setContactsLoading(true);
    try {
      const { data } = await api.get("/contacts");
      setContacts(data);
    } catch {}
    setContactsLoading(false);
  }

  // ── Name save ────────────────────────────────────────────────────────
  async function saveName(e) {
    e.preventDefault();
    if (!name.trim()) return;
    setNameSaving(true);
    try {
      const { data } = await api.put("/profile", { name: name.trim() });
      updateUser(data);
      setNameSaved(true);
      setTimeout(() => setNameSaved(false), 2000);
    } catch (err) {
      console.error("[Profile] Save name failed:", err);
    } finally {
      setNameSaving(false);
    }
  }

  // ── Home location search (Nominatim) ─────────────────────────────────
  async function searchHome(q) {
    setHomeSearch(q);
    if (q.length < 3) { setHomeResults([]); return; }
    setHomeSearching(true);
    try {
      const resp = await fetch(
        `https://nominatim.openstreetmap.org/search?q=${encodeURIComponent(q)}&format=json&limit=4&countrycodes=in`,
        { headers: { "Accept-Language": "en" } }
      );
      const data = await resp.json();
      setHomeResults(data.map(r => ({
        label: r.display_name,
        lat:   parseFloat(r.lat),
        lon:   parseFloat(r.lon),
      })));
    } catch {
      setHomeResults([]);
    } finally {
      setHomeSearching(false);
    }
  }

  async function saveHomeLocation(result) {
    setHomeResults([]);
    setHomeSearch("");
    setHomeSaving(true);
    try {
      const { data } = await api.put("/profile", {
        home_address: result.label.slice(0, 200),
        home_lat:     result.lat,
        home_lon:     result.lon,
      });
      updateUser(data);
      setHomeAddress(data.home_address || result.label);
      setHomeSaved(true);
      setTimeout(() => setHomeSaved(false), 2000);
    } catch (err) {
      console.error("[Profile] Save home failed:", err);
    } finally {
      setHomeSaving(false);
    }
  }

  async function clearHomeLocation() {
    setHomeSaving(true);
    try {
      const { data } = await api.put("/profile", {
        home_address: "",
        home_lat:     null,
        home_lon:     null,
      });
      updateUser(data);
      setHomeAddress("");
    } catch {}
    setHomeSaving(false);
  }

  // ── Contact CRUD ─────────────────────────────────────────────────────
  async function addContact(e) {
    e.preventDefault();
    if (!newName.trim() || !newPhone.trim()) {
      setContactError("Name and phone are required.");
      return;
    }
    setContactSaving(true);
    setContactError(null);
    try {
      const { data } = await api.post("/contacts", {
        name:  newName.trim(),
        phone: newPhone.trim(),
      });
      setContacts(c => [...c, data]);
      setNewName("");
      setNewPhone("");
      setAddingContact(false);
    } catch (err) {
      setContactError(err.response?.data?.detail || "Could not add contact.");
    } finally {
      setContactSaving(false);
    }
  }

  async function deleteContact(id) {
    setDeletingId(id);
    try {
      await api.delete(`/contacts/${id}`);
      setContacts(c => c.filter(x => x.id !== id));
    } catch {}
    setDeletingId(null);
  }

  // ── Initials ─────────────────────────────────────────────────────────
  const initials = (user?.name || user?.phone || "?")
    .split(" ").map(w => w[0]).join("").slice(0, 2).toUpperCase();

  return (
    <div className="min-h-screen bg-gg-bg flex flex-col max-w-md mx-auto">

      {/* Header */}
      <div className="px-5 pt-6 pb-2 flex-shrink-0">
        <h2 className="font-display text-xl font-black text-white">👤 Profile</h2>
      </div>

      {/* Avatar + phone */}
      <div className="px-5 flex flex-col items-center py-5 gap-2">
        <div className="w-20 h-20 rounded-full bg-red-950 border-2 border-gg-red
                        flex items-center justify-center font-display text-3xl font-black text-gg-red">
          {initials}
        </div>
        <p className="text-gray-500 text-sm">{user?.phone}</p>
      </div>

      {/* Name */}
      <form onSubmit={saveName} className="px-5 mb-5">
        <label className="text-xs text-gray-400 uppercase tracking-wider">Display name</label>
        <div className="flex gap-2 mt-1">
          <input
            value={name}
            onChange={e => setName(e.target.value)}
            placeholder="Your name"
            className="flex-1 bg-gg-bg2 border border-gg-border rounded-xl px-4 py-3
                       text-white text-sm placeholder-gray-600 outline-none
                       focus:border-gg-red transition-colors"
          />
          <button
            type="submit"
            disabled={nameSaving}
            className="bg-gg-red text-white font-bold px-4 rounded-xl text-sm disabled:opacity-50"
          >
            {nameSaved ? "✓" : nameSaving ? "…" : "Save"}
          </button>
        </div>
      </form>

      {/* Home location */}
      <div className="px-5 mb-5">
        <label className="text-xs text-gray-400 uppercase tracking-wider">Home location</label>
        <p className="text-gray-600 text-xs mt-0.5 mb-2">
          Used as default destination in Safe Walk.
        </p>

        {homeAddress ? (
          <div className="bg-gg-bg2 border border-gg-border rounded-xl px-4 py-3
                          flex items-start justify-between gap-2">
            <div className="flex-1 min-w-0">
              <p className="text-xs text-gg-green mb-0.5">🏠 Saved</p>
              <p className="text-white text-sm truncate">{homeAddress}</p>
            </div>
            <button
              onClick={clearHomeLocation}
              disabled={homeSaving}
              className="text-gray-600 text-xs flex-shrink-0 mt-0.5"
            >
              {homeSaving ? "…" : "Remove"}
            </button>
          </div>
        ) : (
          <div className="space-y-2">
            <div className="relative">
              <input
                value={homeSearch}
                onChange={e => searchHome(e.target.value)}
                placeholder="Search your home address…"
                className="w-full bg-gg-bg2 border border-gg-border rounded-xl px-4 py-3
                           text-white text-sm placeholder-gray-600 outline-none
                           focus:border-gg-green transition-colors"
              />
              {homeSearching && (
                <div className="absolute right-3 top-3.5 w-4 h-4 rounded-full border-2
                                border-gg-green border-t-transparent animate-spin" />
              )}
            </div>
            {homeResults.length > 0 && (
              <div className="bg-gg-bg2 border border-gg-border rounded-xl overflow-hidden">
                {homeResults.map((r, i) => (
                  <button
                    key={i}
                    onClick={() => saveHomeLocation(r)}
                    disabled={homeSaving}
                    className="w-full text-left px-4 py-3 text-sm text-gray-300
                               hover:bg-white/5 border-b border-gg-border last:border-0"
                  >
                    {r.label.length > 60 ? r.label.slice(0, 60) + "…" : r.label}
                  </button>
                ))}
              </div>
            )}
          </div>
        )}
      </div>

      {/* Emergency contacts */}
      <div className="px-5 mb-5">
        <div className="flex items-center justify-between mb-2">
          <div>
            <label className="text-xs text-gray-400 uppercase tracking-wider">Emergency contacts</label>
            <p className="text-gray-600 text-xs mt-0.5">Alerted by SMS when you trigger SOS</p>
          </div>
          {contacts.length < 5 && !addingContact && (
            <button
              onClick={() => setAddingContact(true)}
              className="text-gg-green text-sm font-bold"
            >
              + Add
            </button>
          )}
        </div>

        {/* Add contact form */}
        {addingContact && (
          <form onSubmit={addContact} className="bg-gg-bg2 border border-gg-border rounded-xl p-4 mb-3 space-y-2">
            <input
              value={newName}
              onChange={e => setNewName(e.target.value)}
              placeholder="Name"
              className="w-full bg-gg-bg border border-gg-border rounded-xl px-4 py-2.5
                         text-white text-sm placeholder-gray-600 outline-none focus:border-gg-green"
            />
            <input
              value={newPhone}
              onChange={e => setNewPhone(e.target.value)}
              placeholder="+91 XXXXX XXXXX"
              type="tel"
              className="w-full bg-gg-bg border border-gg-border rounded-xl px-4 py-2.5
                         text-white text-sm placeholder-gray-600 outline-none focus:border-gg-green"
            />
            {contactError && <p className="text-red-400 text-xs">{contactError}</p>}
            <div className="flex gap-2">
              <button
                type="submit"
                disabled={contactSaving}
                className="flex-1 bg-gg-green text-white font-bold py-2.5 rounded-xl text-sm
                           disabled:opacity-50"
              >
                {contactSaving ? "Saving…" : "Add"}
              </button>
              <button
                type="button"
                onClick={() => { setAddingContact(false); setContactError(null); setNewName(""); setNewPhone(""); }}
                className="flex-1 border border-gg-border text-gray-400 py-2.5 rounded-xl text-sm"
              >
                Cancel
              </button>
            </div>
          </form>
        )}

        {/* Contact list */}
        {contactsLoading ? (
          <div className="space-y-2">
            {[1,2].map(i => (
              <div key={i} className="bg-gg-bg2 border border-gg-border rounded-xl px-4 py-3 animate-pulse">
                <div className="h-3 bg-gg-bg3 rounded w-1/3 mb-1" />
                <div className="h-3 bg-gg-bg3 rounded w-1/4" />
              </div>
            ))}
          </div>
        ) : contacts.length === 0 ? (
          <div className="bg-gg-bg2 border border-amber-900/40 rounded-xl px-4 py-3">
            <p className="text-amber-500 text-xs">⚠ No emergency contacts. Add one so people can be alerted if you trigger SOS.</p>
          </div>
        ) : (
          <div className="space-y-2">
            {contacts.map(c => (
              <div key={c.id}
                   className="bg-gg-bg2 border border-gg-border rounded-xl px-4 py-3
                              flex items-center justify-between">
                <div>
                  <p className="text-white text-sm font-medium">{c.name}</p>
                  <p className="text-gray-500 text-xs">{c.phone}</p>
                </div>
                <button
                  onClick={() => deleteContact(c.id)}
                  disabled={deletingId === c.id}
                  className="text-gray-600 text-xs hover:text-red-500 transition-colors px-2 py-1"
                >
                  {deletingId === c.id ? "…" : "Remove"}
                </button>
              </div>
            ))}
          </div>
        )}
      </div>

      {/* Logout */}
      <div className="px-5 pb-4 mt-auto">
        <button
          onClick={() => { logout(); navigate("/login"); }}
          className="w-full border border-gg-border text-gray-400 rounded-xl py-3 text-sm
                     hover:border-red-900 hover:text-red-500 transition-colors"
        >
          Log Out
        </button>
      </div>

      <BottomNav />
    </div>
  );
}
