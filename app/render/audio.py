"""PCM/WAV helpers for assembling per-scene narration into one track."""
from __future__ import annotations

import wave
from pathlib import Path

from app.llm.gemini import TTS_SAMPLE_RATE

SAMPLE_WIDTH = 2  # 16-bit
CHANNELS = 1


def pcm_duration(pcm: bytes, rate: int = TTS_SAMPLE_RATE) -> float:
    return len(pcm) / (rate * SAMPLE_WIDTH * CHANNELS)


def silence(seconds: float, rate: int = TTS_SAMPLE_RATE) -> bytes:
    return b"\x00" * (int(seconds * rate) * SAMPLE_WIDTH * CHANNELS)


def write_wav(path: Path, pcm: bytes, rate: int = TTS_SAMPLE_RATE) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(CHANNELS)
        wf.setsampwidth(SAMPLE_WIDTH)
        wf.setframerate(rate)
        wf.writeframes(pcm)
    return path


def wav_duration(path: Path) -> float:
    with wave.open(str(path), "rb") as wf:
        return wf.getnframes() / wf.getframerate()
