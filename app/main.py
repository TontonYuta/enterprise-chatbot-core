from pathlib import Path
from typing import List, Optional
from fastapi import FastAPI, HTTPException, Request, WebSocket
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel

from app.core.auth import CoreAuthMiddleware
from app.core.config import settings
from app.core.live_voice import get_live_voice_config, proxy_live_voice_ws
from app.core.orchestrator import ChatbotOrchestrator
from app.core.plugin_manager import discover_plugins, validate_plugin_config
from app.core.schemas import ChatRequest, ChatResponse, KnowledgeItemInput

app = FastAPI(title=settings.APP_NAME, version="1.1.0")
app.add_middleware(
    CoreAuthMiddleware,
    enabled=settings.AUTH_REQUIRED,
    secret_key=settings.AUTH_SECRET_KEY,
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.CORS_ORIGINS,
    allow_credentials=settings.CORS_ORIGINS != ["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)
orchestrator = ChatbotOrchestrator()


class PluginReloadRequest(BaseModel):
    plugin_path: Optional[str] = None


def _apply_verified_identity(req: ChatRequest, request: Request) -> ChatRequest:
    auth_user = getattr(request.state, "auth_user", None)
    if auth_user is None:
        return req
    return req.model_copy(update={"user_role": auth_user.role, "user_name": auth_user.username})


@app.get("/health")
async def health():
    return {
        "status": "healthy",
        "app": settings.APP_NAME,
        "plugin": orchestrator.plugin.plugin_name,
        "auth_required": settings.AUTH_REQUIRED,
    }


@app.get("/api/v1/config")
async def get_plugin_config(request: Request, role: Optional[str] = None):
    auth_user = getattr(request.state, "auth_user", None)
    effective_role = auth_user.role if auth_user else role
    return orchestrator.get_public_config(role=effective_role)


@app.get("/api/v1/rbac/permissions")
async def get_rbac_permissions(request: Request, role: str = "staff"):
    auth_user = getattr(request.state, "auth_user", None)
    effective_role = auth_user.role if auth_user else role
    return orchestrator.rbac.describe_role(
        role=effective_role,
        all_tabs=orchestrator.plugin.tabs,
        all_tools=[t.name for t in orchestrator.tools.list_tools()],
    )


@app.get("/api/v1/plugins")
async def list_plugins():
    return {
        "active_plugin": orchestrator.plugin.plugin_name,
        "active_config_path": str(orchestrator.plugin_path),
        "available": discover_plugins(settings.PLUGINS_DIR),
    }


@app.post("/api/v1/plugins/reload")
async def reload_plugin(payload: PluginReloadRequest):
    target = Path(payload.plugin_path) if payload.plugin_path else orchestrator.plugin_path
    report = validate_plugin_config(target)
    if not report["valid"]:
        raise HTTPException(status_code=422, detail=report)
    cfg = orchestrator.reload_plugin(target)
    return {"status": "reloaded", "plugin": cfg["plugin_name"], "validation": report}


@app.get("/api/v1/telemetry")
async def get_telemetry(limit: int = 20):
    return orchestrator.telemetry.summary(limit=limit)


@app.get("/api/v1/live/config")
async def live_voice_config(request: Request):
    return get_live_voice_config(
        request_scheme=request.url.scheme,
        request_host=request.headers.get("host", ""),
    )


@app.websocket("/api/v1/live/ws")
async def live_voice_ws(websocket: WebSocket):
    await proxy_live_voice_ws(
        websocket,
        system_prompt=orchestrator.plugin.system_prompt,
        phonetic_aliases=orchestrator.plugin.phonetic_aliases,
        entities=orchestrator.plugin.entities,
    )


@app.get("/api/v1/pdf/{filename}")
async def serve_plugin_pdf(filename: str):
    safe_name = Path(filename).name
    target = orchestrator.docs_dir / safe_name
    if not target.exists() or target.suffix.lower() != ".pdf":
        raise HTTPException(status_code=404, detail="PDF not found")
    return FileResponse(str(target), media_type="application/pdf")


@app.post("/api/v1/chat", response_model=ChatResponse)
async def chat(req: ChatRequest, request: Request):
    return await orchestrator.handle_chat(_apply_verified_identity(req, request))


@app.post("/api/v1/chat/stream")
async def chat_stream(req: ChatRequest, request: Request):
    return StreamingResponse(
        orchestrator.stream_chat(_apply_verified_identity(req, request)),
        media_type="text/event-stream",
    )


@app.post("/api/v1/knowledge/ingest")
async def ingest_knowledge(items: List[KnowledgeItemInput]):
    ingested = orchestrator.rag.ingest_items(items)
    orchestrator.rag.index_graph(items, orchestrator.plugin.entities)
    return {"ingested": ingested}
