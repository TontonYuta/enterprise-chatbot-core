"""Live Voice WebSocket Bridge with Real-Time Transcript Merging & Phonetic Normalization."""
from __future__ import annotations

import asyncio
import difflib
import json
import re
from typing import Dict, List, Optional

from fastapi import WebSocket, WebSocketDisconnect

from app.core.config import settings
from app.core.key_pool import key_pool
from app.core.schemas import EntityEntry


def append_transcript_chunk(current: str, chunk: str) -> str:
    """Merge incremental ASR transcript chunks without duplicated prefixes or missing spaces."""
    cur = (current or "").strip()
    nxt = (chunk or "").strip()
    if not nxt:
        return cur
    if not cur:
        return nxt
    if nxt.lower().startswith(cur.lower()):
        return nxt
    if cur.lower().endswith(nxt.lower()):
        return cur
    if cur[-1].isalnum() and nxt[0].isalnum():
        return f"{cur} {nxt}"
    return f"{cur}{nxt}"


def normalize_spoken_query(
    query: str,
    phonetic_aliases: Optional[Dict[str, str]] = None,
    entities: Optional[List[EntityEntry]] = None,
) -> str:
    """Normalize ASR phonetic misrecognitions using plugin phonetic_aliases and fuzzy entity matching."""
    text = (query or "").strip()
    if not text:
        return text

    for wrong, canonical in sorted((phonetic_aliases or {}).items(), key=lambda kv: len(kv[0]), reverse=True):
        if not wrong or not canonical:
            continue
        pattern = re.compile(rf"(?<!\w){re.escape(wrong)}(?!\w)", re.IGNORECASE)
        text = pattern.sub(canonical, text)

    if entities:
        canonical_map: Dict[str, str] = {}
        for ent in entities:
            c_low = ent.canonical_name.lower()
            if len(c_low) >= 6 and " " not in c_low:
                canonical_map[c_low] = ent.canonical_name
            for alias in ent.aliases:
                a_low = alias.lower()
                if len(a_low) >= 6 and " " not in a_low:
                    canonical_map[a_low] = ent.canonical_name

        if canonical_map:
            words = text.split()
            rebuilt: List[str] = []
            for raw_word in words:
                stripped = raw_word.strip(".,?!:;()[]\"'")
                low = stripped.lower()
                if len(low) >= 6 and low.isascii() and low.isalpha() and low not in canonical_map:
                    best_ratio = 0.0
                    best_target = None
                    for cand_key, target in canonical_map.items():
                        ratio = difflib.SequenceMatcher(None, low, cand_key).ratio()
                        if (ratio >= 0.74 or (low[-4:] == cand_key[-4:] and ratio >= 0.65)) and ratio > best_ratio:
                            best_ratio = ratio
                            best_target = target
                    if best_target:
                        raw_word = raw_word.replace(stripped, best_target)
                rebuilt.append(raw_word)
            text = " ".join(rebuilt)
    return text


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
        "realtime_transcript": True,
    }


async def proxy_live_voice_ws(
    websocket: WebSocket,
    system_prompt: str = "",
    phonetic_aliases: Optional[Dict[str, str]] = None,
    entities: Optional[List[EntityEntry]] = None,
) -> None:
    """Bidirectional WebSocket bridge between browser and Gemini Live API with real-time transcript events."""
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
                    "inputAudioTranscription": {},
                    "outputAudioTranscription": {},
                    "systemInstruction": {
                        "parts": [{"text": system_prompt or "Bạn là trợ lý giọng nói nội bộ."}]
                    },
                }
            }
            await upstream.send(json.dumps(setup_payload))
            user_transcript_buf = ""

            async def client_to_gemini() -> None:
                while True:
                    msg = await websocket.receive_text()
                    await upstream.send(msg)

            async def gemini_to_client() -> None:
                nonlocal user_transcript_buf
                async for msg in upstream:
                    if isinstance(msg, bytes):
                        await websocket.send_bytes(msg)
                        continue
                    try:
                        parsed = json.loads(msg)
                        sc = parsed.get("serverContent") or {}
                        in_tx = (sc.get("inputTranscription") or {}).get("text")
                        if in_tx:
                            user_transcript_buf = append_transcript_chunk(user_transcript_buf, in_tx)
                            normalized = normalize_spoken_query(user_transcript_buf, phonetic_aliases, entities)
                            await websocket.send_json({"type": "user_transcript", "text": normalized, "final": False})
                        out_tx = (sc.get("outputTranscription") or {}).get("text")
                        if out_tx:
                            await websocket.send_json({"type": "assistant_transcript", "text": out_tx, "final": False})
                        if sc.get("turnComplete") and user_transcript_buf:
                            normalized = normalize_spoken_query(user_transcript_buf, phonetic_aliases, entities)
                            await websocket.send_json({"type": "user_transcript", "text": normalized, "final": True})
                            user_transcript_buf = ""
                    except Exception:
                        pass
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
