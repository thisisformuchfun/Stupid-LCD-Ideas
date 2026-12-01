# lcd-forge setup for Windows 10/11 + NVIDIA RTX 4090.
# Run from the lcd-forge folder in PowerShell:
#   powershell -ExecutionPolicy Bypass -File .\setup_windows.ps1            (ideas + images + clips)
#   powershell -ExecutionPolicy Bypass -File .\setup_windows.ps1 -With3D    (also installs ComfyUI for the 3D stage)
#   add -Flux to also download FLUX.2 klein 4B
# Safe to run again; it skips what is already there.
param([switch]$With3D, [switch]$Flux)
$ErrorActionPreference = "Continue"
Set-Location $PSScriptRoot
$script:Fails = @()
function Say($m) { Write-Host "`n== $m" -ForegroundColor Green }
function Warn($m) { Write-Host $m -ForegroundColor Yellow }
function Have($c) { [bool](Get-Command $c -ErrorAction SilentlyContinue) }
function Run($exe) { & $exe @args; if ($LASTEXITCODE -ne 0) { Write-Host "FAILED: $exe $args (exit $LASTEXITCODE)" -ForegroundColor Red; exit 1 } }
function RefreshPath { $env:Path = [Environment]::GetEnvironmentVariable("Path","Machine") + ";" + [Environment]::GetEnvironmentVariable("Path","User") + ";$env:LOCALAPPDATA\Programs\Ollama" }
function WingetInstall($id) {
  if (-not (Have "winget")) { Write-Host "winget not found. Install 'App Installer' from the Microsoft Store, then rerun." -ForegroundColor Red; exit 1 }
  winget install -e --id $id --accept-package-agreements --accept-source-agreements --silent
  RefreshPath
}

Say "GPU"
if (-not (Have "nvidia-smi")) { Write-Host "nvidia-smi not found. Install the current NVIDIA driver first." -ForegroundColor Red; exit 1 }
nvidia-smi --query-gpu=name,driver_version,memory.total --format=csv,noheader
$drv = [int]((nvidia-smi --query-gpu=driver_version --format=csv,noheader | Select-Object -First 1).Split(".")[0])
if ($drv -lt 570) { Warn "Driver $drv is older than 570; the CUDA 12.8 torch build needs 570+. Update the NVIDIA driver." }

Say "Python 3.12"
$pyok = $false
if (Have "py") { $null = py -3.12 -c "print(1)" 2>$null; $pyok = ($LASTEXITCODE -eq 0) }
if (-not $pyok) { WingetInstall "Python.Python.3.12"; $null = py -3.12 -c "print(1)" 2>$null; $pyok = ($LASTEXITCODE -eq 0) }
if (-not $pyok) { Write-Host "Python 3.12 still not found. Open a new PowerShell window and run this script again." -ForegroundColor Red; exit 1 }
if (-not (Test-Path ".venv\Scripts\python.exe")) { Run py -3.12 -m venv .venv }
$P = (Resolve-Path ".venv\Scripts\python.exe").Path
Run $P -m pip install -U pip wheel

Say "PyTorch (CUDA 12.8) and packages"
Run $P -m pip install torch --index-url https://download.pytorch.org/whl/cu128
Run $P -m pip install -r requirements.txt
& $P -c "import torch;print('CUDA ok:',torch.cuda.is_available(),torch.cuda.get_device_name(0) if torch.cuda.is_available() else '')"

Say "Node.js (shrinks the 3D models; optional)"
if (-not (Have "npx")) { WingetInstall "OpenJS.NodeJS.LTS" }

