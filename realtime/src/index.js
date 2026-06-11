/**
 * GuardianGrid Realtime Service — Full Handshake Protocol
 *
 * ROOMS:
 *   sos:{sos_id}       — shared between victim + haven provider
 *   haven:{haven_id}   — private room for a specific Haven's device
 *   provider:{user_id} — private room for a provider user
 *
 * HANDSHAKE FLOW:
 *   SOS fires → Sanctuary Pings sent to nearest 3 Havens
 *   → First Haven to ACK wins
 *   → Victim gets stealth map → "Walk to green dot"
 *   → Provider gets alert → "Someone is coming"
 *   → Live GPS flows victim → provider
 *   → Victim marks arrived → both notified → rating unlocked
 */

require("dotenv").config();
const express = require("express");
const http = require("http");
const { Server } = require("socket.io");
const cors = require("cors");
const Redis = require("ioredis");
const { startEscalationWorker } = require("./escalationWorker");

const app = express();
app.use(cors());
app.use(express.json());

const server = http.createServer(app);
const io = new Server(server, {
  cors: { origin: "*", methods: ["GET", "POST"] },
});

const redis = new Redis(process.env.REDIS_URL);
const PORT = process.env.PORT || 3001;

const connectedClients = new Map();

// ── Socket.io ─────────────────────────────────────────────────────────

io.on("connection", (socket) => {
  console.log(`[Socket] Connected: ${socket.id}`);

  // Victim joins after SOS fires
  socket.on("join_sos_room", ({ sos_id, user_id }) => {
    socket.join(`sos:${sos_id}`);
    connectedClients.set(socket.id, { user_id, role: "victim", sos_id });
    socket.emit("room_joined", { sos_id, role: "victim" });
    console.log(`[Room] Victim joined sos:${sos_id}`);
  });

  // Haven provider joins their private room on app open
  socket.on("join_provider_room", ({ user_id, haven_id }) => {
    socket.join(`haven:${haven_id}`);
    socket.join(`provider:${user_id}`);
    connectedClients.set(socket.id, { user_id, role: "provider", haven_id });
    socket.emit("provider_online", { user_id, haven_id });
    console.log(`[Room] Provider user:${user_id} / haven:${haven_id} online`);
  });

  // Provider joins SOS room after ACK (to receive live location)
  socket.on("join_sos_as_provider", ({ sos_id, haven_id }) => {
    socket.join(`sos:${sos_id}`);
    console.log(`[Room] Provider joined sos:${sos_id} for live tracking`);
  });

  // User leaves old SOS room on cancel — prevents stale events bleeding into next SOS
  socket.on("leave_sos_room", ({ sos_id }) => {
    socket.leave(`sos:${sos_id}`);
    console.log(`[Room] User left sos:${sos_id}`);
  });

  // Live GPS from victim → provider
  socket.on("location_update", ({ sos_id, lat, lon }) => {
    socket.to(`sos:${sos_id}`).emit("location_update", {
      lat, lon, timestamp: Date.now(),
    });
  });

  socket.on("disconnect", () => {
    connectedClients.delete(socket.id);
  });
});

// ── Internal HTTP (called by FastAPI) ─────────────────────────────────

app.post("/internal/sos-started", (req, res) => {
  const { sos_id, user_id, lat, lon } = req.body;
  console.log(`[Internal] SOS #${sos_id} started`);
  res.json({ ok: true });
});

app.post("/internal/sanctuary-ping", (req, res) => {
  const { ping_id, sos_id, haven_id, user_lat, user_lon, distance_km, ping_round } = req.body;
  console.log(`[Ping] SOS #${sos_id} → Haven #${haven_id} (${distance_km}km) Round ${ping_round}`);

  io.to(`haven:${haven_id}`).emit("sanctuary_ping", {
    ping_id, sos_id, user_lat, user_lon, distance_km, ping_round,
    message: "SANCTUARY PING — Someone needs help nearby",
    timestamp: Date.now(),
  });

  redis.setex(`ping:${ping_id}`, 300,
    JSON.stringify({ ping_id, sos_id, haven_id, user_lat, user_lon, distance_km }));

  res.json({ ok: true });
});

