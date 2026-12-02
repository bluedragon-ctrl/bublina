@echo off
rem Start Bublina. Double-click, or run "start.bat --http" etc. (arguments go to run.py).
setlocal
cd /d "%~dp0"

rem 1. Virtual environment
if not exist ".venv\Scripts\python.exe" (
    echo Creating virtual environment in .venv ...
    where py >nul 2>nul && (py -3 -m venv .venv) || (python -m venv .venv)
    if not exist ".venv\Scripts\python.exe" (
        echo.
        echo Could not create .venv. Install Python 3.10 or newer from https://www.python.org
        echo and tick "Add python.exe to PATH" during setup.
        goto :fail
    )
)
set "PY=.venv\Scripts\python.exe"

rem 2. Dependencies: install on first run and whenever requirements.txt changes
set "STAMP=.venv\requirements.installed"
fc /b requirements.txt "%STAMP%" >nul 2>nul
if errorlevel 1 (
    echo Installing dependencies ...
    "%PY%" -m pip install --disable-pip-version-check -q -r requirements.txt || goto :fail
    copy /y requirements.txt "%STAMP%" >nul
)

rem 3. Settings
if not exist ".env" (
    copy .env.example .env >nul
    echo.
    echo Created .env from .env.example. Fill in your API keys, then run start.bat again.
    start "" notepad .env
    goto :fail
)

rem 4. Run (HTTPS on :8443 if certs\cert.pem + key.pem exist, else http://localhost:8000)
"%PY%" run.py %*
if errorlevel 1 goto :fail
exit /b 0

:fail
echo.
pause
exit /b 1
