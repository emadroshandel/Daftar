#!/usr/bin/env bash
# Starts Daftar with the NVIDIA cuBLAS/cuDNN libraries (from the Python environment) on the library path.
# Use it exactly like the daftar command:   bash scripts/run.sh serve --warmup
cd "$(dirname "$0")/.." || exit 1
NV_LIBS="$(uv run --quiet python -c 'import os, nvidia
print(":".join(os.path.join(p, d, "lib") for p in nvidia.__path__ for d in sorted(os.listdir(p)) if os.path.isdir(os.path.join(p, d, "lib"))))' 2>/dev/null)"
export LD_LIBRARY_PATH="${NV_LIBS}:/usr/lib/wsl/lib${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
exec uv run daftar "$@"
