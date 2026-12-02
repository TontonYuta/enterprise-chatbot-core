# TECH_STACK.md — Enterprise Chatbot Core

## 1. Danh sách thư viện & lý do lựa chọn

| Thành phần | Công nghệ | Lý do lựa chọn |
| :--- | :--- | :--- |
| **API Framework** | `FastAPI` + `Uvicorn` | Hiệu năng cao, async-native, hỗ trợ sẵn SSE streaming (`/api/v1/chat/stream`) và OpenAPI schema. |
| **Data Validation** | `Pydantic v2` | Khóa cứng Schema-First cho request/response, `ActionCard`, `RagChunk` và cấu hình `DomainPluginConfig`. |
| **Hybrid Search & KB** | `SQLite FTS5` + `NumPy` Vector Cosine | Không cần cài database vector ngoài khi triển khai gọn nhẹ; kết hợp BM25 từ khóa chính xác và ngữ nghĩa vector. |
| **LLM & Embeddings** | `google-genai` (tuỳ chọn fallback offline) | Hỗ trợ Gemini 2.5 Flash & embedding; khi chưa có API key vẫn chạy được bộ từ khóa + CRAG + mock/extractive fallback để test. |
| **Testing** | `pytest` + `httpx` | Kiểm thử end-to-end không phụ thuộc mạng ngoài. |

## 2. Luồng dữ liệu (Data Flow)

```text
User Query
   │
   ▼
[1] Slot & Intent Guard (Orchestrator)
   ├── Đủ tham số thực thi / mở tab? ──► [Semantic Navigation Router] ──► ActionCard
   │
   ▼
[2] Hybrid RAG Retrieval (SQLite FTS5 + Vector + Topic Overlap Guard)
   ├── Không đủ độ khớp & là từ khóa ngắn? ──► [CRAG Fuzzy Matcher] ──► Typo Suggestions
   ├── Không có tài liệu đạt ngưỡng? ──► [Safe Abstention]
   │
   ▼
[3] Synthesis & Evidence Contract Validator
   └── Kiểm chứng claim-source, đính kèm trích dẫn trang/nguồn ──► ChatResponse / SSE Stream
```
