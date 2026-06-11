/**
 * src/services/api.js
 *
 * Central Axios instance for all API calls.
 *
 * WHY CENTRALISE?
 *   - One place to set the base URL
 *   - One place to attach the JWT token to every request
 *   - One place to handle 401 errors (auto logout)
 *
 * Usage:
 *   import api from './services/api'
 *   const { data } = await api.get('/profile')
 *   const { data } = await api.post('/sos', { latitude, longitude })
 */

import axios from "axios";

const api = axios.create({
  baseURL: "/api",      // Vite dev proxy maps /api → FastAPI
  timeout: 10000,       // 10 seconds
});

// ── Request interceptor ────────────────────────────────────────────────
// Runs before EVERY request — attaches the JWT token
api.interceptors.request.use((config) => {
  const token = localStorage.getItem("token");
  if (token) {
    config.headers.Authorization = `Bearer ${token}`;
  }
  return config;
});

// ── Response interceptor ───────────────────────────────────────────────
// Runs after EVERY response — handles auth errors globally
api.interceptors.response.use(
  (response) => response,    // Pass through successful responses
  (error) => {
    if (error.response?.status === 401) {
      // Token expired or invalid — clear auth and redirect to login
      localStorage.removeItem("token");
      localStorage.removeItem("user");
      window.location.href = "/login";
    }
    return Promise.reject(error);
  }
);

export default api;
