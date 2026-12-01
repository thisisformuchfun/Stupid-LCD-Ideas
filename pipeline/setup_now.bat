@echo off
rem One-click setup: installs everything, registers the scheduled task, logs to setup_log.txt
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -Command "& .\setup_windows.ps1 -With3D *>&1 | Tee-Object -FilePath setup_log.txt; & .\register_tasks.ps1 *>&1 | Tee-Object -FilePath setup_log.txt -Append"
echo.
echo Setup finished. This window can be closed.
pause
