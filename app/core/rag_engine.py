import json
import math
import re
import sqlite3
import unicodedata
from pathlib import Path
from typing import Iterable, List, Optional, Set, Tuple

import numpy as np

from app.core.config import settings
from app.core.lightrag_store import DynamicLightRagStore
from app.core.schemas import EntityEntry, KnowledgeItemInput, RagChunk

_STOPWORDS: Set[str] = {
    "la", "gi", "nhu", "the", "nao", "bao", "nhieu", "co", "duoc", "khong",
    "cho", "ve", "cua", "va", "voi", "khi", "trong", "ngoai", "theo", "quy",
    "dinh", "thong", "tin", "huong", "dan", "toi", "ban", "hoi", "muon", "can",
}


def strip_accents(text: str) -> str:
    nfkd = unicodedata.normalize("NFKD", text or "")
    no_accent = "".join(ch for ch in nfkd if not unicodedata.combining(ch))
    return no_accent.replace("đ", "d").replace("Đ", "D")


def tokenize_meaningful(text: str) -> List[str]:
    norm = strip_accents(text.lower())
    tokens = re.findall(r"[a-z0-9]{2,}", norm)
    return [t for t in tokens if t not in _STOPWORDS]


def hashed_bow_embedding(text: str, dims: int = 128) -> np.ndarray:
    """Lightweight deterministic fallback embedding when external embedding API is offline."""
    vec = np.zeros(dims, dtype=np.float32)
    for tok in tokenize_meaningful(text):
        idx = abs(hash(tok)) % dims
        vec[idx] += 1.0
    norm = float(np.linalg.norm(vec))
    if norm > 0:
        vec /= norm
    return vec


def cosine_sim(a: np.ndarray, b: np.ndarray) -> float:
    na = float(np.linalg.norm(a))
    nb = float(np.linalg.norm(b))
    if na == 0.0 or nb == 0.0:
        return 0.0
    return float(np.dot(a, b) / (na * nb))


def compute_topic_overlap(query: str, text: str) -> float:
    q_tokens = set(tokenize_meaningful(query))
    if not q_tokens:
        return 0.0
    d_tokens = set(tokenize_meaningful(text))
    if not d_tokens:
        return 0.0
    return len(q_tokens & d_tokens) / len(q_tokens)


class HybridRagEngine:
    """SQLite FTS5 + Vector Cosine Hybrid Retriever with Topic Overlap Guard."""

    def __init__(self, db_path: Optional[Path] = None) -> None:
        self.db_path = Path(db_path or settings.KNOWLEDGE_DB_PATH)
        self._init_schema()
        self.graph_store = DynamicLightRagStore(self.db_path)

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path))
        conn.row_factory = sqlite3.Row
        return conn

    def _init_schema(self) -> None:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS kb_chunks (
                    chunk_id TEXT PRIMARY KEY,
                    source_doc TEXT NOT NULL,
                    page INTEGER,
                    content TEXT NOT NULL,
                    content_norm TEXT NOT NULL,
                    metadata_json TEXT NOT NULL,
                    embedding_json TEXT NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE VIRTUAL TABLE IF NOT EXISTS kb_chunks_fts USING fts5(
                    chunk_id UNINDEXED,
                    source_doc,
                    content_norm
                )
                """
            )
            conn.commit()

    def clear(self) -> None:
        with self._connect() as conn:
            conn.execute("DELETE FROM kb_chunks")
            conn.execute("DELETE FROM kb_chunks_fts")
            conn.commit()
        self.graph_store.clear()

    def index_graph(self, items: Iterable[KnowledgeItemInput], entities: Iterable[EntityEntry]) -> int:
        entity_list = list(entities)
        self.graph_store.upsert_plugin_entities(entity_list)
        return self.graph_store.index_chunks(items, entity_list)

    def ingest_items(self, items: Iterable[KnowledgeItemInput]) -> int:
        count = 0
        with self._connect() as conn:
            for item in items:
                norm_text = strip_accents(f"{item.source_doc} {item.content}".lower())
                emb = hashed_bow_embedding(f"{item.source_doc} {item.content}").tolist()
                conn.execute(
                    """
                    INSERT OR REPLACE INTO kb_chunks
                    (chunk_id, source_doc, page, content, content_norm, metadata_json, embedding_json)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        item.doc_id,
                        item.source_doc,
                        item.page,
                        item.content,
                        norm_text,
                        json.dumps(item.metadata, ensure_ascii=False),
                        json.dumps(emb),
                    ),
                )
                conn.execute("DELETE FROM kb_chunks_fts WHERE chunk_id = ?", (item.doc_id,))
                conn.execute(
                    "INSERT INTO kb_chunks_fts (chunk_id, source_doc, content_norm) VALUES (?, ?, ?)",
                    (item.doc_id, item.source_doc, norm_text),
                )
                count += 1
            conn.commit()
        return count

    def search(
        self,
        query: str,
        top_k: int = 4,
        min_overlap: Optional[float] = None,
    ) -> List[RagChunk]:
        threshold = settings.RAG_MIN_OVERLAP_SCORE if min_overlap is None else min_overlap
        q_tokens = tokenize_meaningful(query)
        q_vec = hashed_bow_embedding(query)

        with self._connect() as conn:
            fts_scores: dict[str, float] = {}
            if q_tokens:
                fts_query = " OR ".join(q_tokens[:12])
                rows = conn.execute(
                    "SELECT chunk_id, bm25(kb_chunks_fts) AS rank FROM kb_chunks_fts WHERE kb_chunks_fts MATCH ? LIMIT 25",
                    (fts_query,),
                ).fetchall()
                for row in rows:
                    fts_scores[row["chunk_id"]] = 1.0 / (1.0 + math.exp(float(row["rank"])))

            all_rows = conn.execute("SELECT * FROM kb_chunks").fetchall()

        scored: List[Tuple[float, RagChunk]] = []
        for row in all_rows:
            cid = row["chunk_id"]
            full_text = f"{row['source_doc']} {row['content']}"
            overlap = compute_topic_overlap(query, full_text)
            vec = np.asarray(json.loads(row["embedding_json"]), dtype=np.float32)
            v_sim = cosine_sim(q_vec, vec)
            bm25_s = fts_scores.get(cid, 0.0)
            combined = 0.45 * bm25_s + 0.35 * v_sim + 0.20 * overlap

            # Topic Overlap Guard: prevent off-topic hallucination when lexical overlap is too low
            if overlap < threshold and bm25_s < 0.25:
                continue

            chunk = RagChunk(
                chunk_id=cid,
                source_doc=row["source_doc"],
                page=row["page"],
                content=row["content"],
                score=round(combined, 4),
                metadata=json.loads(row["metadata_json"]),
            )
            scored.append((combined, chunk))

        scored.sort(key=lambda x: x[0], reverse=True)
        top_chunks = [c for _, c in scored[:top_k]]
        if len(top_chunks) < top_k:
            existing_text = {c.content.strip() for c in top_chunks}
            for g_chunk in self.graph_store.query_graph(query, top_k=top_k - len(top_chunks)):
                if g_chunk.content.strip() not in existing_text:
                    top_chunks.append(g_chunk)
                    existing_text.add(g_chunk.content.strip())
        return top_chunks[:top_k]
