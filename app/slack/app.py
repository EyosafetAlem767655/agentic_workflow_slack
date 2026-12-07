"""Slack Bolt app: buttons, rating modal, emoji reactions, thread critiques, slash command.

Runs in Socket Mode, so no public HTTPS endpoint is required.
"""
from __future__ import annotations

import logging
import threading

from slack_bolt import App

from app.context import Context
from app.db import session_scope
from app.feedback.distiller import distill
from app.feedback.store import REACTION_RATINGS, record_feedback, run_for_slack_ts, should_distill
from app.models import PromptLesson, Run
from app.slack.blocks import parse_rating_submission, rating_modal

log = logging.getLogger("slack")
_distill_lock = threading.Lock()


def maybe_distill_async(ctx: Context) -> None:
    """Kick off lesson distillation in the background once enough critiques piled up."""

    def _work():
        if not _distill_lock.acquire(blocking=False):
            return
        try:
            with session_scope() as s:
                if should_distill(s, ctx.settings):
                    report = distill(s, ctx.claude, ctx.settings)
                    log.info("auto-distill: %s", report)
        except Exception:
            log.exception("distillation failed")
        finally:
            _distill_lock.release()

    threading.Thread(target=_work, daemon=True).start()


def handle_feedback(ctx: Context, run_id: int, **kwargs) -> bool:
    with session_scope() as s:
        run = s.get(Run, run_id)
        if run is None:
            return False
        record_feedback(s, ctx.settings, run, **kwargs)
    maybe_distill_async(ctx)
    return True


def build_app(ctx: Context, pipeline_trigger=None, **app_kwargs) -> App:
    st = ctx.settings
    app_kwargs.setdefault("token", st.slack_bot_token)
    app_kwargs.setdefault("signing_secret", st.slack_signing_secret or None)
    app = App(**app_kwargs)

    def _ack_ephemeral(client, body, text):
        try:
            client.chat_postEphemeral(channel=body["channel"]["id"], user=body["user"]["id"], text=text)
        except Exception:
            log.debug("ephemeral failed", exc_info=True)

    @app.action("fb_approve")
    def on_approve(ack, body, client):
        ack()
        run_id = int(body["actions"][0]["value"])
        handle_feedback(ctx, run_id, source="button", user_id=body["user"]["id"], overall=5.0)
        _ack_ephemeral(client, body, f"Thanks! Run #{run_id} marked approved (5/5).")

    @app.action("fb_reject")
    def on_reject(ack, body, client):
        ack()
        run_id = int(body["actions"][0]["value"])
        handle_feedback(ctx, run_id, source="button", user_id=body["user"]["id"], overall=1.0)
        client.views_open(trigger_id=body["trigger_id"], view=rating_modal(run_id, "What went wrong?"))

    @app.action("fb_rate")
    def on_rate(ack, body, client):
        ack()
        run_id = int(body["actions"][0]["value"])
        with session_scope() as s:
            run = s.get(Run, run_id)
            title = (run.script or {}).get("title", "") if run else ""
        client.views_open(trigger_id=body["trigger_id"], view=rating_modal(run_id, title))

    @app.view("rate_modal")
    def on_rate_submit(ack, body, view):
        ack()
        run_id = int(view["private_metadata"])
        overall, ratings, critique = parse_rating_submission(view["state"]["values"])
        handle_feedback(ctx, run_id, source="modal", user_id=body["user"]["id"],
                        overall=overall, ratings=ratings, critique=critique)

    @app.event("reaction_added")
    def on_reaction(event):
        rating = REACTION_RATINGS.get(event.get("reaction", "").split("::")[0])
        item = event.get("item", {})
        if rating is None or item.get("type") != "message":
            return
        with session_scope() as s:
            run = run_for_slack_ts(s, item.get("ts", ""))
            run_id = run.id if run else None
        if run_id:
            handle_feedback(ctx, run_id, source="reaction", user_id=event.get("user", ""), overall=float(rating))

    @app.event("message")
    def on_message(event):
        # Thread replies under a run's parent message are free-text critiques.
        if event.get("bot_id") or event.get("subtype") or not event.get("thread_ts"):
            return
        if event.get("thread_ts") == event.get("ts"):
            return
        with session_scope() as s:
            run = run_for_slack_ts(s, event["thread_ts"])
            run_id = run.id if run else None
        if run_id and event.get("text"):
            handle_feedback(ctx, run_id, source="thread", user_id=event.get("user", ""), critique=event["text"])

    @app.command("/storybot")
    def on_command(ack, command, respond):
        ack()
        arg = (command.get("text") or "help").strip().lower()
        if arg == "run":
            if pipeline_trigger is None:
                respond("Pipeline trigger not available in this process.")
                return
            threading.Thread(target=pipeline_trigger, daemon=True).start()
            respond("🚀 Pipeline run started. The video will be posted here when ready.")
        elif arg == "lessons":
            with session_scope() as s:
                rows = s.query(PromptLesson).filter(PromptLesson.active == 1).order_by(PromptLesson.agent).all()
                text = "\n".join(f"• [{r.agent}] {r.polarity.upper()}: {r.text} (x{r.support})" for r in rows)
            respond(text or "No lessons learned yet.")
        elif arg == "distill":
            with session_scope() as s:
                report = distill(s, ctx.claude, ctx.settings)
            respond(f"Distilled {report['processed']} feedback items: {report['agents']}")
        elif arg == "status":
            with session_scope() as s:
                runs = s.query(Run).order_by(Run.id.desc()).limit(5).all()
                text = "\n".join(f"#{r.id} {r.status} ({r.current_step}) {(r.script or {}).get('title', '')}" for r in runs)
            respond(text or "No runs yet.")
        else:
            respond("Usage: `/storybot run | status | lessons | distill`")

    return app
