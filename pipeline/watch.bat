@echo off
rem LCDs On Everything live view (Meatbag Labs): starts the dashboard server if it is not running and opens it full screen.
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Run setup_now.bat first.
  pause
  exit /b 1
)
start "LCDs On Everything live" /min ".venv\Scripts\python.exe" run.py dash --open