Say "Ollama and the two local models"
if (-not (Have "ollama")) { WingetInstall "Ollama.Ollama" }
if (-not (Have "ollama")) { Write-Host "Ollama not found after install. Open a new PowerShell window and run this script again." -ForegroundColor Red; exit 1 }
function StartOllama { try { Invoke-RestMethod http://127.0.0.1:11434/api/tags -TimeoutSec 3 | Out-Null } catch { Start-Process ollama -ArgumentList "serve" -WindowStyle Hidden; Start-Sleep 8 } }
function UpdateOllama {
  Warn "Updating Ollama (the models need a newer version)"
  Get-Process -Name "ollama", "ollama app" -ErrorAction SilentlyContinue | Stop-Process -Force
  Start-Sleep 2
  $src = (Get-Command ollama).Source
  if ($src -match "scoop") { scoop update ollama }
  else {
    winget upgrade -e --id Ollama.Ollama --accept-package-agreements --accept-source-agreements --silent
    if ($LASTEXITCODE -ne 0) { winget install -e --id Ollama.Ollama --force --accept-package-agreements --accept-source-agreements --silent }
    if ($LASTEXITCODE -ne 0) {
      Warn "winget could not update Ollama; using the installer from ollama.com"
      $exe = Join-Path $env:TEMP "OllamaSetup.exe"
      try { Invoke-WebRequest https://ollama.com/download/OllamaSetup.exe -OutFile $exe -UseBasicParsing
            Start-Process $exe -ArgumentList "/VERYSILENT","/SUPPRESSMSGBOXES","/NORESTART" -Wait } catch { Warn "Ollama download failed: $_" }
    }
  }
  RefreshPath
  StartOllama
}
StartOllama
& ollama --version
$cfg = Get-Content config.yaml -Raw
$idea = ([regex]::Match($cfg, "idea_model:\s*(\S+)")).Groups[1].Value
$vlm = ([regex]::Match($cfg, "vlm_model:\s*(\S+)")).Groups[1].Value
# if Ollama cannot be updated, fall back to models older Ollama versions can run (config.yaml is edited to match)
$fallback = @{ $idea = "qwen3:32b"; $vlm = "qwen2.5vl:7b" }
foreach ($m in @($idea, $vlm)) {
  & ollama pull $m
  if ($LASTEXITCODE -ne 0) { UpdateOllama; & ollama --version; & ollama pull $m }
  if ($LASTEXITCODE -ne 0 -and $fallback[$m]) {
    $fb = $fallback[$m]
    Warn "FALLBACK: could not pull $m with this Ollama; using $fb instead"
    & ollama pull $fb
    if ($LASTEXITCODE -eq 0) {
      ((Get-Content config.yaml -Raw).Replace(": $m ", ": $fb ")) | Set-Content config.yaml -NoNewline -Encoding ascii
      Warn "config.yaml now uses $fb. To go back: update Ollama, put $m back in config.yaml, run setup_now.bat."
    }
  }
  if ($LASTEXITCODE -ne 0) { Write-Host "FAILED: ollama pull $m. Setup goes on; rerun setup_now.bat after updating Ollama." -ForegroundColor Red; $script:Fails += "ollama pull $m" }
}

Say "Image model weights (Z-Image-Turbo, about 20 GB)"
$HF = (Resolve-Path ".venv\Scripts\hf.exe").Path
Run $HF download Tongyi-MAI/Z-Image-Turbo
if ($Flux) { Run $HF download black-forest-labs/FLUX.2-klein-4B }

Say "CAD model environment (CADReasoner, Apache-2.0, own venv: it pins an older transformers)"
if (-not (Test-Path ".venv-cad\Scripts\python.exe")) { Run py -3.12 -m venv .venv-cad }
$PC = (Resolve-Path ".venv-cad\Scripts\python.exe").Path
Run $PC -m pip install -U pip wheel
Run $PC -m pip install torch torchvision --index-url https://download.pytorch.org/whl/cu128
Run $PC -m pip install -r requirements-cad.txt
Run (Resolve-Path ".venv-cad\Scripts\hf.exe").Path download kulibinai/cadreasoner
& $PC -c "import cadquery, pyvista, transformers; print('CAD env ok', cadquery.__version__, transformers.__version__)"
if ($LASTEXITCODE -ne 0) { $script:Fails += "CAD env import check" }

if ($With3D) {
  Say "ComfyUI for 3D (own venv, so it can pin its own torch)"
  if (-not (Test-Path ".venv-comfy\Scripts\python.exe")) { Run py -3.12 -m venv .venv-comfy }
  Run .\.venv-comfy\Scripts\python.exe -m pip install -U pip comfy-cli
  $C = (Resolve-Path ".venv-comfy\Scripts\comfy.exe").Path
  if (-not (Test-Path "ComfyUI\main.py")) { Run $C --skip-prompt --workspace "$PSScriptRoot\ComfyUI" install --nvidia }
  & $C --skip-prompt --workspace "$PSScriptRoot\ComfyUI" update all
  Say "3D models for the Pixal3D / TRELLIS.2 template (~12 GB)"
  & $P run.py setup3d
  if ($LASTEXITCODE -ne 0) { $script:Fails += "3D model download (run.py setup3d)" }
}

Say "Check"
& $P run.py doctor
if ($script:Fails.Count) { Write-Host "`nSETUP INCOMPLETE: $($script:Fails -join ', ')" -ForegroundColor Red; Remove-Item setup_ok.txt -ErrorAction SilentlyContinue }
elseif ($With3D) { Set-Content setup_ok.txt (Get-Date -Format s) }
Write-Host "`nSetup done. The scheduled task runs run_all.bat at 3:05 AM, 6 PM daily and when the PC is idle." -ForegroundColor Green
