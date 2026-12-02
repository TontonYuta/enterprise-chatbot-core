import json
from pathlib import Path
from typing import AsyncGenerator, List, Optional

from app.core.config import settings
from app.core.crag_matcher import find_crag_entity_candidates
from app.core.evidence_validator import validate_evidence_grounding
from app.core.rag_engine import HybridRagEngine
from app.core.schemas import ChatRequest, ChatResponse, DomainPluginConfig, KnowledgeItemInput, RagChunk
from app.core.semantic_router import route_semantic_tab


class ChatbotOrchestrator:
    """Domain-agnostic orchestrator driven by DomainPluginConfig + HybridRagEngine."""

    def __init__(
        self,
        plugin_path: Optional[Path] = None,
        rag_engine: Optional[HybridRagEngine] = None,
    ) -> None:
        self.plugin_path = Path(plugin_path or settings.PLUGIN_CONFIG_PATH)
        self.plugin = self._load_plugin(self.plugin_path)
        self.rag = rag_engine or HybridRagEngine()
        self._bootstrap_plugin_knowledge()

    def _load_plugin(self, path: Path) -> DomainPluginConfig:
        raw = json.loads(path.read_text(encoding="utf-8"))
        return DomainPluginConfig(**raw)

    def _bootstrap_plugin_knowledge(self) -> None:
        kb_file = self.plugin_path.parent / self.plugin.knowledge_file
        if not kb_file.exists():
            return
        raw_items = json.loads(kb_file.read_text(encoding="utf-8"))
        items = [KnowledgeItemInput(**item) for item in raw_items]
        if items:
            self.rag.ingest_items(items)

    def _synthesize_grounded_reply(self, query: str, chunks: List[RagChunk]) -> str:
        if settings.GEMINI_API_KEY:
            try:
                from google import genai

                client = genai.Client(api_key=settings.GEMINI_API_KEY)
                context_block = "\n\n".join(
                    f"[{c.source_doc}" + (f" · tr.{c.page}" if c.page else "") + f"]\n{c.content}"
                    for c in chunks
                )
                prompt = (
                    f"{self.plugin.system_prompt}\n\n"
                    f"NGUON TAI LIEU NOI BO:\n{context_block}\n\n"
                    f"CAU HOI: {query}\n\n"
                    "Chi tra loi dua tren nguon tai lieu tren, kem trich dan [Ten tai lieu · tr.X]."
                )
                resp = client.models.generate_content(model=settings.GEMINI_MODEL, contents=prompt)
                if resp and resp.text:
                    return resp.text.strip()
            except Exception:
                pass

        # Deterministic extractive synthesis fallback (offline / no API key)
        bullets = []
        for ch in chunks:
            cite = f"{ch.source_doc} · tr.{ch.page}" if ch.page else ch.source_doc
            bullets.append(f"- {ch.content} *([{cite}])*" )
        return "Dựa trên tài liệu nội bộ đã xác thực:\n\n" + "\n".join(bullets)

    async def handle_chat(self, req: ChatRequest) -> ChatResponse:
        # 1. Semantic Tab / Form Navigation
        nav_res = route_semantic_tab(req.query, self.plugin.tabs, session_id=req.session_id)
        if nav_res is not None:
            return nav_res

        # 2. Hybrid RAG Retrieval + Evidence Validation
        chunks = self.rag.search(req.query, top_k=4)
        grounded, reason = validate_evidence_grounding(req.query, chunks)
        if grounded:
            reply = self._synthesize_grounded_reply(req.query, chunks)
            return ChatResponse(
                intent="KNOWLEDGE_QA",
                reply_text=reply,
                answer_type="rag_answer",
                source_status="grounded",
                confidence=min(1.0, max(0.5, chunks[0].score + 0.35)),
                session_id=req.session_id,
                sources=chunks,
                suggested_chips=self.plugin.suggested_chips[:3],
            )

        # 3. CRAG Fuzzy Typo Suggestion for short unknown entity terms
        if len(req.query.strip().split()) <= 4:
            candidates = find_crag_entity_candidates(req.query, self.plugin.entities)
            if candidates:
                lines = [
                    f"- **{ent.canonical_name}** ({ent.category}): {ent.summary}"
                    for ent, _ in candidates
                ]
                return ChatResponse(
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
                )

        # 4. Safe Abstention when no grounded evidence exists
        return ChatResponse(
            intent="SAFE_ABSTENTION",
            reply_text=self.plugin.abstention_message,
            answer_type="safe_abstention",
            source_status=reason,
            confidence=1.0,
            session_id=req.session_id,
            suggested_chips=self.plugin.suggested_chips[:3],
        )

    async def stream_chat(self, req: ChatRequest) -> AsyncGenerator[str, None]:
        yield f"data: {json.dumps({'type': 'status', 'step': 'Đang kiểm chứng tài liệu nội bộ...'}, ensure_ascii=False)}\n\n"
        result = await self.handle_chat(req)
        yield f"data: {json.dumps({'type': 'done', 'payload': result.model_dump()}, ensure_ascii=False)}\n\n"
