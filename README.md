# Enterprise Chatbot Core

Lõi Chatbot AI đa năng theo kiến trúc **Plugin-First (Core Engine + Domain Plugin)**, tách từ hệ thống trợ lý lâm sàng để tái sử dụng nhanh cho mọi dự án chatbot nội bộ doanh nghiệp (Nhân sự, Pháp chế, ERP/Kho vận, Kỹ thuật, CSKH).

## Kiến trúc 2 lớp

```text
enterprise-chatbot-core/
├── app/
│   ├── core/
│   │   ├── config.py              # Cấu hình qua biến môi trường (.env)
│   │   ├── schemas.py             # Pydantic models chuẩn hóa API & Action Card
│   │   ├── rag_engine.py          # Hybrid RAG (SQLite FTS5 + Cosine Vector + Topic Overlap Guard)
│   │   ├── evidence_validator.py  # Kiểm chứng Claim-Evidence & chống bịa đặt (Safe Abstention)
│   │   ├── crag_matcher.py        # Corrective RAG Fuzzy Matcher (gợi ý khi gõ sai từ khóa)
│   │   ├── semantic_router.py     # Điều hướng Tab/Form bằng Embedding & Slot Guard
│   │   └── orchestrator.py        # Pipeline điều phối tổng & SSE streaming
│   └── main.py                    # FastAPI entrypoint (/health, /api/v1/chat, /api/v1/chat/stream)
├── plugins/
│   └── sample_hr_policy/          # Domain Plugin mẫu (chỉ thay JSON khi sang dự án mới)
│       ├── plugin.json
│       └── knowledge.json
├── tests/
│   └── test_core_pipeline.py
├── TECH_STACK.md
└── requirements.txt
```

## Chạy nhanh (Local / Test)

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env

# Chạy kiểm thử tự động
pytest -q

# Khởi chạy API server
uvicorn app.main:app --host 0.0.0.0 --port 8000

# Khởi chạy Frontend UI Shell (terminal khác)
cd frontend && npm install && npm run dev
```

Hoặc chạy trọn bộ Backend + Frontend bằng Docker:
```bash
cp .env.example .env
docker compose up -d --build
```

## Nhân bản sang dự án mới

1. Tạo thư mục mới trong `plugins/<ten_du_an>/` gồm `plugin.json` (định nghĩa System Prompt, Tab điều hướng, danh sách thực thể) và `knowledge.json` (hoặc ingest PDF qua `POST /api/v1/knowledge/ingest`).
2. Trỏ `PLUGIN_CONFIG_PATH=plugins/<ten_du_an>/plugin.json` trong `.env`.
3. Toàn bộ logic chống bịa đặt, Hybrid RAG, CRAG và Semantic Navigation tự hoạt động theo plugin mới mà không cần sửa code trong `app/core/`.
