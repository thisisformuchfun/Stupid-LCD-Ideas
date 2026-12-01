@echo off
rem LCDs On Everything on YouTube (Meatbag Labs): starts OBS streaming the broadcast view of the live dashboard.
rem First run: adds an "LCDs On Everything" profile and scene to OBS and opens OBS so you can paste your stream key.
rem The key stays in OBS. Details: README.txt, STREAMING TO YOUTUBE.
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Run setup_now.bat first.
  if not "%1"=="--auto" pause
  exit /b 1
)
if "%1"=="--auto" (
  ".venv\Scripts\python.exe" run.py broadcast --bc auto
  exit /b 0
)
".venv\Scripts\python.exe" run.py broadcast --bc start
echo.
pause
