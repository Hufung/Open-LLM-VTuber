"""Browser-agent bridge: lets Mai read the screen and move the cursor.

Architecture
------------
  1. The user installs `browser_agent/extension` in Chrome (MV3 + chrome.debugger).
  2. That service worker connects to `/browser-ws?token=<vtuber-auth>` here.
  3. The server sends CDP-ish requests: screenshot / mouseMove / mouseClick /
     typeText / keyPress / scroll / navigate / domText.
  4. Replies come back on the same socket, keyed by id.

The extension runs on the user's real, signed-in Chrome — so it can see pages
the server itself cannot reach. Auth is the same shared password as the
VTuber (the WS handshake is already gated by BasicAuthMiddleware).

Nothing here stores screenshots: they're relayed to the caller and dropped.
"""

from __future__ import annotations

import asyncio
import json
import uuid
from typing import Any, Dict, Optional

from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from loguru import logger


class BrowserAgentHub:
    """One active operator connection (the most recent one wins)."""

    def __init__(self) -> None:
        self.ws: Optional[WebSocket] = None
        self.pending: Dict[str, asyncio.Future] = {}
        self._lock = asyncio.Lock()

    def attach(self, ws: WebSocket) -> None:
        self.ws = ws
        logger.info("browser agent connected")

    def detach(self, ws: WebSocket) -> None:
        if self.ws is ws:
            self.ws = None
            for fut in self.pending.values():
                if not fut.done():
                    fut.set_exception(RuntimeError("browser agent disconnected"))
            self.pending.clear()
            logger.info("browser agent disconnected")

    @property
    def connected(self) -> bool:
        return self.ws is not None

    async def call(self, op: str, args: list | None = None, timeout: float = 20.0) -> Dict[str, Any]:
        """Send one operation to the extension and await its result."""
        if self.ws is None:
            raise RuntimeError("browser agent not connected (install the Chrome extension)")
        req_id = uuid.uuid4().hex
        fut: asyncio.Future = asyncio.get_event_loop().create_future()
        self.pending[req_id] = fut
        payload = {"id": req_id, "op": op, "args": args or []}
        try:
            async with self._lock:
                await self.ws.send_text(json.dumps(payload))
            return await asyncio.wait_for(fut, timeout=timeout)
        finally:
            self.pending.pop(req_id, None)

    async def handle_message(self, text: str) -> None:
        try:
            msg = json.loads(text)
        except Exception:
            return
        req_id = msg.get("id")
        fut = self.pending.get(req_id) if req_id else None
        if fut and not fut.done():
            fut.set_result(msg)


hub = BrowserAgentHub()


def init_browser_agent_routes() -> APIRouter:
    router = APIRouter()

    @router.websocket("/browser-ws")
    async def browser_ws(websocket: WebSocket):
        # If the client sent the token as a subprotocol, echo it back (the WS
        # spec requires the server to accept the subprotocol it was offered).
        proto = websocket.headers.get("sec-websocket-protocol")
        if proto:
            await websocket.accept(subprotocol=proto)
        else:
            await websocket.accept()
        hub.attach(websocket)
        try:
            while True:
                text = await websocket.receive_text()
                await hub.handle_message(text)
        except WebSocketDisconnect:
            hub.detach(websocket)
        except Exception as e:
            logger.error(f"browser-ws error: {e}")
            hub.detach(websocket)

    @router.post("/api/browser/do")
    async def browser_do(payload: dict):
        """Run one browser op from the page (or from Mai's tools)."""
        from starlette.responses import JSONResponse

        op = (payload or {}).get("op")
        args = (payload or {}).get("args") or []
        if not op:
            return JSONResponse({"ok": False, "error": "missing op"}, status_code=400)
        try:
            res = await hub.call(op, args)
            return JSONResponse(res)
        except Exception as e:
            logger.error(f"browser/do failed: {e}")
            return JSONResponse({"ok": False, "error": str(e)}, status_code=500)

    @router.get("/api/browser/status")
    async def browser_status():
        from starlette.responses import JSONResponse

        return JSONResponse({"connected": hub.connected})

    return router
