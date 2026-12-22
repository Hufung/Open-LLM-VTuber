"""TypeSafe (Jev) decision model for the gomoku / backgammon game.

TypeSafe is a *decision model* (System One): you give it a typed question about
state and get back calibrated probabilities. It is NOT a chat model — no prose.

Design (per the typesafe-ai skill):
  * one judgment per question ("which of these points should O play?")
  * the judgement is a Choice among concrete, named options (the empty cells)
  * code does everything else: legality, applying the move, winning check
  * state holds only what a person would look at (the board + whose turn)
"""

from __future__ import annotations

import os
from typing import Any, Dict, List, Optional

import httpx
from loguru import logger

TYPESAFE_URL = "https://api.typesafe.ai/v1/systemone"
TYPESAFE_MODEL = os.environ.get("TYPESAFE_MODEL", "jev-latest")

# keep the option count sane: Jev does duty on a handful of options, and a
# 15x15 board can have hundreds of empty cells.
MAX_OPTIONS = 12


class JevError(RuntimeError):
    pass


def _api_key() -> str:
    key = os.environ.get("TYPESAFE_API_KEY", "")
    if key:
        return key
    try:
        from pathlib import Path

        for p in (Path("/root/.hermes/.env"), Path("/root/Open-LLM-VTuber/.game-llm.env")):
            if p.exists():
                for line in p.read_text().splitlines():
                    if line.startswith("TYPESAFE_API_KEY="):
                        return line.split("=", 1)[1].strip().strip('"')
    except Exception:
        pass
    return ""


async def ask_choice(state: str, instructions: str, criteria: Dict[str, str],
                     model: str = TYPESAFE_MODEL) -> Dict[str, Any]:
    """One TypeSafe Choice question. Returns the whole answer object."""
    key = _api_key()
    if not key:
        raise JevError("TYPESAFE_API_KEY not set")
    payload = {
        "model": model,
        "state": state,
        "questions": {
            "move": {
                "type": "choice",
                "instructions": instructions,
                "criteria": criteria,
            }
        },
    }
    async with httpx.AsyncClient(timeout=30.0) as cli:
        r = await cli.post(TYPESAFE_URL, json=payload,
                           headers={"Authorization": f"Bearer {key}",
                                    "Content-Type": "application/json"})
        if r.status_code >= 400:
            raise JevError(f"TypeSafe HTTP {r.status_code}: {r.text[:200]}")
        data = r.json()
    ans = (data.get("answers") or {}).get("move")
    if not ans:
        raise JevError(f"no answer in response: {str(data)[:200]}")
    return ans


# --------------------------------------------------------------------------- gomoku
def _gomoku_candidates_for_jev(board: List[List[int]], limit: int = MAX_OPTIONS):
    """Empty cells adjacent to stones, ordered by closeness to the action."""
    from .game_engine import gomoku_candidates

    cands = gomoku_candidates(board)
    if not cands:
        return []
    # prefer cells next to the most stones (a cheap proxy for "the action")
    def score(rc):
        r, c = rc
        n = 0
        for dr in (-1, 0, 1):
            for dc in (-1, 0, 1):
                if dr or dc:
                    rr, cc = r + dr, c + dc
                    if 0 <= rr < len(board) and 0 <= cc < len(board[0]) and board[rr][cc]:
                        n += 1
        return (-n, abs(r - 7) + abs(c - 7))

    cands.sort(key=score)
    return cands[:limit]


def _gomoku_state_text(board: List[List[int]], player: int) -> str:
    from .game_engine import gomoku_board_text

    me = "X" if player == 1 else "O"
    other = "O" if player == 1 else "X"
    return (
        f"Gomoku (five in a row) board, 15x15. Rows 0-14 top to bottom, "
        f"columns 0-14 left to right. X and O are the two players' stones.\n"
        f"{gomoku_board_text(board)}\n"
        f"It is {me}'s turn. {me} wants to win; {other} is the opponent."
    )


async def gomoku_jev_move(board: List[List[int]], player: int) -> Optional[Dict[str, Any]]:
    """Ask Jev which cell to play. Returns {r, c} or None."""
    cands = _gomoku_candidates_for_jev(board)
    if not cands:
        return None
    me = "X" if player == 1 else "O"
    criteria = {f"({r},{c})": f"row {r}, column {c} — empty cell next to existing stones"
                for r, c in cands}
    state = _gomoku_state_text(board, player)
    instructions = (
        f"Where should {me} place its next stone to best build a five-in-a-row "
        f"(and block the opponent)? Pick one cell."
    )
    ans = await ask_choice(state, instructions, criteria)
    choice = ans.get("choice")
    if not choice:
        return None
    # parse "(r,c)"
    try:
        r, c = choice.strip("() ").split(",")
        return {"r": int(r), "c": int(c), "probabilities": ans.get("probabilities")}
    except Exception:
        logger.warning(f"jev gomoku: bad choice {choice!r}")
        return None


# --------------------------------------------------------------------------- backgammon
async def backgammon_jev_move(state: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    from .game_engine import backgammon_legal_moves, backgammon_board_text

    legal = backgammon_legal_moves(state)
    if not legal:
        return None
    # label options by (from -> to)
    criteria = {}
    for frm_kind, a, b in legal[:MAX_OPTIONS]:
        criteria[f"{a}->{b}"] = f"move a checker from point {a} to point {b}"
    if not criteria:
        return None
    instructions = (
        "Which backgammon move should the side to move play? "
        "Pick one of the legal moves listed."
    )
    ans = await ask_choice(backgammon_board_text(state), instructions, criteria)
    choice = ans.get("choice")
    if not choice:
        return None
    try:
        a, b = choice.split("->")
        return {"from": int(a), "to": int(b), "probabilities": ans.get("probabilities")}
    except Exception:
        logger.warning(f"jev backgammon: bad choice {choice!r}")
        return None
