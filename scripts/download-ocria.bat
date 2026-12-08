@echo off
setlocal
cd /d "%~dp0.."
py -3.11 -c "import sys; raise SystemExit(0 if sys.version_info[:2] == (3, 11) else 1)" >nul 2>&1
if errorlevel 1 (
  echo Python 3.11 was not found.
  exit /b 1
)
py -3.11 -m pip install --disable-pip-version-check "liteparse==2.22.0"
if errorlevel 1 exit /b 1
set LITEPARSE_MODEL_DIR=%CD%\models
echo Downloading OCRia-nano into models\
py -3.11 -c "from liteparse import models; print(models.pull('ocria-nano'))"
if errorlevel 1 exit /b 1
echo Models are in models\ocria-nano
exit /b 0
