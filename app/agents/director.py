"""SceneDirectorAgent (Claude): scene-by-scene visual direction in the renderer DSL."""
from __future__ import annotations

import json

from sqlalchemy.orm import Session

from app.agents.base import Agent
from app.prompts import load_prompt
from app.schemas import Background, Element, Issue, SceneSpec, Script, VideoSpec

FALLBACK_PALETTES = [["#1e1b4b", "#6d28d9"], ["#0f172a", "#0369a1"], ["#450a0a", "#b91c1c"], ["#052e16", "#15803d"]]


def fallback_scene(index: int, label: str = "") -> SceneSpec:
    """A safe, always-renderable scene used when the model output is unusable."""
    pal = FALLBACK_PALETTES[index % len(FALLBACK_PALETTES)]
    return SceneSpec(
        index=index,
        background=Background(kind="gradient", colors=pal, angle=135),
        camera="zoom_in" if index % 2 == 0 else "zoom_out",
        elements=[
            Element(kind="text", content=(label or f"Part {index + 1}")[:40], x=0.5, y=0.18, size=0.07, animation="slide_up"),
            Element(kind="emoji", content="👀", x=0.5, y=0.4, size=0.22, animation="pop"),
            Element(kind="progress_bar", content="", x=0.5, y=0.97, size=0.9, color="#facc15", animation="none"),
        ],
    )


def normalize_spec(spec: VideoSpec, script: Script) -> VideoSpec:
    by_index = {s.index: s for s in spec.scenes}
    scenes: list[SceneSpec] = []
    for i, sc in enumerate(script.scenes):
        s = by_index.get(i) or (spec.scenes[i] if i < len(spec.scenes) else None) or fallback_scene(i, sc.mood.title())
        s.index = i
        s.elements = s.elements[:6]
        scenes.append(s)
    spec.scenes = scenes
    return spec


def script_outline(script: Script) -> str:
    out = [f"TITLE: {script.title}", f"SPEAKERS: {', '.join(f'{s.name} ({s.role})' for s in script.speakers)}"]
    for sc in script.scenes:
        out.append(f"SCENE {sc.index} | mood: {sc.mood} | {sc.summary}")
        for ln in sc.lines:
            out.append(f"   {ln.speaker} [{ln.emotion}]: {ln.text}")
    return "\n".join(out)


class SceneDirectorAgent(Agent):
    name = "director"
    memory_key = "director"

    def run(self, session: Session, script: Script) -> tuple[VideoSpec, str]:
        mem = self.memory(session)
        user = script_outline(script) + f"\n\nDesign exactly {len(script.scenes)} scenes."
        with self.timed("direct"):
            spec, usage = self.ctx.claude.structured(
                system=load_prompt("director"), user=user, schema=VideoSpec, memory=mem.text
            )
        self.add_usage(usage)
        return normalize_spec(spec, script), mem.version

    def repair(self, session: Session, script: Script, spec: VideoSpec, issues: list[Issue]) -> VideoSpec:
        mem = self.memory(session)
        problems = "\n".join(f"- scene {i.scene_index} [{i.severity}]: {i.problem} -> fix: {i.fix}" for i in issues)
        user = (
            script_outline(script)
            + "\n\nCURRENT SPEC:\n" + json.dumps(spec.model_dump(), separators=(",", ":"))
            + "\n\nA reviewer found these problems. Return the full corrected spec, changing only what is needed:\n"
            + problems
        )
        with self.timed("repair"):
            fixed, usage = self.ctx.claude.structured(
                system=load_prompt("director"), user=user, schema=VideoSpec, memory=mem.text
            )
        self.add_usage(usage)
        return normalize_spec(fixed, script)
