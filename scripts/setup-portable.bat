@echo off
rem Put a portable Python into the python\ folder and install Bublina's requirements into it.
rem Nothing is installed on the computer: no installer, no admin rights, no registry, no PATH.
rem Delete the python\ folder and it is gone.
rem
rem start.bat runs this by itself when it finds no Python. You can also run it on any
rem Windows PC with internet and then copy the whole Bublina folder (with python\) to
rem a PC that has no internet access to python.org or PyPI.
rem
rem Another Python version: "set PYTHON_VERSION=3.14.2" before running this.
setlocal
cd /d "%~dp0.."

if not defined PYTHON_VERSION set "PYTHON_VERSION=3.13.9"
set "DIR=python"
set "PY=%DIR%\python.exe"
set "URL=https://www.python.org/ftp/python/%PYTHON_VERSION%/python-%PYTHON_VERSION%-embed-amd64.zip"
set "ZIP=%DIR%\python-embed.zip"

if exist "%PY%" goto :configure

rem 1. Download and unpack the "Windows embeddable package" from python.org
where curl >nul 2>nul || (
    echo curl.exe was not found. It comes with Windows 10 version 1803 and newer.
    goto :fail
)
if not exist "%DIR%" mkdir "%DIR%"
echo Downloading portable Python %PYTHON_VERSION% ...
curl -fL# --retry 3 -o "%ZIP%" "%URL%" || (
    echo.
    echo Download failed: %URL%
    echo Check the internet connection, or pick another version from https://www.python.org/ftp/python/
    echo and run "set PYTHON_VERSION=..." first.
    goto :cleanup_fail
)
tar -xf "%ZIP%" -C "%DIR%" 2>nul || powershell -NoProfile -Command "Expand-Archive -Force -LiteralPath '%ZIP%' -DestinationPath '%DIR%'"
del "%ZIP%" >nul 2>nul
if not exist "%PY%" (
    echo Could not unpack %ZIP%.
    goto :cleanup_fail
)

:configure
rem 2. The pythonXY._pth file decides where this Python looks for modules:
rem    its own zip, its folder, site-packages, the Bublina folder (..) for "app",
rem    and "import site" so that pip works.
set "PTH="
for %%f in ("%DIR%\python*._pth") do set "PTH=%%~ff" & set "STDLIB=%%~nf.zip"
if not defined PTH (
    echo No python*._pth file in %DIR%\. Delete the %DIR% folder and run this again.
    goto :fail
)
> "%PTH%" (
    echo %STDLIB%
    echo .
    echo Lib\site-packages
    echo ..
    echo import site
)

rem 3. pip
"%PY%" -m pip --version >nul 2>nul && goto :requirements
echo Installing pip ...
curl -fsSL --retry 3 -o "%DIR%\get-pip.py" https://bootstrap.pypa.io/get-pip.py || (
    echo Could not download https://bootstrap.pypa.io/get-pip.py
    goto :fail
)
"%PY%" "%DIR%\get-pip.py" --disable-pip-version-check --no-warn-script-location -q || goto :fail
del "%DIR%\get-pip.py" >nul 2>nul

:requirements
rem 4. Bublina's requirements (start.bat reinstalls them when requirements.txt changes)
echo Installing dependencies ...
"%PY%" -m pip install --disable-pip-version-check --no-warn-script-location -q -r requirements.txt || goto :fail
copy /y requirements.txt "%DIR%\requirements.installed" >nul

echo.
echo Portable Python is ready in %CD%\%DIR%
if /i not "%~1"=="--no-pause" pause
exit /b 0

:cleanup_fail
del "%ZIP%" >nul 2>nul
:fail
echo.
echo Portable Python setup failed.
if /i not "%~1"=="--no-pause" pause
exit /b 1