app.post("/internal/ping-acked", (req, res) => {
  const { sos_id, ping_id, haven_id, haven_lat, haven_lon, haven_name, provider_name } = req.body;
  console.log(`[ACK] Haven ${haven_name} accepted SOS #${sos_id}`);

  // Tell victim: walk here
  io.to(`sos:${sos_id}`).emit("haven_assigned", {
    haven_id, haven_lat, haven_lon, haven_name, provider_name,
    message: `${haven_name} is ready for you. Walk there now.`,
    timestamp: Date.now(),
  });

  // Tell provider: person is coming
  io.to(`haven:${haven_id}`).emit("sos_incoming", {
    sos_id,
    message: "Someone is walking to you. Stay visible. Do NOT call them.",
    timestamp: Date.now(),
  });

  res.json({ ok: true });
});

app.post("/internal/location-update", (req, res) => {
  const { sos_id, lat, lon } = req.body;
  io.to(`sos:${sos_id}`).emit("location_update", { lat, lon, timestamp: Date.now() });
  res.json({ ok: true });
});

app.post("/internal/user-arrived", (req, res) => {
  const { sos_id, haven_id } = req.body;

  io.to(`sos:${sos_id}`).emit("user_safe", {
    sos_id,
    message: "They have arrived safely.",
    timestamp: Date.now(),
  });
  io.to(`haven:${haven_id}`).emit("user_safe", {
    sos_id,
    message: "The person arrived. You can now stand down. Thank you.",
    timestamp: Date.now(),
  });

  console.log(`[SAFE] SOS #${sos_id} resolved at Haven #${haven_id}`);
  res.json({ ok: true });
});

app.get("/health", (req, res) => {
  res.json({ status: "ok", connected: connectedClients.size });
});

// All escalation rounds exhausted — no haven responded
// Tell the victim's screen to stop spinning and show 112 fallback
app.post("/internal/no-haven-found", (req, res) => {
  const { sos_id, rounds_tried } = req.body;
  console.log(`[No Haven] SOS #${sos_id} — all ${rounds_tried} rounds exhausted`);
  io.to(`sos:${sos_id}`).emit("no_haven_found", {
    sos_id,
    rounds_tried,
    message: "No helpers responded. Please call 112.",
    timestamp: Date.now(),
  });
  res.json({ ok: true });
});

// ── New internal endpoints (Phase A2) ─────────────────────────────────

// Called by FastAPI when escalation moves to a new round
// Tells the victim's UI which round is running so they see correct status text
app.post("/internal/escalation-round", (req, res) => {
  const { sos_id, round, havens_tried } = req.body;
  console.log(`[Escalation] SOS #${sos_id} → round ${round} (${havens_tried} tried so far)`);

  io.to(`sos:${sos_id}`).emit("escalation_round", {
    sos_id,
    round,
    havens_tried,
    message: round === 1
      ? "Contacting nearest Haven..."
      : round === 2
        ? "Expanding search..."
        : "Urgent — contacting all nearby Havens",
  });

  res.json({ ok: true });
});

// Called by FastAPI when SOS is resolved — clean up the room
app.post("/internal/room-close", (req, res) => {
  const { sos_id } = req.body;

  // Give clients 60 seconds to see the safe confirmation before closing
  setTimeout(() => {
    io.to(`sos:${sos_id}`).emit("room_closed", {
      sos_id,
      message: "SOS resolved. Stay safe.",
    });
    // Disconnect all sockets from this room
    io.in(`sos:${sos_id}`).socketsLeave(`sos:${sos_id}`);
    console.log(`[Room] sos:${sos_id} closed and cleaned up`);
  }, 60000);

  res.json({ ok: true });
});

server.listen(PORT, () => {
  console.log(`[Realtime] Port ${PORT}`);
  // Start escalation worker AFTER server is up
  startEscalationWorker();
});
