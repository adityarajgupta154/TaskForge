param(
    [switch]$Docker
)

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $Root

if (-not (Test-Path ".env")) {
    Copy-Item ".env.example" ".env"
    Write-Host "Created .env from .env.example. Set LLM_API_KEY in .env for live LLM runs." -ForegroundColor Yellow
}

$dockerCmd = Get-Command docker -ErrorAction SilentlyContinue
$dockerRunning = $false
if ($dockerCmd) {
    try {
        docker info *> $null
        if ($LASTEXITCODE -eq 0) { $dockerRunning = $true }
    } catch { $dockerRunning = $false }
}

if ($Docker -or $dockerRunning) {
    Write-Host "Starting TaskForge with Docker Compose..." -ForegroundColor Cyan
    docker build -t taskforge-sandbox-py:3.11 -f sandbox/python.Dockerfile sandbox
    docker build -t taskforge-sandbox-node:20 -f sandbox/node.Dockerfile sandbox
    docker compose up --build -d
    Write-Host "TaskForge running: http://localhost:3000 (Backend: http://localhost:8000/docs)" -ForegroundColor Green
    Start-Process "http://localhost:3000"
    exit 0
}

Write-Host "Docker daemon not detected; starting local backend + frontend..." -ForegroundColor Yellow
if (-not (Test-Path "backend\.venv\Scripts\python.exe")) {
    Write-Error "backend\.venv not found. Create it and install backend\requirements.txt first."
    exit 1
}

Push-Location backend
.\.venv\Scripts\python.exe -m scripts.init_db
Pop-Location

Start-Process powershell -ArgumentList "-NoExit", "-Command", "cd '$Root\backend'; .\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000"
Start-Process powershell -ArgumentList "-NoExit", "-Command", "cd '$Root\frontend'; npm run dev -- --hostname 127.0.0.1 --port 3000"

Start-Sleep -Seconds 3
Write-Host "TaskForge local servers launching at http://127.0.0.1:3000" -ForegroundColor Green
Start-Process "http://127.0.0.1:3000"
