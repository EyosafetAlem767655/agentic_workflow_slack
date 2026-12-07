"""Google Gemini wrapper: structured/multimodal checks and (multi-speaker) TTS."""
from __future__ import annotations

import logging
import re
from typing import TypeVar

from pydantic import BaseModel
from tenacity import retry, stop_after_attempt, wait_exponential

from app.config import Settings

log = logging.getLogger(__name__)
T = TypeVar("T", bound=BaseModel)

TTS_SAMPLE_RATE = 24000  # Gemini TTS returns 16-bit mono PCM @ 24 kHz


def speaker_tag(name: str) -> str:
    """Gemini multi-speaker transcripts need simple speaker labels."""
    return re.sub(r"[^A-Za-z0-9]", "", name) or "Speaker"


class GeminiClient:
    def __init__(self, settings: Settings):
        from google import genai  # imported lazily so dry-run needs no credentials

        self.settings = settings
        self.client = genai.Client(api_key=settings.gemini_api_key or None)

    @retry(stop=stop_after_attempt(3), wait=wait_exponential(min=2, max=20), reraise=True)
    def structured(self, prompt: str, schema: type[T], images: list[bytes] | None = None) -> T:
        from google.genai import types

        contents: list = [prompt]
        for img in images or []:
            contents.append(types.Part.from_bytes(data=img, mime_type="image/png"))
        resp = self.client.models.generate_content(
            model=self.settings.gemini_model,
            contents=contents,
            config=types.GenerateContentConfig(
                response_mime_type="application/json",
                response_schema=schema,
            ),
        )
        if isinstance(resp.parsed, schema):
            return resp.parsed
        return schema.model_validate_json(resp.text or "{}")

    @retry(stop=stop_after_attempt(3), wait=wait_exponential(min=2, max=20), reraise=True)
    def tts(self, transcript: str, voices: dict[str, str], style: str = "") -> bytes:
        """Synthesize speech. ``voices`` maps speaker tag -> prebuilt voice name.

        With two speakers, uses Gemini's multi-speaker mode and expects the
        transcript to be formatted as ``Tag: text`` lines. Returns raw PCM bytes.
        """
        from google.genai import types

        if len(voices) >= 2:
            speech_config = types.SpeechConfig(
                multi_speaker_voice_config=types.MultiSpeakerVoiceConfig(
                    speaker_voice_configs=[
                        types.SpeakerVoiceConfig(
                            speaker=tag,
                            voice_config=types.VoiceConfig(
                                prebuilt_voice_config=types.PrebuiltVoiceConfig(voice_name=voice)
                            ),
                        )
                        for tag, voice in list(voices.items())[:2]
                    ]
                )
            )
        else:
            voice = next(iter(voices.values()))
            speech_config = types.SpeechConfig(
                voice_config=types.VoiceConfig(
                    prebuilt_voice_config=types.PrebuiltVoiceConfig(voice_name=voice)
                )
            )
        prompt = f"{style.strip()}\n\n{transcript}" if style else transcript
        resp = self.client.models.generate_content(
            model=self.settings.gemini_tts_model,
            contents=prompt,
            config=types.GenerateContentConfig(
                response_modalities=["AUDIO"],
                speech_config=speech_config,
            ),
        )
        data = resp.candidates[0].content.parts[0].inline_data.data
        if not data:
            raise RuntimeError("Gemini TTS returned no audio")
        return data
