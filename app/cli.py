"""Command-line entry point: `python -m app <command>`."""
from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Optional

import typer

from app.config import get_settings
from app.context import Context
from app.db import init_db, session_scope

cli = typer.Typer(add_completion=False, help="Reddit -> animated video multi-agent pipeline with Slack RLHF.")


def _setup(dry_run: bool | None = None) -> Context:
    st = get_settings()
    logging.basicConfig(level=st.log_level, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    init_db()
    return Context.build(st, dry_run=dry_run)


@cli.command("init-db")
def init_db_cmd():
    """Create database tables."""
    _setup()
    typer.echo("database ready")


@cli.command()
def ingest(dry_run: bool = typer.Option(None, "--dry-run/--live")):
    """Fetch and store new Reddit stories."""
    from app.agents.ingestion import RedditIngestionAgent

    ctx = _setup(dry_run)
    with session_scope() as s:
        ids = RedditIngestionAgent(ctx).run(s)
    typer.echo(f"stored {len(ids)} new stories: {ids}")


@cli.command("run-once")
def run_once(
    dry_run: bool = typer.Option(None, "--dry-run/--live", help="Use offline stubs instead of real APIs"),
    limit: int = typer.Option(0, help="Videos to produce (default VIDEOS_PER_RUN)"),
    story_id: Optional[int] = typer.Option(None, help="Process a specific stored story"),
):
    """Run the whole pipeline once."""
    from app.pipeline import Pipeline

    ctx = _setup(dry_run)
    p = Pipeline(ctx)
    run_ids = [p.process_story(story_id)] if story_id else p.run_once(limit or None)
    from app.models import Run

    with session_scope() as s:
        for rid in run_ids:
            r = s.get(Run, rid)
            typer.echo(f"run #{r.id}: {r.status} video={r.video_path} {r.error.splitlines()[0] if r.error else ''}")


@cli.command()
def serve():
    """Start the Slack bot (Socket Mode) and the periodic pipeline scheduler."""
    from apscheduler.schedulers.background import BackgroundScheduler
    from apscheduler.triggers.cron import CronTrigger
    from slack_bolt.adapter.socket_mode import SocketModeHandler

    from app.pipeline import Pipeline
    from app.slack.app import build_app

    ctx = _setup()
    st = ctx.settings
    pipeline = Pipeline(ctx)
    scheduler = BackgroundScheduler(timezone="UTC")
    scheduler.add_job(pipeline.run_once, CronTrigger.from_crontab(st.schedule_cron), max_instances=1, coalesce=True)
    scheduler.start()
    logging.getLogger("serve").info("scheduler started: %s", st.schedule_cron)
    app = build_app(ctx, pipeline_trigger=pipeline.run_once)
    SocketModeHandler(app, st.slack_app_token).start()


@cli.command()
def web(host: str = typer.Option("0.0.0.0"), port: int = typer.Option(8080),
        dry_run: bool = typer.Option(None, "--dry-run/--live", help="Default: dry run unless API keys are set")):
    """Serve the landing page and operator console (http://localhost:8080)."""
    import uvicorn

    from app.web.server import create_app

    st = get_settings()
    logging.basicConfig(level=st.log_level, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    uvicorn.run(create_app(st, dry_run=dry_run), host=host, port=port, log_level="warning")


@cli.command()
def distill(dry_run: bool = typer.Option(None, "--dry-run/--live")):
    """Distill pending Slack critiques into prompt lessons now."""
    from app.feedback.distiller import distill as do_distill

    ctx = _setup(dry_run)
    with session_scope() as s:
        report = do_distill(s, ctx.claude, ctx.settings)
    typer.echo(json.dumps(report, indent=2, default=str))


@cli.command()
def lessons():
    """Show active lessons and the current memory block per agent."""
    from app.feedback.memory import build_memory
    from app.feedback.weights import get_weights

    ctx = _setup(True)
    with session_scope() as s:
        for agent in ("script", "director", "voice", "selection"):
            m = build_memory(s, agent, ctx.settings)
            typer.echo(f"=== {agent} (version {m.version}) ===\n{m.text or '(empty)'}\n")
        typer.echo(f"selection weights: {get_weights(s)}")


@cli.command("feedback")
def add_feedback(run_id: int, overall: float = typer.Option(None), critique: str = typer.Option("")):
    """Record feedback manually (useful for testing without Slack)."""
    from app.feedback.store import record_feedback
    from app.models import Run

    ctx = _setup(True)
    with session_scope() as s:
        run = s.get(Run, run_id)
        if not run:
            raise typer.BadParameter(f"run {run_id} not found")
        record_feedback(s, ctx.settings, run, source="cli", overall=overall, critique=critique)
    typer.echo("feedback recorded")


@cli.command("render-spec")
def render_spec(spec_file: Path, seconds_per_scene: float = 3.0, out: Path = Path("data/output/spec_preview.mp4")):
    """Render a VideoSpec JSON file with silent audio (for designing/debugging scenes)."""
    from app.agents.voice import VoiceResult
    from app.agents.assembler import AssemblerAgent
    from app.render.audio import silence, write_wav
    from app.schemas import VideoSpec

    ctx = _setup(True)
    spec = VideoSpec.model_validate_json(spec_file.read_text())
    n = len(spec.scenes)
    wav = write_wav(out.with_suffix(".wav"), silence(seconds_per_scene * n))
    voice = VoiceResult(wav_path=wav, durations=[seconds_per_scene] * n, cues=[[] for _ in range(n)], memory_version="-")
    AssemblerAgent(ctx).run(spec, voice, out)
    typer.echo(f"wrote {out}")


if __name__ == "__main__":
    cli()
