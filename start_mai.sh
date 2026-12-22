#!/usr/bin/env bash
# Start Mai (Open-LLM-VTuber) with the free game-decision model configured.
#
# Game moves use a FREE OpenRouter model (scaledown/toolcall-fast:free),
# which is a tool-call-only model -> GAME_LLM_TOOLS=1 makes the game engine
# use the tools API instead of asking for JSON in plain text.
#
# Keys stay in this file (chmod 600) — never in conf.yaml.

set -euo pipefail
cd /root/Open-LLM-VTuber

# --- free game-decision model (OpenRouter) ---
if [ -f /root/Open-LLM-VTuber/.game-llm.env ]; then
  set -a
  . /root/Open-LLM-VTuber/.game-llm.env
  set +a
fi

exec uv run run_server.py --verbose
