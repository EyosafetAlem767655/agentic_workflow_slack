"""Web console: JSON API + static landing page and operator console (no build step).

Run with `python -m app web` (or the `web` service in docker-compose).
"""
from __future__ import annotations

import logging
import threading
from collections import OrderedDict
from datetime import datetime, timezone
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from typing import Annotated

from pydantic import BaseModel, Field
from sqlalchemy import select

from app.config import Settings, get_settings
from app.context import Context
from app.db import init_db, session_scope
from app.feedback.distiller import distill
from app.feedback.memory import AGENT_DIMENSION, MAX_MEMORY_CHARS, build_memory, run_rating
from app.feedback.store import pending_distill_count, record_feedback, should_distill
from app.feedback.weights import DEFAULT_WEIGHTS, FEATURES, get_weights
from app.models import Feedback, PromptLesson, Run, Story

log = logging.getLogger("web")
STATIC = Path(__file__).resolve().parent / "static"
STEPS = ["ingest", "script", "direct", "validate_spec", "voice", "validate_frames", "assemble", "report"]
STEP_METRIC = {
    "script": "script_s", "direct": "direct_s", "validate_spec": "validate_spec_s", "voice": "tts_s",
    "validate_frames": "validate_frames_s", "assemble": "render_s",
}
AGENTS = ["script", "director", "voice", "selection"]


class FeedbackIn(BaseModel):
    overall: Annotated[float, Field(ge=1, le=5)] | None = None
    ratings: dict[str, Annotated[float, Field(ge=1, le=5)]] = {}
    critique: str = Field("", max_length=4000)


# --------------------------------------------------------------- serializers --
def _iso(dt: datetime | None) -> str | None:
    if dt is None:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.isoformat()


def _media(settings: Settings, run: Run) -> dict:
    folder = Path(settings.output_dir) / f"run_{run.id:05d}"
    base = f"/media/run_{run.id:05d}"
    frames = sorted(p.name for p in folder.glob("scene_*.jpg")) if folder.exists() else []
    return {
        "video_url": f"{base}/video.mp4" if (folder / "video.mp4").exists() else None,
        "keyframes": [f"{base}/{f}" for f in frames],
        "poster_url": f"{base}/{frames[0]}" if frames else None,
    }


def run_summary(settings: Settings, run: Run) -> dict:
    script = run.script or {}
    m = run.metrics or {}
    ratings = [f.overall for f in run.feedback if f.overall is not None]
    media = _media(settings, run)
    return {
        "id": run.id,
        "status": run.status,
        "step": run.current_step,
        "title": script.get("title") or (run.story.title if run.story else ""),
        "subreddit": run.story.subreddit if run.story else "",
        "story_url": run.story.url if run.story else "",
        "upvotes": run.story.upvotes if run.story else 0,
        "created_at": _iso(run.created_at),
        "finished_at": _iso(run.finished_at),
        "video_s": m.get("video_s"),
        "scenes": len(script.get("scenes", [])),
        "rating": round(sum(ratings) / len(ratings), 2) if ratings else None,
        "feedback_count": len(run.feedback),
        "prompt_versions": run.prompt_versions or {},
        "poster_url": media["poster_url"],
        "error": (run.error or "").splitlines()[0] if run.error else "",
    }


def run_detail(settings: Settings, run: Run) -> dict:
    d = run_summary(settings, run)
    m = run.metrics or {}
    d.update(_media(settings, run))
    d.update({
        "script": run.script or {},
        "scene_spec": run.scene_spec or {},
        "validation": run.validation or {},
        "metrics": m,
        "timeline": [
            {"step": s, "seconds": round(float(m.get(STEP_METRIC[s], 0) or 0), 2)} for s in STEPS if s in STEP_METRIC
        ],
        "story": {
            "title": run.story.title, "body": run.story.body, "url": run.story.url, "subreddit": run.story.subreddit,
            "upvotes": run.story.upvotes, "num_comments": run.story.num_comments, "features": run.story.features or {},
            "score": run.story.score,
        } if run.story else None,
        "feedback": [
            {"id": f.id, "source": f.source, "overall": f.overall, "ratings": f.ratings or {},
             "critique": f.critique, "user": f.user_id, "created_at": _iso(f.created_at)}
            for f in sorted(run.feedback, key=lambda f: f.id, reverse=True)
        ],
    })
    return d


