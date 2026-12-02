from typing import List
from threading import Lock
from app.core.config import settings


class GeminiKeyPool:
    """Thread-safe round-robin pool for multiple Gemini API keys with cooldown on 429/quota errors."""

    def __init__(self, raw_keys: str = "", primary_key: str = "") -> None:
        self._lock = Lock()
        keys: List[str] = []
        for item in [primary_key, *(raw_keys.split(",") if raw_keys else [])]:
            cleaned = (item or "").strip()
            if cleaned and cleaned not in keys:
                keys.append(cleaned)
        self._keys: List[str] = keys
        self._index: int = 0

    @property
    def has_keys(self) -> bool:
        return len(self._keys) > 0

    def get_key(self) -> str:
        with self._lock:
            if not self._keys:
                return ""
            key = self._keys[self._index % len(self._keys)]
            return key

    def rotate_on_error(self) -> str:
        with self._lock:
            if not self._keys:
                return ""
            self._index = (self._index + 1) % len(self._keys)
            return self._keys[self._index]

    def size(self) -> int:
        return len(self._keys)


key_pool = GeminiKeyPool(raw_keys=settings.GEMINI_API_KEYS, primary_key=settings.GEMINI_API_KEY)
