"""Builds the bounded feedback "memory" block injected into agent prompts.

Raw feedback never goes into a prompt. Agents only see:
  * up to N distilled lessons (ranked by support x weight), and
  * up to K short, truncated excerpts of their best-rated past outputs.
The block is hard-capped in characters so it cannot grow with feedback volume.
Its hash is the "memory version" recorded on each Run, so ratings can be
compared across prompt versions.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import Settings
from app.models import Feedback, PromptLesson, Run

MAX_MEMORY_CHARS = 2400
EXAMPLE_CHARS = 700

# Which rating dimension best reflects each agent's own output.
AGENT_DIMENSION = {"script": "script", "director": "visuals", "voice": "voice", "selection": "story"}


@dataclass
class Memory:
    text: str
    version: str


def run_rating(run: Run, dimension: str | None = None) -> float | None:
    """Average of the relevant rating dimension (falling back to overall) over a run's feedback."""
    vals: list[float] = []
    for fb in run.feedback:
        v = (fb.ratings or {}).get(dimension) if dimension else None
        if v is None:
            v = fb.overall
        if v is not None:
            vals.append(float(v))
    return sum(vals) / len(vals) if vals else None


def _lessons(session: Session, agent: str, limit: int) -> list[PromptLesson]:
    rows = session.scalars(
        select(PromptLesson).where(PromptLesson.agent == agent, PromptLesson.active == 1)
    ).all()
    rows = sorted(rows, key=lambda l: (l.support * l.weight, l.updated_at), reverse=True)
    return rows[:limit]


def _example(agent: str, run: Run) -> str:
    script = run.script or {}
    if agent == "script":
        lines = [
            f"{ln.get('speaker')}: {ln.get('text')}"
            for sc in script.get("scenes", [])[:3]
            for ln in sc.get("lines", [])
        ]
        return f"Title: {script.get('title', '')}\nHook: {script.get('hook', '')}\n" + "\n".join(lines)
    if agent == "director":
        scenes = (run.scene_spec or {}).get("scenes", [])[:1]
        return json.dumps({"style_notes": (run.scene_spec or {}).get("style_notes"), "scenes": scenes}, separators=(",", ":"))
    if agent == "voice":
        return json.dumps(script.get("speakers", []), separators=(",", ":"))
    return ""


def top_examples(session: Session, agent: str, k: int, min_rating: float = 4.0) -> list[tuple[float, Run]]:
    if k <= 0 or agent == "selection":
        return []
    runs = session.scalars(
        select(Run).where(Run.status == "done").join(Feedback).distinct().order_by(Run.id.desc()).limit(200)
    ).all()
    dim = AGENT_DIMENSION.get(agent)
    scored = [(r, run_rating(r, dim)) for r in runs]
    good = [(s, r) for r, s in scored if s is not None and s >= min_rating]
    good.sort(key=lambda x: (x[0], x[1].id), reverse=True)
    return good[:k]


def build_memory(session: Session, agent: str, settings: Settings) -> Memory:
    parts: list[str] = []
    lessons = _lessons(session, agent, settings.max_lessons_per_agent)
    if lessons:
        parts.append("## Lessons from human reviewers (follow these)")
        for l in lessons:
            tag = "DO" if l.polarity == "do" else "AVOID"
            parts.append(f"- {tag}: {l.text} (x{l.support})")
    examples = top_examples(session, agent, settings.max_few_shot_examples)
    if examples:
        parts.append("\n## Highly rated past outputs (for style reference only; do not copy content)")
        for rating, run in examples:
            ex = _example(agent, run)[:EXAMPLE_CHARS]
            parts.append(f"<example rating=\"{rating:.1f}\">\n{ex}\n</example>")
    text = "\n".join(parts)[:MAX_MEMORY_CHARS]
    version = hashlib.sha1(text.encode()).hexdigest()[:10] if text else "base"
    return Memory(text=text, version=version)
