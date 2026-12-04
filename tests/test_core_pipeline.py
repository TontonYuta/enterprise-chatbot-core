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

        rbac_guest = await client.get("/api/v1/rbac/permissions", params={"role": "guest"})
        assert rbac_guest.status_code == 200
        assert rbac_guest.json()["allowed_tabs"] == ["leave_form"]
        assert rbac_guest.json()["allowed_tools"] == []

        guest_cfg = await client.get("/api/v1/config", params={"role": "guest"})
        assert guest_cfg.status_code == 200
        assert [t["tab_id"] for t in guest_cfg.json()["tabs"]] == ["leave_form"]


def test_dynamic_lightrag_graph_retrieval(tmp_path):
    from app.core.rag_engine import HybridRagEngine
    from app.core.schemas import EntityEntry, KnowledgeItemInput

    engine = HybridRagEngine(db_path=tmp_path / "graph_test.db")
    entities = [
        EntityEntry(
            canonical_name="Nghỉ phép năm",
            aliases=["annual leave", "phep nam"],
            category="Nhân sự",
            summary="Tối thiểu 12 ngày phép năm hưởng nguyên lương.",
        )
    ]
    items = [
        KnowledgeItemInput(
            doc_id="hr_doc_1",
            source_doc="Sổ tay nhân sự",
            page=3,
            content="Chế độ nghỉ phép năm áp dụng tối thiểu 12 ngày có hưởng lương cho nhân viên chính thức.",
        )
    ]
    engine.ingest_items(items)
    indexed = engine.index_graph(items, entities)
    assert indexed >= 1
    graph_hits = engine.graph_store.query_graph("annual leave là gì?", top_k=3)
    assert len(graph_hits) >= 1
    assert any("12 ngày" in h.content for h in graph_hits)


def test_live_voice_transcript_merge_and_phonetic_normalization():
    from app.core.live_voice import append_transcript_chunk, normalize_spoken_query
    from app.core.schemas import EntityEntry

    merged = append_transcript_chunk("Kiểm tra", "Kiểm tra phep nam")
    assert merged == "Kiểm tra phep nam"
    merged2 = append_transcript_chunk(merged, "của tôi")
    assert merged2 == "Kiểm tra phep nam của tôi"

    normalized = normalize_spoken_query(
        "Tra cứu chế độ phep nam và axetamol",
        phonetic_aliases={"phep nam": "Nghỉ phép năm"},
        entities=[EntityEntry(canonical_name="Paracetamol", aliases=[], category="Thuốc", summary="Hạ sốt")],
    )
    assert "Nghỉ phép năm" in normalized
    assert "Paracetamol" in normalized


@pytest.mark.asyncio
async def test_rbac_blocks_unauthorized_tab_and_tool_for_guest():
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        # Guest is NOT allowed to navigate to expense_claim tab
        res_tab = await client.post(
            "/api/v1/chat",
            json={"query": "Mở tab công tác phí", "user_role": "guest"},
        )
        assert res_tab.status_code == 200
        assert res_tab.json()["intent"] != "NAVIGATE_TAB"

        # Guest is NOT allowed to execute tools
        res_tool = await client.post(
            "/api/v1/chat",
            json={"query": "Kiểm tra số ngày phép còn lại của mã NV001", "user_role": "guest"},
        )
        assert res_tool.status_code == 200
        assert res_tool.json()["tools_used"] == []


def test_plugin_scaffold_validate_discover_and_hot_reload(tmp_path):
    from app.core.orchestrator import ChatbotOrchestrator
    from app.core.plugin_manager import discover_plugins, scaffold_plugin, validate_plugin_config
    from app.core.rag_engine import HybridRagEngine

    cfg_path = scaffold_plugin(
        tmp_path,
        "vstep_tutor",
        app_title="Trợ Lý Luyện Thi VSTEP",
        domain_description="Ôn luyện 4 kỹ năng VSTEP B1-B2-C1",
    )
    report = validate_plugin_config(cfg_path)
    assert report["valid"] is True
    assert report["plugin_name"] == "Trợ Lý Luyện Thi VSTEP"

    found = discover_plugins(tmp_path)
    assert len(found) == 1
    assert found[0]["plugin_id"] == "vstep_tutor"

    orch = ChatbotOrchestrator(
        plugin_path=cfg_path,
        rag_engine=HybridRagEngine(db_path=tmp_path / "kb.db"),
    )
    assert orch.plugin.plugin_name == "Trợ Lý Luyện Thi VSTEP"
    assert "check_system_status" in [t.name for t in orch.tools.list_tools()]

    reloaded = orch.reload_plugin(cfg_path)
    assert reloaded["plugin_name"] == "Trợ Lý Luyện Thi VSTEP"


@pytest.mark.asyncio
async def test_core_auth_middleware_enforces_token_and_prevents_role_spoofing():
    from fastapi import FastAPI, Request
    from app.core.auth import CoreAuthMiddleware, issue_access_token, verify_access_token

    secret = "super-secret-production-key-2026"
    guest_tok = issue_access_token("guest_user", "guest", secret, ttl_seconds=120)
    admin_tok = issue_access_token("admin_user", "admin", secret, ttl_seconds=120)
    assert verify_access_token(guest_tok, secret).role == "guest"
    assert verify_access_token("bad.token", secret) is None

    secured = FastAPI()
    secured.add_middleware(CoreAuthMiddleware, enabled=True, secret_key=secret)

    @secured.post("/api/v1/chat")
    async def secured_chat(request: Request):
        return {"role": request.state.auth_user.role, "user": request.state.auth_user.username}

    @secured.post("/api/v1/knowledge/ingest")
    async def secured_ingest():
        return {"ok": True}

    async with AsyncClient(transport=ASGITransport(app=secured), base_url="http://test") as client:
        # Missing token -> 401
        r_unauth = await client.post("/api/v1/chat")
        assert r_unauth.status_code == 401

        # Guest token -> cannot call admin ingest (403)
        r_forbid = await client.post(
            "/api/v1/knowledge/ingest",
            headers={"Authorization": f"Bearer {guest_tok}"},
        )
        assert r_forbid.status_code == 403

        # Guest token on /chat -> server enforces verified role 'guest'
        r_guest = await client.post(
            "/api/v1/chat",
            headers={"Authorization": f"Bearer {guest_tok}"},
        )
        assert r_guest.status_code == 200
        assert r_guest.json()["role"] == "guest"

        # Admin token -> allowed on /knowledge/ingest (200)
        r_admin = await client.post(
            "/api/v1/knowledge/ingest",
            headers={"Authorization": f"Bearer {admin_tok}"},
        )
        assert r_admin.status_code == 200
