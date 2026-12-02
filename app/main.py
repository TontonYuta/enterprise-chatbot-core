from typing import List
from fastapi import FastAPI
from fastapi.responses import StreamingResponse

from app.core.config import settings
from app.core.orchestrator import ChatbotOrchestrator
from app.core.schemas import ChatRequest, ChatResponse, KnowledgeItemInput

app = FastAPI(title=settings.APP_NAME, version="1.0.0")
orchestrator = ChatbotOrchestrator()


@app.get("/health")
async def health():
    return {
        "status": "healthy",
        "app": settings.APP_NAME,
        "plugin": orchestrator.plugin.plugin_name,
    }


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
