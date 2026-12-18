@echo off
setlocal
cd /d "%~dp0.."

set "PY_CMD=py -3"
py -3.11 -V >nul 2>&1
if not errorlevel 1 set "PY_CMD=py -3.11"

echo Using %PY_CMD% to install rm-serial-monitor (editable, with GUI extras)...
%PY_CMD% -m pip install -e ".[gui]"
if errorlevel 1 (
    echo.
    echo Installation failed. Ensure Python 3.11 is available for PyQt5/PyQtWebEngine wheels,
    echo or install core-only with: %PY_CMD% -m pip install -e .
    pause
    exit /b 1
)
echo Installation succeeded.
