import asyncio
import json
from typing import Dict
from fastapi import WebSocket, WebSocketDisconnect

from app.core.config import settings
from app.core.key_pool import key_pool


def get_live_voice_config(request_scheme: str = "http", request_host: str = "") -> Dict[str, object]:
    if settings.BACKEND_PUBLIC_URL:
        ws_origin = (
            "wss://" if settings.BACKEND_PUBLIC_URL.startswith("https://") else "ws://"
        ) + settings.BACKEND_PUBLIC_URL.split("://", 1)[1]
    elif request_host:
        ws_scheme = "wss" if request_scheme == "https" else "ws"
        ws_origin = f"{ws_scheme}://{request_host}"
    else:
        ws_origin = ""

    return {
        "enabled": key_pool.has_keys,
        "model": settings.GEMINI_LIVE_MODEL,
        "ws_url": f"{ws_origin}/api/v1/live/ws" if ws_origin else "/api/v1/live/ws",
    }


async def proxy_live_voice_ws(websocket: WebSocket, system_prompt: str = "") -> None:
    """Bidirectional WebSocket bridge between browser and Gemini Live API."""
    await websocket.accept()
    api_key = key_pool.get_key()
    if not api_key:
        await websocket.send_json({"type": "error", "message": "GEMINI_API_KEY chưa được cấu hình cho Live Voice."})
        await websocket.close(code=1008)
        return

    import websockets

    gemini_ws_url = (
        "wss://generativelanguage.googleapis.com/ws/"
        "google.ai.generativelanguage.v1beta.GenerativeService.BidiGenerateContent"
        f"?key={api_key}"
    )

    try:
        async with websockets.connect(gemini_ws_url) as upstream:
            setup_payload = {
                "setup": {
                    "model": f"models/{settings.GEMINI_LIVE_MODEL}",
                    "generationConfig": {"responseModalities": ["AUDIO"]},
                    "systemInstruction": {
                        "parts": [{"text": system_prompt or "Bạn là trợ lý giọng nói nội bộ."}]
                    },
                }
            }
            await upstream.send(json.dumps(setup_payload))

            async def client_to_gemini() -> None:
                while True:
                    msg = await websocket.receive_text()
                    await upstream.send(msg)

            async def gemini_to_client() -> None:
                async for msg in upstream:
                    if isinstance(msg, bytes):
                        await websocket.send_bytes(msg)
                    else:
                        await websocket.send_text(msg)

            await asyncio.gather(client_to_gemini(), gemini_to_client())
    except WebSocketDisconnect:
        return
    except Exception as exc:
        key_pool.rotate_on_error()
        try:
            await websocket.send_json({"type": "error", "message": str(exc)})
            await websocket.close(code=1011)
        except Exception:
            pass
