@echo off
setlocal
cd /d "%~dp0.."

py -3.11 -c "import sys; raise SystemExit(0 if sys.version_info[:2] == (3, 11) else 1)" >nul 2>&1
if errorlevel 1 (
  echo Python 3.11 was not found.
  echo Install offline\python-3.11.9-amd64.exe, including pip and the py launcher, then run this again.
  exit /b 1
)

if not exist wheels\*.whl (
  echo The wheels folder is missing or empty.
  echo Copy the full project folder, including wheels, onto this PC.
  exit /b 1
)

if not exist .venv (
  py -3.11 -m venv .venv
  if errorlevel 1 exit /b 1
)

.venv\Scripts\python -c "import sys; raise SystemExit(0 if sys.version_info[:2] == (3, 11) else 1)"
if errorlevel 1 (
  echo The existing .venv is not Python 3.11. Delete the .venv folder and run this again.
  exit /b 1
)

set PIP_DISABLE_PIP_VERSION_CHECK=1
.venv\Scripts\python -m pip install --no-index --find-links=wheels -r requirements.txt
if errorlevel 1 exit /b 1

call "%~dp0start.bat"
