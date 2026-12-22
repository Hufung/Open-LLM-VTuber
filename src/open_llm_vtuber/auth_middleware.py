"""HTTP Basic Auth gate for the Open-LLM-VTuber server.

Why: the service has an LLM API key (spending someone else's quota) and a TTS
backend. On localhost it is pre-authenticated; once it is exposed (tunnel,
LAN) anyone with the URL can chat on that key. This middleware requires a
shared password for every HTTP request and every WebSocket handshake.

IMPORTANT: this is a raw ASGI middleware, NOT BaseHTTPMiddleware. Starlette's
BaseHTTPMiddleware skips non-"http" scopes, so a WebSocket handshake sailed
straight past the first version of this gate (verified: ws without token got
"group-update"). Raw ASGI sees both scope types.

Security layers (2026-12-21 hardening):
  1. auth: Basic header / ?token= / cookie (checked for every scope)
  2. brute-force throttle: N failed attempts per source IP within a window
     -> 429 + Retry-After (and ws close 1013)
  3. response hardening headers on every response
  4. /healthz is the only unauthenticated path (leaks nothing)
  5. cookie: HttpOnly, SameSite=Lax, Secure when https; value is a
     password-derived hash (rotating the password invalidates every cookie)
  6. ?token= is scrubbed from logs by server.py (see scrub_token below)

Enabled only when VTUBER_AUTH_PASSWORD is set (env or /root/Open-LLM-VTuber/.vtuber-auth).
The password is never written into conf.yaml.
"""

import base64
import hashlib
import hmac
import os
import time
from collections import defaultdict, deque
from pathlib import Path

PASS_FILE = Path(__file__).resolve().parents[2] / ".vtuber-auth"
OPEN_PATHS = {"/healthz"}
COOKIE_NAME = "vtuber_auth"

# brute-force throttle
AUTH_WINDOW_SECONDS = 300   # 5 minutes
AUTH_MAX_FAILURES = 15      # per IP per window
AUTH_LOCKOUT_SECONDS = 600  # after crossing the limit

_failures: dict = defaultdict(deque)
_lockouts: dict = {}


def scrub_token(text: str, password: str | None = None) -> str:
    """Replace the password so it never lands in a log line."""
    pw = password if password is not None else _load_password()
    if not pw or not text:
        return text
    return text.replace(pw, "***")


def _load_password() -> str:
    env = os.environ.get("VTUBER_AUTH_PASSWORD")
    if env:
        return env.strip()
    try:
        return PASS_FILE.read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def _cookie_token(password: str) -> str:
    """Stable per-password token so we never put the password itself in a cookie."""
    return hashlib.sha256(("vtuber-cookie:" + password).encode()).hexdigest()


# ------------------------------------------------------------------ rate limiting
def _client_ip(scope) -> str:
    """Prefer Cloudflare's headers when present (we sit behind a tunnel)."""
    hdrs = {}
    for k, v in scope.get("headers", []):
        kl = k.decode("latin-1").lower() if isinstance(k, bytes) else str(k).lower()
        vv = v.decode("latin-1") if isinstance(v, bytes) else str(v)
        hdrs.setdefault(kl, vv)
    for name in ("cf-connecting-ip", "x-forwarded-for"):
        val = hdrs.get(name)
        if val:
            return val.split(",")[0].strip()
    c = scope.get("client")
    return c[0] if c else "unknown"


def _is_locked(ip: str) -> bool:
    until = _lockouts.get(ip, 0)
    if until and time.time() < until:
        return True
    if until and time.time() >= until:
        _lockouts.pop(ip, None)
    return False


def _record_failure(ip: str) -> None:
    now = time.time()
    q = _failures[ip]
    q.append(now)
    while q and now - q[0] > AUTH_WINDOW_SECONDS:
        q.popleft()
    if len(q) >= AUTH_MAX_FAILURES:
        _lockouts[ip] = now + AUTH_LOCKOUT_SECONDS
        q.clear()


# ------------------------------------------------------------------ credential check
def _check(headers, query_string: bytes) -> tuple[bool, bool]:
    """Return (authorised, came_from_query_token)."""
    password = _load_password()
    if not password:
        return True, False  # auth disabled (localhost-only dev)

    auth_val = ""
    cookie_val = ""
    for k, v in headers:
        kl = k.lower() if isinstance(k, bytes) else str(k).lower()
        vv = v.decode("latin-1") if isinstance(v, bytes) else str(v)
        if kl == b"authorization":
            auth_val = vv
        elif kl == b"cookie":
            for part in vv.split(";"):
                name, _, val = part.strip().partition("=")
                if name == COOKIE_NAME:
                    cookie_val = val

    if auth_val.lower().startswith("basic "):
        try:
            raw = base64.b64decode(auth_val.split(" ", 1)[1]).decode("utf-8", "replace")
            _, _, supplied = raw.partition(":")
            if hmac.compare_digest(supplied, password):
                return True, False
        except Exception:
            pass

    if cookie_val and hmac.compare_digest(cookie_val, _cookie_token(password)):
        return True, False

    # Browsers cannot set Authorization on a WebSocket -> accept ?token=...
    if query_string:
        from urllib.parse import parse_qs

        qs = parse_qs(query_string.decode("utf-8", "replace"))
        for tok in qs.get("token", []):
            if hmac.compare_digest(tok, password):
                return True, True

    # Preferred (no token in the URL -> never lands in proxy/tunnel logs):
    # the WS handshake carries it in Sec-WebSocket-Protocol instead.
    for k, v in headers:
        kl = k.lower() if isinstance(k, bytes) else str(k).lower()
        if kl in ("sec-websocket-protocol", b"sec-websocket-protocol"):
            raw = v.decode("latin-1") if isinstance(v, bytes) else str(v)
            for part in raw.split(","):
                cand = part.strip()
                if hmac.compare_digest(cand, password):
                    return True, False
    return False, False


