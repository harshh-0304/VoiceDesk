import logging
import os
import re
from typing import AsyncGenerator, Optional

logger = logging.getLogger("VoiceDesk.TTSStream")

DEFAULT_VOICE = (os.getenv("VOICEDESK_VOICE") or "").strip() or "en-US-ChristopherNeural"
PUNCTUATION_SPLIT_REGEX = re.compile(r"([.!?]+(?:\s+|\n+))")
DEFAULT_MIN_FLUSH_CHARS = 15

_ABBREVIATIONS = frozenset(
    {"dr.", "mr.", "mrs.", "ms.", "prof.", "sr.", "jr.", "vs.", "etc.", "e.g.", "i.e.", "st."}
)
_ABBR_TOKEN_REGEX = re.compile(r"([A-Za-z]+(?:\.[A-Za-z]+)*)$")


def _parse_min_flush_chars() -> int:
    raw = os.getenv("VOICEDESK_TTS_MIN_CHARS", str(DEFAULT_MIN_FLUSH_CHARS))
    try:
        value = int(raw)
        return value if value > 0 else DEFAULT_MIN_FLUSH_CHARS
    except (TypeError, ValueError):
        return DEFAULT_MIN_FLUSH_CHARS


MIN_FLUSH_CHARS = _parse_min_flush_chars()


def get_tts_config() -> dict:
    return {
        "voice": (os.getenv("VOICEDESK_VOICE") or "").strip() or DEFAULT_VOICE,
        "min_flush_chars": _parse_min_flush_chars(),
    }


def _ends_with_abbreviation(prefix: str) -> bool:
    match = _ABBR_TOKEN_REGEX.search(prefix)
    return bool(match and f"{match.group(1).lower()}." in _ABBREVIATIONS)


def split_thought_boundaries(buffer: str) -> tuple[str, str]:
    min_chars = _parse_min_flush_chars()
    if len(buffer) < min_chars or not any(p in buffer for p in [".", "!", "?", "\n"]):
        return "", buffer

    last_split_end = None
    for match in PUNCTUATION_SPLIT_REGEX.finditer(buffer):
        delimiter = match.group(1)
        if delimiter.startswith(".") and _ends_with_abbreviation(buffer[: match.start()]):
            continue
        last_split_end = match.end()

    if last_split_end is not None:
        ready = buffer[:last_split_end].strip()
        remaining = buffer[last_split_end:]
        if ready:
            return ready, remaining

    return "", buffer


async def _stream_text_chunk(text: str, voice: str) -> AsyncGenerator[bytes, None]:
    clean_text = text.strip()
    if not clean_text:
        return

    try:
        import edge_tts
    except ImportError:
        logger.error("edge-tts is not installed. Run: pip install edge-tts")
        return

    try:
        communicate = edge_tts.Communicate(clean_text, voice)
        full_audio = b""
        async for chunk in communicate.stream():
            if chunk.get("type") == "audio" and "data" in chunk:
                full_audio += chunk["data"]

        if full_audio:
            yield full_audio

    except Exception as exc:
        logger.error(f"Error during edge-tts synthesis: {exc}")


async def generate_audio_stream(
    text_iterator: AsyncGenerator[str, None],
    voice: Optional[str] = None,
) -> AsyncGenerator[bytes, None]:
    selected_voice = (voice or os.getenv("VOICEDESK_VOICE") or "").strip() or DEFAULT_VOICE
    buffer = ""

    try:
        async for chunk in text_iterator:
            buffer += chunk

            ready_text, remaining_buffer = split_thought_boundaries(buffer)
            if ready_text:
                buffer = remaining_buffer
                async for audio_chunk in _stream_text_chunk(ready_text, selected_voice):
                    yield audio_chunk

        remaining = buffer.strip()
        if remaining:
            async for audio_chunk in _stream_text_chunk(remaining, selected_voice):
                yield audio_chunk

    except Exception as exc:
        logger.error(f"Streaming audio pipeline error: {exc}")


async def tts_to_file(
    text: str,
    output_file: str,
    voice: Optional[str] = None,
) -> bool:
    try:
        import edge_tts
        selected_voice = (voice or os.getenv("VOICEDESK_VOICE") or "").strip() or DEFAULT_VOICE
        communicate = edge_tts.Communicate(text, selected_voice)
        await communicate.save(output_file)
        return True
    except Exception as exc:
        logger.error(f"Failed to save TTS audio file: {exc}")
        return False
