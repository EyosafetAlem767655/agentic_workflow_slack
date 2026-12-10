# Agentic Workflow → Slack: Reddit Story Video Pipeline with Human Feedback

A modular, multi-agent pipeline that:

1. **Ingests** high-engagement Reddit stories (configurable subreddits, upvotes, comments, length, NSFW filter), dedupes them, and stores them in SQLite or Postgres/Supabase.
2. **Selects** the best story with a weighted score. Gemini 3 Flash adds sentiment, intensity and safety signals, and the weights are **learned from Slack ratings**.
3. **Writes** a scene-by-scene narration script with **Claude Opus 4.5** (structured output).
4. **Directs** the animation with Claude: each scene becomes a validated JSON **scene DSL** (backgrounds, emoji "characters", text, chat bubbles, shapes, animations, camera moves).
5. **Validates** with **Gemini 3 Flash**: deterministic layout checks, a spec review, and a **multimodal check of rendered keyframes**. Claude gets one repair pass if needed.
6. **Voices** it with **Gemini TTS** using expressive **multi-speaker** narration (narrator plus one character).
7. **Assembles** an MP4 (1080×1920, H.264/AAC). A deterministic Pillow renderer pipes frames into FFmpeg. Each scene's length is the measured length of its audio, so sync is exact, and captions highlight word by word.
8. **Reports** to Slack with the video, script and metadata, plus **Approve / Reject / Rate** buttons, a rating modal, emoji reactions and thread critiques.
9. **Self-improves**: feedback is stored and then distilled into a small set of per-agent **lessons** and **few-shot examples** that go into future prompts. Story-selection weights are updated online.

```
Reddit ─► Ingestion ─► Selection(Gemini) ─► Script(Claude) ─► Director(Claude)
                                                                   │
            Slack ◄── Reporter ◄── Assembler(FFmpeg) ◄── Voice(Gemini TTS) ◄── Validator(Gemini) ⇄ repair
              │
              └─► buttons / modal / reactions / thread ─► Feedback DB ─► Distiller(Claude) ─► Lessons + few-shot
                                                                   └──► selection weights (online)
```

## Quick start (no API keys needed)

```bash
python -m venv .venv && . .venv/bin/activate
pip install -r requirements-dev.txt          # needs ffmpeg on PATH
python -m app run-once --dry-run             # offline stubs -> data/output/run_00001/video.mp4
pytest -q                                    # 19 tests, includes a real render + ffmpeg mux
```

The dry run uses deterministic stand-ins for Claude, Gemini and TTS (TTS is replaced by a tone sized to the word count), along with bundled fixture stories. It runs the real renderer and FFmpeg, and it writes the Slack message it would post to `video.slack.json`.

## Web console

A landing page and an operator console are served by the same Python app. They're plain HTML, CSS and JS, so there's no npm and no build step.

```bash
python -m app web                            # http://localhost:8080  (dry run if API keys are missing)
python scripts/seed_demo.py                  # optional: 6 demo runs with simulated reviewer feedback
docker compose up -d web                     # same thing in Docker, on port 8080
```

* **Landing** (`/`): what the system does, real rendered frames, the scene format, and the feedback loop.
* **Overview** (`/console`): videos made, ratings, approval rate, rating by prompt version, time per step, and a **Run pipeline** button with live progress.
* **Run sheet**: the video, production timeline, QA results, prompt versions, a storyboard, and a form to rate and critique the run. Ratings entered here go through the same path as ratings from Slack.
* **Learning**: each agent's distilled rules, the exact memory block it receives (with the 2,400-character cap), and the learned story-selection weights.
* **Story queue**: ingested stories with their signals and scores.

The JSON API is documented at `/api/docs`.

| | |
|---|---|
| ![Landing](docs/screenshots/01-landing-hero.png) | ![Overview](docs/screenshots/03-console-overview.png) |
| ![Run sheet](docs/screenshots/04-console-run-detail.png) | ![Learning](docs/screenshots/06-console-learning.png) |
| ![Live run](docs/screenshots/11-console-live-run.png) | ![Story queue](docs/screenshots/08-console-stories.png) |

The screenshots come from a dry-run demo instance. Model calls are stubbed and reviewer feedback is simulated, but the frames, videos and timings are real renders.

## Production

```bash
cp .env.example .env        # fill in keys, see docs/SETUP.md
docker compose up -d --build
```

`serve` starts the Slack bot in Socket Mode (no public URL needed) and the cron scheduler (`SCHEDULE_CRON`). From Slack: `/storybot run | status | lessons | distill`.

| Command | What it does |
|---|---|
| `python -m app run-once [--dry-run] [--story-id N]` | Run the full pipeline once |
| `python -m app serve` | Start the Slack bot and the scheduler |
| `python -m app web [--port 8080]` | Start the landing page and console |
| `python -m app ingest` | Fetch and store new stories only |
| `python -m app distill` | Turn pending critiques into lessons now |
| `python -m app lessons` | Show each agent's current memory block and the selection weights |
| `python -m app feedback RUN_ID --overall 4 --critique "..."` | Record feedback without Slack |
| `python -m app render-spec spec.json` | Render a scene spec with silent audio, to design or debug visuals |

## Docs

* [docs/SETUP.md](docs/SETUP.md): API keys, Slack app (manifest included), deployment
* [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md): agents, data model, the feedback loop, and answers to the screening questions
* [docs/WALKTHROUGH.md](docs/WALKTHROUGH.md): a script for recording the Loom walkthrough

## Model note

`CLAUDE_MODEL` defaults to `claude-opus-4-5`, as the brief specifies. **Anthropic has deprecated that model, and it retires on 2027-01-22.** Set `CLAUDE_MODEL=claude-opus-5-5` to move to the current Opus. No code changes are needed, because the pipeline uses structured outputs (`output_config`), which both models support. Gemini model IDs are also set through the environment (`GEMINI_MODEL`, `GEMINI_TTS_MODEL`).

## Project layout

```
app/
  agents/      ingestion, selection, script, director, validator, voice, assembler, reporter
  feedback/    store (DB writes), memory (bounded prompt injection), distiller, weights
  llm/         claude.py, gemini.py, stubs.py (offline)
  render/      renderer.py (scene DSL -> frames -> ffmpeg), audio.py
  slack/       app.py (Bolt handlers), blocks.py (Block Kit)
  pipeline.py  orchestrator      cli.py  commands      schemas.py  structured-output models
prompts/       versioned base system prompts (script, director, distill)
tests/         unit and end-to-end tests (offline)
```
