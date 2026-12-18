@echo off
setlocal
cd /d "%~dp0.."

set "PY_CMD=py -3"
py -3.11 -V >nul 2>&1
if not errorlevel 1 set "PY_CMD=py -3.11"

echo Starting RM Serial Monitor GUI (%PY_CMD%)...
%PY_CMD% -B -m serial_monitor %*
if errorlevel 1 pause
