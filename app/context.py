"""Dependency container passed to agents (real clients or offline stubs)."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from app.config import Settings, get_settings


@dataclass
class Context:
    settings: Settings
    claude: Any
    gemini: Any
    slack: Any = None  # slack_sdk.WebClient or None (dry run)
    dry_run: bool = False
    extras: dict = field(default_factory=dict)

    @classmethod
    def build(cls, settings: Settings | None = None, dry_run: bool | None = None) -> "Context":
        settings = settings or get_settings()
        dry = settings.dry_run if dry_run is None else dry_run
        if dry:
            from app.llm.stubs import StubClaude, StubGemini

            return cls(settings=settings, claude=StubClaude(), gemini=StubGemini(), slack=None, dry_run=True)

        from app.llm.claude import ClaudeClient
        from app.llm.gemini import GeminiClient

        slack = None
        if settings.slack_bot_token:
            from slack_sdk import WebClient

            slack = WebClient(token=settings.slack_bot_token)
        return cls(settings=settings, claude=ClaudeClient(settings), gemini=GeminiClient(settings), slack=slack)
