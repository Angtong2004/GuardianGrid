/**
 * src/components/OnboardingModal.jsx
 *
 * First-login flow: prompt user to add an emergency contact.
 * Shown as a full-screen overlay after first authentication.
 *
 * Source of truth: user.onboarding_complete (backend).
 * localStorage is used as a read cache only.
 *
 * Flow:
 *   → Add contact + Continue  → POST /contacts, PUT /profile {onboarding_complete:true}
 *   → Skip                    → PUT /profile {onboarding_complete:true}, show warning banner
 */

import { useState } from "react";
import api from "../services/api";
import useAuthStore from "../store/authStore";

export default function OnboardingModal({ onDone }) {
  const { completeOnboarding } = useAuthStore();
  const [name,    setName]    = useState("");
  const [phone,   setPhone]   = useState("");
  const [saving,  setSaving]  = useState(false);
  const [error,   setError]   = useState(null);

  async function markComplete(showWarning = false) {
    try {
      await api.put("/profile", { onboarding_complete: true });
      completeOnboarding();
      onDone(showWarning);
    } catch {
      completeOnboarding(); // still complete locally if backend blips
      onDone(showWarning);
    }
  }

  async function handleAdd() {
    if (!name.trim() || !phone.trim()) {
      setError("Please fill in both fields.");
      return;
    }
    setSaving(true);
    setError(null);
    try {
      await api.post("/contacts", { name: name.trim(), phone: phone.trim() });
      await markComplete(false);
    } catch (err) {
      setError(err.response?.data?.detail || "Could not save contact. Please try again.");
      setSaving(false);
    }
  }

  return (
    <div className="fixed inset-0 bg-black/80 z-50 flex items-end justify-center">
      <div className="w-full max-w-md bg-gg-bg2 rounded-t-3xl p-6 pb-10">
        {/* Handle */}
        <div className="w-10 h-1 bg-gray-600 rounded-full mx-auto mb-6" />

        <div className="text-3xl mb-3 text-center">🛡️</div>
        <h2 className="font-display text-xl font-black text-white text-center mb-1">
          Add an emergency contact
        </h2>
        <p className="text-gray-500 text-sm text-center mb-6">
          If you trigger SOS, they'll be alerted immediately by SMS.
        </p>

        <div className="space-y-3 mb-4">
          <div>
            <label className="text-xs text-gray-400 uppercase tracking-wider">Name</label>
            <input
              value={name}
              onChange={e => setName(e.target.value)}
              placeholder="Contact name"
              className="w-full mt-1 bg-gg-bg border border-gg-border rounded-xl px-4 py-3
                         text-white text-sm placeholder-gray-600 outline-none
                         focus:border-gg-green transition-colors"
            />
          </div>
          <div>
            <label className="text-xs text-gray-400 uppercase tracking-wider">Phone number</label>
            <input
              value={phone}
              onChange={e => setPhone(e.target.value)}
              placeholder="+91 XXXXX XXXXX"
              type="tel"
              className="w-full mt-1 bg-gg-bg border border-gg-border rounded-xl px-4 py-3
                         text-white text-sm placeholder-gray-600 outline-none
                         focus:border-gg-green transition-colors"
            />
          </div>
        </div>

        {error && (
          <p className="text-red-400 text-xs mb-3">{error}</p>
        )}

        <button
          onClick={handleAdd}
          disabled={saving}
          className="w-full bg-gg-green text-white font-display font-bold py-4 rounded-2xl
                     text-base disabled:opacity-50 mb-3"
        >
          {saving ? "Saving…" : "Add Contact & Continue"}
        </button>

        <button
          onClick={() => markComplete(true)}
          disabled={saving}
          className="w-full text-gray-500 text-sm py-2"
        >
          Skip for now
        </button>
      </div>
    </div>
  );
}
