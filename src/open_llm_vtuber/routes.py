import os
import json
from uuid import uuid4
import numpy as np
from datetime import datetime
from fastapi import APIRouter, WebSocket, UploadFile, File, Response
from starlette.responses import JSONResponse
from starlette.websockets import WebSocketDisconnect
from loguru import logger
from .service_context import ServiceContext
from .websocket_handler import WebSocketHandler
from .proxy_handler import ProxyHandler


def init_client_ws_route(default_context_cache: ServiceContext) -> APIRouter:
    """
    Create and return API routes for handling the `/client-ws` WebSocket connections.

    Args:
        default_context_cache: Default service context cache for new sessions.

    Returns:
        APIRouter: Configured router with WebSocket endpoint.
    """

    router = APIRouter()
    ws_handler = WebSocketHandler(default_context_cache)

    @router.websocket("/client-ws")
    async def websocket_endpoint(websocket: WebSocket):
        """WebSocket endpoint for client connections"""
        await websocket.accept()
        client_uid = str(uuid4())

        try:
            await ws_handler.handle_new_connection(websocket, client_uid)
            await ws_handler.handle_websocket_communication(websocket, client_uid)
        except WebSocketDisconnect:
            await ws_handler.handle_disconnect(client_uid)
        except Exception as e:
            logger.error(f"Error in WebSocket connection: {e}")
            await ws_handler.handle_disconnect(client_uid)
            raise

    return router


def init_proxy_route(server_url: str) -> APIRouter:
    """
    Create and return API routes for handling proxy connections.

    Args:
        server_url: The WebSocket URL of the actual server

    Returns:
        APIRouter: Configured router with proxy WebSocket endpoint
    """
    router = APIRouter()
    proxy_handler = ProxyHandler(server_url)

    @router.websocket("/proxy-ws")
    async def proxy_endpoint(websocket: WebSocket):
        """WebSocket endpoint for proxy connections"""
        try:
            await proxy_handler.handle_client_connection(websocket)
        except Exception as e:
            logger.error(f"Error in proxy connection: {e}")
            raise

    return router


