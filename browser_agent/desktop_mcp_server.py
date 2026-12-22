#!/usr/bin/env python3
"""Mai Desktop Operator — MCP server (stdio) for the exe build.

The Chrome-extension bridge (`browser_mcp_server.py`) only sees ONE tab.
This server sees the WHOLE desktop: any window, not just the browser.

It is what makes the Windows exe "read the screen and control the PC":

    desktop_screenshot  -> PNG of the whole screen  (PIL.ImageGrab)
    desktop_move        -> move the mouse to (x, y) (pyautogui)
    desktop_click       -> click at (x, y)
    desktop_type        -> type text
    desktop_key         -> press a key (enter, tab, ctrl+c, ...)
    desktop_drag        -> drag from (x1,y1) to (x2,y2)
    desktop_scroll      -> scroll the wheel
    desktop_windows     -> list open window titles (helps Mai pick a target)

Deps (installed by the Windows launcher):
    pillow, pyautogui
    pyautogui needs: pip install pyautogui

On Linux this also works when DISPLAY is set (X11 via scrot/xdotool fallback).
"""

from __future__ import annotations

import os
import sys
from typing import Any, Dict, List, Optional

try:
    from mcp.server.fastmcp import FastMCP
    from mcp.types import ImageContent
except Exception as e:  # pragma: no cover
    print(f"mcp not available: {e}", file=sys.stderr)
    raise

mcp = FastMCP("mai-desktop")

# --------------------------------------------------------------------------- deps
def _grab():
    """Return a PIL Image of the whole screen. Raises with a useful message."""
    try:
        from PIL import ImageGrab
    except ImportError as e:
        raise RuntimeError(
            "Pillow is not installed. On Windows: pip install pillow"
        ) from e
    return ImageGrab.grab()


def _pg():
    """Import pyautogui lazily (it fails fast on headless machines)."""
    try:
        import pyautogui
    except Exception as e:
        raise RuntimeError(
            f"pyautogui unavailable ({e}). On Windows: pip install pyautogui"
        ) from e
    pyautogui.FAILSAFE = True   # moving to a corner aborts - good for safety
    return pyautogui


def _png_bytes(img) -> bytes:
    import io

    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


# --------------------------------------------------------------------------- tools
@mcp.tool()
async def desktop_screenshot():
    """Capture the whole desktop and return it as an image.

    This sees every window (not just the browser tab). Use this when the user
    says "look at my screen" — the returned image is what you can actually see.
    """
    import base64

    try:
        img = _grab()
    except Exception as e:
        return f"desktop_screenshot failed: {e}"
    w, h = img.size
    b64 = base64.b64encode(_png_bytes(img)).decode()
    return ImageContent(type="image", data=b64, mimeType="image/png")


@mcp.tool()
async def desktop_size() -> str:
    """Return the screen size in pixels, e.g. '1920x1080'."""
    try:
        w, h = _grab().size
        return f"{w}x{h}"
    except Exception as e:
        return f"desktop_size failed: {e}"


@mcp.tool()
async def desktop_move(x: int, y: int) -> str:
    """Move the mouse cursor to (x, y) on the desktop."""
    try:
        _pg().moveTo(int(x), int(y), duration=0.25)
        return f"moved to ({x},{y})"
    except Exception as e:
        return f"desktop_move failed: {e}"


@mcp.tool()
async def desktop_click(x: int, y: int, button: str = "left", clicks: int = 1) -> str:
    """Click at (x, y). button: left|right|middle; clicks: 1 or 2 (double)."""
    try:
        pg = _pg()
        pg.moveTo(int(x), int(y), duration=0.2)
        pg.click(button=button if button in ("left", "right", "middle") else "left",
                 clicks=max(1, min(int(clicks), 3)))
        return f"clicked ({x},{y}) {button} x{clicks}"
    except Exception as e:
        return f"desktop_click failed: {e}"


@mcp.tool()
async def desktop_type(text: str) -> str:
    """Type text into whatever has keyboard focus."""
    try:
        _pg().write(str(text), interval=0.02)
        return f"typed {len(str(text))} chars"
    except Exception as e:
        return f"desktop_type failed: {e}"


@mcp.tool()
async def desktop_key(key: str = "enter") -> str:
    """Press a key. Examples: enter, tab, esc, backspace, up, down, ctrl+c."""
    try:
        _pg().hotkey(*key.lower().split("+"))
        return f"pressed {key}"
    except Exception as e:
        return f"desktop_key failed: {e}"


@mcp.tool()
async def desktop_drag(x1: int, y1: int, x2: int, y2: int) -> str:
    """Drag from (x1,y1) to (x2,y2)."""
    try:
        pg = _pg()
        pg.moveTo(int(x1), int(y1), duration=0.2)
        pg.mouseDown()
        pg.moveTo(int(x2), int(y2), duration=0.35)
        pg.mouseUp()
        return f"dragged ({x1},{y1}) -> ({x2},{y2})"
    except Exception as e:
        return f"desktop_drag failed: {e}"


@mcp.tool()
async def desktop_scroll(clicks: int = 3) -> str:
    """Scroll the wheel. Positive = up, negative = down."""
    try:
        _pg().scroll(int(clicks))
        return f"scrolled {clicks}"
    except Exception as e:
        return f"desktop_scroll failed: {e}"


@mcp.tool()
async def desktop_windows() -> str:
    """List the titles of the open windows (helps choose a target window)."""
    try:
        titles: List[str] = []
        if sys.platform.startswith("win"):
            import ctypes
            from ctypes import wintypes

            user32 = ctypes.windll.user32
            EnumWindowsProc = ctypes.WINFUNCTYPE(
                wintypes.BOOL, wintypes.HWND, wintypes.LPARAM
            )

            def cb(hwnd, lparam):
                if user32.IsWindowVisible(hwnd):
                    n = user32.GetWindowTextLengthW(hwnd)
                    if n:
                        buf = ctypes.create_unicode_buffer(n + 1)
                        user32.GetWindowTextW(hwnd, buf, n + 1)
                        titles.append(buf.value)
                return True

            user32.EnumWindows(EnumWindowsProc(cb), 0)
        else:
            # X11 fallback if xdotool / wmctrl exists
            import subprocess

            out = subprocess.run(
                ["xdotool", "search", "--onlyvisible", "--name", ".*", "getwindowname", "%@"],
                capture_output=True, text=True, timeout=5,
            )
            titles = [t for t in out.stdout.splitlines() if t.strip()]
        return "\n".join(titles[:40]) if titles else "(no visible windows)"
    except Exception as e:
        return f"desktop_windows failed: {e}"


if __name__ == "__main__":
    mcp.run()
