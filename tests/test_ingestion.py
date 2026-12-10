from app.agents.ingestion import RedditIngestionAgent, content_hash
from app.agents.selection import StorySelectionAgent
from app.models import Story


def test_ingestion_filters_and_dedupes(ctx, session):
    agent = RedditIngestionAgent(ctx)
    first = agent.run(session)
    assert len(first) == 7  # the one short fixture is filtered out
    assert agent.run(session) == []  # second run: all duplicates


def test_content_hash_normalizes_whitespace_and_punctuation():
    assert content_hash("a", "Hello,   World!") == content_hash("b", "hello world")


def test_selection_marks_selected(ctx, session):
    RedditIngestionAgent(ctx).run(session)
    chosen = StorySelectionAgent(ctx).run(session, limit=1)
    assert len(chosen) == 1 and chosen[0].status == "selected"
    assert chosen[0].features["intensity"] >= 0
    assert session.query(Story).filter(Story.status == "new").count() == 6
