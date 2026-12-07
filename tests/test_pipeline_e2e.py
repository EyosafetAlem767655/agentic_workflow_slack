import json
from pathlib import Path

from app.db import session_scope
from app.feedback.store import record_feedback
from app.models import Run
from app.pipeline import Pipeline


def test_dry_run_end_to_end(ctx):
    run_ids = Pipeline(ctx).run_once(limit=1)
    assert len(run_ids) == 1
    with session_scope() as s:
        run = s.get(Run, run_ids[0])
        assert run.status == "done", run.error
        assert Path(run.video_path).exists()
        assert run.prompt_versions["script"] == "base"
        preview = json.loads(Path(run.video_path).with_suffix(".slack.json").read_text())
        assert preview["blocks"][0]["type"] == "header"
        record_feedback(s, ctx.settings, run, source="modal", overall=5, ratings={"script": 5}, critique="great hook")
    # the next run sees the rated example in its memory -> new prompt version
    run2 = Pipeline(ctx).run_once(limit=1)[0]
    with session_scope() as s:
        assert s.get(Run, run2).prompt_versions["script"] != "base"
    assert "Highly rated past outputs" in ctx.claude.calls[-2]["memory"] or any(
        "Highly rated" in c["memory"] for c in ctx.claude.calls
    )
