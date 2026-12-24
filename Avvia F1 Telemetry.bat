@echo off
title F1 Telemetry Studio
cd /d "%~dp0"

set "VENV_PY=.venv\Scripts\python.exe"
if not exist "%VENV_PY%" (
    set "VENV_PY=%USERPROFILE%\.gemini\antigravity\scratch\f1-telemetry-env\.venv\Scripts\python.exe"
)

if exist "%VENV_PY%" (
    "%VENV_PY%" main.py < nul
) else (
    python main.py < nul
)

if errorlevel 1 (
    echo.
    echo [ERROR] Application exited with an error.
    pause
)
