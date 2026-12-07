"""ReporterAgent: posts the finished video, script and metadata to Slack."""
from __future__ import annotations

import json
from pathlib import Path

from app.agents.base import Agent
from app.models import Run
from app.slack.blocks import run_message_blocks, script_text


class ReporterAgent(Agent):
    name = "reporter"

    def post_run(self, run: Run, meta: dict) -> tuple[str, str]:
        """Returns (channel, ts) of the parent message, or ('', '') in dry-run."""
        story = run.story
        title = (run.script or {}).get("title", story.title)
        blocks = run_message_blocks(run.id, title, story.url, story.subreddit, meta)
        slack = self.ctx.slack
        channel = self.settings.slack_channel_id
        if slack is None or not channel:
            preview = Path(run.video_path).with_suffix(".slack.json")
            preview.write_text(json.dumps({"blocks": blocks, "script": script_text(run.script)}, indent=2))
            self.log.info("[dry-run] Slack message written to %s", preview)
            return "", ""

        msg = slack.chat_postMessage(channel=channel, text=f"New video #{run.id}: {title}", blocks=blocks)
        ts = msg["ts"]
        slack.files_upload_v2(
            channel=channel, thread_ts=ts, file=run.video_path, filename=f"video_{run.id}.mp4",
            title=title, initial_comment="🎬 Rendered video",
        )
        slack.chat_postMessage(channel=channel, thread_ts=ts, text=script_text(run.script))
        slack.chat_postMessage(
            channel=channel, thread_ts=ts,
            text="```" + json.dumps(run.metrics, indent=1)[:2800] + "```",
        )
        return channel, ts

    def post_failure(self, run: Run, error: str) -> None:
        if self.ctx.slack is None or not self.settings.slack_channel_id:
            return
        self.ctx.slack.chat_postMessage(
            channel=self.settings.slack_channel_id,
            text=f":warning: Run #{run.id} failed at `{run.current_step}`: {error[:500]}",
        )
