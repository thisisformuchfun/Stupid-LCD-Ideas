# LCDs On Everything power guard (Meatbag Labs).
# Runs with admin rights as a scheduled task that the pipeline starts (no prompt): caps the GPU power while a run is
# working, and puts the card back to its default as soon as the run stops, whether it paused, restarted or crashed.
#   power_guard.ps1        cap now; watch out\run.lock every 3 s; reset when the run is gone for 20 s or out\power_guard.stop appears
#   power_guard.ps1 -Off   reset to the default now
param([switch]$Off)
$ErrorActionPreference = "SilentlyContinue"
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$out = Join-Path $root "out"
$log = Join-Path $out "power_guard.log"
function Log($m) { Add-Content -Path $log -Value ("{0} {1}" -f (Get-Date -Format "yyyy-MM-dd HH:mm:ss"), $m) }
$smi = Join-Path $env:SystemRoot "System32\nvidia-smi.exe"
if (-not (Test-Path $smi)) { $smi = "nvidia-smi" }
$def = [int][double]((& $smi --query-gpu=power.default_limit --format=csv,noheader,nounits | Select-Object -First 1).Trim())
$cap = 320
$cfg = Get-Content (Join-Path $root "config.yaml") -Raw
if ($cfg -match "(?m)^\s*power_cap_w:\s*(\d+)") { $cap = [int]$Matches[1] }
function SetLimit($w, $why) {
    & $smi -pl $w | Out-Null
    if ($LASTEXITCODE -ne 0) {
        Log "power limit $w W FAILED (rc=$LASTEXITCODE, $why)"
        return $false
    }
    Log "power limit $w W ($why)"
    $j = '{"limit":' + $w + ',"cap":' + $cap + ',"default":' + $def + ',"state":"' + $why + '","t":"' + (Get-Date -Format o) + '"}'
    $dst = Join-Path $out "power_guard.json"
    $tmp = "$dst.$PID.tmp"
    Set-Content -Path $tmp -Value $j -Encoding Ascii
    Move-Item -Path $tmp -Destination $dst -Force
    return $true
}
function RunAlive {
    $lock = Join-Path $out "run.lock"
    if (-not (Test-Path $lock)) { return $false }
    $p = 0
    if (-not [int]::TryParse(((Get-Content $lock -TotalCount 1) + "").Trim(), [ref]$p)) { return $false }
    $proc = Get-Process -Id $p -ErrorAction SilentlyContinue
    if (-not $proc) { return $false }
    return ($proc.ProcessName -like "python*")
}
if ($Off -or $def -le 0) {
    if ($def -gt 0) {
        if ($Off -and (RunAlive) -and -not (Test-Path (Join-Path $out "power_guard.stop"))) {
            Log "skip off: a run is active"
            exit
        }
        SetLimit $def "off" | Out-Null
    }
    exit
}
if ($cap -le 0 -or $cap -ge $def) { SetLimit $def "no cap configured"; exit }
if (-not (RunAlive)) { SetLimit $def "no run"; exit }
$stop = Join-Path $out "power_guard.stop"
if (Test-Path $stop) { Remove-Item $stop }
SetLimit $cap "run working"
$gone = $null
$n = 0
while ($true) {
    Start-Sleep -Seconds 3
    if (Test-Path $stop) { Remove-Item $stop; SetLimit $def "run stopped"; break }
    if (RunAlive) {
        $gone = $null
        $n++
        if ($n % 5 -eq 0) {
            # a restart can reset the card while this guard keeps running (one instance at a time): put the cap back
            $now = [int][double]((& $smi --query-gpu=power.limit --format=csv,noheader,nounits | Select-Object -First 1).Trim())
            if ($now -gt 0 -and [math]::Abs($now - $cap) -gt 2) { SetLimit $cap "run working" }
        }
        continue
    }
    if (-not $gone) { $gone = Get-Date }
    if (((Get-Date) - $gone).TotalSeconds -ge 20) { SetLimit $def "run gone"; break }
}