def init_webtool_routes(default_context_cache: ServiceContext) -> APIRouter:
    """
    Create and return API routes for handling web tool interactions.

    Args:
        default_context_cache: Default service context cache for new sessions.

    Returns:
        APIRouter: Configured router with WebSocket endpoint.
    """

    router = APIRouter()

    @router.get("/web-tool")
    async def web_tool_redirect():
        """Redirect /web-tool to /web_tool/index.html"""
        return Response(status_code=302, headers={"Location": "/web-tool/index.html"})

    @router.get("/web_tool")
    async def web_tool_redirect_alt():
        """Redirect /web_tool to /web_tool/index.html"""
        return Response(status_code=302, headers={"Location": "/web-tool/index.html"})

    @router.get("/live2d-models/info")
    async def get_live2d_folder_info():
        """Get information about available Live2D models"""
        live2d_dir = "live2d-models"
        if not os.path.exists(live2d_dir):
            return JSONResponse(
                {"error": "Live2D models directory not found"}, status_code=404
            )

        valid_characters = []
        supported_extensions = [".png", ".jpg", ".jpeg"]

        for entry in os.scandir(live2d_dir):
            if entry.is_dir():
                folder_name = entry.name.replace("\\", "/")
                model3_file = os.path.join(
                    live2d_dir, folder_name, f"{folder_name}.model3.json"
                ).replace("\\", "/")

                if os.path.isfile(model3_file):
                    # Find avatar file if it exists
                    avatar_file = None
                    for ext in supported_extensions:
                        avatar_path = os.path.join(
                            live2d_dir, folder_name, f"{folder_name}{ext}"
                        )
                        if os.path.isfile(avatar_path):
                            avatar_file = avatar_path.replace("\\", "/")
                            break

                    valid_characters.append(
                        {
                            "name": folder_name,
                            "avatar": avatar_file,
                            "model_path": model3_file,
                        }
                    )
        return JSONResponse(
            {
                "type": "live2d-models/info",
                "count": len(valid_characters),
                "characters": valid_characters,
            }
        )

    @router.post("/asr")
    async def transcribe_audio(file: UploadFile = File(...)):
        """
        Endpoint for transcribing audio using the ASR engine
        """
        logger.info(f"Received audio file for transcription: {file.filename}")

        try:
            contents = await file.read()

            # Validate minimum file size
            if len(contents) < 44:  # Minimum WAV header size
                raise ValueError("Invalid WAV file: File too small")

            # Decode the WAV header and get actual audio data
            wav_header_size = 44  # Standard WAV header size
            audio_data = contents[wav_header_size:]

            # Validate audio data size
            if len(audio_data) % 2 != 0:
                raise ValueError("Invalid audio data: Buffer size must be even")

            # Convert to 16-bit PCM samples to float32
            try:
                audio_array = (
                    np.frombuffer(audio_data, dtype=np.int16).astype(np.float32)
                    / 32768.0
                )
            except ValueError as e:
                raise ValueError(
                    f"Audio format error: {str(e)}. Please ensure the file is 16-bit PCM WAV format."
                )

            # Validate audio data
            if len(audio_array) == 0:
                raise ValueError("Empty audio data")

            text = await default_context_cache.asr_engine.async_transcribe_np(
                audio_array
            )
            logger.info(f"Transcription result: {text}")
            return {"text": text}

        except ValueError as e:
            logger.error(f"Audio format error: {e}")
            return Response(
                content=json.dumps({"error": str(e)}),
                status_code=400,
                media_type="application/json",
            )
        except Exception as e:
            logger.error(f"Error during transcription: {e}")
            return Response(
                content=json.dumps(
                    {"error": "Internal server error during transcription"}
                ),
                status_code=500,
                media_type="application/json",
            )

    @router.websocket("/tts-ws")
    async def tts_endpoint(websocket: WebSocket):
        """WebSocket endpoint for TTS generation"""
        await websocket.accept()
        logger.info("TTS WebSocket connection established")

        try:
            while True:
                data = await websocket.receive_json()
                text = data.get("text")
                if not text:
                    continue

                logger.info(f"Received text for TTS: {text}")

                # Split text into sentences
                sentences = [s.strip() for s in text.split(".") if s.strip()]

                try:
                    # Generate and send audio for each sentence
                    for sentence in sentences:
                        sentence = sentence + "."  # Add back the period
                        file_name = f"{datetime.now().strftime('%Y%m%d_%H%M%S')}_{str(uuid4())[:8]}"
                        audio_path = (
                            await default_context_cache.tts_engine.async_generate_audio(
                                text=sentence, file_name_no_ext=file_name
                            )
                        )
                        logger.info(
                            f"Generated audio for sentence: {sentence} at: {audio_path}"
                        )

                        await websocket.send_json(
                            {
                                "status": "partial",
                                "audioPath": audio_path,
                                "text": sentence,
                            }
                        )

                    # Send completion signal
                    await websocket.send_json({"status": "complete"})

                except Exception as e:
                    logger.error(f"Error generating TTS: {e}")
                    await websocket.send_json({"status": "error", "message": str(e)})

        except WebSocketDisconnect:
            logger.info("TTS WebSocket client disconnected")
        except Exception as e:
            logger.error(f"Error in TTS WebSocket connection: {e}")
            await websocket.close()

    return router


