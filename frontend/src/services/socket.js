/**
 * src/services/socket.js
 *
 * Socket.io client — manages the WebSocket connection.
 *
 * We export functions rather than the raw socket so components
 * don't need to know the implementation details.
 */

import { io } from "socket.io-client";

let socket = null;

export function connectSocket() {
  if (socket?.connected) return socket;
  socket = io("/", {
    path: "/socket.io",
    transports: ["websocket", "polling"],
  });
  socket.on("connect", () => console.log("[Socket] Connected:", socket.id));
  socket.on("disconnect", () => console.log("[Socket] Disconnected"));
  return socket;
}

export function getSocket() { return socket; }

// Victim joins their SOS room
export function joinSOSRoom(sos_id, user_id) {
  if (!socket) connectSocket();
  socket.emit("join_sos_room", { sos_id, user_id });
}

// Provider joins their private room
export function joinProviderRoom(user_id, haven_id) {
  if (!socket) connectSocket();
  socket.emit("join_provider_room", { user_id, haven_id });
}

// Victim pushes live GPS
export function sendLocationUpdate(sos_id, lat, lon) {
  if (!socket) return;
  socket.emit("location_update", { sos_id, lat, lon });
}

export function disconnectSocket() {
  socket?.disconnect();
  socket = null;
}
