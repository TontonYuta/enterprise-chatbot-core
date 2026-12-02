import pytest
from httpx import ASGITransport, AsyncClient

from app.core.orchestrator import ChatbotOrchestrator
from app.core.rag_engine import HybridRagEngine
from app.core.schemas import ChatRequest
from app.main import app


@pytest.fixture
def isolated_orchestrator(tmp_path):
    rag = HybridRagEngine(db_path=tmp_path / "test_kb.db")
    return ChatbotOrchestrator(rag_engine=rag)


@pytest.mark.asyncio
async def test_hybrid_rag_grounded_answer(isolated_orchestrator):
    req = ChatRequest(query="Nhân viên chính thức được nghỉ phép năm bao nhiêu ngày?")
    res = await isolated_orchestrator.handle_chat(req)
    assert res.intent == "KNOWLEDGE_QA"
    assert res.source_status == "grounded"
    assert "12 ngày" in res.reply_text
    assert len(res.sources) >= 1
    assert res.sources[0].source_doc == "Quy chế Nhân sự 2026"
    assert res.sources[0].page == 5


@pytest.mark.asyncio
async def test_topic_overlap_guard_safe_abstention(isolated_orchestrator):
    req = ChatRequest(query="Giá cổ phiếu công ty X hôm nay tăng hay giảm?")
    res = await isolated_orchestrator.handle_chat(req)
    assert res.intent == "SAFE_ABSTENTION"
    assert res.answer_type == "safe_abstention"
    assert len(res.sources) == 0


@pytest.mark.asyncio
async def test_crag_fuzzy_typo_suggestion(isolated_orchestrator):
    req = ChatRequest(query="congg tacc phi")
    res = await isolated_orchestrator.handle_chat(req)
    assert res.intent == "TYPO_SUGGESTION"
    assert res.answer_type == "corrective_clarification"
    assert "Công tác phí" in res.reply_text


@pytest.mark.asyncio
async def test_semantic_navigation_plugin_tab(isolated_orchestrator):
    req = ChatRequest(query="Mở form nghỉ phép giúp tôi")
    res = await isolated_orchestrator.handle_chat(req)
    assert res.intent == "NAVIGATE_TAB"
    assert res.card is not None
    assert res.card.target_tab == "leave_form"
    assert res.card.data.get("openModal") == "create_leave_request"


@pytest.mark.asyncio
async def test_fastapi_endpoints_and_sse_stream():
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        h = await client.get("/health")
        assert h.status_code == 200
        assert h.json()["status"] == "healthy"

        chat_res = await client.post(
            "/api/v1/chat",
            json={"query": "Phụ cấp lưu trú công tác phí nội địa tối đa bao nhiêu?"},
        )
        assert chat_res.status_code == 200
        body = chat_res.json()
        assert body["intent"] == "KNOWLEDGE_QA"
        assert "350.000" in body["reply_text"]

        sse_res = await client.post(
            "/api/v1/chat/stream",
            json={"query": "Mở tab nghỉ phép"},
        )
        assert sse_res.status_code == 200
        assert "NAVIGATE_TAB" in sse_res.text
