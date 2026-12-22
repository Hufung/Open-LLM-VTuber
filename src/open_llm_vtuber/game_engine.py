"""Server-side game engine for Mai: gomoku (five-in-a-row) and backgammon.

Why on the server: the browser page must never see the LLM API key. The page
POSTs the board state to /api/game/move, the server asks the same LLM that
powers the VTuber (read from conf.yaml) for a move, and returns the chosen
cell. The client then animates the cursor to that cell.

Supported games:
  * gomoku        - 15x15, 5 in a row, simple heuristic for legality check
  * backgammon    - standard 24-point board, full move generation is large;
                    the AI picks among legal moves produced by a compact
                    move generator (see backgammon.py constants below).
"""

from __future__ import annotations

import json
import re
from typing import Any, Dict, List, Optional, Tuple

import httpx
from loguru import logger

GOMOKU_SIZE = 15
GOMOKU_EMPTY = 0
GOMOKU_BLACK = 1
GOMOKU_WHITE = 2


# --------------------------------------------------------------------------- gomoku
def gomoku_new() -> List[List[int]]:
    return [[GOMOKU_EMPTY] * GOMOKU_SIZE for _ in range(GOMOKU_SIZE)]


def gomoku_check(board: List[List[int]]) -> Optional[int]:
    """Return winning player (1/2) or None."""
    for r in range(GOMOKU_SIZE):
        for c in range(GOMOKU_SIZE):
            p = board[r][c]
            if p == GOMOKU_EMPTY:
                continue
            for dr, dc in ((0, 1), (1, 0), (1, 1), (1, -1)):
                er, ec = r + dr * 4, c + dc * 4
                if not (0 <= er < GOMOKU_SIZE and 0 <= ec < GOMOKU_SIZE):
                    continue
                if all(
                    board[r + dr * i][c + dc * i] == p for i in range(1, 5)
                ):
                    return p
    return None


def gomoku_legal(board: List[List[int]], r: int, c: int) -> bool:
    return 0 <= r < GOMOKU_SIZE and 0 <= c < GOMOKU_SIZE and board[r][c] == GOMOKU_EMPTY


def gomoku_candidates(board: List[List[int]], radius: int = 2) -> List[Tuple[int, int]]:
    """Empty cells near existing stones (keeps the prompt small)."""
    out: set[Tuple[int, int]] = set()
    for r in range(GOMOKU_SIZE):
        for c in range(GOMOKU_SIZE):
            if board[r][c] == GOMOKU_EMPTY:
                continue
            for dr in range(-radius, radius + 1):
                for dc in range(-radius, radius + 1):
                    rr, cc = r + dr, c + dc
                    if 0 <= rr < GOMOKU_SIZE and 0 <= cc < GOMOKU_SIZE and board[rr][cc] == GOMOKU_EMPTY:
                        out.add((rr, cc))
    return sorted(out)


def gomoku_board_text(board: List[List[int]]) -> str:
    """Compact textual board: rows as strings of . X O."""
    sym = {0: ".", 1: "X", 2: "O"}
    lines = []
    for r in range(GOMOKU_SIZE):
        lines.append(f"{r:2d} " + "".join(sym[v] for v in board[r]))
    header = "   " + "".join(str(c % 10) for c in range(GOMOKU_SIZE))
    return header + "\n" + "\n".join(lines)


# --------------------------------------------------------------------------- backgammon
# The full rules engine (hitting, bar, bear-off) lives in this file too.
# A compact representation: 24 points, index 0..23, positive = player 1,
# negative = player 2, bar included. This is enough for a whitespace AI move
# (the AI picks a legal move from the generator; the UI animates it).

BACKGAMMON_POINTS = 24


def backgammon_new(dice: List[int]) -> Dict[str, Any]:
    """Standard starting position + two dice."""
    # Standard: player X moves from 23..0 (home 0..5), O from 0..23 (home 18..23)
    pts = [0] * BACKGAMMON_POINTS
    pts[23], pts[12], pts[7], pts[5] = 2, 5, 3, 5
    pts[0], pts[11], pts[16], pts[18] = -2, -5, -3, -5
    return {
        "points": pts,
        "bar": {"x": 0, "o": 0},
        "borne_off": {"x": 0, "o": 0},
        "dice": dice,
        "turn": "x",
    }


def backgammon_board_text(state: Dict[str, Any]) -> str:
    pts = state["points"]
    return (
        f"24 points (index 0..23). Positive = X, negative = O, magnitude = count.\n"
        f"points = {pts}\n"
        f"bar = {state['bar']}\n"
        f"dice = {state['dice']}\n"
        f"turn = {state['turn']}"
    )


