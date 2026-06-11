import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import { VitePWA } from "vite-plugin-pwa";

export default defineConfig({
  plugins: [
    react(),
    VitePWA({
      registerType: "autoUpdate",
      includeAssets: ["favicon.ico", "apple-touch-icon.png"],
      manifest: {
        name: "GuardianGrid",
        short_name: "GuardianGrid",
        description: "Personal safety PWA for Northeast India",
        theme_color: "#E53935",
        background_color: "#0A0A0F",
        display: "standalone",
        icons: [
          { src: "pwa-192x192.png", sizes: "192x192", type: "image/png" },
          { src: "pwa-512x512.png", sizes: "512x512", type: "image/png" },
        ],
      },
      workbox: {
        runtimeCaching: [
          {
            urlPattern: /\/haven\/nearby/,
            handler: "StaleWhileRevalidate",
            options: { cacheName: "haven-cache", expiration: { maxAgeSeconds: 3600 } },
          },
          {
            urlPattern: /\/places\/nearby/,
            handler: "StaleWhileRevalidate",
            options: { cacheName: "places-cache", expiration: { maxAgeSeconds: 1800 } },
          },
        ],
      },
    }),
  ],
  server: {
    proxy: {
      // Proxy /api/* to FastAPI in development
      "/api": { target: "http://localhost:8000", changeOrigin: true, rewrite: (path) => path.replace(/^\/api/, "") },
      "/socket.io": { target: "http://localhost:3001", ws: true },
    },
  },
});
