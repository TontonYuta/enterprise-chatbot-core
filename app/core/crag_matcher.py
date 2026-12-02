import difflib
from typing import List, Tuple
from app.core.rag_engine import strip_accents
from app.core.schemas import EntityEntry


def find_crag_entity_candidates(
    raw_query: str,
    entities: List[EntityEntry],
    top_k: int = 3,
    cutoff: float = 0.62,
) -> List[Tuple[EntityEntry, float]]:
    """Find fuzzy/prefix matches against domain entities when exact lookup fails."""
    kw = strip_accents(raw_query.strip().lower())
    if len(kw) < 3 or not entities:
        return []

    scored: List[Tuple[EntityEntry, float]] = []
    for entity in entities:
        names = [entity.canonical_name, *entity.aliases]
        best = 0.0
        for name in names:
            norm_name = strip_accents(name.strip().lower())
            if not norm_name:
                continue
            if norm_name.startswith(kw):
                best = max(best, 0.92)
            else:
                ratio = difflib.SequenceMatcher(None, kw, norm_name).ratio()
                best = max(best, ratio)
        if best >= cutoff:
            scored.append((entity, round(best, 3)))

    scored.sort(key=lambda item: item[1], reverse=True)
    return scored[:top_k]
