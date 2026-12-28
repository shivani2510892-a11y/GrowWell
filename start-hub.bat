@echo off
rem Double-click to run a GrowWell hub on Windows. The first run needs internet to install.
cd /d "%~dp0"
where py >nul 2>nul && (set "PY=py -3") || (set "PY=python")
%PY% -c "import sys; sys.exit(sys.version_info < (3, 10))" 2>nul
if errorlevel 1 (
  echo GrowWell needs Python 3.10 or newer. Get it from https://www.python.org/downloads/
  echo During setup, tick "Add python.exe to PATH". Then run this file again.
  pause
  exit /b 1
)
if not exist .venv\ready (
  echo Installing GrowWell. This happens once and takes a minute or two.
  %PY% -m venv .venv || goto failed
  .venv\Scripts\python -m pip install --disable-pip-version-check -q -r server\requirements.txt || goto failed
  echo ok> .venv\ready
)
set "GROWWELL_DATA=%~dp0growwell-data"
start "" /b cmd /c "timeout /t 3 >nul & start http://localhost:8080"
cd server
..\.venv\Scripts\python -m growwell
pause
exit /b 0
:failed
echo Installation did not finish. Check the internet connection and run this file again.
pause
exit /b 1
