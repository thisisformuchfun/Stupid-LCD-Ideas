@echo off
rem LCDs On Everything on YouTube: stops the stream by closing OBS.
cd /d "%~dp0"
".venv\Scripts\python.exe" run.py broadcast --bc stop
timeout /t 6
