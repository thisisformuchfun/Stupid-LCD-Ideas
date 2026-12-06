@echo off
rem Lets phones and laptops on your home Wi-Fi open the LCDs On Everything live view (port 8765, home network only).
rem Asks for admin once to add one Windows firewall rule. Run again any time; it replaces its own rule.
cd /d "%~dp0"
net session >nul 2>&1
if errorlevel 1 (
  powershell -NoProfile -Command "Start-Process -FilePath '%~f0' -Verb RunAs"
  exit /b
)
netsh advfirewall firewall delete rule name="LCDs On Everything live" >nul 2>&1
netsh advfirewall firewall add rule name="LCDs On Everything live" dir=in action=allow protocol=TCP localport=8765 remoteip=localsubnet profile=private
echo.
echo Firewall rule added. On your phone (same Wi-Fi) open:
powershell -NoProfile -Command "try{(Get-Content out\dash.json -Raw | ConvertFrom-Json).phone}catch{'start the dashboard first (watch.bat)'}"
echo.
pause
