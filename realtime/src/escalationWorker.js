/**
 * escalationWorker.js
 *
 * WHAT THIS DOES:
 *   Subscribes to Redis keyspace expiry events.
 *   When an escalation:{sos_id} key expires (10s with no Haven ACK),
 *   it calls the FastAPI backend to fire the next escalation round.
 *
 * WHY IT LIVES HERE (Node.js, not Python):
 *   Redis pub/sub requires a dedicated blocking connection.
 *   Node.js event loop handles this naturally with zero extra threads.
 *   Python's async Redis would require a separate process.
 *
 * HOW IT CONNECTS:
 *   docker-compose.yml  → Redis runs with --notify-keyspace-events Ex
 *   escalation.py       → sets escalation:{sos_id} key with 10s TTL + state JSON
 *   THIS WORKER        → detects expiry → calls /internal/escalate-next
 *   FastAPI             → /internal/escalate-next calls escalate_next_round()
 *
 * KEY PATTERN:
 *   escalation:{sos_id}  — value is JSON state from escalation.py
 *
 * IMPORTANT — Two Redis connections required:
 *   Redis pub/sub uses a dedicated connection that cannot run other commands.
 *   We use `redisMain` for get/set and `redisSub` for subscribe only.
 */

const Redis = require("ioredis");
const axios = require("axios");

const BACKEND_URL = process.env.BACKEND_URL || "http://backend:8000";
const REDIS_URL   = process.env.REDIS_URL   || "redis://redis:6379";

// Two separate connections — pub/sub requires a dedicated one
const redisMain = new Redis(REDIS_URL);
const redisSub  = new Redis(REDIS_URL);

// Track in-flight escalations to prevent double-firing
const inFlightEscalations = new Set();

/**
 * Start the worker — call once on app startup.
 */
function startEscalationWorker() {
  // Subscribe to keyspace expiry events on DB 0
  // Redis publishes "__keyevent@0__:expired" when any key expires
  redisSub.subscribe("__keyevent@0__:expired", (err) => {
    if (err) {
      console.error("[EscalationWorker] Failed to subscribe:", err.message);
      return;
    }
    console.log("[EscalationWorker] Listening for escalation timeouts...");
  });

  redisSub.on("message", async (channel, expiredKey) => {
    // Handle Safe Walk expiry
    if (expiredKey.startsWith("safewalk:")) {
      const userId = expiredKey.split(":")[1];
      if (!userId || isNaN(parseInt(userId))) return;

      console.log(`[EscalationWorker] safewalk:${userId} expired — firing auto-SOS`);

      try {
        const stateJson = await redisMain.get(`safewalk_state:${userId}`);
        if (!stateJson) {
          console.log(`[EscalationWorker] No Safe Walk state for user #${userId}`);
          return;
        }
        const state = JSON.parse(stateJson);
        await axios.post(
          `${BACKEND_URL}/internal/safewalk-expired`,
          { user_id: parseInt(userId), state },
          { timeout: 8000, headers: { "X-Internal-Secret": process.env.INTERNAL_SECRET || "dev_internal_secret_replace_in_prod" } }
        );
        console.log(`[EscalationWorker] Safe Walk SOS fired for user #${userId}`);
      } catch (err) {
        console.error(`[EscalationWorker] Safe Walk fire failed for user #${userId}:`, err.message);
      }
      return;
    }

    // We only care about escalation keys
    if (!expiredKey.startsWith("escalation:")) return;

    const sosId = expiredKey.split(":")[1];
    if (!sosId || isNaN(parseInt(sosId))) return;

    const sosIdInt = parseInt(sosId);

    // Prevent double-firing if Redis delivers the event twice (rare but possible)
    if (inFlightEscalations.has(sosIdInt)) {
      console.log(`[EscalationWorker] SOS #${sosIdInt} already processing — skipping duplicate`);
      return;
    }

    inFlightEscalations.add(sosIdInt);
    console.log(`[EscalationWorker] escalation:${sosIdInt} expired — checking if ACK received`);

    try {
      // The key expired — but we need the state that was stored IN the key.
      // Problem: once expired, the value is gone from Redis.
      // Solution: escalation.py also stores a backup in escalation_state:{sos_id}
      //           with a longer TTL (60s) so we can read it after expiry.
      const stateJson = await redisMain.get(`escalation_state:${sosIdInt}`);

      if (!stateJson) {
        console.log(`[EscalationWorker] No state for SOS #${sosIdInt} — may already be resolved`);
        return;
      }

      const state = JSON.parse(stateJson);

      // Call FastAPI to fire next round
      // FastAPI will check if SOS is still active and if no ACK has been received
      const response = await axios.post(
        `${BACKEND_URL}/internal/escalate-next`,
        { sos_id: sosIdInt, state },
        { timeout: 8000, headers: { "X-Internal-Secret": process.env.INTERNAL_SECRET || "dev_internal_secret_replace_in_prod" } }
      );

      if (response.data.escalated) {
        console.log(`[EscalationWorker] SOS #${sosIdInt} → round ${response.data.round} fired`);
      } else {
        console.log(`[EscalationWorker] SOS #${sosIdInt} → ${response.data.reason} (no escalation needed)`);
      }

    } catch (err) {
      if (err.response) {
        console.error(`[EscalationWorker] Backend error for SOS #${sosIdInt}:`, err.response.data);
      } else {
        console.error(`[EscalationWorker] Network error for SOS #${sosIdInt}:`, err.message);
      }
    } finally {
      // Remove from in-flight after 2 seconds (allows re-entry for next round)
      setTimeout(() => inFlightEscalations.delete(sosIdInt), 2000);
    }
  });

  redisSub.on("error", (err) => {
    console.error("[EscalationWorker] Redis sub error:", err.message);
  });

  redisMain.on("error", (err) => {
    console.error("[EscalationWorker] Redis main error:", err.message);
  });
}

module.exports = { startEscalationWorker };
