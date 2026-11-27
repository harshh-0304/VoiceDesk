"""
VoiceDesk - Real-time Streaming Text-to-Speech Engine

Leverages Microsoft Edge TTS for low-latency, neural speech generation.
Buffers incoming streaming tokens from LLMs and streams complete audio frames.
"""

import logging
import os
import re
from typing import AsyncGenerator, Optional

logger = logging.getLogger("VoiceDesk.TTSStream")

DEFAULT_VOICE = os.getenv("VOICEDESK_VOICE", "en-US-ChristopherNeural")
PUNCTUATION_SPLIT_REGEX = re.compile(r"([.!?]+(?:\s+|\n+))")

# Minimum buffered characters before flushing a clause to synthesis. Keeps
# short fragments and decimals (e.g. "3.14") from being split prematurely.
MIN_FLUSH_CHARS = int(os.getenv("VOICEDESK_TTS_MIN_CHARS", "15"))


def get_tts_config() -> dict:
    """Return active streaming TTS voice and buffering configuration."""
    return {
        "voice": os.getenv("VOICEDESK_VOICE", DEFAULT_VOICE),
        "min_flush_chars": MIN_FLUSH_CHARS,
    }


def split_thought_boundaries(buffer: str) -> tuple[str, str]:
    """
    Split text buffer at sentence punctuation boundary.
    Returns (ready_text, remaining_buffer).
    """
    if len(buffer) < MIN_FLUSH_CHARS or not any(p in buffer for p in [".", "!", "?", "\n"]):
        return "", buffer

    parts = PUNCTUATION_SPLIT_REGEX.split(buffer)
    if len(parts) > 2:
        ready = "".join(parts[:-1]).strip()
        remaining = parts[-1]
        return ready, remaining
    return "", buffer


async def _stream_text_chunk(text: str, voice: str) -> AsyncGenerator[bytes, None]:
    """Helper to stream audio frames for a synthesized clause or sentence."""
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
    """
    Consumes an async generator of LLM tokens, buffers them into conversational
    thought boundaries, and yields audio bytes (MP3 frame chunks) for real-time playback.

    :param text_iterator: Stream of token deltas from LLM.
    :param voice: Neural voice identifier (falls back to DEFAULT_VOICE).
    :return: Stream of binary MP3 audio frames.
    """
    selected_voice = voice or DEFAULT_VOICE
    buffer = ""

    try:
        async for chunk in text_iterator:
            buffer += chunk

            # Check if we have complete sentences or thought boundaries
            # Avoid prematurely splitting on short strings or decimals
            ready_text, remaining_buffer = split_thought_boundaries(buffer)
            if ready_text:
                buffer = remaining_buffer
                async for audio_chunk in _stream_text_chunk(ready_text, selected_voice):
                    yield audio_chunk

        # Process any trailing content in the buffer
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
    """
    Synthesize text directly into an audio file asynchronously.

    :param text: Text to speak.
    :param output_file: Target audio file path.
    :param voice: Voice identifier.
    :return: True if successful, False otherwise.
    """
    try:
        import edge_tts
        selected_voice = voice or DEFAULT_VOICE
        communicate = edge_tts.Communicate(text, selected_voice)
        await communicate.save(output_file)
        return True
    except Exception as exc:
        logger.error(f"Failed to save TTS audio file: {exc}")
        return False
