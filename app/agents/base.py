"""Agent base class: every LLM agent gets its feedback memory injected the same way."""
from __future__ import annotations

import logging
import time
from contextlib import contextmanager

from sqlalchemy.orm import Session

from app.context import Context
from app.feedback.memory import Memory, build_memory


class Agent:
    name: str = "agent"
    memory_key: str | None = None  # which lesson bucket this agent reads

    def __init__(self, ctx: Context):
        self.ctx = ctx
        self.settings = ctx.settings
        self.log = logging.getLogger(f"agent.{self.name}")
        self.metrics: dict = {}

    def memory(self, session: Session) -> Memory:
        if not self.memory_key:
            return Memory(text="", version="base")
        return build_memory(session, self.memory_key, self.settings)

    @contextmanager
    def timed(self, label: str):
        t0 = time.perf_counter()
        try:
            yield
        finally:
            self.metrics[f"{label}_s"] = round(time.perf_counter() - t0, 2)

    def add_usage(self, usage: dict) -> None:
        for k, v in (usage or {}).items():
            self.metrics[k] = self.metrics.get(k, 0) + (v or 0)
