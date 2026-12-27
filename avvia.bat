@echo off
title Octavia AI
cd /d "%~dp0"
echo ===================================================
echo             AVVIO OCTAVIA AI
echo ===================================================
if exist ".venv\Scripts\python.exe" (
    .venv\Scripts\python.exe main.py
) else (
    py main.py
)
if %ERRORLEVEL% NEQ 0 (
    echo.
    echo Si e verificato un errore durante l'esecuzione di Octavia.
    pause
)
