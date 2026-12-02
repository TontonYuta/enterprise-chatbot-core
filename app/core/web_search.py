from typing import List
import httpx
from app.core.config import settings
from app.core.schemas import RagChunk


async def search_web_chunks(query: str, max_results: int = 3) -> List[RagChunk]:
    """Search external web sources via Serper API (or return empty cleanly if unconfigured)."""
    if not settings.SERPER_API_KEY:
        return []

    try:
        async with httpx.AsyncClient(timeout=8.0) as client:
            resp = await client.post(
                "https://google.serper.dev/search",
                headers={"X-API-KEY": settings.SERPER_API_KEY, "Content-Type": "application/json"},
                json={"q": query, "num": max_results},
            )
            if resp.status_code != 200:
                return []
            data = resp.json()
    except Exception:
        return []

    chunks: List[RagChunk] = []
    for idx, item in enumerate((data.get("organic") or [])[:max_results], start=1):
        title = (item.get("title") or "Web Result").strip()
        link = (item.get("link") or "").strip()
        snippet = (item.get("snippet") or "").strip()
        if not snippet:
            continue
        chunks.append(
            RagChunk(
                chunk_id=f"web_{idx}",
                source_doc=title,
                page=None,
                content=f"{snippet} (URL: {link})" if link else snippet,
                score=0.75,
                metadata={"url": link, "type": "web_search"},
            )
        )
    return chunks
