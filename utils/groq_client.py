import asyncio
import logging
import os
import threading
from typing import TYPE_CHECKING, Optional

if TYPE_CHECKING:
    from groq import AsyncGroq

logger = logging.getLogger("VoiceDesk.Groq")

_async_groq_client = None
_client_loop = None
_client_lock = threading.Lock()


def _current_loop():
    try:
        return asyncio.get_running_loop()
    except RuntimeError:
        return None


def get_async_groq_client() -> Optional["AsyncGroq"]:
    global _async_groq_client, _client_loop

    running_loop = _current_loop()
    with _client_lock:
        if _async_groq_client is not None:
            loop_closed = _client_loop is not None and _client_loop.is_closed()
            same_loop = _client_loop is running_loop
            if not loop_closed and (same_loop or running_loop is None):
                return _async_groq_client
            _async_groq_client = None
            _client_loop = None

        api_key = (os.getenv("GROQ_API_KEY") or "").strip()
        if not api_key:
            logger.warning("GROQ_API_KEY is not configured in environment or .env file.")
            return None

        try:
            from groq import AsyncGroq
            _async_groq_client = AsyncGroq(api_key=api_key)
            _client_loop = running_loop
            return _async_groq_client
        except ImportError:
            logger.error("The 'groq' package is not installed. Install with: pip install groq")
            return None


async def close_groq_client() -> None:
    global _async_groq_client, _client_loop
    with _client_lock:
        client = _async_groq_client
        _async_groq_client = None
        _client_loop = None
    if client is not None and hasattr(client, "close"):
        try:
            await client.close()
        except Exception:
            pass


def reset_groq_client() -> None:
    global _async_groq_client, _client_loop
    with _client_lock:
        _async_groq_client = None
        _client_loop = None