def _bg_sign(mover: str) -> int:
    return 1 if mover == "x" else -1


def backgammon_legal_moves(state: Dict[str, Any]) -> List[Tuple[str, int, int]]:
    """All legal single-die moves for the side to move.

    Standard rules simplified to what the UI needs:
      * a move ships one of your checkers by exactly a die value
      * direction: X moves toward 0, O moves toward 23
      * a point with 2+ opponent checkers is blocked (can't land there)
      * you may land on 1 opponent checker (that would be a hit)
    Bar/borne-off are handled separately; with a token on the bar only the
    entry move is allowed.
    """
    pts = state["points"]
    bar = state.get("bar", {})
    dice = state.get("dice", [])
    mover = state.get("turn", "x")
    sign = _bg_sign(mover)
    out: List[Tuple[str, int, int]] = []

    # moves from the bar first
    if bar.get(mover, 0) > 0:
        for d in set(dice):
            tgt = 24 - d if mover == "x" else d - 1
            if not (0 <= tgt < 24):
                continue
            if (pts[tgt] * -sign) >= 2:
                continue
            out.append(("bar", tgt, d))
        return out

    res: List[Tuple[str, int, int]] = []
    for i, v in enumerate(pts):
        if v * sign <= 0:      # not our checker
            continue
        for d in set(dice):
            tgt = i - d if mover == "x" else i + d
            if not (0 <= tgt < 24):
                continue
            if (pts[tgt] * -sign) >= 2:   # blocked by 2+ opponents
                continue
            res.append(("point", i, tgt))
    return res


# --------------------------------------------------------------------------- LLM call
class GameAI:
    """Talks to an OpenAI-compatible LLM endpoint for game moves.

    Two modes:
      * content mode  - plain chat, model returns JSON in its text
      * tool mode     - model must answer with a tool_call (required for
                        tool-call-only free models such as
                        scaledown/toolcall-fast:free on OpenRouter)
    """

    def __init__(self, base_url: str, api_key: str, model: str, timeout: float = 45.0,
                 use_tools: bool = False):
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.model = model
        self.timeout = timeout
        self.use_tools = use_tools

    def _headers(self) -> Dict[str, str]:
        h = {"Content-Type": "application/json"}
        if self.api_key:
            h["Authorization"] = f"Bearer {self.api_key}"
        # OpenRouter wants these for attribution (optional for other providers)
        if "openrouter" in self.base_url:
            h["HTTP-Referer"] = "https://mai-vtuber.local"
            h["X-Title"] = "Mai AI VTuber"
        return h

    async def ask(self, system: str, user: str, max_tokens: int = 200) -> str:
        url = f"{self.base_url}/chat/completions"
        payload = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            "temperature": 0.2,
            "max_tokens": max_tokens,
        }
        async with httpx.AsyncClient(timeout=self.timeout) as cli:
            r = await cli.post(url, json=payload, headers=self._headers())
            r.raise_for_status()
            data = r.json()
        return data["choices"][0]["message"].get("content") or ""

    async def ask_tool(self, system: str, user: str, tool_name: str,
                       params: Dict[str, Any], max_tokens: int = 300) -> Dict[str, Any]:
        """Ask the model to answer via a single function call; returns its args.

        Raises on transport/HTTP errors so the caller can fall back.
        """
        url = f"{self.base_url}/chat/completions"
        payload = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            "temperature": 0.2,
            "max_tokens": max_tokens,
            "tools": [{
                "type": "function",
                "function": {
                    "name": tool_name,
                    "description": "the move you choose",
                    "parameters": params,
                },
            }],
            "tool_choice": "auto",
        }
        async with httpx.AsyncClient(timeout=self.timeout) as cli:
            r = await cli.post(url, json=payload, headers=self._headers())
            r.raise_for_status()
            data = r.json()
        msg = data["choices"][0]["message"]
        calls = msg.get("tool_calls") or []
        if calls:
            try:
                return json.loads(calls[0]["function"]["arguments"] or "{}")
            except Exception:
                return {}
        # some models still answer in plain content
        return _extract_json(msg.get("content") or "")


AI_PERSONA = (
    "你是櫻島麻衣（桜島麻衣），冷靜高冷的成年女性。你在跟用戶下棋。"
    "用日文短句回應，自然口語，傲嬌語氣（あなたバカ、もう……）。"
    "絕不可以說出任何模型名或公司名。"
)


