#!/usr/bin/env python3
"""Mai Browser Operator — MCP server (stdio).

Exposes the Chrome-extension bridge as tools so Mai's LLM can read the screen
and move the user's cursor:

    browser_screenshot   -> base64 PNG of the active tab
    browser_move         -> move the cursor to (x, y)
    browser_click        -> click at (x, y)
    browser_type         -> type text into the focused field
    browser_key          -> press a named key (Enter/Tab/Escape/...)
    browser_scroll       -> scroll the page
    browser_navigate     -> open a URL in the active tab
    browser_text         -> read the visible text of the page
    browser_status       -> is an extension connected?

It talks to the running Open-LLM-VTuber server over HTTP, so the MCP server
does not need the token in its env: the server's own auth file is read.

Run: python3 browser_mcp_server.py   (stdio transport)
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

import httpx
from mcp.server.fastmcp import FastMCP

BASE = os.environ.get("MAI_BROWSER_BASE", "http://127.0.0.1:12393").rstrip("/")
PASS_FILE = Path("/root/Open-LLM-VTuber/.vtuber-auth")


def _auth() -> tuple[str, str]:
    pw = os.environ.get("VTUBER_AUTH_PASSWORD") or (
        PASS_FILE.read_text().strip() if PASS_FILE.exists() else ""
    )
    return ("mai", pw)


mcp = FastMCP("mai-browser")


async def _do(op: str, args: list | None = None, timeout: float = 25.0) -> dict:
    async with httpx.AsyncClient(timeout=timeout) as cli:
        r = await cli.post(f"{BASE}/api/browser/do",
                           json={"op": op, "args": args or []},
                           auth=_auth())
        r.raise_for_status()
        return r.json()


@mcp.tool()
async def browser_status() -> str:
    """Check whether the Mai Chrome extension is connected to the server."""
    async with httpx.AsyncClient(timeout=10) as cli:
        r = await cli.get(f"{BASE}/api/browser/status", auth=_auth())
        return r.text


@mcp.tool()
async def browser_screenshot():
    """Take a screenshot of the user's active browser tab.

    Returns an IMAGE content item, so the model actually sees the picture
    (a base64 string would just look like noise to it).
    """
    from mcp.types import ImageContent

    res = await _do("shot")
    r = res.get("result") or {}
    b64 = r.get("data", "")
    if not b64:
        return "screenshot failed: the Chrome extension returned no image"
    return ImageContent(type="image", data=b64, mimeType="image/png")


@mcp.tool()
async def browser_text() -> str:
    """Read the visible text of the user's active browser tab."""
    res = await _do("domText")
    r = res.get("result") or {}
    return (r.get("text") or "")[:8000]


@mcp.tool()
async def browser_move(x: int, y: int) -> str:
    """Move the user's mouse cursor to (x, y) in the active tab."""
    return str(await _do("mouseMove", [x, y]))


@mcp.tool()
async def browser_click(x: int, y: int, button: str = "left", count: int = 1) -> str:
    """Click at (x, y) in the active tab (button: left|right|middle)."""
    return str(await _do("mouseClick", [x, y, {"button": button, "count": count}]))


@mcp.tool()
async def browser_type(text: str) -> str:
    """Type text into the focused field of the active tab."""
    return str(await _do("typeText", [text]))


@mcp.tool()
async def browser_key(key: str = "Enter") -> str:
    """Press a key: Enter, Tab, Escape, Backspace, ArrowUp, ArrowDown."""
    return str(await _do("keyPress", [key]))


@mcp.tool()
async def browser_scroll(delta_y: int = 400) -> str:
    """Scroll the active tab (positive = down)."""
    return str(await _do("scroll", [delta_y]))


@mcp.tool()
async def browser_navigate(url: str) -> str:
    """Open a URL in the active tab."""
    return str(await _do("navigate", [url]))


if __name__ == "__main__":
    mcp.run()
