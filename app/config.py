"""Central configuration, loaded from environment / .env."""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    # --- Storage ---
    database_url: str = "sqlite:///data/pipeline.db"
    output_dir: Path = Path("data/output")

    # --- Reddit ---
    reddit_client_id: str = ""
    reddit_client_secret: str = ""
    reddit_user_agent: str = "agentic-story-pipeline/1.0"
    subreddits: str = "AmItheAsshole,tifu,pettyrevenge,MaliciousCompliance"
    reddit_time_filter: str = "day"  # hour|day|week|month|year|all
    reddit_fetch_limit: int = 50
    min_upvotes: int = 500
    min_comments: int = 20
    min_words: int = 150
    max_words: int = 1200
    allow_nsfw: bool = False
    niche_keywords: str = ""  # comma-separated, boosts selection score

    # --- Anthropic (Claude) ---
    anthropic_api_key: str = ""
    claude_model: str = "claude-opus-4-5"
    claude_max_tokens: int = 16000

    # --- Google Gemini ---
    gemini_api_key: str = ""
    gemini_model: str = "gemini-3-flash-preview"
    gemini_tts_model: str = "gemini-2.5-flash-preview-tts"
    narrator_voice: str = "Charon"
    character_voice: str = "Kore"

    # --- Slack ---
    slack_bot_token: str = ""
    slack_app_token: str = ""  # xapp-... for Socket Mode
    slack_signing_secret: str = ""
    slack_channel_id: str = ""

    # --- Video ---
    video_width: int = 1080
    video_height: int = 1920
    video_fps: int = 30
    max_scenes: int = 10

    # --- Feedback / self-improvement ---
    distill_every_n_feedback: int = 5
    max_lessons_per_agent: int = 10
    max_few_shot_examples: int = 2
    weights_learning_rate: float = 0.15

    # --- Scheduler ---
    schedule_cron: str = "0 */6 * * *"
    videos_per_run: int = 1

    # --- Misc ---
    dry_run: bool = Field(default=False, description="Use stub LLM/TTS/Slack clients")
    log_level: str = "INFO"

    @property
    def subreddit_list(self) -> list[str]:
        return [s.strip() for s in self.subreddits.split(",") if s.strip()]

    @property
    def niche_keyword_list(self) -> list[str]:
        return [s.strip().lower() for s in self.niche_keywords.split(",") if s.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
