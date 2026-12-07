"""ScriptAgent (Claude): restructures a Reddit story into a scene-based narration script."""
from __future__ import annotations

from sqlalchemy.orm import Session

from app.agents.base import Agent
from app.models import Story
from app.prompts import load_prompt
from app.schemas import Script


def normalize_script(script: Script, max_scenes: int) -> Script:
    """Enforce invariants the renderer/TTS rely on, regardless of model output."""
    speakers = script.speakers[:2] or []
    if not any(s.role == "narrator" for s in speakers):
        from app.schemas import Speaker

        speakers = [Speaker(name="Narrator", role="narrator", voice_direction="clear storyteller")] + speakers[:1]
    names = {s.name for s in speakers}
    narrator = next(s.name for s in speakers if s.role == "narrator")
    scenes = [sc for sc in script.scenes if sc.lines][:max_scenes]
    for i, sc in enumerate(scenes):
        sc.index = i
        for ln in sc.lines:
            if ln.speaker not in names:
                ln.speaker = narrator
    script.speakers = speakers
    script.scenes = scenes
    if not scenes:
        raise ValueError("script has no scenes")
    return script


class ScriptAgent(Agent):
    name = "script"
    memory_key = "script"

    def run(self, session: Session, story: Story) -> tuple[Script, str]:
        mem = self.memory(session)
        system = load_prompt("script", max_scenes=self.settings.max_scenes)
        user = (
            f"SUBREDDIT: r/{story.subreddit}\n"
            f"UPVOTES: {story.upvotes}  COMMENTS: {story.num_comments}\n"
            f"TITLE: {story.title}\n"
            f"BODY: {story.body}\n\n"
            "Write the script."
        )
        with self.timed("script"):
            script, usage = self.ctx.claude.structured(system=system, user=user, schema=Script, memory=mem.text)
        self.add_usage(usage)
        return normalize_script(script, self.settings.max_scenes), mem.version
