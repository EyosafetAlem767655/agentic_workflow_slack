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

# Each story gets one palette family (picked from its title) so runs look distinct.
PALETTE_FAMILIES = [
    [["#1c1a17", "#4a3b2a"], ["#2b1410", "#9a3a1f"], ["#1c1a17", "#6b4a1f"], ["#2b1410", "#c2562a"]],
    [["#0e2420", "#245a4a"], ["#10201c", "#3d7a5f"], ["#0e2420", "#1f4d63"], ["#132a24", "#c58b2b"]],
    [["#1a1a24", "#3b3550"], ["#24161c", "#7a2e3b"], ["#1a1a24", "#51476e"], ["#24161c", "#b4463a"]],
    [["#231d12", "#7a5a1e"], ["#1b1a14", "#56502a"], ["#231d12", "#a8741f"], ["#2a1712", "#b5482c"]],
]
EMOJIS = ["😳", "🤯", "😤", "🙃", "💀", "🫠"]
BEATS = ["THE SETUP", "IT ESCALATES", "THE TWIST", "THE PAYOFF", "AFTERMATH", "EPILOGUE"]

# Keyword -> (agent, polarity, lesson). Used to fake distillation deterministically.
DISTILL_RULES = [
    (("hook", "intro", "opening", "slow start"), "script", "do", "Open on the most absurd moment, then rewind; no setup before the hook."),
    (("long", "rambl", "too many words"), "script", "avoid", "Avoid scenes with more than three narration lines; cut backstory first."),
    (("ending", "question", "comment"), "script", "do", "End on a one-line question that takes a side, to provoke comments."),
    (("color", "colour", "bright", "dark", "contrast"), "director", "do", "Keep backgrounds dark and desaturated; save saturated color for the twist scene."),
    (("emoji", "cringe", "childish"), "director", "avoid", "Avoid more than one emoji per scene; prefer chat bubbles for dialogue."),
    (("shake", "twist", "zoom", "camera"), "director", "do", "Use shake on the reveal and a slow zoom-in on setup scenes."),
    (("caption", "readab", "text small"), "director", "do", "Keep on-screen labels to three words, top third of the frame."),
    (("voice", "robotic", "flat", "monoton"), "voice", "do", "Narrator should sound dry and amused, not dramatic; slow down on punchlines."),
    (("pace", "fast", "rushed"), "voice", "avoid", "Avoid rushing the last line of a scene; leave a beat before the payoff."),
    (("story", "boring", "pick", "relatable"), "selection", "do", "Prefer workplace and roommate conflicts with a clear, petty payoff."),
]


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
            return self._distill(user), usage  # type: ignore[return-value]
        raise NotImplementedError(schema)

    def _distill(self, user: str) -> DistillResult:
        """Merge current lessons with keyword-matched lessons from new critiques."""
        current, _, new = user.partition("NEW FEEDBACK:")
        lessons: dict[str, dict[str, LessonOut]] = {}
        for m in re.finditer(r"^\[(\w+)\] (DO|AVOID): (.+?) \(support (\d+)\)$", current, re.M):
            agent, pol, text, sup = m.groups()
            lessons.setdefault(agent, {})[text] = LessonOut(text=text, polarity=pol.lower(), support=int(sup))
        for crit in re.findall(r"critique \([^)]*\): (.+)", new):
            low = crit.lower()
            for keys, agent, pol, text in DISTILL_RULES:
                if any(k in low for k in keys):
                    bucket = lessons.setdefault(agent, {})
                    if text in bucket:
                        bucket[text].support += 1
                    else:
                        bucket[text] = LessonOut(text=text, polarity=pol, support=1)
        return DistillResult(agents=[
            AgentLessons(agent=a, lessons=sorted(b.values(), key=lambda l: -l.support))  # type: ignore[arg-type]
            for a, b in lessons.items()
        ])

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
        title = (re.search(r"TITLE:\s*(.+)", user) or [None, ""])[1]
        family = PALETTE_FAMILIES[sum(map(ord, title)) % len(PALETTE_FAMILIES)]
        quotes = re.findall(r"^\s+\w+ \[[^\]]*\]: (.+)$", user, re.M)
        scenes = []
        for i in range(n):
            pal = family[i % len(family)]
            extra = []
            if i == 1 and len(quotes) > 2:
                extra.append(Element(kind="chat_bubble", content=quotes[2][:90], x=0.52, y=0.47, size=0.3,
                                     color="#f4f1ea", animation="slide_up", start=0.15))
            scenes.append(
                SceneSpec(
                    index=i,
                    background=Background(kind="gradient", colors=pal, angle=120),
                    camera=["zoom_in", "pan_left", "zoom_out", "static"][i % 4],
                    elements=[
                        Element(kind="text", content=BEATS[min(i, len(BEATS) - 1)] if i < n - 1 else BEATS[3],
                                x=0.5, y=0.1, size=0.05, color="#f4f1ea", animation="slide_up"),
                        Element(kind="emoji", content=EMOJIS[i % len(EMOJIS)], x=0.5, y=0.29 if not extra else 0.24,
                                size=0.22, animation="shake" if i == 2 else "pop"),
                        *extra,
                        Element(kind="progress_bar", content="", x=0.5, y=0.97, size=0.9, color="#e8743b", animation="none"),
                    ],
                )
            )
        return VideoSpec(style_notes="Dark, desaturated storytime style", caption_highlight="#f0a04b", scenes=scenes)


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
