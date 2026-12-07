"""Persist human feedback and trigger cheap online updates."""
from __future__ import annotations

import logging

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config import Settings
from app.feedback.weights import update_weights
from app.models import Feedback, Run

log = logging.getLogger(__name__)

# Emoji reactions -> light-weight overall rating.
REACTION_RATINGS = {
    "fire": 5, "star-struck": 5, "heart_eyes": 5, "100": 5,
    "+1": 4, "thumbsup": 4, "white_check_mark": 4, "heart": 4,
    "neutral_face": 3, "thinking_face": 3,
    "-1": 2, "thumbsdown": 2, "confused": 2,
    "x": 1, "poop": 1, "nauseated_face": 1,
}


def run_for_slack_ts(session: Session, ts: str) -> Run | None:
    if not ts:
        return None
    return session.scalars(select(Run).where(Run.slack_ts == ts)).first()


def record_feedback(
    session: Session,
    settings: Settings,
    run: Run,
    *,
    source: str,
    user_id: str = "",
    overall: float | None = None,
    ratings: dict | None = None,
    critique: str = "",
) -> Feedback:
    fb = Feedback(
        run_id=run.id,
        user_id=user_id,
        source=source,
        overall=overall,
        ratings={k: float(v) for k, v in (ratings or {}).items() if v is not None},
        critique=(critique or "").strip()[:4000],
    )
    session.add(fb)
    session.flush()
    story_rating = (fb.ratings or {}).get("story", overall)
    if story_rating is not None and run.story is not None:
        update_weights(session, run.story.features or {}, float(story_rating), settings.weights_learning_rate)
    log.info("feedback stored run=%s source=%s overall=%s", run.id, source, overall)
    return fb


def pending_distill_count(session: Session) -> int:
    return session.scalar(
        select(func.count(Feedback.id)).where(Feedback.distilled == 0, Feedback.critique != "")
    ) or 0


def should_distill(session: Session, settings: Settings) -> bool:
    return pending_distill_count(session) >= settings.distill_every_n_feedback
