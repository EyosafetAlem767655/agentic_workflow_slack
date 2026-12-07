# Loom walkthrough script (~8 minutes)

1. **Intro (30s).** Show the README diagram: Reddit → agents → MP4 → Slack → feedback → better prompts.
2. **Config (45s).** Open `.env.example` and point out the model IDs, the thresholds and the feedback settings. Open `slack_manifest.yml`.
3. **Dry run (1m).** Run `python -m app run-once --dry-run`. Show the logged steps, play `data/output/run_00001/video.mp4`, and open `video.slack.json`.
4. **Agents (2m).** Walk through `app/pipeline.py`, then `agents/script.py` and `agents/director.py` (structured outputs), then `prompts/director.md` (the DSL rules), then `agents/validator.py` (static, spec and keyframe checks), then `agents/voice.py` (multi-speaker TTS and caption cues).
5. **Renderer (1m).** Show `render/renderer.py`: background, elements, camera, captions, and the FFmpeg pipe. Explain that audio length drives scene length.
6. **Live run (1m).** Run `python -m app run-once --live` and show the Slack post: the buttons, plus the thread with the video, the script and the metrics.
7. **Feedback (1.5m).** Click Rate, submit ratings and a critique, react with :fire:, and reply in the thread. Then run `/storybot distill` followed by `/storybot lessons`. Run `python -m app lessons` to show the memory block that will be injected and the updated selection weights.
8. **Deploy (30s).** Run `docker compose up -d --build`, then `/storybot run`.
9. **Tests (15s).** Run `pytest -q`.
