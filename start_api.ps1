# Starts the dashboard API on http://127.0.0.1:8000 (read-only; never sends alerts)
$ErrorActionPreference = "Stop"
$workspace = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $workspace
$python = Join-Path $workspace ".venv\Scripts\python.exe"
if (-not (Test-Path $python)) { $python = "python" }
& $python -m uvicorn trading_bot.api.main:app --host 127.0.0.1 --port 8000
