# Setup and deployment

## 1. Prerequisites

* Python 3.11+ and FFmpeg (`apt install ffmpeg fonts-noto-color-emoji`), **or** Docker.
* API access: Reddit (a script app), Anthropic, Google AI Studio (Gemini), and a Slack workspace where you can install apps.

## 2. Credentials

Copy `.env.example` to `.env` and fill it in.

### Reddit
1. Go to https://www.reddit.com/prefs/apps, choose **create another app**, and pick type **script**.
2. Put the client ID (shown under the app name) in `REDDIT_CLIENT_ID` and the secret in `REDDIT_CLIENT_SECRET`.
3. Set `REDDIT_USER_AGENT` to something descriptive that includes your Reddit username (this is Reddit's API rule).
4. Tune `SUBREDDITS`, `MIN_UPVOTES`, `MIN_COMMENTS`, `MIN_WORDS`, `MAX_WORDS` and `NICHE_KEYWORDS`.

If `REDDIT_CLIENT_ID` is empty, the bundled fixture stories are used.

### Anthropic
Create a key in the Claude Console and set `ANTHROPIC_API_KEY`. `CLAUDE_MODEL` defaults to `claude-opus-4-5`. That model retires on 2027-01-22, so switch to `claude-opus-5-5` before then.

### Gemini
Create a key at https://aistudio.google.com/apikey and set `GEMINI_API_KEY`.
* `GEMINI_MODEL` (default `gemini-3-flash-preview`) handles sentiment, spec review and multimodal keyframe review.
* `GEMINI_TTS_MODEL` (default `gemini-2.5-flash-preview-tts`) handles speech. It supports up to two speakers per request, so the script agent limits each script to a narrator plus one character.
* `NARRATOR_VOICE` and `CHARACTER_VOICE` take Gemini prebuilt voice names (Charon, Kore, Puck, Fenrir, Aoede, Zephyr, ...).

### Slack
1. Go to https://api.slack.com/apps, choose **Create New App**, then **From a manifest**, and paste `slack_manifest.yml`.
2. Under **Basic Information**, go to **App-Level Tokens** and create a token with the `connections:write` scope. Set it as `SLACK_APP_TOKEN` (`xapp-...`).
3. Install the app to the workspace. Set the **Bot User OAuth Token** as `SLACK_BOT_TOKEN` (`xoxb-...`) and the **Signing Secret** as `SLACK_SIGNING_SECRET`.
4. Create a channel such as `#story-videos`, run `/invite @StoryBot` in it, and set `SLACK_CHANNEL_ID` to the channel's ID (shown in the channel's details).

Socket Mode is enabled, so the bot needs no public URL, ingress or TLS certificate.

## 3. Run

### Docker (recommended)
```bash
docker compose up -d --build          # SQLite stored in ./data
docker compose logs -f pipeline
```
For Postgres, set `DATABASE_URL=postgresql+psycopg://pipeline:pipeline@db:5432/pipeline` and run
`docker compose --profile postgres up -d --build`.
For Supabase, use the connection string from your Supabase project, in the form `postgresql+psycopg://...`.

### Bare metal
```bash
pip install -r requirements.txt
python -m app init-db
python -m app run-once --live      # one video, posted to Slack
python -m app serve                # bot + scheduler; run it under systemd/supervisor
```

### Any cloud VM
A small VM (2 vCPU / 4 GB) is enough. Rendering a 60-second 1080×1920 video takes about 1–2 minutes of CPU. Install Docker, copy the repo and `.env`, and run `docker compose up -d`. Back up `./data`, which holds the database and the videos.

## 4. Using the feedback loop

On each posted video, reviewers can:

* Click **👍 Approve** (overall rating 5) or **👎 Reject** (overall rating 1). Reject also opens the critique form.
* Click **⭐ Rate & critique** to open a modal with 1–5 ratings for overall, story, script, visuals and voice, plus free text.
* React with :fire: (5), :+1: (4), :thinking_face: (3), :-1: (2) or :x: (1).
* Reply in the thread. Every reply is stored as a critique.

Once `DISTILL_EVERY_N_FEEDBACK` critiques have built up, the distiller runs in the background. You can also run `/storybot distill`. Run `/storybot lessons` to see what the agents have learned.

## 5. Costs (rough, per 60-second video)

Claude makes 2–4 calls (script, direction, possibly repairs), using about 15–25k tokens in total. Gemini Flash makes about 12 small calls plus one multimodal call with about 8 images. Gemini TTS makes one call per scene. Distillation is one Claude call per batch of critiques.
