"""Thin wrapper over the Anthropic SDK for structured (schema-validated) output."""
from __future__ import annotations

import logging
from typing import TypeVar

import anthropic
from pydantic import BaseModel

from app.config import Settings

log = logging.getLogger(__name__)
T = TypeVar("T", bound=BaseModel)


class LLMError(RuntimeError):
    pass


class ClaudeClient:
    def __init__(self, settings: Settings):
        self.settings = settings
        self.client = anthropic.Anthropic(api_key=settings.anthropic_api_key or None, max_retries=4)
        self.model = settings.claude_model

    def structured(self, *, system: str, user: str, schema: type[T], memory: str = "") -> tuple[T, dict]:
        """Call Claude and return an instance of ``schema``.

        The static system prompt is marked cacheable; the (changing) feedback memory
        block goes *after* it so the cached prefix stays stable between runs.
        """
        system_blocks: list[dict] = [
            {"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}
        ]
        if memory:
            system_blocks.append({"type": "text", "text": memory})
        try:
            resp = self.client.messages.parse(
                model=self.model,
                max_tokens=self.settings.claude_max_tokens,
                system=system_blocks,
                messages=[{"role": "user", "content": user}],
                output_format=schema,
            )
        except anthropic.RateLimitError as e:
            raise LLMError(f"Claude rate limited: {e}") from e
        except anthropic.APIStatusError as e:
            raise LLMError(f"Claude API error {e.status_code}: {e.message}") from e
        except anthropic.APIConnectionError as e:
            raise LLMError(f"Claude connection error: {e}") from e

        if resp.stop_reason == "refusal":
            raise LLMError("Claude declined the request (refusal)")
        if resp.stop_reason == "max_tokens":
            raise LLMError("Claude output truncated (max_tokens); raise CLAUDE_MAX_TOKENS")
        parsed = resp.parsed_output
        if parsed is None:
            raise LLMError("Claude returned no parsable output")
        u = resp.usage
        usage = {
            "input_tokens": u.input_tokens,
            "output_tokens": u.output_tokens,
            "cache_read_input_tokens": getattr(u, "cache_read_input_tokens", 0) or 0,
        }
        log.debug("claude usage %s", usage)
        return parsed, usage
