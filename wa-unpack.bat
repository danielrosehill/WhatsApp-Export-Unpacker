@echo off
REM WhatsApp Export Unpacker - Web UI Launcher (Windows)
REM Double-click this file, or run it from PowerShell/CMD.

setlocal
set SCRIPT_DIR=%~dp0
set VENV_PYTHON=%SCRIPT_DIR%.venv\Scripts\python.exe

if not exist "%VENV_PYTHON%" (
    echo Error: Virtual environment not found at %SCRIPT_DIR%.venv
    echo Run install first to set up the environment.
    pause
    exit /b 1
)

if not exist "%SCRIPT_DIR%app.py" (
    echo Error: app.py not found at %SCRIPT_DIR%app.py
    pause
    exit /b 1
)

echo ==================================================
echo   WhatsApp Export Unpacker - Web UI
echo ==================================================
echo   Open http://127.0.0.1:5000 in your browser
echo   Press Ctrl+C to stop the server
echo.

"%VENV_PYTHON%" "%SCRIPT_DIR%app.py"

pause
