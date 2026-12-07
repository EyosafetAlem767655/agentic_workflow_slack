"""Structured output schemas shared by agents.

These Pydantic models are passed to Claude (structured outputs) and Gemini
(response_schema), so they intentionally avoid numeric range constraints;
values are clamped downstream by the renderer instead.
"""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


# ---------------------------------------------------------------- Script ----
class Speaker(BaseModel):
    name: str = Field(description="Short speaker label, e.g. 'Narrator' or 'Mom'")
    role: Literal["narrator", "character"]
    voice_direction: str = Field(description="How this voice should sound (tone, pace, emotion)")


class Line(BaseModel):
    speaker: str = Field(description="Must match one of the speaker names")
    text: str
    emotion: str = Field(description="One or two words, e.g. 'sarcastic', 'shocked'")


class ScriptScene(BaseModel):
    index: int
    summary: str = Field(description="What happens visually/narratively in this scene")
    mood: str
    lines: list[Line]


class Script(BaseModel):
    title: str
    hook: str = Field(description="First sentence the viewer hears; must grab attention in < 3s")
    speakers: list[Speaker] = Field(description="At most two speakers: one narrator, optionally one character")
    scenes: list[ScriptScene]
    caption: str = Field(description="Social media caption")
    hashtags: list[str]


# ------------------------------------------------------- Scene / visual DSL --
Animation = Literal["none", "fade_in", "pop", "typewriter", "slide_up", "float", "shake"]
Camera = Literal["static", "zoom_in", "zoom_out", "pan_left", "pan_right"]


class Background(BaseModel):
    kind: Literal["solid", "gradient", "radial"]
    colors: list[str] = Field(description="Hex colors like '#1e1b4b'. 1 for solid, 2-3 for gradients")
    angle: float = Field(default=90, description="Gradient angle in degrees (gradient only)")


class Element(BaseModel):
    kind: Literal["text", "emoji", "shape", "chat_bubble", "progress_bar"]
    content: str = Field(description="Text, a single emoji, or shape name: circle|rect|rounded_rect")
    x: float = Field(description="Horizontal center, 0..1 of frame width")
    y: float = Field(description="Vertical center, 0..1 of frame height")
    size: float = Field(description="Relative size 0.02..0.5 (font size or shape size as fraction of width)")
    color: str = Field(default="#ffffff")
    animation: Animation = "fade_in"
    start: float = Field(default=0.0, description="Appear time as fraction of scene duration 0..1")
    end: float = Field(default=1.0, description="Disappear time as fraction of scene duration 0..1")
    align: Literal["left", "center", "right"] = "center"


class SceneSpec(BaseModel):
    index: int
    background: Background
    elements: list[Element]
    camera: Camera = "static"
    transition_in: Literal["cut", "fade"] = "fade"


class VideoSpec(BaseModel):
    style_notes: str = Field(description="One sentence describing the overall visual style")
    caption_color: str = "#ffffff"
    caption_highlight: str = "#facc15"
    scenes: list[SceneSpec]


# ------------------------------------------------------------- Validation --
class Issue(BaseModel):
    scene_index: int
    severity: Literal["low", "medium", "high"]
    problem: str
    fix: str


class SpecReview(BaseModel):
    ok: bool
    score: float = Field(description="Overall quality 1..10")
    issues: list[Issue]


class SentimentResult(BaseModel):
    sentiment: float = Field(description="-1 very negative .. 1 very positive")
    intensity: float = Field(description="0 calm .. 1 extremely dramatic")
    niche: str
    safe_for_work: bool


# ----------------------------------------------------------- Distillation --
class LessonOut(BaseModel):
    text: str = Field(description="Imperative, <= 25 words, specific and actionable")
    polarity: Literal["do", "avoid"]
    support: int = Field(description="How many critiques back this lesson (merge counts)")


class AgentLessons(BaseModel):
    agent: Literal["script", "director", "voice", "selection"]
    lessons: list[LessonOut]


class DistillResult(BaseModel):
    agents: list[AgentLessons]
