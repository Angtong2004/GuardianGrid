# GuardianGrid MVP

Personal safety PWA for Northeast India.

## Quick Start (3 commands)

```bash
# 1. Clone and enter the project
cd guardiangrid

# 2. Start the entire backend stack
docker-compose up --build

# 3. In a new terminal — start the React frontend
cd frontend
npm install
npm run dev
```

Open http://localhost:5173

In development mode, OTPs are printed to the **backend container logs** — no SMS needed.

---

## Project Structure

```
guardiangrid/
├── frontend/          React + Vite PWA
├── backend/           Python FastAPI
├── realtime/          Node.js + Socket.io
├── infra/             Nginx config
└── docker-compose.yml All services
```

## Services (when Docker is running)

| Service   | URL                        |
|-----------|----------------------------|
| Frontend  | http://localhost:5173 (dev)|
| Backend   | http://localhost:8000      |
| API Docs  | http://localhost:8000/docs |
| Realtime  | http://localhost:3001      |
| Nginx     | http://localhost:80        |

## Development Tips

- **OTP in dev**: Check `docker-compose logs backend` for the printed OTP
- **API docs**: http://localhost:8000/docs (Swagger UI, auto-generated)
- **Reset DB**: `docker-compose down -v` (deletes volumes)
- **Backend hot-reload**: Uvicorn reloads on file save automatically

## MVP Scope

✅ Phone OTP auth  
✅ Emergency contacts (max 5)  
✅ SOS trigger with GPS  
✅ SMS to all contacts  
✅ Nearest Safe Havens  
✅ Live location via Socket.io  
✅ Offline haven cache  

## Phase Roadmap

- Phase 1 ✅ — Project setup
- Phase 2 ✅ — Authentication
- Phase 3 ✅ — Emergency contacts
- Phase 4 ✅ — SOS core
- Phase 5 ✅ — Safe Haven system
- Phase 6 ✅ — Realtime system
- Phase 7 — Offline PWA (next)
