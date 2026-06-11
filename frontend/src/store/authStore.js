/**
 * src/store/authStore.js
 *
 * Global authentication state using Zustand.
 * Persisted to localStorage so the user stays logged in on refresh.
 * onboarding_complete is cached here but source-of-truth is the backend.
 */

import { create } from "zustand";

const useAuthStore = create((set) => ({
  token:           localStorage.getItem("token") || null,
  user:            JSON.parse(localStorage.getItem("user") || "null"),
  isAuthenticated: !!localStorage.getItem("token"),

  login: (token, user) => {
    localStorage.setItem("token", token);
    localStorage.setItem("user", JSON.stringify(user));
    set({ token, user, isAuthenticated: true });
  },

  logout: () => {
    localStorage.removeItem("token");
    localStorage.removeItem("user");
    set({ token: null, user: null, isAuthenticated: false });
  },

  updateUser: (user) => {
    localStorage.setItem("user", JSON.stringify(user));
    set({ user });
  },

  // Mark onboarding done locally (backend is already updated by caller)
  completeOnboarding: () => {
    set((state) => {
      const updated = { ...state.user, onboarding_complete: true };
      localStorage.setItem("user", JSON.stringify(updated));
      return { user: updated };
    });
  },
}));

export default useAuthStore;
