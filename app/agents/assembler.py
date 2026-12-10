"""AssemblerAgent: renders DSL scenes to frames sized to the narration and muxes the MP4."""
from __future__ import annotations

from pathlib import Path

from app.agents.base import Agent
from app.agents.voice import VoiceResult
from app.render.renderer import SceneRenderer, probe_duration, render_video
from app.schemas import VideoSpec


class AssemblerAgent(Agent):
    name = "assembler"

    def renderers(self, spec: VideoSpec, voice: VoiceResult) -> list[SceneRenderer]:
        s = self.settings
        return [
            SceneRenderer(scene, voice.durations[i], voice.cues[i], spec, s.video_width, s.video_height, s.video_fps)
            for i, scene in enumerate(spec.scenes)
        ]

    def keyframes(self, spec: VideoSpec, voice: VoiceResult) -> list[bytes]:
        return [r.keyframe_png(0.6) for r in self.renderers(spec, voice)]

    def save_keyframes(self, spec: VideoSpec, voice: VoiceResult, out_dir: Path, width: int = 432) -> list[Path]:
        """Write one JPEG still per scene (used by the web console's storyboard)."""
        paths = []
        for i, r in enumerate(self.renderers(spec, voice)):
            img = r.frame_at(r.duration * 0.6)
            img = img.resize((width, round(img.height * width / img.width)))
            p = out_dir / f"scene_{i:02d}.jpg"
            img.save(p, quality=86)
            paths.append(p)
        return paths

    def run(self, spec: VideoSpec, voice: VoiceResult, out_path: Path) -> Path:
        with self.timed("render"):
            render_video(self.renderers(spec, voice), voice.wav_path, out_path, self.settings.video_fps)
        self.metrics["video_s"] = round(probe_duration(out_path), 2)
        self.metrics["video_mb"] = round(out_path.stat().st_size / 1e6, 2)
        return out_path
