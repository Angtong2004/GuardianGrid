/**
 * src/pages/LoginPage.jsx
 *
 * Two-step phone OTP login:
 *   Step 1: Enter phone number → call /auth/send-otp
 *   Step 2: Enter 6-digit OTP → call /auth/verify-otp → get JWT
 */

import { useState } from "react";
import { useNavigate } from "react-router-dom";
import api from "../services/api";
import useAuthStore from "../store/authStore";

export default function LoginPage() {
  const navigate = useNavigate();
  const { login } = useAuthStore();

  const [step, setStep] = useState(1);         // 1 = enter phone, 2 = enter OTP
  const [phone, setPhone] = useState("");
  const [otp, setOtp] = useState("");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");

  async function handleSendOTP(e) {
    e.preventDefault();
    setError("");

    // Client-side validation — catch obvious bad inputs before hitting backend
    const cleaned = phone.replace(/[\s\-()]/g, "");
    const valid = /^(\+91)?[6-9]\d{9}$/.test(cleaned);
    if (!valid) {
      setError("Enter a valid 10-digit Indian mobile number (e.g. 9876543210)");
      return;
    }

    setLoading(true);
    try {
      await api.post("/auth/send-otp", { phone: cleaned });
      setStep(2);
    } catch (err) {
      setError(err.response?.data?.detail || "Failed to send OTP");
    } finally {
      setLoading(false);
    }
  }

  async function handleVerifyOTP(e) {
    e.preventDefault();
    setError("");
    setLoading(true);
    try {
      const { data } = await api.post("/auth/verify-otp", { phone, otp });
      // Fetch full profile after login
      const { data: profile } = await api.get("/profile", {
        headers: { Authorization: `Bearer ${data.access_token}` },
      });
      login(data.access_token, profile);
      navigate("/");
    } catch (err) {
      setError(err.response?.data?.detail || "Incorrect OTP");
    } finally {
      setLoading(false);
    }
  }

  return (
    <div className="min-h-screen bg-gg-bg flex flex-col items-center justify-center px-6">
      {/* Logo */}
      <div className="mb-10 text-center">
        <h1 className="font-display text-4xl font-black tracking-tight">
          Guardian<span className="text-gg-red">Grid</span>
        </h1>
        <p className="text-gray-500 text-sm mt-2">Personal safety for Northeast India</p>
      </div>

      <div className="w-full max-w-sm">
        {step === 1 ? (
          <form onSubmit={handleSendOTP} className="space-y-4">
            <div>
              <label className="block text-xs text-gray-500 mb-2 tracking-widest uppercase">
                Mobile Number
              </label>
              <input
                type="tel"
                value={phone}
                onChange={(e) => setPhone(e.target.value)}
                placeholder="+91 94301 XXXXX"
                required
                className="w-full bg-gg-bg2 border border-gg-border rounded-xl px-4 py-3
                           text-white placeholder-gray-600 focus:outline-none
                           focus:border-gg-red transition-colors"
              />
            </div>
            {error && <p className="text-red-400 text-sm">{error}</p>}
            <button
              type="submit"
              disabled={loading}
              className="w-full bg-gg-red text-white font-display font-bold py-4
                         rounded-xl tracking-wide disabled:opacity-50 transition-opacity"
            >
              {loading ? "Sending…" : "Send OTP"}
            </button>
            <p className="text-xs text-gray-600 text-center">
              In development mode, check the backend console for your OTP.
            </p>
          </form>
        ) : (
          <form onSubmit={handleVerifyOTP} className="space-y-4">
            <div>
              <p className="text-gray-400 text-sm mb-4">
                OTP sent to <span className="text-white">{phone}</span>
              </p>
              <label className="block text-xs text-gray-500 mb-2 tracking-widest uppercase">
                6-Digit OTP
              </label>
              <input
                type="text"
                value={otp}
                onChange={(e) => setOtp(e.target.value.replace(/\D/g, "").slice(0, 6))}
                placeholder="123456"
                maxLength={6}
                required
                className="w-full bg-gg-bg2 border border-gg-border rounded-xl px-4 py-3
                           text-white text-2xl tracking-widest text-center placeholder-gray-600
                           focus:outline-none focus:border-gg-red transition-colors"
              />
            </div>
            {error && <p className="text-red-400 text-sm">{error}</p>}
            <button
              type="submit"
              disabled={loading || otp.length < 6}
              className="w-full bg-gg-red text-white font-display font-bold py-4
                         rounded-xl tracking-wide disabled:opacity-50 transition-opacity"
            >
              {loading ? "Verifying…" : "Verify & Login"}
            </button>
            <button
              type="button"
              onClick={() => { setStep(1); setError(""); setOtp(""); }}
              className="w-full text-gray-500 text-sm py-2"
            >
              ← Change number
            </button>
          </form>
        )}
      </div>
    </div>
  );
}
