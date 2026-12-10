"""Orchestrator: ingest -> select -> script -> direct -> validate/repair -> voice ->
keyframe QA -> assemble -> report. Each step is recorded on the Run row."""
from __future__ import annotations

import logging
import traceback
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy.orm import Session

from app.agents.assembler import AssemblerAgent
from app.agents.director import SceneDirectorAgent
from app.agents.ingestion import RedditIngestionAgent
from app.agents.reporter import ReporterAgent
from app.agents.script import ScriptAgent
from app.agents.selection import StorySelectionAgent
from app.agents.validator import SceneValidatorAgent
from app.agents.voice import VoiceAgent
from app.context import Context
from app.db import session_scope
from app.models import Run, Story

log = logging.getLogger("pipeline")


class Pipeline:
    def __init__(self, ctx: Context):
        self.ctx = ctx
        self.settings = ctx.settings

    # ------------------------------------------------------------------ steps
    def ingest_and_select(self, limit: int) -> list[int]:
        with session_scope() as session:
            RedditIngestionAgent(self.ctx).run(session)
            session.flush()
            chosen = StorySelectionAgent(self.ctx).run(session, limit=limit)
            return [s.id for s in chosen]

    def run_once(self, limit: int | None = None) -> list[int]:
        limit = limit or self.settings.videos_per_run
        story_ids = self.ingest_and_select(limit)
        if not story_ids:
            log.info("no eligible stories this run")
        return [self.process_story(sid) for sid in story_ids]

    def process_story(self, story_id: int) -> int:
        with session_scope() as session:
            story = session.get(Story, story_id)
            if story is None:
                raise ValueError(f"story {story_id} not found")
            run = Run(story_id=story.id, status="running")
            session.add(run)
            session.commit()
            reporter = ReporterAgent(self.ctx)
            try:
                self._execute(session, run, story)
                story.status = "used"
                run.status = "done"
            except Exception as e:
                log.error("run %s failed at %s: %s", run.id, run.current_step, e)
                run.status, run.error = "failed", f"{e}\n{traceback.format_exc()[-3000:]}"
                session.commit()
                try:
                    reporter.post_failure(run, str(e))
                except Exception:
                    log.exception("failed to report failure to Slack")
            run.finished_at = datetime.now(timezone.utc)
            return run.id

    def _step(self, session: Session, run: Run, name: str) -> None:
        run.current_step = name
        session.commit()
        log.info("run %s -> %s", run.id, name)

    def _execute(self, session: Session, run: Run, story: Story) -> None:
        out_dir = Path(self.settings.output_dir) / f"run_{run.id:05d}"
        out_dir.mkdir(parents=True, exist_ok=True)
        script_agent, director = ScriptAgent(self.ctx), SceneDirectorAgent(self.ctx)
        validator, voice_agent = SceneValidatorAgent(self.ctx), VoiceAgent(self.ctx)
        assembler, reporter = AssemblerAgent(self.ctx), ReporterAgent(self.ctx)
        versions: dict[str, str] = {}

        self._step(session, run, "script")
        script, versions["script"] = script_agent.run(session, story)
        run.script = script.model_dump()

        self._step(session, run, "direct")
        spec, versions["director"] = director.run(session, script)

        self._step(session, run, "validate_spec")
        review = validator.review_spec(spec, script)
        repairs = 0
        if not review.ok:
            spec = director.repair(session, script, spec, review.issues)
            repairs += 1
            review = validator.review_spec(spec, script)
        run.scene_spec = spec.model_dump()

        self._step(session, run, "voice")
        voice = voice_agent.run(session, script, out_dir)
        versions["voice"] = voice.memory_version
        run.audio_path = str(voice.wav_path)

        self._step(session, run, "validate_frames")
        frame_review = validator.review_keyframes(assembler.keyframes(spec, voice), script)
        if not frame_review.ok:
            spec = director.repair(session, script, spec, frame_review.issues)
            repairs += 1
            run.scene_spec = spec.model_dump()
        run.validation = {
            "spec": review.model_dump(), "frames": frame_review.model_dump(), "repairs": repairs,
        }

        self._step(session, run, "assemble")
        video = assembler.run(spec, voice, out_dir / "video.mp4")
        run.video_path = str(video)
        run.prompt_versions = versions
        assembler.save_keyframes(spec, voice, out_dir)

        metrics: dict = {}
        for agent in (script_agent, director, validator, voice_agent, assembler):
            for k, v in agent.metrics.items():
                metrics[k] = metrics.get(k, 0) + v if isinstance(v, (int, float)) else v
        run.metrics = metrics

        self._step(session, run, "report")
        qa = [x for x in (review.score, frame_review.score) if x]
        meta = {
            "video_s": metrics.get("video_s"),
            "scenes": len(spec.scenes),
            "qa_score": f"{sum(qa) / len(qa):.1f}/10" if qa else "n/a",
            "models": f"{getattr(self.ctx.claude, 'model', '')} + {self.settings.gemini_model}",
            "prompt_versions": ", ".join(f"{k}:{v}" for k, v in versions.items()),
        }
        run.slack_channel, run.slack_ts = reporter.post_run(run, meta)
