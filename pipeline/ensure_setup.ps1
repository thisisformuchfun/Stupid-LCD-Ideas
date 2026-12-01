# Scheduled runs call this first: if setup is incomplete (no setup_ok.txt, no CAD env or no ComfyUI), run
# setup_windows.ps1 -With3D (it skips what is already installed). run_all.bat re-registers the task after the run.
# Tries at most once every 4 hours, so a failing download does not loop.
Set-Location $PSScriptRoot
$ok = (Test-Path "setup_ok.txt") -and (Test-Path ".venv-cad\Scripts\python.exe") -and (Test-Path "ComfyUI\main.py")
if ($ok) { exit 0 }
New-Item -ItemType Directory -Force "out" | Out-Null
$t = "out\setup_try.txt"
if ((Test-Path $t) -and (((Get-Date) - (Get-Item $t).LastWriteTime).TotalHours -lt 4)) { exit 0 }
Set-Content $t (Get-Date -Format s)
Write-Host "Setup is incomplete; running setup_windows.ps1 -With3D (log: setup_log.txt)"
& .\setup_windows.ps1 -With3D *>&1 | Out-File -FilePath "setup_log.txt"
if (Test-Path "setup_ok.txt") { Set-Content "out\reregister.txt" "1"; Write-Host "setup complete" }
else { Write-Host "setup still incomplete; see setup_log.txt" }
exit 0
