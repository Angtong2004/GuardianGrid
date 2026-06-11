/**
 * src/App.jsx
 *
 * App shell — routes + onboarding modal overlay.
 *
 * Active routes (nav-visible):
 *   /           → HomePage
 *   /safewalk   → SafeWalkPage   (new)
 *   /haven      → HavenPage      (refactored)
 *   /profile    → ProfilePage    (refactored)
 *
 * Preserved but off-nav (files kept, routes registered):
 *   /map        → MapPage
 *   /circles    → CirclesPage
 *   /contacts   → ContactsPage   (legacy, superseded by ProfilePage contacts)
 *
 * Onboarding modal: shown once after first login, source of truth is
 * user.onboarding_complete from the backend (cached in authStore/localStorage).
 */

import { useState, useEffect } from "react";
import { BrowserRouter, Routes, Route, Navigate } from "react-router-dom";
import useAuthStore from "./store/authStore";
import api from "./services/api";

// Active pages
import LoginPage     from "./pages/LoginPage";
import HomePage      from "./pages/HomePage";
import SafeWalkPage  from "./pages/SafeWalkPage";
import HavenPage     from "./pages/HavenPage";
import ProfilePage   from "./pages/ProfilePage";

// Preserved, off-nav
import MapPage       from "./pages/MapPage";
import CirclesPage   from "./pages/CirclesPage";
import ContactsPage  from "./pages/ContactsPage";

// Onboarding
import OnboardingModal from "./components/OnboardingModal";

function ProtectedRoute({ children }) {
  const { isAuthenticated } = useAuthStore();
  return isAuthenticated ? children : <Navigate to="/login" replace />;
}

// Wraps protected routes and injects the onboarding modal when needed
function AuthShell({ children }) {
  const { user, updateUser, logout } = useAuthStore();
  const [showWarning, setShowWarning] = useState(false);
  const [profileReady, setProfileReady] = useState(false);

  // Fetch fresh profile on every mount — fixes stale localStorage cache on refresh.
  // Without this: onboarding modal reappears, home_lat/lon stale, socket rooms lost.
  useEffect(() => {
    api.get("/profile")
      .then(({ data }) => {
        updateUser(data);         // sync localStorage with server truth
        setProfileReady(true);
      })
      .catch((err) => {
        if (err.response?.status === 401) {
          logout();               // token expired — send to login
        } else {
          setProfileReady(true);  // network blip — use cached data, don't block
        }
      });
  }, []); // runs once per mount (i.e. once per page load/refresh)

  // Show modal if backend says onboarding not complete
  const needsOnboarding = profileReady && user && !user.onboarding_complete;

  function handleOnboardingDone(warnUser) {
    if (warnUser) setShowWarning(true);
  }

  // Show nothing until profile is confirmed — prevents flash of onboarding modal
  // on refresh for users who already completed it. The delay is ~100ms (one API call).
  if (!profileReady) {
    return (
      <div className="h-screen flex items-center justify-center bg-gg-bg">
        <div className="w-6 h-6 rounded-full border-2 border-gg-red border-t-transparent animate-spin" />
      </div>
    );
  }

  return (
    <>
      {children}
      {needsOnboarding && (
        <OnboardingModal onDone={handleOnboardingDone} />
      )}
      {showWarning && !needsOnboarding && (
        <div className="fixed top-4 left-1/2 -translate-x-1/2 z-40 max-w-sm w-11/12
                        bg-amber-950 border border-amber-700 rounded-2xl px-4 py-3
                        flex items-center justify-between gap-3 shadow-xl">
          <p className="text-amber-300 text-xs">
            ⚠ No emergency contacts. Add one in Profile for SOS alerts.
          </p>
          <button
            onClick={() => setShowWarning(false)}
            className="text-amber-600 text-sm flex-shrink-0"
          >
            ✕
          </button>
        </div>
      )}
    </>
  );
}

export default function App() {
  return (
    <BrowserRouter>
      <Routes>
        <Route path="/login" element={<LoginPage />} />

        {/* Active nav pages */}
        <Route path="/" element={
          <ProtectedRoute><AuthShell><HomePage /></AuthShell></ProtectedRoute>
        } />
        <Route path="/safewalk" element={
          <ProtectedRoute><AuthShell><SafeWalkPage /></AuthShell></ProtectedRoute>
        } />
        <Route path="/haven" element={
          <ProtectedRoute><AuthShell><HavenPage /></AuthShell></ProtectedRoute>
        } />
        <Route path="/profile" element={
          <ProtectedRoute><AuthShell><ProfilePage /></AuthShell></ProtectedRoute>
        } />

        {/* Preserved, off-nav */}
        <Route path="/map"      element={<ProtectedRoute><MapPage /></ProtectedRoute>} />
        <Route path="/circles"  element={<ProtectedRoute><CirclesPage /></ProtectedRoute>} />
        <Route path="/contacts" element={<ProtectedRoute><ContactsPage /></ProtectedRoute>} />

        {/* Catch-all */}
        <Route path="*" element={<Navigate to="/" replace />} />
      </Routes>
    </BrowserRouter>
  );
}
