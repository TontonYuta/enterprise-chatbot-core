from pathlib import Path
from typing import List, Optional
from fastapi import FastAPI, HTTPException, Request, WebSocket
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, StreamingResponse

from app.core.config import settings
from app.core.live_voice import get_live_voice_config, proxy_live_voice_ws
from app.core.orchestrator import ChatbotOrchestrator
from app.core.schemas import ChatRequest, ChatResponse, KnowledgeItemInput

app = FastAPI(title=settings.APP_NAME, version="1.0.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
orchestrator = ChatbotOrchestrator()


@app.get("/health")
async def health():
    return {
        "status": "healthy",
        "app": settings.APP_NAME,
        "plugin": orchestrator.plugin.plugin_name,
    }


@app.get("/api/v1/config")
async def get_plugin_config(role: Optional[str] = None):
    return orchestrator.get_public_config(role=role)


@app.get("/api/v1/rbac/permissions")
async def get_rbac_permissions(role: str = "staff"):
    return orchestrator.rbac.describe_role(
        role=role,
        all_tabs=orchestrator.plugin.tabs,
        all_tools=[t.name for t in orchestrator.tools.list_tools()],
    )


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
async def chat(req: ChatRequest):
    return await orchestrator.handle_chat(req)


@app.post("/api/v1/chat/stream")
async def chat_stream(req: ChatRequest):
    return StreamingResponse(orchestrator.stream_chat(req), media_type="text/event-stream")


@app.post("/api/v1/knowledge/ingest")
async def ingest_knowledge(items: List[KnowledgeItemInput]):
    ingested = orchestrator.rag.ingest_items(items)
    return {"ingested": ingested}
