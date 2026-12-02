import base64
import pytest
from httpx import ASGITransport, AsyncClient

from app.core.key_pool import GeminiKeyPool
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
async def test_plugin_tool_execution(isolated_orchestrator):
    req = ChatRequest(query="Kiểm tra số ngày phép còn lại của mã NV001")
    res = await isolated_orchestrator.handle_chat(req)
    assert res.intent == "TOOL_AND_RAG"
    assert "check_leave_balance" in res.tools_used
    assert "8 ngày" in res.reply_text


@pytest.mark.asyncio
async def test_vision_ocr_attachment(isolated_orchestrator):
    sample_b64 = base64.b64encode(b"fake-png-bytes").decode("ascii")
    req = ChatRequest(query="Đọc hóa đơn này", image_base64=sample_b64, image_mime_type="image/png")
    res = await isolated_orchestrator.handle_chat(req)
    assert res.intent == "VISION_OCR"
    assert res.source_status == "image_analyzed"


def test_gemini_key_pool_rotation():
    pool = GeminiKeyPool(raw_keys="key_b,key_c", primary_key="key_a")
    assert pool.size() == 3
    assert pool.get_key() == "key_a"
    assert pool.rotate_on_error() == "key_b"
    assert pool.rotate_on_error() == "key_c"
    assert pool.rotate_on_error() == "key_a"


@pytest.mark.asyncio
async def test_fastapi_endpoints_and_sse_stream():
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        h = await client.get("/health")
        assert h.status_code == 200
        assert h.json()["status"] == "healthy"

        cfg = await client.get("/api/v1/config")
        assert cfg.status_code == 200
        assert cfg.json()["branding"]["app_title"]
        assert "check_leave_balance" in cfg.json()["tools"]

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
            json={"query": "Mở tab nghỉ phép", "use_web_search": False},
        )
        assert sse_res.status_code == 200
        assert "NAVIGATE_TAB" in sse_res.text

        live_cfg = await client.get("/api/v1/live/config")
        assert live_cfg.status_code == 200
        assert "ws_url" in live_cfg.json()

        tel = await client.get("/api/v1/telemetry")
        assert tel.status_code == 200
        assert tel.json()["total_requests"] >= 2
        assert "avg_latency_ms" in tel.json()
        assert "grounded_rate" in tel.json()
