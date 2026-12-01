#!/usr/bin/env bash
# lcd-forge setup for Linux or WSL2 (Ubuntu 22.04/24.04) with an NVIDIA RTX 4090.
#   bash setup_linux.sh            ideas + images
#   bash setup_linux.sh --3d       also ComfyUI for the 3D stage
#   bash setup_linux.sh --flux     also download FLUX.2 klein 4B
set -euo pipefail
cd "$(dirname "$0")"
WITH3D=0; FLUX=0
for a in "$@"; do case "$a" in --3d) WITH3D=1;; --flux) FLUX=1;; esac; done
say(){ printf '\n== %s\n' "$1"; }

say "GPU"
command -v nvidia-smi >/dev/null || { echo "nvidia-smi missing: install the NVIDIA driver (on WSL2 install it on Windows)"; exit 1; }
nvidia-smi --query-gpu=name,driver_version,memory.total --format=csv,noheader

say "System packages"
if command -v apt-get >/dev/null; then sudo apt-get update -y && sudo apt-get install -y python3 python3-venv python3-pip ffmpeg curl nodejs npm; fi

say "Python venv, PyTorch (CUDA 12.8) and packages"
[ -x .venv/bin/python ] || python3 -m venv .venv
P=.venv/bin/python
$P -m pip install -U pip wheel
$P -m pip install torch --index-url https://download.pytorch.org/whl/cu128
$P -m pip install -r requirements.txt
$P -c "import torch;print('CUDA ok:',torch.cuda.is_available())"

say "Ollama and the two local models"
command -v ollama >/dev/null || curl -fsSL https://ollama.com/install.sh | sh
curl -s -m 3 http://127.0.0.1:11434/api/tags >/dev/null || { (ollama serve >/tmp/ollama.log 2>&1 &); sleep 5; }
IDEA=$(grep -oP 'idea_model:\s*\K\S+' config.yaml); VLM=$(grep -oP 'vlm_model:\s*\K\S+' config.yaml)
ollama pull "$IDEA"; ollama pull "$VLM"

say "Image model weights (Z-Image-Turbo, about 20 GB)"
.venv/bin/hf download Tongyi-MAI/Z-Image-Turbo
[ "$FLUX" = 1 ] && .venv/bin/hf download black-forest-labs/FLUX.2-klein-4B

if [ "$WITH3D" = 1 ]; then
  say "ComfyUI for 3D"
  [ -x .venv-comfy/bin/python ] || python3 -m venv .venv-comfy
  .venv-comfy/bin/pip install -U pip comfy-cli
  [ -f ComfyUI/main.py ] || .venv-comfy/bin/comfy --skip-prompt --workspace "$PWD/ComfyUI" install --nvidia
  .venv-comfy/bin/comfy --skip-prompt --workspace "$PWD/ComfyUI" update all
  .venv/bin/python run.py setup3d
  echo "One manual step is left for 3D: README.txt, section 3D."
fi

say "Check"
$P run.py doctor || true
echo "Next: bash run_all.sh"
