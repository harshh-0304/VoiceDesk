"""
VoiceDesk - FastAPI Real-time WebSocket Server

Handles duplex communication for speech recognition, LLM reasoning,
and streaming audio synthesis over WebSockets.
"""

import asyncio
import base64
import json
import logging
import os
import tempfile
import time

from dotenv import load_dotenv
from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware

from asr import transcribe_audio
from llm import (
    DEFAULT_LLM_MODEL,
    DEFAULT_LLM_TIMEOUT,
    DEFAULT_MAX_TOKENS,
    DEFAULT_TEMPERATURE,
    generate_response_stream,
)
from memory import ConversationMemory
from tts_stream import DEFAULT_VOICE, generate_audio_stream, get_tts_config
from utils.audio import get_audio_input_devices

# Configure logging
logging.basicConfig(
    level=os.getenv("LOG_LEVEL", "INFO").upper(),
    format="%(asctime)s [%(levelname)s] [%(name)s]: %(message)s",
)
logger = logging.getLogger("VoiceDesk.Server")

load_dotenv()

def _parse_positive_int_env(name: str, default: int) -> int:
    """Safely parse a positive integer environment variable with fallback."""
    try:
        val = int(os.getenv(name, str(default)))
        return val if val > 0 else default
    except (TypeError, ValueError):
        return default


# Reject oversized audio payloads early to bound per-connection memory use.
MAX_AUDIO_BYTES = _parse_positive_int_env("MAX_AUDIO_BYTES", 25 * 1024 * 1024)


