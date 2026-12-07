"""Turns accumulated human critiques into a small, merged set of per-agent lessons."""
from __future__ import annotations

import logging

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import Settings
from app.db import kv_get, kv_set
from app.models import Feedback, PromptLesson
from app.prompts import load_prompt
from app.schemas import DistillResult

log = logging.getLogger(__name__)

MAX_ITEMS_PER_BATCH = 40


def _current_lessons_text(session: Session) -> str:
    rows = session.scalars(select(PromptLesson).where(PromptLesson.active == 1).order_by(PromptLesson.agent)).all()
    if not rows:
        return "(none yet)"
    return "\n".join(f"[{r.agent}] {r.polarity.upper()}: {r.text} (support {r.support})" for r in rows)


def _feedback_text(fbs: list[Feedback]) -> str:
    out = []
    for fb in fbs:
        script = (fb.run.script or {}) if fb.run else {}
        ratings = ", ".join(f"{k}={v:g}" for k, v in (fb.ratings or {}).items())
        out.append(
            f"- video #{fb.run_id} \"{script.get('title', '')}\" | overall={fb.overall} {ratings}\n"
            f"  hook: {script.get('hook', '')[:160]}\n"
            f"  critique ({fb.source}): {fb.critique[:800]}"
        )
    return "\n".join(out)


def distill(session: Session, claude, settings: Settings) -> dict:
    """Distill undistilled critiques into lessons. Returns a small report dict."""
    fbs = session.scalars(
        select(Feedback)
        .where(Feedback.distilled == 0, Feedback.critique != "")
        .order_by(Feedback.id)
        .limit(MAX_ITEMS_PER_BATCH)
    ).all()
    if not fbs:
        return {"processed": 0, "agents": {}}

    system = load_prompt("distill", max_lessons=settings.max_lessons_per_agent)
    user = (
        "CURRENT LESSONS:\n" + _current_lessons_text(session) + "\n\nNEW FEEDBACK:\n" + _feedback_text(fbs)
        + "\n\nReturn the updated lesson lists."
    )
    result, usage = claude.structured(system=system, user=user, schema=DistillResult)

    report: dict[str, int] = {}
    for group in result.agents:
        existing = {
            r.text: r for r in session.scalars(select(PromptLesson).where(PromptLesson.agent == group.agent)).all()
        }
        for r in existing.values():
            r.active = 0
        kept = 0
        for lesson in group.lessons[: settings.max_lessons_per_agent]:
            text = lesson.text.strip()
            if not text:
                continue
            row = existing.get(text)
            if row:
                row.active, row.polarity, row.support = 1, lesson.polarity, max(1, lesson.support)
            else:
                row = PromptLesson(agent=group.agent, text=text, polarity=lesson.polarity, support=max(1, lesson.support))
                session.add(row)
                existing[text] = row
            kept += 1
        report[group.agent] = kept

    for fb in fbs:
        fb.distilled = 1
    counter = kv_get(session, "memory_epoch", {"n": 0})
    counter["n"] = int(counter.get("n", 0)) + 1
    kv_set(session, "memory_epoch", counter)
    log.info("distilled %d feedback items -> %s", len(fbs), report)
    return {"processed": len(fbs), "agents": report, "usage": usage}