def init_game_routes(default_context_cache: ServiceContext) -> APIRouter:
    """Game endpoints for the gomoku / backgammon page.

    The page never sees the LLM key: it POSTs the board state here and the
    server asks the same LLM that powers the VTuber for a move.
    """
    from fastapi import Request

    router = APIRouter()

    def _ai() -> "GameAI":
        from .game_engine import GameAI
        import os

        # Dedicated free model for game moves (env vars override the VTuber LLM).
        # GAME_LLM_BASE / GAME_LLM_KEY / GAME_LLM_MODEL / GAME_LLM_TOOLS=1
        env_base = os.environ.get("GAME_LLM_BASE")
        if env_base:
            return GameAI(
                base_url=env_base,
                api_key=os.environ.get("GAME_LLM_KEY", ""),
                model=os.environ.get("GAME_LLM_MODEL", ""),
                use_tools=os.environ.get("GAME_LLM_TOOLS", "0") == "1",
            )

        cfg = default_context_cache.config
        llm_cfg = None
        # real path: character_config.agent_config.llm_configs.openai_compatible_llm
        try:
            pool = cfg.character_config.agent_config.llm_configs
            llm_cfg = getattr(pool, "openai_compatible_llm", None)
        except Exception:
            pass
        if llm_cfg is None:
            raise RuntimeError("no openai_compatible_llm config found")
        return GameAI(
            base_url=str(getattr(llm_cfg, "base_url", "")),
            api_key=str(getattr(llm_cfg, "llm_api_key", "")),
            model=str(getattr(llm_cfg, "model", "")),
        )

    @router.post("/api/game/new")
    async def game_new(payload: dict):
        from .game_engine import gomoku_new, backgammon_new

        game = (payload or {}).get("game", "gomoku")
        if game == "gomoku":
            return JSONResponse({"ok": True, "board": gomoku_new(), "size": 15})
        if game == "backgammon":
            import random

            dice = [random.randint(1, 6), random.randint(1, 6)]
            return JSONResponse({"ok": True, "state": backgammon_new(dice)})
        return JSONResponse({"ok": False, "error": f"unknown game {game}"}, status_code=400)

    @router.post("/api/game/move")
    async def game_move(payload: dict):
        from .game_engine import (
            gomoku_ai_move,
            gomoku_check,
            backgammon_ai_move,
        )
        from .game_engine_jev import gomoku_jev_move, backgammon_jev_move

        game = (payload or {}).get("game", "gomoku")
        backend = os.environ.get("GAME_BACKEND", "llm")  # "llm" | "jev"
        try:
            if game == "gomoku":
                board = payload.get("board")
                player = int(payload.get("player", 2))
                if not board:
                    return JSONResponse({"ok": False, "error": "missing board"}, status_code=400)
                res = None
                if backend == "jev":
                    try:
                        jev = await gomoku_jev_move(board, player)
                        if jev:
                            res = {"ok": True, "r": jev["r"], "c": jev["c"], "say": ""}
                    except Exception as e:
                        logger.warning(f"jev gomoku failed, falling back: {e}")
                if res is None:
                    ai = _ai()
                    res = await gomoku_ai_move(ai, board, player)
                if res.get("ok"):
                    # client will place the stone; also report win state
                    b = [row[:] for row in board]
                    b[res["r"]][res["c"]] = player
                    res["win"] = gomoku_check(b)
                return JSONResponse(res)
            if game == "backgammon":
                state = payload.get("state")
                if not state:
                    return JSONResponse({"ok": False, "error": "missing state"}, status_code=400)
                if backend == "jev":
                    try:
                        jev = await backgammon_jev_move(state)
                        if jev:
                            return JSONResponse({"ok": True, "from": jev["from"], "to": jev["to"], "say": ""})
                    except Exception as e:
                        logger.warning(f"jev backgammon failed, falling back: {e}")
                ai = _ai()
                return JSONResponse(await backgammon_ai_move(ai, state))
            return JSONResponse({"ok": False, "error": f"unknown game {game}"}, status_code=400)
        except Exception as e:
            logger.error(f"game_move failed: {e}")
            return JSONResponse({"ok": False, "error": str(e)}, status_code=500)

    @router.post("/api/game/say")
    async def game_say(payload: dict):
        from .game_engine import game_chat

        try:
            return JSONResponse({"ok": True, "text": await game_chat(_ai(), str((payload or {}).get("text", "")))})
        except Exception as e:
            logger.error(f"game_say failed: {e}")
            return JSONResponse({"ok": False, "error": str(e)}, status_code=500)

    return router
