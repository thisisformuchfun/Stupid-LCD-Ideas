@echo off
rem Restart the lcd-forge run so it picks up new code. Safe: waits for a clean watchdog exit before force-killing.
cd /d "%~dp0"
if not exist out mkdir out
set PID=
if exist out\run.lock set /p PID=<out\run.lock
if defined PID (
  tasklist /FI "PID eq %PID%" /FI "IMAGENAME eq python.exe" /NH | find "%PID%" >nul
  if not errorlevel 1 (
    echo restart> out\restart.flag
    echo %date% %time% restart_forge: requesting clean restart of pid %PID% >> out\tasks.log
    echo Waiting up to 40s for pid %PID% to finish cleanup cleanly...
    powershell -NoProfile -Command "for($i=0;$i -lt 40;$i++){ $p=Get-Process -Id %PID% -ErrorAction SilentlyContinue; if(-not $p -or $p.ProcessName -notlike 'python*'){ exit 0 }; Start-Sleep -Seconds 1 }; exit 1"
    if errorlevel 1 (
      echo %date% %time% restart_forge: force-stopping pid %PID% >> out\tasks.log
      taskkill /PID %PID% /T /F
    )
    echo Restarted. run_all.bat starts it again on the new code in a few seconds. Progress: out\forge.log
    timeout /t 8
    exit /b 0
  )
)
echo No run active. Starting the scheduled task.
if exist out\restart.flag del out\restart.flag
schtasks /Run /TN lcd-forge
timeout /t 8