HARDENING_HEADERS = [
    (b"x-content-type-options", b"nosniff"),
    (b"x-frame-options", b"DENY"),
    (b"referrer-policy", b"no-referrer"),
    (b"permissions-policy", b"camera=(), microphone=(self), geolocation=()"),
    (b"cache-control", b"no-store"),
]


def _with_hardening_headers(message):
    """Inject security headers into an http.response.start message."""
    if message.get("type") != "http.response.start":
        return message
    headers = list(message.get("headers", []))
    present = {k.lower() for k, _ in headers}
    for k, v in HARDENING_HEADERS:
        if k not in present:
            headers.append((k, v))
    return {**message, "headers": headers}


class BasicAuthMiddleware:
    """Raw ASGI middleware: gates both HTTP and WebSocket connections."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] not in ("http", "websocket"):
            return await self.app(scope, receive, send)

        path = scope.get("path", "")

        # Wrap send so security headers land on every response we pass through.
        async def send_with_headers(message):
            await send(_with_hardening_headers(message))

        if path in OPEN_PATHS:
            return await self.app(scope, receive, send_with_headers)

        ip = _client_ip(scope)

        # CSWSH guard: a browser page on another origin must not open our WS
        # even if it somehow has a cookie. Require an Origin that matches Host
        # (or is absent, e.g. a native client / our own test scripts).
        if scope["type"] == "websocket":
            hdrs = {}
            for k, v in scope.get("headers", []):
                ks = k.decode("latin-1").lower() if isinstance(k, bytes) else str(k).lower()
                vs = v.decode("latin-1") if isinstance(v, bytes) else str(v)
                hdrs.setdefault(ks, vs)
            origin = hdrs.get("origin")
            host = hdrs.get("host")
            if origin and host and not (origin.endswith("://" + host)):
                # Chrome extensions send Origin: chrome-extension://<id>; our
                # Mai Browser Operator extension must be able to connect, so
                # allow that scheme explicitly (still gated by the token).
                if origin.startswith("chrome-extension://"):
                    pass
                else:
                    import logging

                    logging.getLogger("uvicorn.error").warning(
                        f"[cswsh] refused ws from origin={origin!r} host={host!r}"
                    )
                    return await send({"type": "websocket.close", "code": 1008})

        authorised, from_query = _check(
            scope.get("headers", []), scope.get("query_string", b"")
        )

        # A correct credential always wins, even from a throttled IP -- so a
        # brute-force from the outside can never lock the owner out.
        if authorised:
            if _is_locked(ip):
                _lockouts.pop(ip, None)  # good credential clears the lock
            # If the caller arrived with ?token= (phone-friendly link), set a
            # cookie so sub-resources (JS/CSS/Live2D) authenticate without the
            # token in their URL. Keep ?token= on the redirect so the frontend
            # still knows to put it on the WebSocket URL.
            if scope["type"] == "http" and from_query:
                password = _load_password()
                if password:
                    cookie = f"{COOKIE_NAME}={_cookie_token(password)}; Path=/; HttpOnly; SameSite=Lax"
                    if scope.get("scheme") == "https":
                        cookie += "; Secure"
                    qs = scope.get("query_string", b"").decode("latin-1")
                    loc = (path or "/") + (f"?{qs}" if qs else "")
                    await send(
                        {
                            "type": "http.response.start",
                            "status": 307,
                            "headers": [
                                (b"set-cookie", cookie.encode()),
                                (b"location", loc.encode()),
                                (b"cache-control", b"no-store"),
                            ],
                        }
                    )
                    await send({"type": "http.response.body", "body": b""})
                    return
            return await self.app(scope, receive, send_with_headers)

        # Failed auth: if this IP already crossed the limit, tell them to wait.
        if _is_locked(ip):
            if scope["type"] == "websocket":
                return await send({"type": "websocket.close", "code": 1013})
            await send(
                {
                    "type": "http.response.start",
                    "status": 429,
                    "headers": [
                        (b"retry-after", str(AUTH_LOCKOUT_SECONDS).encode()),
                        (b"content-type", b"text/plain"),
                    ],
                }
            )
            await send(
                {"type": "http.response.body", "body": b"Too many failed attempts"}
            )
            return

        # failed auth -> throttle bookkeeping
        _record_failure(ip)

        if scope["type"] == "websocket":
            # Reject the handshake before accept().
            return await send({"type": "websocket.close", "code": 1008})

        await send(
            {
                "type": "http.response.start",
                "status": 401,
                "headers": [
                    (b"www-authenticate", b'Basic realm="Open-LLM-VTuber"'),
                    (b"content-type", b"text/plain"),
                ],
            }
        )
        await send({"type": "http.response.body", "body": b"Authentication required"})
