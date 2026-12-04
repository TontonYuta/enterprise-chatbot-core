import os
from pathlib import Path
from typing import List
from dotenv import load_dotenv

load_dotenv()

BASE_DIR = Path(__file__).resolve().parents[2]


def _parse_csv(raw: str) -> List[str]:
    return [item.strip().rstrip("/") for item in (raw or "").split(",") if item.strip()]


class Settings:
    APP_NAME: str = os.getenv("APP_NAME", "Enterprise Chatbot Core")
    GEMINI_API_KEY: str = os.getenv("GEMINI_API_KEY", "").strip()
    GEMINI_API_KEYS: str = os.getenv("GEMINI_API_KEYS", "").strip()
    GEMINI_MODEL: str = os.getenv("GEMINI_MODEL", "gemini-2.5-flash").strip()
    GEMINI_LIVE_MODEL: str = os.getenv("GEMINI_LIVE_MODEL", "gemini-2.5-flash-native-audio-preview-12-2025").strip()
    SERPER_API_KEY: str = os.getenv("SERPER_API_KEY", "").strip()
    BACKEND_PUBLIC_URL: str = os.getenv("BACKEND_PUBLIC_URL", "").strip().rstrip("/")
    PLUGINS_DIR: Path = Path(os.getenv("PLUGINS_DIR", str(BASE_DIR / "plugins")))
    PLUGIN_CONFIG_PATH: Path = Path(
        os.getenv("PLUGIN_CONFIG_PATH", str(BASE_DIR / "plugins/sample_hr_policy/plugin.json"))
    )
    KNOWLEDGE_DB_PATH: Path = Path(os.getenv("KNOWLEDGE_DB_PATH", str(BASE_DIR / "runtime_kb.db")))
    NAV_SIMILARITY_THRESHOLD: float = float(os.getenv("NAV_SIMILARITY_THRESHOLD", "0.72"))
    RAG_MIN_OVERLAP_SCORE: float = float(os.getenv("RAG_MIN_OVERLAP_SCORE", "0.35"))

    # Production Auth & CORS controls (opt-in so local dev works out of the box)
    AUTH_REQUIRED: bool = os.getenv("AUTH_REQUIRED", "false").strip().lower() in {"1", "true", "yes"}
    AUTH_SECRET_KEY: str = os.getenv("AUTH_SECRET_KEY", "").strip()
    AUTH_TOKEN_TTL_SECONDS: int = int(os.getenv("AUTH_TOKEN_TTL_SECONDS", "28800"))
    CORS_ORIGINS: List[str] = _parse_csv(os.getenv("CORS_ORIGINS", "")) or (
        ["http://localhost:3000", "http://localhost:5173"] if AUTH_REQUIRED else ["*"]
    )


settings = Settings()
