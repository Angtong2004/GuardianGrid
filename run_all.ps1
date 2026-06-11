# run_all.ps1
# ──────────────────────────────────────────────────────────────────────
#  GuardianGrid — Local Developer Stack Launcher
# ──────────────────────────────────────────────────────────────────────
#  This script starts all components of the GuardianGrid application
#  in separate PowerShell windows so you can see their individual logs.
# ──────────────────────────────────────────────────────────────────────

Write-Host "Starting GuardianGrid local services..." -ForegroundColor Green

# 1. Start Mock Redis Server
Write-Host "[1/4] Starting Mock Redis Server on port 6379..." -ForegroundColor Gray
Start-Process powershell -ArgumentList "-NoExit", "-Command", "cd backend; .venv\Scripts\python redis_mock.py" -WindowStyle Normal

# Wait for mock Redis to initialize
Start-Sleep -Seconds 2

# 2. Start FastAPI Backend
Write-Host "[2/4] Starting FastAPI Backend on port 8000..." -ForegroundColor Gray
Start-Process powershell -ArgumentList "-NoExit", "-Command", "cd backend; .venv\Scripts\uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload" -WindowStyle Normal

# 3. Start Node.js Realtime Service
Write-Host "[3/4] Starting Node.js Realtime Service on port 3001..." -ForegroundColor Gray
Start-Process powershell -ArgumentList "-NoExit", "-Command", "cd realtime; npm start" -WindowStyle Normal

# 4. Start Vite Frontend PWA
Write-Host "[4/4] Starting Vite Frontend PWA on port 5173..." -ForegroundColor Gray
Start-Process powershell -ArgumentList "-NoExit", "-Command", "cd frontend; npm run dev" -WindowStyle Normal

Write-Host ""
Write-Host "==================================================" -ForegroundColor Green
Write-Host "  All services started successfully!" -ForegroundColor Green
Write-Host "==================================================" -ForegroundColor Green
Write-Host "  Vite Frontend:        http://localhost:5173" -ForegroundColor Cyan
Write-Host "  FastAPI Backend:     http://localhost:8000" -ForegroundColor Cyan
Write-Host "  API Swagger Docs:     http://localhost:8000/docs" -ForegroundColor Cyan
Write-Host "  Realtime Service:     http://localhost:3001" -ForegroundColor Cyan
Write-Host "==================================================" -ForegroundColor Green
Write-Host "  Note: To stop the services, simply close the spawned terminal windows." -ForegroundColor Yellow
