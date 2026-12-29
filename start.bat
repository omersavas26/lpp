@echo off
REM Language Practice Partner (LPP) - Windows launcher. Double-click to run, then open the printed URL in your browser.
cd /d "%~dp0"
REM The venv lives outside the project folder: espeak (used by the Piper/Kokoro voices) can't load from paths with
REM non-ASCII characters (e.g. OneDrive\Masaustu with u-umlaut), and OneDrive shouldn't sync ~500 MB of packages.
set "VENV=%LOCALAPPDATA%\LPP\venv"
where py >nul 2>nul && (set PY=py -3) || (set PY=python)
if not exist "%VENV%\Scripts\python.exe" (
  echo Creating virtual environment in %VENV% ...
  %PY% -m venv "%VENV%" || (echo Python 3.11 - 3.14 is required: https://www.python.org/downloads/ & pause & exit /b 1)
)
REM Use the venv's python directly: activate.bat hardcodes paths.
set "PY=%VENV%\Scripts\python.exe"
REM (Re)install when requirements.txt changed since the last install.
fc /b requirements.txt "%VENV%\.deps-ok" >nul 2>nul || (
  echo Installing dependencies - takes a few minutes the first time...
  "%PY%" -m pip install --upgrade pip >nul
  "%PY%" -m pip install -r requirements.txt || (pause & exit /b 1)
  copy /y requirements.txt "%VENV%\.deps-ok" >nul
)
"%PY%" -m server
if errorlevel 1 pause
