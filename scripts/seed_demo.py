"""Populate a demo database for the web console with real dry-run renders.

Runs the actual pipeline offline (stubbed Claude/Gemini, real renderer + FFmpeg)
on the bundled fixture stories, then records SIMULATED reviewer feedback and
distills it, so every console page has content. Leaves one story unprocessed
so "Run pipeline" can be demonstrated live.

    python scripts/seed_demo.py            # uses DATABASE_URL / OUTPUT_DIR from .env
"""
from __future__ import annotations

import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.config import get_settings  # noqa: E402
from app.context import Context  # noqa: E402
from app.db import init_db, session_scope  # noqa: E402
from app.feedback.distiller import distill  # noqa: E402
from app.feedback.store import record_feedback  # noqa: E402
from app.models import Feedback, Run  # noqa: E402
from app.pipeline import Pipeline  # noqa: E402

# (source, overall, per-dimension ratings, critique) per run: simulated reviewers.
FEEDBACK = [
    [("modal", 3, {"story": 4, "script": 2, "visuals": 3, "voice": 3},
      "Hook is way too slow, it takes eight seconds before anything happens."),
     ("reaction", 2, {}, "")],
    [("thread", None, {}, "Colors are too bright and the emoji feel a bit childish."),
     ("modal", 3, {"story": 3, "script": 3, "visuals": 2, "voice": 2}, "Voice sounds flat and robotic on the punchline.")],
    [("modal", 4, {"story": 4, "script": 4, "visuals": 3, "voice": 3}, "Better hook. The ending should ask a question to get comments."),
     ("reaction", 5, {}, "")],
    [("modal", 4, {"story": 4, "script": 4, "visuals": 4, "voice": 4}, "Love the shake on the twist. Captions are easy to read now."),
     ("thread", None, {}, "Pace feels rushed in the last scene, give the payoff a beat.")],
    [("button", 5, {}, ""),
     ("modal", 5, {"story": 5, "script": 5, "visuals": 4, "voice": 5}, "This is the one. Open on the absurd moment like this every time.")],
    [("modal", 4, {"story": 5, "script": 4, "visuals": 4, "voice": 4}, "Good story pick, very relatable workplace drama. Hook could be punchier."),
     ("reaction", 4, {}, "")],
]
DISTILL_AFTER = {1, 3, 5}  # zero-based run indexes


def main() -> None:
    st = get_settings().model_copy(update={"video_width": 540, "video_height": 960, "video_fps": 24, "dry_run": True})
    init_db(st.database_url)
    ctx = Context.build(st, dry_run=True)
    pipeline = Pipeline(ctx)
    now = datetime.now(timezone.utc)
    for i, items in enumerate(FEEDBACK):
        run_id = pipeline.run_once(1)[0]
        with session_scope() as s:
            run = s.get(Run, run_id)
            print(f"run #{run.id}: {run.status} {(run.script or {}).get('title', '')[:60]}")
            when = now - timedelta(hours=(len(FEEDBACK) - i) * 9 + 3)
            run.created_at, run.finished_at = when, when + timedelta(minutes=2)
            for j, (source, overall, ratings, critique) in enumerate(items):
                fb = record_feedback(s, st, run, source=source, user_id=f"U0DEMO{j}", overall=overall,
                                     ratings=ratings, critique=critique)
                fb.created_at = when + timedelta(minutes=20 + 35 * j)
            if i in DISTILL_AFTER:
                report = distill(s, ctx.claude, st)
                print("  distilled:", report["agents"])
    with session_scope() as s:
        print(f"{s.query(Run).count()} runs, {s.query(Feedback).count()} feedback items")


if __name__ == "__main__":
    main()
