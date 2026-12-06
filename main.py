import asyncio
import logging
import os
import shutil
import subprocess
import tempfile
from typing import Optional

from dotenv import load_dotenv

from asr import transcribe_audio
from llm import generate_response_async
from memory import ConversationMemory
from tts import cleanup_audio_file, text_to_speech
from utils.audio import is_microphone_available, record_microphone

load_dotenv()

logging.basicConfig(level=os.getenv("LOG_LEVEL", "WARNING").upper())
logger = logging.getLogger("VoiceDesk.CLI")


def load_system_prompt(path: str = "prompts/system_prompt.txt") -> str:
    if os.path.exists(path):
        try:
            with open(path, "r", encoding="utf-8") as f:
                content = f.read().strip()
                if content:
                    return content
        except Exception as exc:
            logger.warning(f"Failed to read {path}: {exc}")

    return (
        "You are VoiceDesk, an articulate AI assistant. "
        "Keep your answers concise, helpful, and natural."
    )


def play_audio_file(audio_path: str) -> None:
    if not audio_path or not os.path.exists(audio_path):
        return

    for player in ["ffplay", "paplay", "aplay", "mpv", "afplay"]:
        bin_path = shutil.which(player)
        if bin_path:
            args = [bin_path, audio_path]
            if player == "ffplay":
                args = [bin_path, "-nodisp", "-autoexit", "-loglevel", "quiet", audio_path]
            try:
                subprocess.run(
                    args,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    check=False,
                )
                return
            except Exception:
                continue

    try:
        from playsound import playsound
        playsound(audio_path)
    except Exception:
        print(f"[*] Audio saved to {audio_path} (no audio player found in PATH).")


async def _process_and_speak_turn(
    user_text: str,
    system_prompt: str,
    memory: ConversationMemory,
    temp_dir: Optional[str] = None,
) -> None:
    memory.add_user(user_text)
    print("[VoiceDesk] Generating response...")
    reply = await generate_response_async(
        user_text=user_text,
        system_prompt=system_prompt,
        memory=memory,
    )
    print(f"[VoiceDesk]: {reply}\n")
    memory.add_assistant(reply)

    reply_path = os.path.join(temp_dir, "temp_cli_reply.mp3") if temp_dir else "temp_cli_reply.mp3"
    tts_output = await asyncio.to_thread(text_to_speech, reply, reply_path)
    if tts_output:
        try:
            await asyncio.to_thread(play_audio_file, tts_output)
        finally:
            cleanup_audio_file(tts_output)


async def run_voice_turn(
    system_prompt: str,
    memory: ConversationMemory,
    temp_dir: Optional[str] = None,
) -> bool:
    try:
        await asyncio.to_thread(
            input,
            "\n[VoiceDesk] Press [ENTER] to record 5s of audio (or Ctrl+C to quit)... ",
        )
    except EOFError:
        return False

    input_path = os.path.join(temp_dir, "temp_cli_input.wav") if temp_dir else "temp_cli_input.wav"
    audio_file = await asyncio.to_thread(record_microphone, input_path, 5)
    if not audio_file or not os.path.exists(audio_file):
        print("[VoiceDesk] Could not record audio. Please check your microphone.")
        return True

    try:
        print("[VoiceDesk] Transcribing audio with Whisper...")
        user_text = await transcribe_audio(audio_file)
        if not user_text:
            print("[VoiceDesk] No speech detected. Please speak louder or closer to the mic.")
            return True

        print(f"\n[You]: {user_text}")
        await _process_and_speak_turn(user_text, system_prompt, memory, temp_dir=temp_dir)
        return True
    finally:
        cleanup_audio_file(input_path)


def _export_transcript(memory: ConversationMemory, command: str) -> None:
    parts = command.split(maxsplit=1)
    out_path = parts[1].strip() if len(parts) > 1 and parts[1].strip() else "voicedesk_transcript.md"
    try:
        with open(out_path, "w", encoding="utf-8") as f:
            f.write(memory.export_markdown())
        print(f"[VoiceDesk] Transcript exported to {out_path}")
    except OSError as exc:
        print(f"[VoiceDesk] Failed to export transcript to {out_path}: {exc}")


async def run_text_turn(
    system_prompt: str,
    memory: ConversationMemory,
    temp_dir: Optional[str] = None,
) -> bool:
    try:
        user_text = (await asyncio.to_thread(input, "\n[You] > ")).strip()
    except EOFError:
        return False

    if not user_text:
        return True

    lowered = user_text.lower()
    if lowered in {"q", "quit", "exit"}:
        return False

    if lowered == "/clear":
        memory.clear()
        print("[VoiceDesk] Conversation memory cleared.")
        return True

    if lowered == "/help":
        print("[VoiceDesk] Commands: /help, /stats, /export [file.md], /clear, q/quit/exit")
        return True

    if lowered == "/stats":
        summary = memory.get_summary()
        print(
            f"[VoiceDesk] Session stats: {summary['total_messages']} messages "
            f"({summary['user_messages']} user, {summary['assistant_messages']} assistant), "
            f"~{summary['estimated_tokens']} tokens."
        )
        return True

    if lowered == "/export" or lowered.startswith("/export "):
        _export_transcript(memory, user_text)
        return True

    await _process_and_speak_turn(user_text, system_prompt, memory, temp_dir=temp_dir)
    return True


async def main() -> None:
    print("=" * 60)
    print("      VOICEDESK - INTELLIGENT VOICE ASSISTANT")
    print("=" * 60)

    system_prompt = load_system_prompt()
    memory = ConversationMemory(max_messages=12)
    mic_ready = await asyncio.to_thread(is_microphone_available)

    print(f"Microphone status: {'[DETECTED]' if mic_ready else '[NOT FOUND / DISABLED]'}")
    print("Select mode:")
    print("  [1] Voice Mode (Microphone speech-to-speech)")
    print("  [2] Text Chat Mode (Console input + Audio voice output)")
    print("  Type 'q' anytime to exit.\n")

    mode = "2"
    if mic_ready:
        try:
            selection = (await asyncio.to_thread(input, "Choose mode [1 or 2, default=1]: ")).strip()
        except EOFError:
            print("Exiting VoiceDesk.")
            return
        if selection in {"1", "2"}:
            mode = selection
        elif selection.lower() in {"q", "exit"}:
            print("Exiting VoiceDesk.")
            return
    else:
        print("[Notice] Defaulting to Text Chat Mode because microphone is unavailable.")
        mode = "2"

    with tempfile.TemporaryDirectory(prefix="voicedesk_cli_") as temp_dir:
        try:
            active = True
            while active:
                if mode == "1":
                    active = await run_voice_turn(system_prompt, memory, temp_dir=temp_dir)
                else:
                    active = await run_text_turn(system_prompt, memory, temp_dir=temp_dir)
        except KeyboardInterrupt:
            print("\n\n[VoiceDesk] Session terminated by user. Goodbye!")


if __name__ == "__main__":
    asyncio.run(main())
