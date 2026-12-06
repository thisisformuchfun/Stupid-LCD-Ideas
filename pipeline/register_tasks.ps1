# Registers one Windows scheduled task, "lcd-forge", for the current user. Triggers:
#   once at 3:05 AM on 2026-11-28 (first run), every day at 6:00 PM, and whenever the PC goes idle.
# run.py decides how long to keep going: always between 6 PM and 9 AM, otherwise only while nobody is using the PC
# (it exits within about a minute of mouse/keyboard input outside the night window, and unloads the GPU models).
# Remove with:  Unregister-ScheduledTask -TaskName "lcd-forge" -Confirm:$false
$dir = $PSScriptRoot
$bat = Join-Path $dir "run_all.bat"
$act = New-ScheduledTaskAction -Execute "cmd.exe" -Argument "/c `"`"$bat`" --unattended`"" -WorkingDirectory $dir
$trig = @(
  (New-ScheduledTaskTrigger -Once -At ([datetime]"2026-11-28T03:05:00")),
  (New-ScheduledTaskTrigger -Daily -At ([datetime]"2026-11-28T18:00:00"))
)
try {
  $cls = Get-CimClass -Namespace Root/Microsoft/Windows/TaskScheduler -ClassName MSFT_TaskIdleTrigger
  $trig += New-CimInstance -CimClass $cls -ClientOnly
} catch { Write-Host "Idle trigger not available: $_" -ForegroundColor Yellow }
$set = New-ScheduledTaskSettingsSet -WakeToRun -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
        -MultipleInstances IgnoreNew -DontStopOnIdleEnd -ExecutionTimeLimit (New-TimeSpan -Seconds 0)
$p = New-ScheduledTaskPrincipal -UserId "$env:USERDOMAIN\$env:USERNAME" -LogonType Interactive -RunLevel Limited
Register-ScheduledTask -TaskName "lcd-forge" -Action $act -Trigger $trig -Settings $set -Principal $p `
  -Description "lcd-forge: Add an LCD pipeline (ideas, renders, QA, clips, CAD, 3D). Resumes where it stopped." -Force | Out-Null
Get-ScheduledTask -TaskName "lcd-forge" | Select-Object TaskName, State | Format-Table
(Get-ScheduledTask -TaskName "lcd-forge").Triggers | Select-Object @{n="Trigger";e={$_.CimClass.CimClassName}}, StartBoundary | Format-Table
Write-Host "Scheduled task 'lcd-forge' registered. Logs: $dir\out\forge.log" -ForegroundColor Green
