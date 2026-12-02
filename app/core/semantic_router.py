from typing import List, Optional
from app.core.config import settings
from app.core.rag_engine import cosine_sim, hashed_bow_embedding, strip_accents
from app.core.schemas import ActionCard, ChatResponse, TabRouteConfig

_INQUIRY_MARKERS = (
    "là gì", "bao nhiêu", "như thế nào", "tại sao", "vì sao",
    "điều kiện", "quy trình", "hạn mức", "khi nào", "?",
)


def is_knowledge_inquiry(query: str) -> bool:
    norm = query.strip().lower()
    return any(m in norm for m in _INQUIRY_MARKERS)


def route_semantic_tab(
    query: str,
    tabs: List[TabRouteConfig],
    session_id: str = "default",
    threshold: Optional[float] = None,
) -> Optional[ChatResponse]:
    """Route UI navigation commands using plugin-configured tabs & prototypes."""
    clean_q = query.strip()
    if not clean_q or len(clean_q) > 180 or not tabs or is_knowledge_inquiry(clean_q):
        return None

    q_norm = strip_accents(clean_q.lower())
    q_vec = hashed_bow_embedding(clean_q)
    min_sim = settings.NAV_SIMILARITY_THRESHOLD if threshold is None else threshold

    best_tab: Optional[TabRouteConfig] = None
    best_score = 0.0

    for tab in tabs:
        cue_hit = any(strip_accents(c.lower()) in q_norm for c in tab.cues)
        if cue_hit:
            best_tab = tab
            best_score = 1.0
            break
        for proto in tab.prototypes:
            sim = cosine_sim(q_vec, hashed_bow_embedding(proto))
            if sim > best_score:
                best_score = sim
                best_tab = tab

    if not best_tab or best_score < min_sim:
        return None

    card = ActionCard(
        card_type=f"{best_tab.tab_id}_navigation",
        title=best_tab.title,
        summary=best_tab.description,
        target_tab=best_tab.tab_id,
        primary_action_label=best_tab.action_label,
        primary_action_type="NAVIGATE_TAB",
        data={"targetTab": best_tab.tab_id, "openModal": best_tab.open_modal},
    )
    return ChatResponse(
        intent="NAVIGATE_TAB",
        reply_text=best_tab.reply_template,
        answer_type="navigation",
        source_status="system_navigation",
        confidence=round(best_score, 3),
        session_id=session_id,
        card=card,
    )
