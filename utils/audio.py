import logging
import os
import wave
from typing import Optional

logger = logging.getLogger("VoiceDesk.Audio")


def _is_positive_int(val: object) -> bool:
    return isinstance(val, int) and not isinstance(val, bool) and val > 0


def is_microphone_available() -> bool:
    try:
        import pyaudio
        pa = pyaudio.PyAudio()
        try:
            device_count = pa.get_device_count()
            for i in range(device_count):
                info = pa.get_device_info_by_index(i)
                if info.get("maxInputChannels", 0) > 0:
                    return True
            return False
        finally:
            pa.terminate()
    except Exception:
        return False


def get_audio_input_devices() -> list[dict]:
    devices: list[dict] = []
    try:
        import pyaudio
        pa = pyaudio.PyAudio()
        try:
            device_count = pa.get_device_count()
            for i in range(device_count):
                info = pa.get_device_info_by_index(i)
                if info.get("maxInputChannels", 0) > 0:
                    devices.append({
                        "index": i,
                        "name": str(info.get("name", f"Microphone {i}")),
                        "channels": int(info.get("maxInputChannels", 1)),
                        "default_sample_rate": int(info.get("defaultSampleRate", 16000)),
                    })
        finally:
            pa.terminate()
    except Exception as exc:
        logger.debug(f"Could not enumerate host audio devices: {exc}")
    return devices


def record_microphone(
    output_path: str = "input.wav",
    duration_seconds: int = 5,
    rate: int = 16000,
    channels: int = 1,
    chunk_size: int = 1024,
) -> Optional[str]:
    if (
        not _is_positive_int(duration_seconds)
        or not _is_positive_int(rate)
        or not _is_positive_int(channels)
        or not _is_positive_int(chunk_size)
    ):
        logger.error("Recording parameters duration_seconds, rate, channels, and chunk_size must be positive integers.")
        return None

    try:
        import pyaudio
    except ImportError:
        logger.error(
            "PyAudio is not installed. To enable CLI microphone recording, install: pip install PyAudio"
        )
        return None

    audio_interface = None
    stream = None

    try:
        audio_interface = pyaudio.PyAudio()
        fmt = pyaudio.paInt16

        stream = audio_interface.open(
            format=fmt,
            channels=channels,
            rate=rate,
            input=True,
            frames_per_buffer=chunk_size,
        )

        logger.info(f"Recording microphone for {duration_seconds} seconds ({rate}Hz)...")
        frames = []
        total_chunks = max(1, int(rate / chunk_size * duration_seconds))

        for _ in range(total_chunks):
            data = stream.read(chunk_size, exception_on_overflow=False)
            frames.append(data)

        os.makedirs(os.path.dirname(os.path.abspath(output_path)), exist_ok=True)
        with wave.open(output_path, "wb") as wf:
            wf.setnchannels(channels)
            wf.setsampwidth(audio_interface.get_sample_size(fmt))
            wf.setframerate(rate)
            wf.writeframes(b"".join(frames))

        logger.info(f"Recording successfully saved to: {output_path}")
        return output_path

    except Exception as exc:
        logger.error(f"Microphone recording failed: {exc}")
        if output_path and os.path.exists(output_path):
            try:
                os.remove(output_path)
            except OSError:
                pass
        return None

    finally:
        if stream is not None:
            try:
                stream.stop_stream()
                stream.close()
            except Exception:
                pass
        if audio_interface is not None:
            try:
                audio_interface.terminate()
            except Exception:
                pass
