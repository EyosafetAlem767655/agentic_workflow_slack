"""Story selection: feature scoring with learned weights + Gemini sentiment/safety."""
from __future__ import annotations

import math

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agents.base import Agent
from app.feedback.weights import get_weights, score
from app.models import Story
from app.schemas import SentimentResult

PRESCREEN_LIMIT = 10  # only the top-N by cheap features get a Gemini call


class StorySelectionAgent(Agent):
    name = "selection"

    def base_features(self, s: Story) -> dict[str, float]:
        st = self.settings
        ideal = (st.min_words + st.max_words) / 2
        half = max((st.max_words - st.min_words) / 2, 1)
        text = f"{s.title} {s.body}".lower()
        kws = st.niche_keyword_list
        niche = (sum(1 for k in kws if k in text) / len(kws)) if kws else 0.5
        return {
            "engagement": min(1.0, math.log10(max(s.upvotes, 1)) / 5),  # 100k upvotes -> 1.0
            "discussion": min(1.0, (s.num_comments / max(s.upvotes, 1)) * 5),
            "approval": float(s.upvote_ratio or 0.0),
            "length_fit": max(0.0, 1 - abs(s.word_count - ideal) / half),
            "intensity": 0.5,
            "niche": min(1.0, niche * 2) if kws else 0.5,
        }

    def analyze(self, s: Story) -> SentimentResult:
        prompt = (
            "Analyze this Reddit story for a short-form storytime video channel. "
            "Return sentiment (-1..1), dramatic intensity (0..1), a 1-3 word niche label, "
            "and whether it is safe for a general audience.\n\n"
            f"TITLE: {s.title}\n\n{s.body[:6000]}"
        )
        return self.ctx.gemini.structured(prompt, SentimentResult)

    def run(self, session: Session, limit: int = 1) -> list[Story]:
        weights = get_weights(session)
        candidates = session.scalars(select(Story).where(Story.status == "new")).all()
        if not candidates:
            return []
        pre = sorted(candidates, key=lambda s: score(self.base_features(s), weights), reverse=True)[:PRESCREEN_LIMIT]
        for s in pre:
            feats = self.base_features(s)
            try:
                a = self.analyze(s)
                feats["intensity"] = max(0.0, min(1.0, float(a.intensity)))
                s.sentiment = float(a.sentiment)
                feats["niche_label"] = a.niche  # type: ignore[assignment]
                if not a.safe_for_work and not self.settings.allow_nsfw:
                    s.status = "rejected"
            except Exception as e:
                self.log.warning("sentiment analysis failed for story %s: %s", s.id, e)
            s.features = feats
            s.score = score({k: v for k, v in feats.items() if isinstance(v, (int, float))}, weights)
        ranked = sorted((s for s in pre if s.status == "new"), key=lambda s: s.score or 0, reverse=True)
        chosen = ranked[:limit]
        for s in chosen:
            s.status = "selected"
        self.log.info("selected %s (weights=%s)", [s.id for s in chosen], {k: round(v, 2) for k, v in weights.items()})
        return chosen
