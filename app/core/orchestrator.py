import json
import time
from pathlib import Path
from typing import AsyncGenerator, Dict, List, Optional

from app.core.config import settings
from app.core.crag_matcher import find_crag_entity_candidates
from app.core.evidence_validator import validate_evidence_grounding
from app.core.key_pool import key_pool
from app.core.live_voice import normalize_spoken_query
from app.core.pdf_ingestor import extract_pdf_chunks
from app.core.rag_engine import HybridRagEngine
from app.core.rbac import RbacPolicyEngine
from app.core.schemas import ChatRequest, ChatResponse, DomainPluginConfig, KnowledgeItemInput, RagChunk
from app.core.semantic_router import route_semantic_tab
from app.core.telemetry import TelemetryStore
from app.core.tool_registry import ToolRegistry
from app.core.vision_ocr import analyze_uploaded_image
from app.core.web_search import search_web_chunks


class ChatbotOrchestrator:
    """Domain-agnostic orchestrator driven by DomainPluginConfig + HybridRagEngine + ToolRegistry."""

    def __init__(
        self,
        plugin_path: Optional[Path] = None,
        rag_engine: Optional[HybridRagEngine] = None,
        telemetry: Optional[TelemetryStore] = None,
    ) -> None:
        self.plugin_path = Path(plugin_path or settings.PLUGIN_CONFIG_PATH)
        self.plugin = self._load_plugin(self.plugin_path)
        self.rag = rag_engine or HybridRagEngine()
        self.telemetry = telemetry or TelemetryStore(db_path=self.rag.db_path)
        self.tools = ToolRegistry()
        self.rbac = RbacPolicyEngine(self.plugin.rbac_policies)
        self.docs_dir = self.plugin_path.parent / self.plugin.docs_dir
        self._bootstrap_plugin()

    def _load_plugin(self, path: Path) -> DomainPluginConfig:
        raw = json.loads(path.read_text(encoding="utf-8"))
        return DomainPluginConfig(**raw)

    def _bootstrap_plugin(self) -> None:
        items: List[KnowledgeItemInput] = []
        kb_file = self.plugin_path.parent / self.plugin.knowledge_file
        if kb_file.exists():
            raw_items = json.loads(kb_file.read_text(encoding="utf-8"))
            items.extend(KnowledgeItemInput(**item) for item in raw_items)

        items.extend(extract_pdf_chunks(self.docs_dir))
        if items:
            self.rag.ingest_items(items)
            self.rag.index_graph(items, self.plugin.entities)

        tools_file = self.plugin_path.parent / self.plugin.tools_module
        self.tools.load_from_plugin(tools_file)

    def reload_plugin(self, plugin_path: Optional[Path] = None) -> Dict[str, object]:
        """Hot-reload or switch active domain plugin cleanly without restarting core."""
        target = Path(plugin_path or self.plugin_path)
        self.plugin_path = target
        self.plugin = self._load_plugin(target)
        self.docs_dir = target.parent / self.plugin.docs_dir
        self.rag.clear()
        self.tools = ToolRegistry()
        self.rbac = RbacPolicyEngine(self.plugin.rbac_policies)
        self._bootstrap_plugin()
        return self.get_public_config()

    def get_public_config(self, role: Optional[str] = None) -> Dict[str, object]:
        pdf_files = sorted(p.name for p in self.docs_dir.glob("*.pdf")) if self.docs_dir.exists() else []
        visible_tabs = self.rbac.filter_tabs(role, self.plugin.tabs) if role else self.plugin.tabs
        tool_names = [t.name for t in self.tools.list_tools()]
        if role:
            tool_names = [t for t in tool_names if self.rbac.can_use_tool(role, t)]
        return {
            "plugin_name": self.plugin.plugin_name,
            "domain_description": self.plugin.domain_description,
            "branding": self.plugin.branding.model_dump(),
            "suggested_chips": self.plugin.suggested_chips,
            "tabs": [t.model_dump() for t in visible_tabs],
            "pdf_docs": pdf_files,
            "tools": tool_names,
            "features": {
                "web_search": bool(settings.SERPER_API_KEY),
                "live_voice": key_pool.has_keys,
                "lightrag_graph": True,
                "rbac": bool(self.plugin.rbac_policies),
            },
        }

    def _synthesize_grounded_reply(
        self,
        query: str,
        chunks: List[RagChunk],
        tool_results: Optional[List[Dict[str, object]]] = None,
    ) -> str:
        if key_pool.has_keys:
            from google import genai

            context_parts: List[str] = []
            for c in chunks:
                label = f"{c.source_doc} · tr.{c.page}" if c.page else c.source_doc
                context_parts.append(f"[{label}]\n{c.content}")
            for tr in (tool_results or []):
                context_parts.append(f"[Tool: {tr['tool']}]\n{json.dumps(tr.get('output', tr.get('error')), ensure_ascii=False)}")

            context_block = "\n\n".join(context_parts)
            prompt = (
                f"{self.plugin.system_prompt}\n\n"
                f"NGUON DU LIEU:\n{context_block}\n\n"
                f"CAU HOI: {query}\n\n"
                "Chi tra loi dua tren nguon du lieu tren, kem trich dan [Ten tai lieu · tr.X]."
            )
            attempts = max(1, key_pool.size())
            for _ in range(attempts):
                api_key = key_pool.get_key()
                try:
                    client = genai.Client(api_key=api_key)
                    resp = client.models.generate_content(model=settings.GEMINI_MODEL, contents=prompt)
                    if resp and resp.text:
                        return resp.text.strip()
                except Exception:
                    key_pool.rotate_on_error()

        sections: List[str] = []
        if tool_results:
            for tr in tool_results:
                out = tr.get("output")
                if isinstance(out, dict) and out.get("summary"):
                    sections.append(f"**[{tr['tool']}]** {out['summary']}")
                else:
                    sections.append(f"**[{tr['tool']}]** `{json.dumps(out, ensure_ascii=False)}`")
        if chunks:
            bullets = []
            for ch in chunks:
                cite = f"{ch.source_doc} · tr.{ch.page}" if ch.page else ch.source_doc
                bullets.append(f"- {ch.content} *([{cite}])*" )
            sections.append("Dựa trên nguồn dữ liệu đã xác thực:\n\n" + "\n".join(bullets))
        return "\n\n".join(sections)

    def _record_and_return(
        self,
        started_at: float,
        req: ChatRequest,
        resp: ChatResponse,
    ) -> ChatResponse:
        latency_ms = int((time.perf_counter() - started_at) * 1000)
        self.telemetry.record(
            session_id=req.session_id,
            intent=resp.intent,
            source_status=resp.source_status,
            latency_ms=latency_ms,
            tools_used=resp.tools_used,
            used_web=req.use_web_search,
            used_vision=bool(req.image_base64),
        )
        return resp

    async def handle_chat(self, req: ChatRequest) -> ChatResponse:
        started_at = time.perf_counter()

        # 0. Vision OCR when image is attached
        if req.image_base64:
            vision_reply = analyze_uploaded_image(
                query=req.query,
                image_base64=req.image_base64,
                mime_type=req.image_mime_type,
                system_prompt=self.plugin.system_prompt,
            )
            return self._record_and_return(
                started_at,
                req,
                ChatResponse(
                    intent="VISION_OCR",
                    reply_text=vision_reply,
                    answer_type="vision_analysis",
                    source_status="image_analyzed",
                    confidence=0.95,
                    session_id=req.session_id,
                    suggested_chips=self.plugin.suggested_chips[:3],
                ),
            )

        normalized_query = normalize_spoken_query(
            req.query,
            phonetic_aliases=self.plugin.phonetic_aliases,
            entities=self.plugin.entities,
        )

        # 1. Semantic Tab / Form Navigation (RBAC-filtered)
        allowed_tabs = self.rbac.filter_tabs(req.user_role, self.plugin.tabs)
        nav_res = route_semantic_tab(normalized_query, allowed_tabs, session_id=req.session_id)
        if nav_res is not None:
            return self._record_and_return(started_at, req, nav_res)

        # 2. Plugin Tool Calling (RBAC-gated) + Hybrid RAG (+ Dynamic LightRAG + optional Web Search)
        raw_tool_results = self.tools.match_and_execute(normalized_query)
        tool_results = [
            tr for tr in raw_tool_results
            if self.rbac.can_use_tool(req.user_role, str(tr.get("tool", "")))
        ]
        tools_used = [str(tr["tool"]) for tr in tool_results if "output" in tr]
        chunks = self.rag.search(normalized_query, top_k=4)
        grounded, reason = validate_evidence_grounding(normalized_query, chunks)

        web_chunks: List[RagChunk] = []
        if req.use_web_search:
            web_chunks = await search_web_chunks(normalized_query, max_results=3)

        combined_chunks = [*(chunks if grounded else []), *web_chunks]
        if combined_chunks or tools_used:
            reply = self._synthesize_grounded_reply(normalized_query, combined_chunks, tool_results=tool_results)
            return self._record_and_return(
                started_at,
                req,
                ChatResponse(
                    intent="WEB_SEARCH_QA" if web_chunks and not grounded else ("TOOL_AND_RAG" if tools_used else "KNOWLEDGE_QA"),
                    reply_text=reply,
                    answer_type="rag_answer",
                    source_status="grounded" if (grounded or web_chunks or tools_used) else reason,
                    confidence=0.95 if tools_used else min(1.0, max(0.5, combined_chunks[0].score + 0.35)),
                    session_id=req.session_id,
                    sources=combined_chunks,
                    tools_used=tools_used,
                    suggested_chips=self.plugin.suggested_chips[:3],
                ),
            )

        # 3. CRAG Fuzzy Typo Suggestion for short unknown entity terms
        if len(req.query.strip().split()) <= 4:
            candidates = find_crag_entity_candidates(req.query, self.plugin.entities)
            if candidates:
                lines = [
                    f"- **{ent.canonical_name}** ({ent.category}): {ent.summary}"
                    for ent, _ in candidates
                ]
                return self._record_and_return(
                    started_at,
                    req,
                    ChatResponse(
                        intent="TYPO_SUGGESTION",
                        reply_text=(
                            f"Không tìm thấy chính xác **\"{req.query.strip()}\"** trong danh mục. "
                            f"Có phải bạn muốn tìm:\n\n" + "\n".join(lines)
                        ),
                        answer_type="corrective_clarification",
                        source_status="crag_fuzzy_candidates",
                        confidence=candidates[0][1],
                        session_id=req.session_id,
                        suggested_chips=[ent.canonical_name for ent, _ in candidates],
                    ),
                )

        # 4. Safe Abstention when no grounded evidence exists
        return self._record_and_return(
            started_at,
            req,
            ChatResponse(
                intent="SAFE_ABSTENTION",
                reply_text=self.plugin.abstention_message,
                answer_type="safe_abstention",
                source_status=reason,
                confidence=1.0,
                session_id=req.session_id,
                suggested_chips=self.plugin.suggested_chips[:3],
            ),
        )

    async def stream_chat(self, req: ChatRequest) -> AsyncGenerator[str, None]:
        step_msg = "Đang tìm kiếm Web & kiểm chứng tài liệu..." if req.use_web_search else "Đang kiểm chứng tài liệu & công cụ nội bộ..."
        yield f"data: {json.dumps({'type': 'status', 'step': step_msg}, ensure_ascii=False)}\n\n"
        result = await self.handle_chat(req)
        yield f"data: {json.dumps({'type': 'done', 'payload': result.model_dump()}, ensure_ascii=False)}\n\n"
