@echo off
rem Start Bublina. Double-click, or run "start.bat --http" etc. (arguments go to run.py).
setlocal
cd /d "%~dp0"

rem 1. Python: portable python\ folder, else .venv, else a new .venv,
rem    else (no Python on this PC) download a portable Python into python\
if exist "python\python.exe" goto :portable
if exist ".venv\Scripts\python.exe" goto :venv
echo Creating virtual environment in .venv ...
where py >nul 2>nul && (py -3 -m venv .venv >nul 2>nul) || (python -m venv .venv >nul 2>nul)
if exist ".venv\Scripts\python.exe" goto :venv
if exist ".venv" rmdir /s /q ".venv"
echo Python is not installed. Setting up a portable Python in the python folder instead.
echo (Nothing is installed on this PC. You can also install Python 3.10 or newer from https://www.python.org)
call scripts\setup-portable.bat --no-pause || goto :fail

:portable
set "PY=python\python.exe"
set "STAMP=python\requirements.installed"
goto :deps

:venv
set "PY=.venv\Scripts\python.exe"
set "STAMP=.venv\requirements.installed"

:deps
rem 2. Dependencies: install on first run and whenever requirements.txt changes
fc /b requirements.txt "%STAMP%" >nul 2>nul
if errorlevel 1 (
    echo Installing dependencies ...
    "%PY%" -m pip install --disable-pip-version-check --no-warn-script-location -q -r requirements.txt || goto :fail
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
