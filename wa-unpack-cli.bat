@echo off
REM WhatsApp Export Unpacker - CLI Launcher (Windows)
REM Usage:  wa-unpack-cli.bat "C:\path\to\WhatsApp Chat - X.zip"
REM Example: wa-unpack-cli.bat "C:\Users\mohdl\Downloads\chat.zip" --no-html --pdf

setlocal
set SCRIPT_DIR=%~dp0
set VENV_PYTHON=%SCRIPT_DIR%.venv\Scripts\python.exe

if not exist "%VENV_PYTHON%" (
    echo Error: Virtual environment not found at %SCRIPT_DIR%.venv
    echo Run install first to set up the environment.
    pause
    exit /b 1
)

if not exist "%SCRIPT_DIR%cli.py" (
    echo Error: cli.py not found at %SCRIPT_DIR%cli.py
    pause
    exit /b 1
)

if "%~1"=="" (
    echo Usage: wa-unpack-cli.bat "C:\path\to\chat.zip" [options]
    echo.
    echo Options:
    echo   --no-html             Skip HTML generation
    echo   --pdf                 Generate PDF (requires typst)
    echo   --transcribe-voice    Transcribe voice messages (requires OPENAI_API_KEY)
    echo   --transcribe-videos   Transcribe videos (requires OPENAI_API_KEY)
    echo   --anonymize STYLE     Anonymize participants (human^|generic^|codename)
    echo   --output PATH         Output directory
    exit /b 1
)

"%VENV_PYTHON%" "%SCRIPT_DIR%cli.py" %*

pause
