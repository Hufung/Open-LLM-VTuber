# PyInstaller spec for Mai AI VTuber (Windows exe)
#
# Build ON WINDOWS (PyInstaller cannot cross-compile):
#   pip install pyinstaller
#   pyinstaller mai_vtuber.spec
# Output: dist/MaiVTuber/MaiVTuber.exe
#
# What it does
#   * bundles the FastAPI server (run_server.py) into a one-file/folder exe
#   * data files (conf.yaml, frontend/, live2d-models/, avatars/, backgrounds/,
#     web_tool/, model_dict.json, prompts/, mcp_servers.json, browser_agent/)
#     are copied alongside
#   * models/ (1.1 GB ASR) is NOT bundled — it is downloaded on first run.
#     That keeps the exe small and lets people with a GPU/large disk opt in.
#
# NOTE: the Live2D runtime is a **browser** feature. The exe serves the same
# web UI on 127.0.0.1:12393 — the user opens it in Chrome. The exe is the
# server, not a native window.

import os
from pathlib import Path

ROOT = Path(SPECPATH).resolve()

datas = [
    ("conf.yaml", "."),
    ("pyproject.toml", "."),
    ("model_dict.json", "."),
    ("mcp_servers.json", "."),
    ("prompts", "prompts"),
    ("frontend", "frontend"),
    ("live2d-models", "live2d-models"),
    ("avatars", "avatars"),
    ("backgrounds", "backgrounds"),
    ("web_tool", "web_tool"),
    ("browser_agent", "browser_agent"),
    ("config_templates", "config_templates"),
    ("characters", "characters"),
    ("upgrade_codes", "upgrade_codes"),
]

hiddenimports = [
    "uvicorn.logging",
    "uvicorn.loops.auto",
    "uvicorn.protocols.http.auto",
    "uvicorn.protocols.websockets.auto",
    "uvicorn.lifespan.on",
    "src.open_llm_vtuber",
    "src.open_llm_vtuber.server",
    "src.open_llm_vtuber.routes",
    "src.open_llm_vtuber.auth_middleware",
    "src.open_llm_vtuber.browser_agent",
    "src.open_llm_vtuber.game_engine",
    "src.open_llm_vtuber.game_engine_jev",
    "mcp",
    "mcp.server.fastmcp",
    "sherpa_onnx",
    "numpy",
]

a = Analysis(
    ["run_server.py"],
    pathex=[str(ROOT)],
    binaries=[],
    datas=[(str(ROOT / d), sub) for d, sub in datas],
    hiddenimports=hiddenimports,
    hookspath=[],
    runtime_hooks=[],
    excludes=["torch", "torchaudio", "transformers"],  # keep it small
    noarchive=False,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="MaiVTuber",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=True,        # keep a console: shows the URL + token, useful
    icon=None,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    name="MaiVTuber",
)
