@echo off
setlocal
cd /d "%~dp0.."

set "PY_CMD=py -3"
py -3.11 -V >nul 2>&1
if not errorlevel 1 set "PY_CMD=py -3.11"

echo === Python unit and integration tests (%PY_CMD%) ===
%PY_CMD% -m unittest discover -s tests -v
if errorlevel 1 exit /b 1

where node >nul 2>&1
if not errorlevel 1 (
    echo.
    echo === Frontend Node tests ===
    node tests\integration\test_web_frontend.cjs
    if errorlevel 1 exit /b 1
)

echo.
echo All automated checks passed.
