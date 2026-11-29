@echo off
setlocal
cd /d "%~dp0" || exit /b 1
set "VENV_PY=.venv\Scripts\python.exe"

if exist "%VENV_PY%" goto dependencies
python --version >nul 2>&1
if errorlevel 1 (
    py -3 -m venv .venv
) else (
    python -m venv .venv
)
if errorlevel 1 goto failed

:dependencies
"%VENV_PY%" -c "import flask, dotenv" >nul 2>&1
if errorlevel 1 (
    "%VENV_PY%" -m pip install -r requirements.txt
    if errorlevel 1 goto failed
)

"%VENV_PY%" -c "import socket, sys; s = socket.socket(); s.settimeout(1); sys.exit(int(s.connect_ex(('127.0.0.1', 5107)) == 0))"
if errorlevel 1 (
    echo Port 5107 is already in use. If Night Archive is running, open http://127.0.0.1:5107/ in your browser.
    pause
    exit /b 1
)
echo Open http://127.0.0.1:5107/ when Flask says Running. Press Ctrl+C to stop.
"%VENV_PY%" -m flask --app app:create_app run --host 127.0.0.1 --port 5107 --no-reload --no-debugger
if errorlevel 1 goto failed
exit /b 0

:failed
echo Startup failed. Check the error above and the Windows instructions in README.md.
pause
exit /b 1
