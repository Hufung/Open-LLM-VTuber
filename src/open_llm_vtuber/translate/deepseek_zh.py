"""ja -> zh subtitle translator using the same OpenAI-compatible backend as the LLM.

Added for the Mai VTuber setup: the LLM speaks Japanese (TTS), while the
on-screen subtitle (display_text) shows Chinese.

`translate` is called from inside the asyncio conversation loop, so the HTTP
call MUST be async -- a synchronous httpx.post here blocks the whole event
loop for the round-trip (this stalled the reply stream during testing).
"""
import re
from typing import Optional

import httpx
from loguru import logger

from .translate_interface import TranslateInterface


class DeepSeekZhTranslate(TranslateInterface):
    """Translate Japanese text to Chinese via an OpenAI-compatible LLM endpoint."""

    def __init__(
        self,
        base_url: str,
        api_key: str,
        model: str = "deepseek-v4.1-flash",
        timeout: float = 20.0,
    ):
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.model = model
        self.timeout = timeout
        self._client: Optional[httpx.AsyncClient] = None

    def translate(self, text: str) -> str:
        """Sync API kept for compatibility; prefer `atranslate` in async code."""
        return _sync_translate(self, text)

    async def atranslate(self, text: str) -> str:
        return await _async_translate(self, text)


def _need_translate(text: str) -> bool:
    return bool(re.sub(r"[\s.,!?，。！？、…！」』）】\-~～ー]", "", text or ""))


async def _async_translate(engine: DeepSeekZhTranslate, text: str) -> str:
    text = (text or "").strip()
    if not text or not _need_translate(text):
        return text
    if engine._client is None:
        engine._client = httpx.AsyncClient(timeout=engine.timeout)
    try:
        resp = await engine._client.post(
            f"{engine.base_url}/chat/completions",
            headers={
                "Authorization": f"Bearer {engine.api_key}",
                "Content-Type": "application/json",
            },
            json={
                "model": engine.model,
                "messages": [
                    {
                        "role": "system",
                        "content": (
                            "你是翻譯。把以下日文翻譯成繁體中文，只輸出譯文，"
                            "不要解釋、不要加引號。保留語氣（冷淡、傲嬌、輕微毒舌）。"
                        ),
                    },
                    {"role": "user", "content": text},
                ],
                "temperature": 0.2,
                "max_tokens": 300,
            },
        )
        resp.raise_for_status()
        data = resp.json()
        out = (data["choices"][0]["message"]["content"] or "").strip()
        return out or text
    except Exception as e:  # never kill the reply stream over a subtitle
        logger.warning(f"[zh-subtitle] translate failed: {e}; falling back to original")
        return text


def _sync_translate(engine: DeepSeekZhTranslate, text: str) -> str:
    text = (text or "").strip()
    if not text or not _need_translate(text):
        return text
    try:
        resp = httpx.post(
            f"{engine.base_url}/chat/completions",
            headers={
                "Authorization": f"Bearer {engine.api_key}",
                "Content-Type": "application/json",
            },
            json={
                "model": engine.model,
                "messages": [
                    {
                        "role": "system",
                        "content": (
                            "你是翻譯。把以下日文翻譯成繁體中文，只輸出譯文，"
                            "不要解釋、不要加引號。保留語氣（冷淡、傲嬌、輕微毒舌）。"
                        ),
                    },
                    {"role": "user", "content": text},
                ],
                "temperature": 0.2,
                "max_tokens": 300,
            },
            timeout=engine.timeout,
        )
        resp.raise_for_status()
        data = resp.json()
        out = (data["choices"][0]["message"]["content"] or "").strip()
        return out or text
    except Exception as e:
        logger.warning(f"[zh-subtitle] translate failed: {e}; falling back to original")
        return text
