@echo off
setlocal
cd /d "%~dp0.."
py -3.11 -c "import sys; raise SystemExit(0 if sys.version_info[:3] == (3, 11, 9) else 1)"
if errorlevel 1 (
  echo This downloader expects Python 3.11.9. Check with: py -3.11 -V
  exit /b 1
)
if not exist wheels mkdir wheels
echo Downloading Windows wheels for Python 3.11.9 into wheels\
py -3.11 -m pip download --only-binary=:all: -r requirements.txt -d wheels
if errorlevel 1 exit /b 1
py -3.11 -m pip download --only-binary=:all: pip setuptools wheel -d wheels
if errorlevel 1 exit /b 1
echo Wheels are in wheels\
exit /b 0
