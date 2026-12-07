import base64
from fastapi.testclient import TestClient
import pytest

from llm import _build_messages
from memory import ConversationMemory
from server import _decode_audio_payload, app
from tts_stream import DEFAULT_VOICE, get_tts_config, split_thought_boundaries


def test_memory_trimming_search_and_serialization():
    mem = ConversationMemory(max_messages=2)
    mem.add_user("first question")
    mem.add_assistant("first reply")
    mem.add_user("second question")

    assert len(mem) == 2
    assert mem.get_last_user_message() == "second question"
    assert mem.search("REPLY")[0]["role"] == "assistant"

    restored = ConversationMemory.from_dict(mem.to_dict())
    assert restored.get_history() == mem.get_history()
    assert "VoiceDesk" in restored.export_markdown(title="Audit")


def test_build_messages_avoids_duplicate_trailing_user_message():
    mem = ConversationMemory(max_messages=4)
    mem.add_user("hello")
    messages = _build_messages("Be concise.", mem, "hello")
    user_entries = [m for m in messages if m["role"] == "user"]
    assert len(user_entries) == 1
    assert user_entries[0]["content"] == "hello"


def test_tts_stream_abbreviations_and_blank_env(monkeypatch):
    monkeypatch.setenv("VOICEDESK_VOICE", "   ")
    assert get_tts_config()["voice"] == DEFAULT_VOICE

    ready, rem = split_thought_boundaries("Dr. Smith arrived early today. Ready now.")
    assert ready == "Dr. Smith arrived early today."
    assert rem == "Ready now."

    ready2, rem2 = split_thought_boundaries("See Dr. Smith soon.")
    assert ready2 == ""
    assert rem2 == "See Dr. Smith soon."


def test_decode_audio_payload_validates_base64_and_size():
    raw = b"RIFF1234WAVE"
    encoded = base64.b64encode(raw).decode("ascii")
    assert _decode_audio_payload(f"data:audio/wav;base64,{encoded}") == raw

    with pytest.raises(ValueError):
        _decode_audio_payload("not-valid-base64!!!")

    with pytest.raises(ValueError):
        _decode_audio_payload(encoded, max_bytes=4)


def test_http_and_websocket_routes(monkeypatch):
    client = TestClient(app)

    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    monkeypatch.setenv("VOICEDESK_VOICE", "")

    assert client.get("/health").json()["status"] == "degraded"
    assert client.get("/ready").status_code == 503
    assert client.get("/api/voices").json()["active_voice"] == DEFAULT_VOICE

    with client.websocket_connect("/ws/audio") as ws:
        ws.send_json({"type": "text_query", "text": 123})
        err = ws.receive_json()
        assert err["type"] == "error"

        ws.send_json({"type": "export_memory", "title": 999})
        exported = ws.receive_json()
        assert exported["type"] == "memory_export"
        assert exported["markdown"].startswith("# VoiceDesk Transcript")
