"""Reddit ingestion: fetch, filter and deduplicate high-engagement stories."""
from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agents.base import Agent
from app.models import Story

FIXTURES = Path(__file__).resolve().parent.parent / "fixtures" / "stories.json"
REMOVED = {"[removed]", "[deleted]", ""}


@dataclass
class RawPost:
    reddit_id: str
    subreddit: str
    title: str
    body: str
    url: str
    author: str
    upvotes: int
    num_comments: int
    upvote_ratio: float
    over_18: bool = False
    stickied: bool = False


def normalize(text: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^\w\s]", "", text.lower())).strip()


def content_hash(title: str, body: str) -> str:
    return hashlib.sha256(normalize(body or title).encode()).hexdigest()


def word_count(text: str) -> int:
    return len(re.findall(r"\b\w+\b", text))


class RedditIngestionAgent(Agent):
    name = "ingestion"

    def fetch(self) -> list[RawPost]:
        if self.ctx.dry_run or not self.settings.reddit_client_id:
            self.log.info("using fixture stories (dry run or no Reddit credentials)")
            return [RawPost(**p) for p in json.loads(FIXTURES.read_text())]
        import praw

        reddit = praw.Reddit(
            client_id=self.settings.reddit_client_id,
            client_secret=self.settings.reddit_client_secret,
            user_agent=self.settings.reddit_user_agent,
            check_for_async=False,
        )
        posts: list[RawPost] = []
        for name in self.settings.subreddit_list:
            try:
                for s in reddit.subreddit(name).top(
                    time_filter=self.settings.reddit_time_filter, limit=self.settings.reddit_fetch_limit
                ):
                    if not s.is_self:
                        continue
                    posts.append(
                        RawPost(
                            reddit_id=s.id,
                            subreddit=name,
                            title=s.title,
                            body=s.selftext or "",
                            url=f"https://www.reddit.com{s.permalink}",
                            author=str(s.author) if s.author else "",
                            upvotes=int(s.score),
                            num_comments=int(s.num_comments),
                            upvote_ratio=float(getattr(s, "upvote_ratio", 0.0) or 0.0),
                            over_18=bool(s.over_18),
                            stickied=bool(s.stickied),
                        )
                    )
            except Exception as e:  # one bad subreddit should not kill the run
                self.log.warning("failed to fetch r/%s: %s", name, e)
        return posts

    def passes_filters(self, p: RawPost) -> tuple[bool, str]:
        s = self.settings
        if p.stickied:
            return False, "stickied"
        if p.over_18 and not s.allow_nsfw:
            return False, "nsfw"
        if p.body.strip() in REMOVED:
            return False, "removed"
        if p.upvotes < s.min_upvotes:
            return False, "low_upvotes"
        if p.num_comments < s.min_comments:
            return False, "low_comments"
        wc = word_count(p.body)
        if not (s.min_words <= wc <= s.max_words):
            return False, "length"
        return True, "ok"

    def run(self, session: Session) -> list[int]:
        """Fetch + filter + dedupe + store. Returns ids of newly stored stories."""
        new_ids: list[int] = []
        stats: dict[str, int] = {}
        with self.timed("ingest"):
            for p in self.fetch():
                ok, reason = self.passes_filters(p)
                stats[reason] = stats.get(reason, 0) + 1
                if not ok:
                    continue
                h = content_hash(p.title, p.body)
                dup = session.scalars(
                    select(Story.id).where((Story.reddit_id == p.reddit_id) | (Story.content_hash == h))
                ).first()
                if dup:
                    stats["duplicate"] = stats.get("duplicate", 0) + 1
                    continue
                story = Story(
                    reddit_id=p.reddit_id, content_hash=h, subreddit=p.subreddit, title=p.title, body=p.body,
                    url=p.url, author=p.author, upvotes=p.upvotes, num_comments=p.num_comments,
                    upvote_ratio=p.upvote_ratio, word_count=word_count(p.body),
                )
                session.add(story)
                session.flush()
                new_ids.append(story.id)
        self.log.info("ingestion stats: %s, new=%d", stats, len(new_ids))
        return new_ids
