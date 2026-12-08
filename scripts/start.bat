@echo off
setlocal
cd /d "%~dp0.."

if not exist .venv\Scripts\python.exe (
  echo The app is not set up yet. Run scripts\run.bat once.
  exit /b 1
)

set LITEPARSE_MODEL_DIR=%CD%\models
echo Starting on http://localhost:8080
echo Other computers on the intranet can use http://^<this-pc^>:8080
echo Close this window or run scripts\stop.bat to stop.
.venv\Scripts\python -m uvicorn app.main:app --host 0.0.0.0 --port 8080
