@echo off
rem lcd-forge: run every stage. Close the window to stop; run again to resume.
rem The scheduled task calls this with --unattended (no pause at the end, exits when you start using the PC outside 6pm-9am).
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Run setup_now.bat first.
  if not "%1"=="--unattended" pause
  exit /b 1
)
if not exist out mkdir out
echo %date% %time% run_all start %* >> out\tasks.log
rem finish setup first if it is incomplete (downloads only; at most once every 4 hours)
powershell -NoProfile -ExecutionPolicy Bypass -File ensure_setup.ps1 >> out\tasks.log 2>&1
if "%1"=="--unattended" (
  ".venv\Scripts\python.exe" run.py gate >> out\tasks.log 2>&1
  if errorlevel 1 (
    echo %date% %time% run_all skipped: schedule >> out\tasks.log
    exit /b 0
  )
)
rem keep packages current (fast when nothing changed)
".venv\Scripts\python.exe" -m pip install -q -r requirements.txt >> out\tasks.log 2>&1
rem start Ollama if it is not answering
powershell -NoProfile -Command "try{Invoke-RestMethod http://127.0.0.1:11434/api/tags -TimeoutSec 3|Out-Null}catch{Start-Process ollama -ArgumentList serve -WindowStyle Hidden;Start-Sleep 6}"
rem start ComfyUI in the background if it is installed and not running (3D stage)
if exist ".venv-comfy\Scripts\comfy.exe" (
  powershell -NoProfile -Command "try{Invoke-RestMethod http://127.0.0.1:8188/system_stats -TimeoutSec 3|Out-Null}catch{Start-Process '.venv-comfy\Scripts\comfy.exe' -ArgumentList '--skip-prompt','--workspace','%~dp0ComfyUI','launch','--background' -WindowStyle Hidden}"
)
set PYTHONUNBUFFERED=1
".venv\Scripts\python.exe" run.py all %*
rem out\restart.flag (made by restart_forge.bat, or by Claude after a code update) stops the run; start over on the new code
if exist out\restart.flag (
  del out\restart.flag
  echo %date% %time% run_all restart on new code >> out\tasks.log
  call "%~f0" %*
  exit /b 0
)
rem out\crash.flag (written by run.py when it dies on an error, at most 5 times an hour) starts it again after a minute
if exist out\crash.flag (
  del out\crash.flag
  echo %date% %time% run_all restart after a crash, see out\forge.log >> out\tasks.log
  powershell -NoProfile -Command "Start-Sleep -Seconds 60"
  call "%~f0" %*
  exit /b 0
)
".venv\Scripts\python.exe" run.py status >> out\tasks.log 2>&1
rem after a setup finished by a scheduled run: refresh the task settings (done last, so it cannot cut a run short)
if exist out\reregister.txt (
  powershell -NoProfile -ExecutionPolicy Bypass -File register_tasks.ps1 >> out\tasks.log 2>&1
  del out\reregister.txt
)
echo %date% %time% run_all end >> out\tasks.log
if not "%1"=="--unattended" (
  echo.
  echo Stopped or finished. Run again any time to continue. The site is in out\site.
  pause
)