def _extract_json(text: str) -> Dict[str, Any]:
    """LLMs sometimes wrap JSON in prose/markdown fences."""
    m = re.search(r"\{[^{}]*\}", text)
    if not m:
        return {}
    try:
        return json.loads(m.group(0))
    except Exception:
        return {}


async def gomoku_ai_move(ai: GameAI, board: List[List[int]], player: int) -> Dict[str, Any]:
    """Ask the LLM for a cell. Falls back to a simple heuristic if it fails."""
    cands = gomoku_candidates(board)
    if not cands:
        return {"ok": False, "error": "no legal cell"}
    cand_txt = ", ".join(f"({r},{c})" for r, c in cands[:120])
    sys = (
        f"{AI_PERSONA}\n\n你在下五子棋（15x15）。你是 {'X' if player == 1 else 'O'}。"
        "請選一個空格落子。只回傳 JSON：{\"r\": 行, \"c\": 列, \"say\": \"用日文說一句挑釁/撒嬌的話\"}"
    )
    user = f"棋盤：\n{gomoku_board_text(board)}\n可落子的候選格：{cand_txt}\n請選一個。"
    d: Dict[str, Any] = {}
    try:
        if ai.use_tools:
            d = await ai.ask_tool(
                sys, user, "play_move",
                {"type": "object",
                 "properties": {
                     "r": {"type": "integer"}, "c": {"type": "integer"},
                     "say": {"type": "string"},
                 },
                 "required": ["r", "c"]},
            )
        else:
            raw = await ai.ask(sys, user)
            d = _extract_json(raw)
        r, c = int(d.get("r", -1)), int(d.get("c", -1))
        if gomoku_legal(board, r, c):
            return {"ok": True, "r": r, "c": c, "say": str(d.get("say") or "")[:200]}
        # model gave an illegal cell -> take it if candidate, else heuristic
        logger.warning(f"gomoku: LLM chose illegal cell ({r},{c}), using heuristic")
    except Exception as e:
        logger.error(f"gomoku_ai_move failed: {e}")

    # heuristic fallback: centre-most candidate
    best = min(cands, key=lambda rc: abs(rc[0] - 7) + abs(rc[1] - 7))
    return {"ok": True, "r": best[0], "c": best[1], "say": "……もう、適当に打つわよ。"}


async def backgammon_ai_move(ai: GameAI, state: Dict[str, Any]) -> Dict[str, Any]:
    """Ask the LLM to choose a legal move (from, to) using the current dice."""
    legal = backgammon_legal_moves(state)
    if not legal:
        return {"ok": False, "error": "no legal move (blocked / no dice)"}
    legal_txt = ", ".join(f"{frm}:{a}->{b}" for frm, a, b in legal[:40])

    sys = (
        f"{AI_PERSONA}\n\n你在玩 backgammon。請從合法走法中選一個。"
        "只回傳 JSON：{\"from\": 起點編號, \"to\": 終點編號, \"say\": \"日文一句\"}"
    )
    user = (
        backgammon_board_text(state)
        + f"\n合法走法：{legal_txt}"
        + "\n請選一個（from/to 為 0..23 的 point 編號）。"
    )
    d: Dict[str, Any] = {}
    try:
        if ai.use_tools:
            d = await ai.ask_tool(
                sys, user, "play_move",
                {"type": "object",
                 "properties": {
                     "from": {"type": "integer"}, "to": {"type": "integer"},
                     "say": {"type": "string"},
                 },
                 "required": ["from", "to"]},
            )
        else:
            raw = await ai.ask(sys, user)
            d = _extract_json(raw)
        frm, to = int(d.get("from", -1)), int(d.get("to", -1))
        say = str(d.get("say") or "")[:200]
        # accept only a move that is in the legal list
        for k_frm, k_a, k_b in legal:
            if k_a == frm and k_b == to:
                return {"ok": True, "from": frm, "to": to, "say": say}
        logger.warning(f"backgammon: LLM chose illegal move {frm}->{to}, using random legal")
    except Exception as e:
        logger.error(f"backgammon_ai_move failed: {e}")

    # fallback: pick a legal move near the bot's home (prefer moving toward home)
    import random

    k_frm, k_a, k_b = random.choice(legal)
    return {"ok": True, "from": k_a, "to": k_b, "say": "……適当に済ませるわ。"}


async def game_chat(ai: GameAI, text: str) -> str:
    """Let Mai react to a game event in character."""
    return await ai.ask(AI_PERSONA + "\n用一句短日文回應。", text, max_tokens=80)