def _decode_audio_payload(audio_b64: object, max_bytes: int = MAX_AUDIO_BYTES) -> bytes:
    """Validate and decode a base64 (or data-URI) audio payload within max_bytes."""
    if not isinstance(audio_b64, str) or not audio_b64.strip():
        raise ValueError("Missing audio_data in commit payload.")

    payload = audio_b64.strip()
    if payload.startswith("data:"):
        header, sep, body = payload.partition(",")
        if not sep or ";base64" not in header.lower():
            raise ValueError("Invalid base64 audio payload.")
        payload = body

    compact = "".join(payload.split())
    if not compact:
        raise ValueError("Missing audio_data in commit payload.")

    # Pre-decode cap prevents allocating large buffers on oversized base64 inputs
    max_b64_chars = ((max_bytes + 2) // 3) * 4
    if len(compact) > max_b64_chars:
        raise ValueError("Audio payload exceeds size limit.")

    try:
        audio_bytes = base64.b64decode(compact, validate=True)
    except Exception as exc:
        raise ValueError("Invalid base64 audio payload.") from exc

    if not audio_bytes:
        raise ValueError("Missing audio_data in commit payload.")
    if len(audio_bytes) > max_bytes:
        raise ValueError("Audio payload exceeds size limit.")
    return audio_bytes

SERVICE_VERSION = "1.2.0"
SERVER_START_TIME = time.time()

app = FastAPI(
    title="VoiceDesk Audio AI Server",
    description="Real-time voice assistant API with Groq Whisper ASR, LLaMA 3, and Edge TTS streaming.",
    version=SERVICE_VERSION,
)

# Parse CORS origins from environment or default to common development URLs
cors_env = os.getenv("CORS_ORIGINS", "http://localhost:3000,http://127.0.0.1:3000,*")
allowed_origins = [origin.strip() for origin in cors_env.split(",") if origin.strip()]

app.add_middleware(
    CORSMiddleware,
    allow_origins=allowed_origins or ["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


def load_system_prompt() -> str:
    """Load default persona prompt from file or fallback to safe default."""
    prompt_path = os.path.join(os.path.dirname(__file__), "prompts", "system_prompt.txt")
    if os.path.exists(prompt_path):
        try:
            with open(prompt_path, "r", encoding="utf-8") as f:
                content = f.read().strip()
                if content:
                    return content
        except Exception as exc:
            logger.warning(f"Could not read prompt from {prompt_path}: {exc}")

    return (
        "You are VoiceDesk, an articulate and fast AI voice assistant. "
        "Keep your answers concise, friendly, and spoken-language friendly."
    )


@app.get("/")
async def root():
    """Root health check status."""
    return {
        "status": "online",
        "service": "VoiceDesk",
        "version": SERVICE_VERSION,
        "endpoints": {
            "health": "/health",
            "info": "/api/info",
            "stats": "/api/stats",
            "models": "/api/models",
            "voices": "/api/voices",
            "devices": "/api/devices",
            "websocket": "/ws/audio",
        },
    }


@app.get("/health")
async def health_check():
    """Health check endpoint for liveness and readiness probes."""
    has_groq_key = bool(os.getenv("GROQ_API_KEY"))
    return {
        "status": "healthy" if has_groq_key else "degraded",
        "groq_configured": has_groq_key,
        "default_model": os.getenv("VOICEDESK_MODEL", DEFAULT_LLM_MODEL),
        "default_voice": os.getenv("VOICEDESK_VOICE", DEFAULT_VOICE),
    }


@app.get("/api/info")
async def server_info():
    """Return runtime metadata and active engine configuration."""
    return {
        "name": "VoiceDesk Real-Time Voice Engine",
        "model": os.getenv("VOICEDESK_MODEL", DEFAULT_LLM_MODEL),
        "voice": os.getenv("VOICEDESK_VOICE", DEFAULT_VOICE),
        "sample_rate": 16000,
        "format": "audio/wav",
    }


@app.get("/api/stats")
async def server_stats():
    """Return live system telemetry and runtime uptime metrics."""
    tts_cfg = get_tts_config()
    return {
        "uptime_seconds": round(time.time() - SERVER_START_TIME, 2),
        "version": SERVICE_VERSION,
        "max_audio_bytes": MAX_AUDIO_BYTES,
        "active_model": os.getenv("VOICEDESK_MODEL", DEFAULT_LLM_MODEL),
        "active_voice": tts_cfg["voice"],
        "tts_min_flush_chars": tts_cfg["min_flush_chars"],
        "llm_timeout": DEFAULT_LLM_TIMEOUT,
        "temperature": DEFAULT_TEMPERATURE,
        "max_tokens": DEFAULT_MAX_TOKENS,
        "groq_configured": bool(os.getenv("GROQ_API_KEY")),
    }


@app.get("/api/models")
async def list_models():
    """Return catalog of supported LLM and ASR models with capabilities."""
    return {
        "llm_models": [
            {
                "id": "llama-3.3-70b-versatile",
                "name": "LLaMA 3.3 70B Versatile",
                "context_window": 128000,
                "recommended": True,
            },
            {
                "id": "llama-3.1-8b-instant",
                "name": "LLaMA 3.1 8B Instant",
                "context_window": 128000,
                "recommended": False,
            },
            {
                "id": "mixtral-8x7b-32768",
                "name": "Mixtral 8x7B",
                "context_window": 32768,
                "recommended": False,
            },
        ],
        "asr_models": [
            {
                "id": "whisper-large-v3",
                "name": "Whisper Large v3",
                "multilingual": True,
                "recommended": True,
            },
            {
                "id": "whisper-large-v3-turbo",
                "name": "Whisper Large v3 Turbo",
                "multilingual": True,
                "recommended": False,
            },
        ],
    }


@app.get("/api/voices")
async def list_voices():
    """Return catalog of recommended Edge-TTS neural voices."""
    active_voice = os.getenv("VOICEDESK_VOICE", DEFAULT_VOICE)
    return {
        "active_voice": active_voice,
        "voices": [
            {"id": "en-US-ChristopherNeural", "locale": "en-US", "gender": "Male", "style": "Authoritative"},
            {"id": "en-US-EricNeural", "locale": "en-US", "gender": "Male", "style": "Friendly"},
            {"id": "en-US-JennyNeural", "locale": "en-US", "gender": "Female", "style": "Natural"},
            {"id": "en-GB-SoniaNeural", "locale": "en-GB", "gender": "Female", "style": "British"},
        ],
    }


@app.get("/api/devices")
async def audio_devices():
    """Return host audio input hardware available to the server."""
    devices = get_audio_input_devices()
    return {
        "count": len(devices),
        "devices": devices,
    }


def _detect_audio_suffix(audio_bytes: bytes) -> str:
    """Infer audio container extension from magic bytes, defaulting to .webm."""
    if audio_bytes.startswith(b"\x1a\x45\xdf\xa3"):
        return ".webm"
    if audio_bytes.startswith(b"RIFF"):
        return ".wav"
    if audio_bytes.startswith(b"OggS"):
        return ".ogg"
    if audio_bytes.startswith(b"ID3") or audio_bytes.startswith(b"\xff\xfb"):
        return ".mp3"
    return ".webm"


async def _stream_assistant_turn(
    websocket: WebSocket,
    user_text: str,
    system_prompt: str,
    memory: ConversationMemory,
) -> None:
    """Emit user transcription, stream LLM deltas and synthesized audio, and update memory."""
    await websocket.send_json(
        {"type": "transcription", "text": user_text, "role": "user"}
    )
    memory.add_user(user_text)

    await websocket.send_json({"type": "status", "state": "speaking"})
    full_response_text = ""

    llm_stream = generate_response_stream(
        user_text=user_text,
        system_prompt=system_prompt,
        memory=memory,
    )

    async def text_tapper(iterator):
        nonlocal full_response_text
        async for text_chunk in iterator:
            full_response_text += text_chunk
            await websocket.send_json(
                {"type": "text_delta", "delta": text_chunk}
            )
            yield text_chunk

    audio_stream = generate_audio_stream(text_tapper(llm_stream))

    async for audio_chunk in audio_stream:
        b64_audio = base64.b64encode(audio_chunk).decode("utf-8")
        await websocket.send_json(
            {"type": "audio_stream", "data": b64_audio}
        )

    memory.add_assistant(full_response_text)
    await websocket.send_json(
        {"type": "response_complete", "text": full_response_text}
    )
    await websocket.send_json({"type": "status", "state": "listening"})


@app.websocket("/ws/audio")
async def audio_websocket(websocket: WebSocket):
    """
    WebSocket endpoint handling client audio payloads, transcription,
    streaming LLM completion, and streaming synthesized audio chunks.
    """
    await websocket.accept()
    client_ip = websocket.client.host if websocket.client else "unknown"
    logger.info(f"Client connected from {client_ip}")

    memory = ConversationMemory(max_messages=20)
    system_prompt = load_system_prompt()

    try:
        while True:
            raw_data = await websocket.receive_text()

            try:
                message = json.loads(raw_data)
            except json.JSONDecodeError:
                await websocket.send_json(
                    {"type": "error", "message": "Invalid JSON format received."}
                )
                continue

            msg_type = message.get("type")

            if msg_type == "ping":
                pong_payload = {"type": "pong", "server_time": time.time()}
                if "timestamp" in message:
                    pong_payload["client_timestamp"] = message["timestamp"]
                await websocket.send_json(pong_payload)

            elif msg_type == "commit":
                audio_b64 = message.get("audio_data")
                try:
                    audio_bytes = _decode_audio_payload(audio_b64)
                except ValueError as payload_err:
                    logger.warning(f"Rejected audio payload: {payload_err}")
                    await websocket.send_json(
                        {"type": "error", "message": str(payload_err)}
                    )
                    continue

                # Auto-detect container format to ensure Groq Whisper decodes correctly
                suffix = _detect_audio_suffix(audio_bytes)

                # Write audio payload to a temporary file for ASR
                temp_file = tempfile.NamedTemporaryFile(suffix=suffix, delete=False)
                temp_filename = temp_file.name

                try:
                    temp_file.write(audio_bytes)
                    temp_file.flush()
                    temp_file.close()

                    # Save debug copy if debug flag is enabled
                    if os.getenv("VOICEDESK_DEBUG_AUDIO", "").lower() in {"1", "true", "yes"}:
                        try:
                            with open("debug_last_audio" + suffix, "wb") as dbg:
                                dbg.write(audio_bytes)
                        except Exception:
                            pass

                    logger.info(
                        f"Received audio payload: {len(audio_bytes)} bytes, format: {suffix}"
                    )

                    # 1. Automatic Speech Recognition
                    await websocket.send_json({"type": "status", "state": "transcribing"})
                    user_text = await transcribe_audio(temp_filename)

                    if not user_text:
                        await websocket.send_json(
                            {"type": "error", "message": "No intelligible speech detected."}
                        )
                        await websocket.send_json({"type": "status", "state": "listening"})
                        continue

                    # 2. Interleaved LLM generation and Edge TTS streaming
                    await _stream_assistant_turn(websocket, user_text, system_prompt, memory)

                except Exception as process_err:
                    logger.error(f"Error processing audio session: {process_err}")
                    await websocket.send_json(
                        {"type": "error", "message": "Internal error processing voice request."}
                    )
                    await websocket.send_json({"type": "status", "state": "listening"})

                finally:
                    if os.path.exists(temp_filename):
                        try:
                            os.remove(temp_filename)
                        except OSError:
                            pass

            elif msg_type == "clear_memory":
                memory.clear()
                await websocket.send_json({"type": "memory_cleared"})

            elif msg_type == "get_stats":
                await websocket.send_json(
                    {"type": "session_stats", "stats": memory.get_summary()}
                )

            elif msg_type == "export_memory":
                title = (message.get("title") or "VoiceDesk Transcript").strip()
                await websocket.send_json(
                    {
                        "type": "memory_export",
                        "markdown": memory.export_markdown(title=title),
                    }
                )

            elif msg_type == "text_query":
                user_text = (message.get("text") or "").strip()
                if not user_text:
                    await websocket.send_json(
                        {"type": "error", "message": "Empty text prompt provided."}
                    )
                    continue

                try:
                    await _stream_assistant_turn(websocket, user_text, system_prompt, memory)
                except Exception as t_err:
                    logger.error(f"Error executing text query: {t_err}")
                    await websocket.send_json(
                        {"type": "error", "message": "Internal error processing voice request."}
                    )
                    await websocket.send_json({"type": "status", "state": "listening"})

            else:
                await websocket.send_json(
                    {"type": "error", "message": f"Unsupported message type: {msg_type}"}
                )

    except WebSocketDisconnect:
        logger.info(f"Client disconnected ({client_ip})")
    except Exception as exc:
        logger.error(f"WebSocket session terminated with error: {exc}")


def start_server():
    """CLI helper to boot the ASGI server using environment parameters."""
    import uvicorn

    host = os.getenv("HOST", "0.0.0.0")
    port = int(os.getenv("PORT", "8000"))
    logger.info(f"Starting VoiceDesk server on http://{host}:{port}")
    uvicorn.run("server:app", host=host, port=port, reload=False)


if __name__ == "__main__":
    start_server()
