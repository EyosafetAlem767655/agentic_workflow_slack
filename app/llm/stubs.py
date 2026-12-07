"""Deterministic offline stand-ins for Claude/Gemini, used by --dry-run and tests.

They let the full pipeline (including rendering and muxing) run end-to-end
without API keys.
"""
from __future__ import annotations

import math
import re
import struct
from typing import TypeVar

from pydantic import BaseModel

from app.llm.gemini import TTS_SAMPLE_RATE
from app.schemas import (
    AgentLessons,
    Background,
    DistillResult,
    Element,
    LessonOut,
    Line,
    SceneSpec,
    Script,
    ScriptScene,
    SentimentResult,
    Speaker,
    SpecReview,
    VideoSpec,
)

T = TypeVar("T", bound=BaseModel)

PALETTES = [
    ["#1e1b4b", "#7c3aed"],
    ["#0f172a", "#0ea5e9"],
    ["#3f0d12", "#a71d31"],
    ["#052e16", "#16a34a"],
]
EMOJIS = ["😳", "🤯", "😤", "🙃", "💀", "✨"]


def _sentences(text: str) -> list[str]:
    parts = re.split(r"(?<=[.!?])\s+", text.strip())
    return [p.strip() for p in parts if len(p.strip()) > 3]


class StubClaude:
    model = "stub-claude"

    def __init__(self, *_args, story_text: str = "", **_kwargs):
        self.calls: list[dict] = []

    def structured(self, *, system: str, user: str, schema: type[T], memory: str = "") -> tuple[T, dict]:
        self.calls.append({"system": system, "user": user, "schema": schema.__name__, "memory": memory})
        usage = {"input_tokens": len(user) // 4, "output_tokens": 200, "cache_read_input_tokens": 0}
        if schema is Script:
            return self._script(user), usage  # type: ignore[return-value]
        if schema is VideoSpec:
            return self._spec(user), usage  # type: ignore[return-value]
        if schema is DistillResult:
            return DistillResult(
                agents=[
                    AgentLessons(
                        agent="script",
                        lessons=[LessonOut(text="Open with the most shocking moment of the story.", polarity="do", support=1)],
                    )
                ]
            ), usage  # type: ignore[return-value]
        raise NotImplementedError(schema)

    def _script(self, user: str) -> Script:
        title_match = re.search(r"TITLE:\s*(.+)", user)
        body_match = re.search(r"BODY:\s*(.+)", user, re.S)
        title = title_match.group(1).strip() if title_match else "A Reddit Story"
        sents = _sentences(body_match.group(1) if body_match else title)[:12] or [title]
        chunk = max(1, math.ceil(len(sents) / 4))
        scenes = []
        for i in range(0, len(sents), chunk):
            group = sents[i : i + chunk]
            lines = [Line(speaker="Narrator", text=s, emotion="dramatic") for s in group]
            if i == chunk:  # give the character one line for multi-speaker coverage
                lines.append(Line(speaker="OP", text="I could not believe it.", emotion="shocked"))
            scenes.append(ScriptScene(index=len(scenes), summary=group[0][:80], mood="tense", lines=lines))
        return Script(
            title=title[:90],
            hook=sents[0],
            speakers=[
                Speaker(name="Narrator", role="narrator", voice_direction="warm, storyteller pace"),
                Speaker(name="OP", role="character", voice_direction="exasperated"),
            ],
            scenes=scenes,
            caption=title[:120],
            hashtags=["#reddit", "#storytime"],
        )

    def _spec(self, user: str) -> VideoSpec:
        n = len(re.findall(r"^SCENE \d+", user, re.M)) or 1
        scenes = []
        for i in range(n):
            pal = PALETTES[i % len(PALETTES)]
            scenes.append(
                SceneSpec(
                    index=i,
                    background=Background(kind="gradient", colors=pal, angle=120),
                    camera=["zoom_in", "pan_left", "zoom_out", "static"][i % 4],
                    elements=[
                        Element(kind="emoji", content=EMOJIS[i % len(EMOJIS)], x=0.5, y=0.3, size=0.25, animation="pop"),
                        Element(kind="text", content=f"Part {i + 1}", x=0.5, y=0.12, size=0.06, animation="slide_up"),
                        Element(kind="shape", content="circle", x=0.15, y=0.8, size=0.08, color="#ffffff33", animation="float"),
                        Element(kind="progress_bar", content="", x=0.5, y=0.97, size=0.9, color="#facc15", animation="none"),
                    ],
                )
            )
        return VideoSpec(style_notes="Bold gradient storytime style", scenes=scenes)


class StubGemini:
    def __init__(self, *_args, **_kwargs):
        self.tts_calls: list[str] = []

    def structured(self, prompt: str, schema: type[T], images: list[bytes] | None = None) -> T:
        if schema is SpecReview:
            return SpecReview(ok=True, score=8.0, issues=[])  # type: ignore[return-value]
        if schema is SentimentResult:
            neg = sum(prompt.lower().count(w) for w in ("angry", "hate", "furious", "cheated", "lied"))
            return SentimentResult(sentiment=-min(1.0, neg / 5), intensity=min(1.0, 0.3 + neg / 5), niche="drama", safe_for_work=True)  # type: ignore[return-value]
        raise NotImplementedError(schema)

    def tts(self, transcript: str, voices: dict[str, str], style: str = "") -> bytes:
        """Return a quiet tone whose length is proportional to the word count (~2.6 words/s)."""
        self.tts_calls.append(transcript)
        words = len(re.findall(r"\w+", transcript))
        seconds = max(1.0, words / 2.6)
        n = int(seconds * TTS_SAMPLE_RATE)
        freq = 220.0
        return b"".join(
            struct.pack("<h", int(1500 * math.sin(2 * math.pi * freq * i / TTS_SAMPLE_RATE))) for i in range(n)
        )
