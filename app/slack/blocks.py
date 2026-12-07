"""Slack Block Kit builders (pure functions, easy to unit test)."""
from __future__ import annotations

RATING_DIMENSIONS = [
    ("overall", "Overall"),
    ("story", "Story choice"),
    ("script", "Script / hook"),
    ("visuals", "Visuals / animation"),
    ("voice", "Voice / delivery"),
]


def run_message_blocks(run_id: int, title: str, story_url: str, subreddit: str, meta: dict) -> list[dict]:
    fields = [
        f"*Subreddit:* r/{subreddit}",
        f"*Length:* {meta.get('video_s', '?')}s",
        f"*Scenes:* {meta.get('scenes', '?')}",
        f"*QA score:* {meta.get('qa_score', 'n/a')}",
        f"*Models:* {meta.get('models', '')}",
        f"*Prompt versions:* {meta.get('prompt_versions', '')}",
    ]
    return [
        {"type": "header", "text": {"type": "plain_text", "text": f"New video #{run_id}: {title}"[:150]}},
        {"type": "section", "text": {"type": "mrkdwn", "text": f"<{story_url}|Source post>  •  Video, script and metadata are in the thread."}},
        {"type": "section", "fields": [{"type": "mrkdwn", "text": f} for f in fields]},
        {
            "type": "actions",
            "block_id": "feedback_actions",
            "elements": [
                {"type": "button", "action_id": "fb_approve", "style": "primary", "value": str(run_id),
                 "text": {"type": "plain_text", "text": "👍 Approve"}},
                {"type": "button", "action_id": "fb_reject", "style": "danger", "value": str(run_id),
                 "text": {"type": "plain_text", "text": "👎 Reject"}},
                {"type": "button", "action_id": "fb_rate", "value": str(run_id),
                 "text": {"type": "plain_text", "text": "⭐ Rate & critique"}},
            ],
        },
        {"type": "context", "elements": [{"type": "mrkdwn", "text":
            "React with :fire: :+1: :-1: for quick ratings, or reply in the thread with critique. Feedback trains the next runs."}]},
    ]


def rating_modal(run_id: int, title: str) -> dict:
    options = [{"text": {"type": "plain_text", "text": f"{'⭐' * i} {i}"}, "value": str(i)} for i in range(5, 0, -1)]
    blocks: list[dict] = []
    for key, label in RATING_DIMENSIONS:
        blocks.append({
            "type": "input", "block_id": f"rate_{key}", "optional": key != "overall",
            "label": {"type": "plain_text", "text": label},
            "element": {"type": "static_select", "action_id": "value", "options": options,
                        "placeholder": {"type": "plain_text", "text": "1–5"}},
        })
    blocks.append({
        "type": "input", "block_id": "critique", "optional": True,
        "label": {"type": "plain_text", "text": "What should change next time?"},
        "element": {"type": "plain_text_input", "action_id": "value", "multiline": True,
                    "placeholder": {"type": "plain_text", "text": "e.g. hook was slow; use darker colors on the twist"}},
    })
    return {
        "type": "modal",
        "callback_id": "rate_modal",
        "private_metadata": str(run_id),
        "title": {"type": "plain_text", "text": "Rate this video"},
        "submit": {"type": "plain_text", "text": "Submit"},
        "close": {"type": "plain_text", "text": "Cancel"},
        "blocks": [{"type": "section", "text": {"type": "mrkdwn", "text": f"*#{run_id}* {title}"[:2900]}}] + blocks,
    }


def parse_rating_submission(values: dict) -> tuple[float | None, dict, str]:
    """Extract (overall, per-dimension ratings, critique) from a view_submission state."""
    ratings: dict[str, float] = {}
    for key, _ in RATING_DIMENSIONS:
        sel = (values.get(f"rate_{key}", {}).get("value", {}) or {}).get("selected_option")
        if sel:
            ratings[key] = float(sel["value"])
    critique = (values.get("critique", {}).get("value", {}) or {}).get("value") or ""
    overall = ratings.pop("overall", None)
    return overall, ratings, critique


def script_text(script: dict) -> str:
    lines = [f"*{script.get('title', '')}*", f"_Hook:_ {script.get('hook', '')}", ""]
    for sc in script.get("scenes", []):
        lines.append(f"*Scene {sc.get('index')}* ({sc.get('mood')})")
        lines += [f"> *{ln.get('speaker')}*: {ln.get('text')}" for ln in sc.get("lines", [])]
    lines += ["", script.get("caption", ""), " ".join(script.get("hashtags", []))]
    return "\n".join(lines)[:3900]
