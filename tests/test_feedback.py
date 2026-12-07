from app.feedback.distiller import distill
from app.feedback.memory import MAX_MEMORY_CHARS, build_memory
from app.feedback.store import REACTION_RATINGS, record_feedback, should_distill
from app.feedback.weights import DEFAULT_WEIGHTS, get_weights
from app.models import PromptLesson, Run, Story


def make_run(session, rating_features=None):
    story = Story(reddit_id=f"r{session.query(Story).count()}", content_hash=str(session.query(Story).count()),
                  subreddit="x", title="t", body="b", features=rating_features or {"engagement": 1.0, "discussion": 0.0})
    session.add(story)
    session.flush()
    run = Run(story_id=story.id, status="done",
              script={"title": "Great title", "hook": "Great hook", "speakers": [],
                      "scenes": [{"index": 0, "lines": [{"speaker": "Narrator", "text": "line"}]}]},
              scene_spec={"style_notes": "bold", "scenes": [{"index": 0}]})
    session.add(run)
    session.flush()
    return run


def test_rating_updates_selection_weights(ctx, session):
    run = make_run(session)
    record_feedback(session, ctx.settings, run, source="button", overall=5)
    w = get_weights(session)
    assert w["engagement"] > DEFAULT_WEIGHTS["engagement"]
    assert w["discussion"] < DEFAULT_WEIGHTS["discussion"]


def test_distill_creates_lessons_and_changes_memory_version(ctx, session):
    run = make_run(session)
    before = build_memory(session, "script", ctx.settings)
    assert before.version == "base"
    record_feedback(session, ctx.settings, run, source="thread", critique="hook was too slow")
    assert not should_distill(session, ctx.settings)
    record_feedback(session, ctx.settings, run, source="modal", overall=5, ratings={"script": 5}, critique="loved it")
    assert should_distill(session, ctx.settings)
    report = distill(session, ctx.claude, ctx.settings)
    assert report["processed"] == 2
    assert session.query(PromptLesson).filter_by(agent="script", active=1).count() == 1
    after = build_memory(session, "script", ctx.settings)
    assert "DO:" in after.text and "Great hook" in after.text  # lesson + few-shot example
    assert after.version != before.version
    assert not should_distill(session, ctx.settings)


def test_memory_is_bounded(ctx, session):
    for i in range(50):
        session.add(PromptLesson(agent="director", text=f"lesson {i} " + "x" * 200, support=i))
    session.flush()
    mem = build_memory(session, "director", ctx.settings)
    assert len(mem.text) <= MAX_MEMORY_CHARS
    assert mem.text.count("- DO:") <= ctx.settings.max_lessons_per_agent


def test_reaction_map_has_positive_and_negative():
    assert REACTION_RATINGS["fire"] > 3 > REACTION_RATINGS["-1"]
