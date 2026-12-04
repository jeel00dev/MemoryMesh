#!/usr/bin/env bash
# Local model server for MemoryMesh extraction (llama.cpp's llama-server).
#
# CPU only by default: every Vulkan device is hidden and no layer is offloaded, so
# the model never touches the GPU. To use the GPU later, run with MEMORYMESH_LLM_GPU=1.
#
#   scripts/llm-server.sh            # start in the foreground
#   scripts/llm-server.sh --check    # print the devices llama.cpp can see and exit
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
LLAMA_SERVER="${LLAMA_SERVER:-$HOME/Projects/llama.cpp/build/bin/llama-server}"
MODEL="${MEMORYMESH_MODEL:-$ROOT/models/Qwen_Qwen3.5-4B-IQ4_XS.gguf}"
PORT="${MEMORYMESH_LLM_PORT:-8088}"
THREADS="${MEMORYMESH_LLM_THREADS:-6}"
CONTEXT="${MEMORYMESH_LLM_CONTEXT:-8192}"

if [[ "${MEMORYMESH_LLM_GPU:-0}" == "1" ]]; then
    DEVICE_ARGS=(-ngl 99)
else
    export GGML_VK_VISIBLE_DEVICES=""   # hide every Vulkan device from llama.cpp
    DEVICE_ARGS=(--device none -ngl 0)  # and offload nothing
fi

if [[ "${1:-}" == "--check" ]]; then
    exec "$LLAMA_SERVER" --list-devices
fi

[[ -x "$LLAMA_SERVER" ]] || { echo "llama-server not found at $LLAMA_SERVER (set LLAMA_SERVER)" >&2; exit 1; }
[[ -f "$MODEL" ]] || { echo "model not found at $MODEL (set MEMORYMESH_MODEL)" >&2; exit 1; }

# --jinja: use the model's own chat template; --reasoning-budget 0: no hidden thinking tokens;
# -np 1: one slot, so the fixed system prompt stays in the prefix cache between requests.
exec "$LLAMA_SERVER" -m "$MODEL" "${DEVICE_ARGS[@]}" -t "$THREADS" -c "$CONTEXT" -np 1 \
    --host 127.0.0.1 --port "$PORT" --jinja --reasoning-budget 0 --alias qwen3.5-4b-iq4_xs
