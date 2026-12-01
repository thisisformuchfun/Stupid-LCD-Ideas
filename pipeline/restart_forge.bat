@echo off
rem Restart the lcd-forge run so it picks up new code. Safe: every stage resumes where it stopped.
cd /d "%~dp0"
if not exist out mkdir out
set PID=
if exist out\run.lock set /p PID=<out\run.lock
if defined PID (
  tasklist /FI "PID eq %PID%" | find "%PID%" >nul
  if not errorlevel 1 (
    echo restart> out\restart.flag
    echo %date% %time% restart_forge: stopping pid %PID% >> out\tasks.log
    taskkill /PID %PID% /T /F
    echo Stopped. run_all.bat starts it again on the new code in a few seconds. Progress: out\forge.log
    timeout /t 8
    exit /b 0
  )
)
echo No run active. Starting the scheduled task.
if exist out\restart.flag del out\restart.flag
schtasks /Run /TN lcd-forge
timeout /t 8
