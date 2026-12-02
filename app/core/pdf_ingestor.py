from pathlib import Path
from typing import List
from app.core.schemas import KnowledgeItemInput


def extract_pdf_chunks(docs_dir: Path) -> List[KnowledgeItemInput]:
    """Read all .pdf files inside docs_dir into page-numbered KnowledgeItemInput chunks."""
    if not docs_dir.exists() or not docs_dir.is_dir():
        return []

    pdf_files = sorted(docs_dir.glob("*.pdf"))
    if not pdf_files:
        return []

    items: List[KnowledgeItemInput] = []
    for pdf_path in pdf_files:
        pages_text: List[tuple[int, str]] = []
        try:
            from pypdf import PdfReader

            reader = PdfReader(str(pdf_path))
            for idx, page in enumerate(reader.pages, start=1):
                txt = (page.extract_text() or "").strip()
                if txt:
                    pages_text.append((idx, txt))
        except Exception:
            try:
                import fitz  # PyMuPDF fallback

                with fitz.open(str(pdf_path)) as doc:
                    for idx, page in enumerate(doc, start=1):
                        txt = (page.get_text("text") or "").strip()
                        if txt:
                            pages_text.append((idx, txt))
            except Exception:
                pages_text = []

        for page_num, text in pages_text:
            items.append(
                KnowledgeItemInput(
                    doc_id=f"pdf_{pdf_path.stem}_p{page_num}",
                    source_doc=pdf_path.name,
                    page=page_num,
                    content=text[:2400],
                    metadata={"pdf_filename": pdf_path.name},
                )
            )
    return items
