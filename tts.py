import logging
import math
import os
import shutil
import subprocess
from typing import Optional

logger = logging.getLogger("VoiceDesk.TTS")

DEFAULT_TTS_LANG = (os.getenv("VOICEDESK_TTS_LANG", "en") or "en").strip()
FFMPEG_TIMEOUT_SECONDS = 30


def cleanup_audio_file(file_path: Optional[str]) -> bool:
    if not file_path or not isinstance(file_path, str) or not os.path.exists(file_path):
        return False
    try:
        os.remove(file_path)
        return True
    except OSError as exc:
        logger.warning(f"Failed to remove audio file '{file_path}': {exc}")
        return False


def text_to_speech(
    text: str,
    output_path: str = "reply.mp3",
    lang: str = DEFAULT_TTS_LANG,
    speed: float = 1.25,
) -> Optional[str]:
    clean_text = text.strip() if isinstance(text, str) else ""
    if not clean_text:
        logger.warning("Empty text passed to text_to_speech; skipping synthesis.")
        return None

    safe_lang = lang.strip() if isinstance(lang, str) and lang.strip() else DEFAULT_TTS_LANG
    safe_speed = (
        float(speed)
        if isinstance(speed, (int, float))
        and not isinstance(speed, bool)
        and math.isfinite(speed)
        and speed > 0
        else 1.0
    )

    try:
        from gtts import gTTS
    except ImportError:
        logger.error("gTTS is not installed. Run: pip install gTTS")
        return None

    fast_output = None
    try:
        os.makedirs(os.path.dirname(os.path.abspath(output_path)), exist_ok=True)
        tts = gTTS(text=clean_text, lang=safe_lang, slow=False)
        tts.save(output_path)

        if abs(safe_speed - 1.0) < 0.05:
            return output_path

        ffmpeg_bin = shutil.which("ffmpeg")
        if not ffmpeg_bin:
            logger.debug("ffmpeg not found in PATH; using default audio speed.")
            return output_path

        base_dir = os.path.dirname(os.path.abspath(output_path))
        fast_output = os.path.join(base_dir, f"fast_{os.path.basename(output_path)}")

        atempo = max(0.5, min(2.0, safe_speed))

        speed_args = [
            ffmpeg_bin,
            "-y",
            "-i",
            output_path,
            "-filter:a",
            f"atempo={atempo:.2f}",
            fast_output,
        ]

        result = subprocess.run(
            speed_args,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
            timeout=FFMPEG_TIMEOUT_SECONDS,
        )

        if result.returncode == 0 and os.path.exists(fast_output):
            os.replace(fast_output, output_path)
            return output_path

        cleanup_audio_file(fast_output)
        return output_path

    except subprocess.TimeoutExpired:
        logger.warning(f"ffmpeg timed out after {FFMPEG_TIMEOUT_SECONDS}s; using original audio.")
        cleanup_audio_file(fast_output)
        return output_path if os.path.exists(output_path) else None
    except Exception as exc:
        logger.error(f"TTS synthesis failed: {exc}")
        cleanup_audio_file(fast_output)
        return None
