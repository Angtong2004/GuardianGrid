/**
 * src/pages/ContactsPage.jsx
 *
 * Manage emergency contacts — people who receive SMS when SOS fires.
 * Max 5 contacts (enforced by backend too).
 */

import { useState, useEffect } from "react";
import { useNavigate } from "react-router-dom";
import api from "../services/api";

export default function ContactsPage() {
  const navigate = useNavigate();
  const [contacts, setContacts] = useState([]);
  const [loading, setLoading] = useState(true);
  const [showForm, setShowForm] = useState(false);
  const [form, setForm] = useState({ name: "", phone: "" });
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    fetchContacts();
  }, []);

  async function fetchContacts() {
    try {
      const { data } = await api.get("/contacts");
      setContacts(data);
    } catch (err) {
      console.error(err);
    } finally {
      setLoading(false);
    }
  }

  async function addContact(e) {
    e.preventDefault();
    setError("");
    setSaving(true);
    try {
      await api.post("/contacts", form);
      setForm({ name: "", phone: "" });
      setShowForm(false);
      fetchContacts();
    } catch (err) {
      setError(err.response?.data?.detail || "Failed to add contact");
    } finally {
      setSaving(false);
    }
  }

  async function deleteContact(id) {
    if (!window.confirm("Remove this contact?")) return;
    try {
      await api.delete(`/contacts/${id}`);
      setContacts((c) => c.filter((x) => x.id !== id));
    } catch (err) {
      console.error(err);
    }
  }

  return (
    <div className="min-h-screen bg-gg-bg flex flex-col max-w-md mx-auto">
      <div className="flex items-center gap-4 px-5 pt-6 pb-4">
        <button onClick={() => navigate("/")} className="text-gray-500">←</button>
        <h2 className="font-display text-xl font-bold">Emergency Contacts</h2>
      </div>

      <p className="px-5 text-xs text-gray-500 mb-4">
        These people receive an SMS with your location when SOS fires. Max 5.
      </p>

      <div className="px-5 space-y-2 flex-1">
        {loading ? (
          <p className="text-gray-600 text-sm">Loading…</p>
        ) : contacts.length === 0 ? (
          <div className="bg-gg-bg2 border border-gg-border rounded-xl p-6 text-center">
            <p className="text-gray-500 text-sm">No contacts yet.</p>
            <p className="text-gray-600 text-xs mt-1">Add someone trusted below.</p>
          </div>
        ) : (
          contacts.map((c) => (
            <div key={c.id}
                 className="bg-gg-bg2 border border-gg-border rounded-xl p-4 flex items-center gap-3">
              <div className="w-10 h-10 rounded-full bg-red-950 flex items-center justify-center
                              font-display font-bold text-gg-red text-sm">
                {c.name.charAt(0).toUpperCase()}
              </div>
              <div className="flex-1">
                <p className="text-sm font-medium text-white">{c.name}</p>
                <p className="text-xs text-gray-500">{c.phone}</p>
              </div>
              <button onClick={() => deleteContact(c.id)} className="text-gray-600 text-lg px-2">
                ×
              </button>
            </div>
          ))
        )}
      </div>

      {/* Add contact form */}
      {showForm ? (
        <form onSubmit={addContact} className="px-5 mt-4 space-y-3">
          <input
            type="text"
            placeholder="Name"
            value={form.name}
            onChange={(e) => setForm({ ...form, name: e.target.value })}
            required
            className="w-full bg-gg-bg2 border border-gg-border rounded-xl px-4 py-3
                       text-white placeholder-gray-600 focus:outline-none focus:border-gg-red"
          />
          <input
            type="tel"
            placeholder="+91 94301 XXXXX"
            value={form.phone}
            onChange={(e) => setForm({ ...form, phone: e.target.value })}
            required
            className="w-full bg-gg-bg2 border border-gg-border rounded-xl px-4 py-3
                       text-white placeholder-gray-600 focus:outline-none focus:border-gg-red"
          />
          {error && <p className="text-red-400 text-sm">{error}</p>}
          <div className="flex gap-3">
            <button type="button" onClick={() => setShowForm(false)}
                    className="flex-1 border border-gg-border text-gray-400 rounded-xl py-3 text-sm">
              Cancel
            </button>
            <button type="submit" disabled={saving}
                    className="flex-1 bg-gg-red text-white rounded-xl py-3 text-sm font-bold disabled:opacity-50">
              {saving ? "Saving…" : "Add Contact"}
            </button>
          </div>
        </form>
      ) : (
        contacts.length < 5 && (
          <div className="px-5 mt-4">
            <button onClick={() => setShowForm(true)}
                    className="w-full border border-dashed border-gg-border rounded-xl py-4
                               text-gray-500 text-sm hover:border-gg-red hover:text-gg-red transition-colors">
              + Add Emergency Contact
            </button>
          </div>
        )
      )}

      <nav className="sticky bottom-0 bg-gg-bg2 border-t border-gg-border flex py-3 mt-6">
        <NavBtn label="Home" onClick={() => navigate("/")} emoji="🏠" />
        <NavBtn label="Map" onClick={() => navigate("/map")} emoji="🗺️" />
        <NavBtn label="Contacts" active emoji="👥" />
        <NavBtn label="Profile" onClick={() => navigate("/profile")} emoji="👤" />
      </nav>
    </div>
  );
}

function NavBtn({ label, emoji, onClick, active }) {
  return (
    <button onClick={onClick}
      className={`flex-1 flex flex-col items-center gap-1 text-xs py-1 ${active ? "text-gg-red" : "text-gray-500"}`}>
      <span>{emoji}</span><span>{label}</span>
    </button>
  );
}
