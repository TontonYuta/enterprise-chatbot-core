from typing import List, Tuple
from app.core.rag_engine import tokenize_meaningful
from app.core.schemas import RagChunk


def validate_evidence_grounding(
    query: str,
    chunks: List[RagChunk],
    min_chunks: int = 1,
) -> Tuple[bool, str]:
    """
    Ensure retrieved chunks provide sufficient lexical grounding for the query
    before synthesizing an answer (prevents unsupported answers).
    """
    if len(chunks) < min_chunks:
        return False, "insufficient_chunks"

    q_tokens = set(tokenize_meaningful(query))
    if not q_tokens:
        return True, "ok"

    evidence_tokens = set()
    for ch in chunks:
        evidence_tokens.update(tokenize_meaningful(f"{ch.source_doc} {ch.content}"))

    overlap = len(q_tokens & evidence_tokens) / len(q_tokens)
    if overlap < 0.35:
        return False, "low_evidence_overlap"
    return True, "ok"
