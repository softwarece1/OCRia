@echo off
setlocal
powershell -NoProfile -Command ^
  "$stopped = $false; " ^
  "$ids = Get-NetTCPConnection -LocalPort 8080 -State Listen -ErrorAction SilentlyContinue | Select-Object -ExpandProperty OwningProcess -Unique; " ^
  "foreach ($procId in $ids) { " ^
  "  $cmd = (Get-CimInstance Win32_Process -Filter \"ProcessId=$procId\").CommandLine; " ^
  "  if ($cmd -like '*uvicorn*app.main*') { " ^
  "    taskkill /F /T /PID $procId | Out-Null; " ^
  "    Write-Output \"Stopped extractor (PID $procId).\"; " ^
  "    $stopped = $true " ^
  "  } " ^
  "} " ^
  "if (-not $stopped) { Write-Output 'The extractor is not running.' }"
exit /b 0
