#!/usr/bin/env bash
# One-shot setup inside WSL2 Ubuntu. Run from the project folder:  bash scripts/install_wsl.sh
set -euo pipefail

command -v uv >/dev/null || { echo "Installing uv"; curl -LsSf https://astral.sh/uv/install.sh | sh; export PATH="$HOME/.local/bin:$PATH"; }
sudo apt-get update -y && sudo apt-get install -y ffmpeg

uv sync --extra gpu --extra dev
[ -f config.toml ] || cp config.example.toml config.toml

echo "--- GPU check"
nvidia-smi --query-gpu=name,driver_version,memory.total --format=csv || echo "nvidia-smi not found: update the Windows NVIDIA driver"

echo "--- Pulling the LLM (skip if you already have it)"
LLM_MODEL="$(uv run python -c 'from daftar.config import load_config; print(load_config().llm.model)')"
if command -v ollama >/dev/null; then ollama pull "$LLM_MODEL" || true; fi

echo "--- Downloading Whisper large-v3 (~3 GB, first time only)"
uv run python -c "from daftar.stt import _preload_cuda_libs; _preload_cuda_libs(); from faster_whisper import WhisperModel; WhisperModel('large-v3', device='cuda', compute_type='float16'); print('Whisper OK on GPU')"

uv run daftar check
echo "Done. Start with:  uv run daftar serve   then open http://localhost:8765"
