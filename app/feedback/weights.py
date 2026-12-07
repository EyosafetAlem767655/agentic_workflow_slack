"""Learned story-selection weights, updated online from human ratings.

Selection is scored as a weighted average of normalised features in [0, 1].
Each rating nudges weights toward features that were high on well-rated
videos (and away from them on poorly rated ones). No tokens are spent.
"""
from __future__ import annotations

from sqlalchemy.orm import Session

from app.db import kv_get, kv_set

FEATURES = ("engagement", "discussion", "approval", "length_fit", "intensity", "niche")
DEFAULT_WEIGHTS = {f: 1.0 for f in FEATURES}
KV_KEY = "selection_weights"
MIN_W, MAX_W = 0.05, 3.0


def get_weights(session: Session) -> dict[str, float]:
    stored = kv_get(session, KV_KEY, DEFAULT_WEIGHTS)
    return {f: float(stored.get(f, 1.0)) for f in FEATURES}


def score(features: dict[str, float], weights: dict[str, float]) -> float:
    total_w = sum(weights.values()) or 1.0
    return sum(weights[f] * float(features.get(f, 0.0)) for f in FEATURES) / total_w


def update_weights(session: Session, features: dict[str, float], overall: float, lr: float) -> dict[str, float]:
    """Reward-weighted update. overall is a 1..5 rating; 3 is neutral."""
    reward = max(-1.0, min(1.0, (overall - 3.0) / 2.0))
    if reward == 0 or not features:
        return get_weights(session)
    w = get_weights(session)
    for f in FEATURES:
        centered = (float(features.get(f, 0.5)) - 0.5) * 2  # -1..1
        w[f] = max(MIN_W, min(MAX_W, w[f] + lr * reward * centered))
    kv_set(session, KV_KEY, w)
    return w
