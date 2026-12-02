import base64
from app.core.config import settings
from app.core.key_pool import key_pool


def analyze_uploaded_image(
    query: str,
    image_base64: str,
    mime_type: str = "image/png",
    system_prompt: str = "",
) -> str:
    """Analyze uploaded document/receipt/screen image using Gemini Vision with key rotation."""
    clean_b64 = image_base64.split(",", 1)[-1].strip()
    raw_bytes = base64.b64decode(clean_b64, validate=False)

    if key_pool.has_keys:
        from google import genai
        from google.genai import types

        attempts = max(1, key_pool.size())
        for _ in range(attempts):
            api_key = key_pool.get_key()
            try:
                client = genai.Client(api_key=api_key)
                prompt = (
                    f"{system_prompt}\n\n"
                    f"Phân tích hình ảnh đính kèm và trả lời yêu cầu sau một cách chính xác, "
                    f"không suy đoán ngoài nội dung nhìn thấy trong ảnh:\n{query}"
                ).strip()
                resp = client.models.generate_content(
                    model=settings.GEMINI_MODEL,
                    contents=[
                        types.Part.from_bytes(data=raw_bytes, mime_type=mime_type),
                        prompt,
                    ],
                )
                if resp and resp.text:
                    return resp.text.strip()
            except Exception:
                key_pool.rotate_on_error()

    size_kb = max(1, len(raw_bytes) // 1024)
    return (
        f"Đã tiếp nhận hình ảnh đính kèm (`{mime_type}`, ~`{size_kb} KB`) cho yêu cầu: **\"{query}\"**. "
        "Hiện chưa cấu hình `GEMINI_API_KEY` nên hệ thống đang ở chế độ kiểm chứng ngoại tuyến; "
        "khi thêm `GEMINI_API_KEY` vào `.env`, Vision OCR sẽ tự động trích xuất và phân tích nội dung ảnh."
    )
