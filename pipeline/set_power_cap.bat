@echo off
rem LCDs On Everything: let the run cap the GPU power only while it is working (one admin prompt, once).
rem   set_power_cap.bat       install the power guard (the cap comes from thermal.power_cap_w in config.yaml, 320 W by default)
rem   set_power_cap.bat off   remove it and put the card back to its default
net session >nul 2>&1
if errorlevel 1 (
  if "%~1"=="" (powershell -NoProfile -Command "Start-Process -FilePath '%~f0' -Verb RunAs") else (powershell -NoProfile -Command "Start-Process -FilePath '%~f0' -ArgumentList '%~1' -Verb RunAs")
  exit /b
)
if /I "%~1"=="off" (
  powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0setup_power_guard.ps1" -Remove
) else (
  powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0setup_power_guard.ps1"
)
pause
