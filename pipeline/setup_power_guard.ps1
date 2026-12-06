# One-time setup (run elevated by set_power_cap.bat): registers the two tasks the pipeline uses to cap the GPU only
# while it works. Both run with highest privileges as you, hidden, and the pipeline can start them without a prompt.
param([switch]$Remove)
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$guard = "LCDs On Everything power guard"; $off = "LCDs On Everything power cap off"; $old = "LCDs On Everything power cap"
$smi = Join-Path $env:SystemRoot "System32\nvidia-smi.exe"; if (-not (Test-Path $smi)) { $smi = "nvidia-smi" }
$def = [int][double]((& $smi --query-gpu=power.default_limit --format=csv,noheader,nounits | Select-Object -First 1).Trim())
Unregister-ScheduledTask -TaskName $old -Confirm:$false -ErrorAction SilentlyContinue      # the old always-on logon cap
if ($Remove) {
    Unregister-ScheduledTask -TaskName $guard -Confirm:$false -ErrorAction SilentlyContinue
    Unregister-ScheduledTask -TaskName $off -Confirm:$false -ErrorAction SilentlyContinue
    & $smi -pl $def | Out-Null
    Write-Host "Removed. GPU power limit is back to the default ($def W)."
    exit
}
$user = [Security.Principal.WindowsIdentity]::GetCurrent().Name
$p = New-ScheduledTaskPrincipal -UserId $user -LogonType S4U -RunLevel Highest
$s = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -ExecutionTimeLimit (New-TimeSpan -Seconds 0) -MultipleInstances IgnoreNew
$ps = Join-Path $env:SystemRoot "System32\WindowsPowerShell\v1.0\powershell.exe"
$f = Join-Path $root "power_guard.ps1"
$a1 = New-ScheduledTaskAction -Execute $ps -Argument ("-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File `"" + $f + "`"")
$a2 = New-ScheduledTaskAction -Execute $ps -Argument ("-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File `"" + $f + "`" -Off")
Register-ScheduledTask -TaskName $guard -Action $a1 -Principal $p -Settings $s -Force | Out-Null
Register-ScheduledTask -TaskName $off -Action $a2 -Principal $p -Settings $s -Force | Out-Null
& $smi -pl $def | Out-Null
$cap = 320
$cfg = Get-Content (Join-Path $root "config.yaml") -Raw
if ($cfg -match "(?m)^\s*power_cap_w:\s*(\d+)") { $cap = [int]$Matches[1] }
Write-Host ""
Write-Host "Power guard installed. From now on the GPU is capped at $cap W only while a run is working,"
Write-Host "and goes back to the default ($def W) within seconds when the run pauses, restarts or crashes."
Write-Host "Change the cap: thermal.power_cap_w in config.yaml. Remove all of it: set_power_cap.bat off"
