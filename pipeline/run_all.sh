#!/usr/bin/env bash
# Run every stage; Ctrl+C to stop, run again to resume.
cd "$(dirname "$0")"
curl -s -m 3 http://127.0.0.1:11434/api/tags >/dev/null || { (ollama serve >/tmp/ollama.log 2>&1 &); sleep 5; }
if [ -x .venv-comfy/bin/comfy ]; then
  curl -s -m 3 http://127.0.0.1:8188/system_stats >/dev/null || .venv-comfy/bin/comfy --skip-prompt --workspace "$PWD/ComfyUI" launch --background
fi
export PYTHONUNBUFFERED=1
.venv/bin/python run.py all "$@"
.venv/bin/python run.py status
echo "Finished. The site is in out/site. Tell Claude: publish lcd-forge"
