"""Loads versioned base system prompts from the prompts/ directory."""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path

PROMPTS_DIR = Path(__file__).resolve().parent.parent / "prompts"


@lru_cache
def _raw(name: str) -> str:
    return (PROMPTS_DIR / f"{name}.md").read_text(encoding="utf-8")


def load_prompt(name: str, **fmt: object) -> str:
    text = _raw(name)
    for k, v in fmt.items():
        text = text.replace("{" + k + "}", str(v))
    return text
