@echo off
rem Opens the site as it stands right now (out\site is rebuilt every 30 minutes while the pipeline runs).
cd /d "%~dp0"
".venv\Scripts\python.exe" serve_site.py
pause
