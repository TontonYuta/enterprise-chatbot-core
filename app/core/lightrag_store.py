"""Dynamic LightRAG SQLite Entity-Relation Graph Store (Domain-Agnostic)."""
from __future__ import annotations

import re
import sqlite3
import unicodedata
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Tuple

from app.core.schemas import EntityEntry, KnowledgeItemInput, RagChunk


def _norm(text: str) -> str:
    nfkd = unicodedata.normalize("NFKD", (text or "").lower())
    cleaned = "".join(ch for ch in nfkd if not unicodedata.combining(ch))
    return cleaned.replace("đ", "d")


class DynamicLightRagStore:
    """Lightweight SQLite graph store for incremental entity/relation extraction & dual-level retrieval."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = Path(db_path)
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path))
        conn.row_factory = sqlite3.Row
        return conn

    def _init_schema(self) -> None:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS kb_graph_entities (
                    entity_id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    name_norm TEXT NOT NULL,
                    category TEXT NOT NULL,
                    summary TEXT NOT NULL,
                    source_doc TEXT NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS kb_graph_relations (
                    rel_id TEXT PRIMARY KEY,
                    src_norm TEXT NOT NULL,
                    dst_norm TEXT NOT NULL,
                    relation TEXT NOT NULL,
                    evidence TEXT NOT NULL,
                    source_doc TEXT NOT NULL,
                    page INTEGER
                )
                """
            )
            conn.commit()

    def clear(self) -> None:
        with self._connect() as conn:
            conn.execute("DELETE FROM kb_graph_entities")
            conn.execute("DELETE FROM kb_graph_relations")
            conn.commit()

    def upsert_plugin_entities(self, entities: Iterable[EntityEntry], source_doc: str = "Plugin Entity Catalog") -> int:
        count = 0
        with self._connect() as conn:
            for ent in entities:
                eid = _norm(ent.canonical_name)
                if not eid:
                    continue
                conn.execute(
                    """
                    INSERT OR REPLACE INTO kb_graph_entities
                    (entity_id, name, name_norm, category, summary, source_doc)
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (eid, ent.canonical_name, eid, ent.category, ent.summary, source_doc),
                )
                for alias in ent.aliases:
                    a_norm = _norm(alias)
                    if a_norm and a_norm != eid:
                        conn.execute(
                            """
                            INSERT OR REPLACE INTO kb_graph_relations
                            (rel_id, src_norm, dst_norm, relation, evidence, source_doc, page)
                            VALUES (?, ?, ?, ?, ?, ?, ?)
                            """,
                            (f"alias:{a_norm}->{eid}", a_norm, eid, "ALIAS_OF", f"{alias} -> {ent.canonical_name}: {ent.summary}", source_doc, None),
                        )
                count += 1
            conn.commit()
        return count

    def index_chunks(self, items: Iterable[KnowledgeItemInput], known_entities: Iterable[EntityEntry]) -> int:
        """Extract co-occurrence relations between known entities (or capitalized phrases) and document chunks."""
        entity_terms: List[Tuple[str, str]] = []
        for ent in known_entities:
            e_norm = _norm(ent.canonical_name)
            if e_norm:
                entity_terms.append((e_norm, ent.canonical_name))
                for alias in ent.aliases:
                    a_norm = _norm(alias)
                    if a_norm:
                        entity_terms.append((a_norm, ent.canonical_name))

        added = 0
        with self._connect() as conn:
            for item in items:
                c_norm = _norm(f"{item.source_doc} {item.content}")
                matched: List[str] = []
                for term_norm, canonical in entity_terms:
                    if term_norm in c_norm and canonical not in matched:
                        matched.append(canonical)
                for i in range(len(matched)):
                    src_n = _norm(matched[i])
                    doc_n = _norm(item.source_doc)
                    conn.execute(
                        """
                        INSERT OR REPLACE INTO kb_graph_relations
                        (rel_id, src_norm, dst_norm, relation, evidence, source_doc, page)
                        VALUES (?, ?, ?, ?, ?, ?, ?)
                        """,
                        (f"doc:{item.doc_id}:{src_n}", src_n, doc_n, "MENTIONED_IN", item.content[:320], item.source_doc, item.page),
                    )
                    added += 1
                    for j in range(i + 1, len(matched)):
                        dst_n = _norm(matched[j])
                        conn.execute(
                            """
                            INSERT OR REPLACE INTO kb_graph_relations
                            (rel_id, src_norm, dst_norm, relation, evidence, source_doc, page)
                            VALUES (?, ?, ?, ?, ?, ?, ?)
                            """,
                            (f"co:{item.doc_id}:{src_n}:{dst_n}", src_n, dst_n, "CO_OCCURS_WITH", item.content[:320], item.source_doc, item.page),
                        )
                        added += 1
            conn.commit()
        return added

    def query_graph(self, query: str, top_k: int = 3) -> List[RagChunk]:
        """Dual-level (entity + 1-hop relation) lookup returning grounded RagChunk hits."""
        q_norm = _norm(query)
        q_tokens = {t for t in re.findall(r"[a-z0-9]{2,}", q_norm)}
        if not q_tokens:
            return []

        results: List[RagChunk] = []
        with self._connect() as conn:
            ent_rows = conn.execute("SELECT * FROM kb_graph_entities").fetchall()
            matched_norms: List[str] = []
            for row in ent_rows:
                name_norm = row["name_norm"]
                if name_norm in q_norm or any(tok == name_norm for tok in q_tokens):
                    matched_norms.append(name_norm)

            if not matched_norms:
                rel_alias_rows = conn.execute("SELECT src_norm, dst_norm FROM kb_graph_relations WHERE relation = 'ALIAS_OF'").fetchall()
                for row in rel_alias_rows:
                    if row["src_norm"] in q_norm:
                        matched_norms.append(row["dst_norm"])

            if not matched_norms:
                return []

            placeholders = ",".join("?" for _ in matched_norms)
            rel_rows = conn.execute(
                f"SELECT * FROM kb_graph_relations WHERE src_norm IN ({placeholders}) OR dst_norm IN ({placeholders}) LIMIT ?",
                (*matched_norms, *matched_norms, top_k * 2),
            ).fetchall()

        seen_evidence: set[str] = set()
        for row in rel_rows:
            ev = (row["evidence"] or "").strip()
            if not ev or ev in seen_evidence:
                continue
            seen_evidence.add(ev)
            results.append(
                RagChunk(
                    chunk_id=f"graph:{row['rel_id']}",
                    source_doc=row["source_doc"],
                    page=row["page"],
                    content=ev,
                    score=0.72,
                    metadata={"retrieval": "lightrag_graph", "relation": row["relation"]},
                )
            )
            if len(results) >= top_k:
                break
        return results
