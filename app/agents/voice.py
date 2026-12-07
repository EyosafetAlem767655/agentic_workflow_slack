"""VoiceAgent (Gemini TTS): expressive multi-speaker narration per scene."""
from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from sqlalchemy.orm import Session

from app.agents.base import Agent
from app.feedback.memory import build_memory
from app.llm.gemini import speaker_tag
from app.render.audio import pcm_duration, silence, write_wav
from app.render.renderer import CaptionCue
from app.schemas import Script, ScriptScene

LEAD_IN_S = 0.15
SCENE_GAP_S = 0.3


@dataclass
class VoiceResult:
    wav_path: Path
    durations: list[float]  # per scene, including trailing gap
    cues: list[list[CaptionCue]]  # per scene, times relative to scene start
    memory_version: str


def line_cues(scene: ScriptScene, speech_s: float, offset: float) -> list[CaptionCue]:
    """Distribute caption cues across the scene audio proportionally to word count."""
    counts = [max(1, len(re.findall(r"\w+", ln.text))) for ln in scene.lines]
    total = sum(counts)
    cues, t = [], offset
    for ln, c in zip(scene.lines, counts):
        d = speech_s * c / total
        cues.append(CaptionCue(start=t, end=t + d, text=ln.text))
        t += d
    return cues


class VoiceAgent(Agent):
    name = "voice"
    memory_key = "voice"

    def voices_for(self, script: Script) -> dict[str, str]:
        voices = {}
        for sp in script.speakers:
            voices[sp.name] = self.settings.narrator_voice if sp.role == "narrator" else self.settings.character_voice
        return voices

    def style_prompt(self, script: Script, scene: ScriptScene, used: list[str], lessons: str) -> str:
        directions = "; ".join(
            f"{speaker_tag(s.name)} sounds {s.voice_direction}" for s in script.speakers if s.name in used
        )
        emotions = ", ".join(dict.fromkeys(ln.emotion for ln in scene.lines))
        base = f"Read this as an engaging short-form storytime video. {directions}. Overall emotion: {emotions}."
        if len(used) >= 2:
            base = f"TTS the following conversation between {' and '.join(speaker_tag(u) for u in used)}. " + base
        if lessons:
            base += " Delivery notes from reviewers: " + lessons
        return base

    def run(self, session: Session, script: Script, out_dir: Path) -> VoiceResult:
        mem = build_memory(session, "voice", self.settings)
        # Only lesson bullets (not examples) are relevant to delivery.
        lessons = " ".join(l[2:] for l in mem.text.splitlines() if l.startswith("- "))[:600]
        voices = self.voices_for(script)
        pcm_all = bytearray(silence(LEAD_IN_S))
        durations: list[float] = []
        cues: list[list[CaptionCue]] = []
        with self.timed("tts"):
            for i, scene in enumerate(script.scenes):
                used = list(dict.fromkeys(ln.speaker for ln in scene.lines))
                scene_voices = {speaker_tag(u): voices.get(u, self.settings.narrator_voice) for u in used}
                if len(scene_voices) >= 2:
                    transcript = "\n".join(f"{speaker_tag(ln.speaker)}: {ln.text}" for ln in scene.lines)
                else:
                    transcript = " ".join(ln.text for ln in scene.lines)
                pcm = self.ctx.gemini.tts(transcript, scene_voices, self.style_prompt(script, scene, used, lessons))
                speech = pcm_duration(pcm)
                lead = LEAD_IN_S if i == 0 else 0.0
                pcm_all += pcm + silence(SCENE_GAP_S)
                durations.append(lead + speech + SCENE_GAP_S)
                cues.append(line_cues(scene, speech, lead))
        wav = write_wav(out_dir / "narration.wav", bytes(pcm_all))
        self.metrics["audio_s"] = round(sum(durations), 2)
        return VoiceResult(wav_path=wav, durations=durations, cues=cues, memory_version=mem.version)
