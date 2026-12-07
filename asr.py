import asyncio
import logging
import os

from dotenv import load_dotenv

from utils.groq_client import get_async_groq_client

load_dotenv()

logger = logging.getLogger("VoiceDesk.ASR")

DEFAULT_ASR_MODEL = (os.getenv("VOICEDESK_ASR_MODEL") or "").strip() or "whisper-large-v3"

PHANTOM_TRANSCRIPTS = frozenset(
    {".", "..", "...", "!", "?", "thank you.", "thank you", "you", "bye.", "silence."}
)


def is_phantom_transcript(text: str) -> bool:
    cleaned = text.strip()
    if len(cleaned) <= 1:
        return True
    return cleaned.lower() in PHANTOM_TRANSCRIPTS


async def transcribe_audio(
    file_path: str,
    model: str = DEFAULT_ASR_MODEL,
    temperature: float = 0.0,
) -> str:
    if not isinstance(file_path, str) or not file_path.strip() or not os.path.exists(file_path):
        logger.error(f"Audio file does not exist: {file_path}")
        return ""

    if os.path.getsize(file_path) == 0:
        logger.warning(f"Audio file is empty: {file_path}")
        return ""

    client = get_async_groq_client()
    if client is None:
        logger.error("Cannot transcribe: Groq client is unavailable.")
        return ""

    try:
        asr_language = os.getenv("VOICEDESK_LANGUAGE", "en").strip() or "en"
        with open(file_path, "rb") as audio_file:
            transcription = await client.audio.transcriptions.create(
                file=audio_file,
                model=model,
                response_format="json",
                temperature=temperature,
                prompt="VoiceDesk, an AI assistant. Conversational English.",
                language=asr_language if asr_language.lower() != "auto" else None,
            )

        raw_text = getattr(transcription, "text", None)
        text = raw_text.strip() if isinstance(raw_text, str) else ""

        if is_phantom_transcript(text):
            logger.info(f"Ignored phantom / silent transcription: '{text}'")
            return ""

        logger.info(f"Transcribed ({os.path.basename(file_path)}): {text}")
        return text

    except Exception as exc:
        logger.error(f"ASR transcription error: {exc}")
        return ""


def transcribe_audio_sync(
    file_path: str,
    model: str = DEFAULT_ASR_MODEL,
    temperature: float = 0.0,
) -> str:
    try:
        return asyncio.run(
            transcribe_audio(file_path=file_path, model=model, temperature=temperature)
        )
    except Exception as exc:
        logger.error(f"Sync ASR transcription error: {exc}")
        return ""