# ----------------------------------------------------------------- the app --
def create_app(settings: Settings | None = None, dry_run: bool | None = None) -> FastAPI:
    settings = settings or get_settings()
    init_db(settings.database_url)
    if dry_run is None:
        dry_run = settings.dry_run or not (settings.anthropic_api_key and settings.gemini_api_key)
    ctx = Context.build(settings, dry_run=dry_run)
    state = {"lock": threading.Lock(), "running": False, "message": "", "started_at": None}

    app = FastAPI(title="Slate console", docs_url="/api/docs", redoc_url=None)
    out_dir = Path(settings.output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    app.mount("/media", StaticFiles(directory=str(out_dir)), name="media")
    app.mount("/static", StaticFiles(directory=str(STATIC)), name="static")

    @app.get("/", include_in_schema=False)
    def landing():
        return FileResponse(STATIC / "landing.html")

    @app.get("/console", include_in_schema=False)
    def console():
        return FileResponse(STATIC / "console.html")

    # ------------------------------------------------------------ read API --
    @app.get("/api/overview")
    def overview():
        with session_scope() as s:
            runs = s.scalars(select(Run).order_by(Run.id.desc())).all()
            done = [r for r in runs if r.status == "done"]
            rated = [(r, run_rating(r)) for r in done]
            rated = [(r, v) for r, v in rated if v is not None]
            avg_rating = sum(v for _, v in rated) / len(rated) if rated else None
            approval = sum(1 for _, v in rated if v >= 4) / len(rated) if rated else None
            renders = [float((r.metrics or {}).get("render_s", 0)) for r in done if (r.metrics or {}).get("render_s")]
            totals = [sum(float((r.metrics or {}).get(k, 0) or 0) for k in STEP_METRIC.values()) for r in done]

            by_version: "OrderedDict[str, list[float]]" = OrderedDict()
            for r, v in sorted(rated, key=lambda x: x[0].id):
                by_version.setdefault((r.prompt_versions or {}).get("script", "base"), []).append(v)
            step_avgs = []
            for step, key in STEP_METRIC.items():
                vals = [float((r.metrics or {}).get(key, 0) or 0) for r in done]
                step_avgs.append({"step": step, "seconds": round(sum(vals) / len(vals), 2) if vals else 0})
            live = next((r for r in runs if r.status == "running"), None)
            return {
                "mode": "dry-run" if ctx.dry_run else "live",
                "models": {"claude": settings.claude_model, "gemini": settings.gemini_model,
                           "tts": settings.gemini_tts_model},
                "counts": {
                    "runs": len(runs), "done": len(done), "failed": sum(1 for r in runs if r.status == "failed"),
                    "stories": s.query(Story).count(), "feedback": s.query(Feedback).count(),
                    "lessons": s.query(PromptLesson).filter(PromptLesson.active == 1).count(),
                    "pending_distill": pending_distill_count(s),
                },
                "avg_rating": round(avg_rating, 2) if avg_rating is not None else None,
                "approval_rate": round(approval, 3) if approval is not None else None,
                "avg_render_s": round(sum(renders) / len(renders), 1) if renders else None,
                "avg_total_s": round(sum(totals) / len(totals), 1) if totals else None,
                "rating_by_version": [
                    {"version": k, "runs": len(v), "avg": round(sum(v) / len(v), 2)} for k, v in by_version.items()
                ],
                "step_avgs": step_avgs,
                "recent": [run_summary(settings, r) for r in runs[:8]],
                "live": run_detail(settings, live) if live else None,
                "pipeline": {"running": state["running"], "message": state["message"]},
            }

    @app.get("/api/runs")
    def list_runs():
        with session_scope() as s:
            return [run_summary(settings, r) for r in s.scalars(select(Run).order_by(Run.id.desc())).all()]

    @app.get("/api/runs/{run_id}")
    def get_run(run_id: int):
        with session_scope() as s:
            run = s.get(Run, run_id)
            if not run:
                raise HTTPException(404, "run not found")
            return run_detail(settings, run)

    @app.get("/api/stories")
    def stories():
        with session_scope() as s:
            rows = s.scalars(select(Story).order_by(Story.id.desc()).limit(100)).all()
            return [{
                "id": st.id, "title": st.title, "subreddit": st.subreddit, "url": st.url, "upvotes": st.upvotes,
                "num_comments": st.num_comments, "words": st.word_count, "status": st.status, "score": st.score,
                "sentiment": st.sentiment, "created_at": _iso(st.created_at),
                "features": {k: v for k, v in (st.features or {}).items() if k in FEATURES},
                "niche": (st.features or {}).get("niche_label"),
            } for st in rows]

    @app.get("/api/learning")
    def learning():
        with session_scope() as s:
            lessons = s.scalars(select(PromptLesson).where(PromptLesson.active == 1)).all()
            memories = {}
            for a in AGENTS:
                m = build_memory(s, a, settings)
                memories[a] = {"version": m.version, "text": m.text, "chars": len(m.text), "cap": MAX_MEMORY_CHARS}
            weights = get_weights(s)
            fbs = s.scalars(select(Feedback).order_by(Feedback.id.desc()).limit(25)).all()
            return {
                "lessons": {a: [{"text": l.text, "polarity": l.polarity, "support": l.support,
                                 "updated_at": _iso(l.updated_at)}
                                for l in sorted(lessons, key=lambda l: -l.support) if l.agent == a] for a in AGENTS},
                "memory": memories,
                "dimension": AGENT_DIMENSION,
                "weights": [{"feature": f, "weight": round(weights[f], 3), "baseline": DEFAULT_WEIGHTS[f]}
                            for f in FEATURES],
                "pending_distill": pending_distill_count(s),
                "distill_every": settings.distill_every_n_feedback,
                "feed": [{
                    "id": f.id, "run_id": f.run_id, "title": (f.run.script or {}).get("title", "") if f.run else "",
                    "source": f.source, "overall": f.overall, "ratings": f.ratings or {}, "critique": f.critique,
                    "distilled": bool(f.distilled), "created_at": _iso(f.created_at),
                } for f in fbs],
            }

    # ----------------------------------------------------------- write API --
    def _pipeline_worker():
        from app.pipeline import Pipeline

        try:
            ids = Pipeline(ctx).run_once(1)
            state["message"] = f"Finished run #{ids[0]}" if ids else "No eligible stories in the queue right now."
        except Exception as e:  # surfaced in the UI
            log.exception("pipeline run failed")
            state["message"] = f"Pipeline error: {e}"
        finally:
            state["running"] = False

    @app.post("/api/runs", status_code=202)
    def start_run():
        with state["lock"]:
            if state["running"]:
                raise HTTPException(409, "a run is already in progress")
            state.update(running=True, message="Starting…", started_at=_iso(datetime.now(timezone.utc)))
        threading.Thread(target=_pipeline_worker, daemon=True).start()
        return {"started": True}

    @app.post("/api/runs/{run_id}/feedback", status_code=201)
    def add_feedback(run_id: int, body: FeedbackIn):
        if body.overall is None and not body.ratings and not body.critique.strip():
            raise HTTPException(422, "empty feedback")
        with session_scope() as s:
            run = s.get(Run, run_id)
            if not run:
                raise HTTPException(404, "run not found")
            fb = record_feedback(s, settings, run, source="console", user_id="console",
                                 overall=body.overall, ratings=body.ratings, critique=body.critique)
            fb_id = fb.id
            distilled = None
            if should_distill(s, settings):
                distilled = distill(s, ctx.claude, settings)
        return {"id": fb_id, "distilled": distilled}

    @app.post("/api/distill")
    def distill_now():
        with session_scope() as s:
            return distill(s, ctx.claude, settings)

    return app
