"""SceneValidatorAgent (Gemini Flash): fast spec review + multimodal keyframe checks."""
from __future__ import annotations

import json

from app.agents.base import Agent
from app.render.renderer import parse_color
from app.schemas import Issue, Script, SpecReview, VideoSpec

CAPTION_BAND = (0.60, 0.78)


def static_checks(spec: VideoSpec, script: Script) -> list[Issue]:
    """Deterministic, free checks that catch the most common layout mistakes."""
    issues: list[Issue] = []
    if len(spec.scenes) != len(script.scenes):
        issues.append(Issue(scene_index=0, severity="high", problem="scene count mismatch", fix="one spec per script scene"))
    sentinel = (1, 2, 3, 4)
    for sc in spec.scenes:
        for c in sc.background.colors:
            if parse_color(c, sentinel) == sentinel:
                issues.append(Issue(scene_index=sc.index, severity="medium", problem=f"invalid color {c!r}", fix="use #rrggbb"))
        for el in sc.elements:
            if el.kind in ("text", "chat_bubble", "emoji") and CAPTION_BAND[0] <= el.y <= CAPTION_BAND[1]:
                issues.append(Issue(scene_index=sc.index, severity="high",
                                    problem=f"{el.kind} '{el.content[:20]}' overlaps caption band (y={el.y:.2f})",
                                    fix="move above y=0.58 or below y=0.8"))
            if el.kind == "text" and len(el.content.split()) > 8:
                issues.append(Issue(scene_index=sc.index, severity="medium", problem="on-screen text too long",
                                    fix="max 6 words; narration is already captioned"))
            if not (0 <= el.x <= 1 and 0 <= el.y <= 1):
                issues.append(Issue(scene_index=sc.index, severity="high", problem="element off-screen", fix="keep x,y in 0..1"))
    return issues


class SceneValidatorAgent(Agent):
    name = "validator"

    def review_spec(self, spec: VideoSpec, script: Script) -> SpecReview:
        issues = static_checks(spec, script)
        prompt = (
            "You are a strict QA reviewer for vertical storytime animations. Check that each scene's visuals "
            "match its narration beat and mood, colors have good contrast, the pacing/camera variety works, "
            "and nothing is confusing or inappropriate. Only report real problems.\n\n"
            "SCRIPT:\n" + json.dumps(script.model_dump(), separators=(",", ":"))[:12000]
            + "\n\nSCENE SPEC:\n" + json.dumps(spec.model_dump(), separators=(",", ":"))[:12000]
        )
        with self.timed("validate_spec"):
            try:
                review = self.ctx.gemini.structured(prompt, SpecReview)
            except Exception as e:
                self.log.warning("gemini spec review failed, using static checks only: %s", e)
                review = SpecReview(ok=True, score=0, issues=[])
        review.issues = issues + review.issues
        review.ok = not any(i.severity == "high" for i in review.issues)
        return review

    def review_keyframes(self, keyframes: list[bytes], script: Script) -> SpecReview:
        """Multimodal check: is text readable, nothing overlapping/cut off, visuals match each beat?"""
        beats = "\n".join(f"Image {i + 1} = scene {sc.index}: {sc.summary}" for i, sc in enumerate(script.scenes))
        prompt = (
            "These are keyframes from a vertical animated video, one per scene, in order. "
            "Check readability of all text and captions, overlapping or cut-off elements, contrast, "
            "and whether each frame fits its beat. Report only concrete problems with scene_index.\n\n" + beats
        )
        with self.timed("validate_frames"):
            try:
                review = self.ctx.gemini.structured(prompt, SpecReview, images=keyframes)
            except Exception as e:
                self.log.warning("gemini keyframe review failed: %s", e)
                return SpecReview(ok=True, score=0, issues=[])
        review.ok = not any(i.severity == "high" for i in review.issues)
        return review
