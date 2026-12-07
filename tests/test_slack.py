from app.slack.blocks import parse_rating_submission, rating_modal, run_message_blocks


def test_message_blocks_have_feedback_buttons():
    blocks = run_message_blocks(7, "Title", "https://reddit.com/x", "tifu", {"video_s": 50})
    actions = next(b for b in blocks if b["type"] == "actions")
    assert {e["action_id"] for e in actions["elements"]} == {"fb_approve", "fb_reject", "fb_rate"}
    assert all(e["value"] == "7" for e in actions["elements"])


def test_modal_roundtrip():
    modal = rating_modal(3, "t")
    assert modal["private_metadata"] == "3"
    values = {
        "rate_overall": {"value": {"selected_option": {"value": "4"}}},
        "rate_visuals": {"value": {"selected_option": {"value": "2"}}},
        "rate_voice": {"value": {"selected_option": None}},
        "critique": {"value": {"value": "darker colors"}},
    }
    overall, ratings, critique = parse_rating_submission(values)
    assert overall == 4.0 and ratings == {"visuals": 2.0} and critique == "darker colors"


import json
import time

from slack_bolt import BoltRequest
from slack_sdk import WebClient

from app.db import session_scope
from app.models import Feedback, Run, Story
from app.slack import app as slack_app


def _event_body(event):
    return {"type": "event_callback", "team_id": "T1", "api_app_id": "A1", "event_id": "Ev1",
            "event_time": int(time.time()), "event": event, "authorizations": [{"team_id": "T1", "user_id": "UBOT"}]}


def test_bolt_handlers_store_feedback(ctx, monkeypatch):
    monkeypatch.setattr(slack_app, "maybe_distill_async", lambda ctx: None)
    with session_scope() as s:
        story = Story(reddit_id="z", content_hash="z", subreddit="x", title="t", body="b", features={})
        s.add(story); s.flush()
        s.add(Run(story_id=story.id, status="done", slack_ts="111.222")); s.flush()
    from slack_bolt.authorization import AuthorizeResult

    auth = lambda **kw: AuthorizeResult(enterprise_id=None, team_id="T1", bot_token="xoxb-test", bot_user_id="UBOT", bot_id="B1")
    app = slack_app.build_app(ctx, client=WebClient(token="xoxb-test"), token=None, authorize=auth,
                              request_verification_enabled=False, process_before_response=True)

    def send(body):
        resp = app.dispatch(BoltRequest(body=json.dumps(body), headers={"content-type": ["application/json"]}))
        assert resp.status == 200

    send(_event_body({"type": "reaction_added", "user": "U1", "reaction": "fire",
                      "item": {"type": "message", "channel": "C1", "ts": "111.222"}}))
    send(_event_body({"type": "message", "user": "U1", "text": "make the hook faster",
                      "channel": "C1", "ts": "111.999", "thread_ts": "111.222"}))
    send({"type": "view_submission", "team": {"id": "T1"}, "user": {"id": "U1"},
          "view": {"type": "modal", "callback_id": "rate_modal", "private_metadata": "1", "state": {"values": {
              "rate_overall": {"value": {"selected_option": {"value": "2"}}},
              "critique": {"value": {"value": "too bright"}}}}}})
    with session_scope() as s:
        fbs = s.query(Feedback).order_by(Feedback.id).all()
        assert [(f.source, f.overall, f.critique) for f in fbs] == [
            ("reaction", 5.0, ""), ("thread", None, "make the hook faster"), ("modal", 2.0, "too bright")]
