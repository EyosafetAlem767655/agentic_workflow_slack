"""Deterministic frame renderer for the scene DSL (app.schemas.VideoSpec).

Claude never writes rendering code; it fills in a small, validated DSL and this
module turns it into frames with Pillow. Frames are piped straight into FFmpeg.
Same spec + same audio => same video, every time.
"""
from __future__ import annotations

import io
import logging
import math
import subprocess
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Iterator

from PIL import Image, ImageDraw, ImageFont

from app.schemas import Background, Element, SceneSpec, VideoSpec

log = logging.getLogger(__name__)

FONT_CANDIDATES = [
    "/usr/share/fonts/opentype/inter/Inter-ExtraBold.otf",
    "/usr/share/fonts/opentype/inter/Inter-Bold.otf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/TTF/DejaVuSans-Bold.ttf",
]
EMOJI_FONT_CANDIDATES = [
    "/usr/share/fonts/truetype/noto/NotoColorEmoji.ttf",
    "/usr/share/fonts/noto/NotoColorEmoji.ttf",
]


# ------------------------------------------------------------------ helpers --
def clamp(v: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, v))


def parse_color(value: str, default: tuple = (255, 255, 255, 255)) -> tuple[int, int, int, int]:
    """Parse '#rgb', '#rrggbb' or '#rrggbbaa' into RGBA; fall back to ``default``."""
    s = (value or "").strip().lstrip("#")
    try:
        if len(s) == 3:
            r, g, b = (int(c * 2, 16) for c in s)
            return (r, g, b, 255)
        if len(s) == 6:
            return (int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16), 255)
        if len(s) == 8:
            return (int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16), int(s[6:8], 16))
    except ValueError:
        pass
    return default


def ease_out_back(t: float) -> float:
    c1, c3 = 1.70158, 2.70158
    return 1 + c3 * (t - 1) ** 3 + c1 * (t - 1) ** 2


def ease_out_cubic(t: float) -> float:
    return 1 - (1 - t) ** 3


@lru_cache(maxsize=64)
def get_font(px: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    for path in FONT_CANDIDATES:
        if Path(path).exists():
            return ImageFont.truetype(path, px)
    return ImageFont.load_default(size=px)


@lru_cache(maxsize=1)
def _emoji_font_path() -> str | None:
    return next((p for p in EMOJI_FONT_CANDIDATES if Path(p).exists()), None)


@lru_cache(maxsize=64)
def render_emoji(char: str, px: int) -> Image.Image:
    """Render an emoji as an RGBA image of roughly ``px`` size.

    Noto Color Emoji is a bitmap font that only renders at size 109; render there
    and scale. Falls back to the text font if no emoji font is installed.
    """
    path = _emoji_font_path()
    if path:
        font = ImageFont.truetype(path, 109)
        img = Image.new("RGBA", (160, 160), (0, 0, 0, 0))
        ImageDraw.Draw(img).text((80, 80), char, font=font, embedded_color=True, anchor="mm")
        bbox = img.getbbox() or (0, 0, 160, 160)
        img = img.crop(bbox)
    else:
        font = get_font(px)
        img = Image.new("RGBA", (px * 2, px * 2), (0, 0, 0, 0))
        ImageDraw.Draw(img).text((px, px), char, font=font, fill="white", anchor="mm")
        img = img.crop(img.getbbox() or (0, 0, px * 2, px * 2))
    scale = px / max(img.width, img.height, 1)
    return img.resize((max(1, int(img.width * scale)), max(1, int(img.height * scale))), Image.LANCZOS)


def wrap_text(text: str, font, max_width: int, draw: ImageDraw.ImageDraw) -> list[str]:
    words, lines, cur = text.split(), [], ""
    for w in words:
        trial = f"{cur} {w}".strip()
        if draw.textlength(trial, font=font) <= max_width or not cur:
            cur = trial
        else:
            lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)
    return lines


# --------------------------------------------------------------- background --
def render_background(bg: Background, w: int, h: int) -> Image.Image:
    colors = [parse_color(c, (20, 20, 30, 255)) for c in (bg.colors or ["#111827"])]
    if bg.kind == "solid" or len(colors) == 1:
        return Image.new("RGB", (w, h), colors[0][:3])
    # Build the gradient on a small canvas, then upscale (fast and smooth).
    sw, sh = 64, 112
    small = Image.new("RGB", (sw, sh))
    px = small.load()
    ang = math.radians(bg.angle)
    dx, dy = math.cos(ang), math.sin(ang)
    stops = len(colors) - 1
    for y in range(sh):
        for x in range(sw):
            if bg.kind == "radial":
                t = math.hypot((x - sw / 2) / (sw / 2), (y - sh / 2) / (sh / 2)) / math.sqrt(2)
            else:
                t = ((x / sw - 0.5) * dx + (y / sh - 0.5) * dy) + 0.5
            t = clamp(t, 0.0, 1.0)
            seg = min(int(t * stops), stops - 1)
            lt = t * stops - seg
            c0, c1 = colors[seg], colors[seg + 1]
            px[x, y] = tuple(int(c0[i] + (c1[i] - c0[i]) * lt) for i in range(3))
    return small.resize((w, h), Image.BICUBIC)


# ------------------------------------------------------------------ captions --
@dataclass
class CaptionCue:
    start: float  # seconds, relative to scene start
    end: float
    text: str


def draw_caption(img: Image.Image, cue: CaptionCue, t: float, color: str, highlight: str) -> None:
    """Karaoke-style caption: words light up progressively across the cue."""
    w, h = img.size
    draw = ImageDraw.Draw(img)
    font = get_font(int(w * 0.058))
    lines = wrap_text(cue.text, font, int(w * 0.86), draw)[:4]
    words_total = sum(len(l.split()) for l in lines) or 1
    progress = clamp((t - cue.start) / max(cue.end - cue.start, 0.01), 0, 1)
    lit = int(progress * words_total + 0.999)
    line_h = int(font.size * 1.25)
    y0 = int(h * 0.68) - (len(lines) * line_h) // 2
    base, hi = parse_color(color), parse_color(highlight, (250, 204, 21, 255))
    idx = 0
    for i, line in enumerate(lines):
        words = line.split()
        total_w = draw.textlength(line, font=font)
        x = (w - total_w) / 2
        y = y0 + i * line_h
        for word in words:
            fill = hi if idx < lit else base
            draw.text((x, y), word, font=font, fill=fill, stroke_width=max(3, font.size // 12), stroke_fill=(0, 0, 0, 255))
            x += draw.textlength(word + " ", font=font)
            idx += 1


# ------------------------------------------------------------------ elements --
def element_state(el: Element, p: float) -> tuple[float, float, float, float] | None:
    """Return (alpha, scale, dx, dy) for an element at scene progress ``p``; None if hidden."""
    start, end = clamp(el.start, 0, 1), clamp(el.end, 0, 1)
    if end <= start:
        end = 1.0
    if p < start or p > end:
        return None
    local = (p - start) / max(end - start, 1e-6)
    intro = clamp(local * 6, 0, 1)  # first ~1/6 of visible span is the intro
    alpha, scale, dx, dy = 1.0, 1.0, 0.0, 0.0
    a = el.animation
    if a == "fade_in":
        alpha = ease_out_cubic(intro)
    elif a == "pop":
        scale = max(0.01, ease_out_back(intro))
        alpha = clamp(intro * 2, 0, 1)
    elif a == "slide_up":
        dy = (1 - ease_out_cubic(intro)) * 0.06
        alpha = ease_out_cubic(intro)
    elif a == "float":
        dy = math.sin(local * math.pi * 4) * 0.012
    elif a == "shake":
        dx = math.sin(local * 80) * 0.006 * (1 - local)
    # fade out in the last 5% of the visible span unless it ends with the scene
    if end < 1.0 and local > 0.95:
        alpha *= (1 - local) / 0.05
    return alpha, scale, dx, dy


def _paste_alpha(canvas: Image.Image, layer: Image.Image, cx: int, cy: int, alpha: float) -> None:
    if alpha < 1.0:
        a = layer.getchannel("A").point(lambda v: int(v * alpha))
        layer = layer.copy()
        layer.putalpha(a)
    canvas.alpha_composite(layer, (int(cx - layer.width / 2), int(cy - layer.height / 2)))


def draw_element(canvas: Image.Image, el: Element, p: float) -> None:
    st = element_state(el, p)
    if st is None:
        return
    alpha, scale, dx, dy = st
    if alpha <= 0.01:
        return
    w, h = canvas.size
    cx, cy = int((clamp(el.x, 0, 1) + dx) * w), int((clamp(el.y, 0, 1) + dy) * h)
    size = clamp(el.size, 0.02, 0.6) * scale
    color = parse_color(el.color)

    if el.kind == "emoji":
        img = render_emoji(el.content.strip()[:2] or "✨", max(8, int(size * w)))
        _paste_alpha(canvas, img, cx, cy, alpha)
    elif el.kind == "text":
        font = get_font(max(10, int(size * w * 0.9)))
        tmp = ImageDraw.Draw(canvas)
        lines = wrap_text(el.content, font, int(w * 0.88), tmp)[:5]
        line_h = int(font.size * 1.2)
        layer = Image.new("RGBA", (w, line_h * len(lines) + 20), (0, 0, 0, 0))
        d = ImageDraw.Draw(layer)
        for i, line in enumerate(lines):
            lw = d.textlength(line, font=font)
            x = {"left": 0.06 * w, "right": w * 0.94 - lw}.get(el.align, (w - lw) / 2)
            d.text((x, 10 + i * line_h), line, font=font, fill=color, stroke_width=max(2, font.size // 14), stroke_fill=(0, 0, 0, 200))
        _paste_alpha(canvas, layer, w // 2 + (cx - w // 2), cy, alpha)
    elif el.kind == "shape":
        r = max(2, int(size * w / 2))
        layer = Image.new("RGBA", (2 * r + 2, 2 * r + 2), (0, 0, 0, 0))
        d = ImageDraw.Draw(layer)
        box = (1, 1, 2 * r, 2 * r)
        shape = el.content.strip().lower()
        if shape == "circle":
            d.ellipse(box, fill=color)
        elif shape == "rounded_rect":
            d.rounded_rectangle(box, radius=r // 3, fill=color)
        else:
            d.rectangle(box, fill=color)
        _paste_alpha(canvas, layer, cx, cy, alpha)
    elif el.kind == "chat_bubble":
        font = get_font(max(12, int(w * 0.045)))
        tmp = ImageDraw.Draw(canvas)
        lines = wrap_text(el.content, font, int(w * 0.62), tmp)[:6]
        line_h = int(font.size * 1.25)
        bw = int(max(tmp.textlength(l, font=font) for l in lines or [" "]) + font.size * 1.4)
        bh = line_h * len(lines) + font.size
        layer = Image.new("RGBA", (bw, bh), (0, 0, 0, 0))
        d = ImageDraw.Draw(layer)
        d.rounded_rectangle((0, 0, bw - 1, bh - 1), radius=font.size, fill=color)
        txt = (20, 20, 20, 255) if sum(color[:3]) > 450 else (255, 255, 255, 255)
        for i, line in enumerate(lines):
            d.text((font.size * 0.7, font.size * 0.5 + i * line_h), line, font=font, fill=txt)
        _paste_alpha(canvas, layer, cx, cy, alpha)
    elif el.kind == "progress_bar":
        bw, bh = int(size * w), max(6, int(h * 0.006))
        layer = Image.new("RGBA", (bw, bh), (255, 255, 255, 60))
        ImageDraw.Draw(layer).rectangle((0, 0, int(bw * p), bh), fill=color)
        _paste_alpha(canvas, layer, cx, cy, alpha)


def apply_camera(frame: Image.Image, camera: str, p: float) -> Image.Image:
    if camera == "static":
        return frame
    w, h = frame.size
    zoom = 1.0
    ox = 0.0
    if camera == "zoom_in":
        zoom = 1.0 + 0.12 * ease_out_cubic(p)
    elif camera == "zoom_out":
        zoom = 1.12 - 0.12 * ease_out_cubic(p)
    elif camera in ("pan_left", "pan_right"):
        zoom = 1.1
        ox = (p - 0.5) * (1 if camera == "pan_left" else -1)
    cw, ch = w / zoom, h / zoom
    max_off = (w - cw) / 2
    left = (w - cw) / 2 + ox * max_off * 2 * 0.9
    top = (h - ch) / 2
    left = clamp(left, 0, w - cw)
    return frame.resize((w, h), Image.BILINEAR, box=(left, top, left + cw, top + ch))


# -------------------------------------------------------------------- scenes --
class SceneRenderer:
    def __init__(self, scene: SceneSpec, duration: float, cues: list[CaptionCue], spec: VideoSpec,
                 width: int, height: int, fps: int):
        self.scene, self.duration, self.cues, self.spec = scene, max(duration, 0.1), cues, spec
        self.w, self.h, self.fps = width, height, fps
        self.bg = render_background(scene.background, width, height).convert("RGBA")

    @property
    def n_frames(self) -> int:
        return max(1, round(self.duration * self.fps))

    def frame_at(self, t: float, prev_last: Image.Image | None = None) -> Image.Image:
        p = clamp(t / self.duration, 0, 1)
        canvas = self.bg.copy()
        hud = [el for el in self.scene.elements if el.kind == "progress_bar"]
        for el in self.scene.elements:
            if el.kind != "progress_bar":
                draw_element(canvas, el, p)
        canvas = apply_camera(canvas, self.scene.camera, p)
        for el in hud:  # HUD elements are not affected by camera moves
            draw_element(canvas, el, p)
        cue = next((c for c in self.cues if c.start <= t < c.end), None)
        if cue:
            draw_caption(canvas, cue, t, self.spec.caption_color, self.spec.caption_highlight)
        if prev_last is not None and self.scene.transition_in == "fade" and t < 0.35:
            canvas = Image.blend(prev_last.convert("RGBA"), canvas, clamp(t / 0.35, 0, 1))
        return canvas.convert("RGB")

    def frames(self, prev_last: Image.Image | None = None) -> Iterator[Image.Image]:
        for i in range(self.n_frames):
            yield self.frame_at(i / self.fps, prev_last)

    def keyframe_png(self, at: float = 0.6) -> bytes:
        buf = io.BytesIO()
        self.frame_at(self.duration * at).save(buf, format="PNG")
        return buf.getvalue()


def render_video(renderers: list[SceneRenderer], audio_path: Path, out_path: Path, fps: int) -> Path:
    """Pipe all scene frames into FFmpeg and mux with the narration WAV."""
    if not renderers:
        raise ValueError("no scenes to render")
    w, h = renderers[0].w, renderers[0].h
    out_path.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        "ffmpeg", "-y", "-loglevel", "error",
        "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{w}x{h}", "-r", str(fps), "-i", "-",
        "-i", str(audio_path),
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "21", "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-b:a", "160k", "-shortest", "-movflags", "+faststart",
        str(out_path),
    ]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=subprocess.PIPE)
    assert proc.stdin is not None
    last: Image.Image | None = None
    try:
        for r in renderers:
            frame = None
            for frame in r.frames(last):
                proc.stdin.write(frame.tobytes())
            last = frame
        proc.stdin.close()
    except BrokenPipeError:
        pass
    _, err = proc.communicate()
    if proc.returncode != 0:
        raise RuntimeError(f"ffmpeg failed: {err.decode(errors='ignore')[-2000:]}")
    return out_path


def probe_duration(path: Path) -> float:
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)],
        capture_output=True, text=True, check=True,
    )
    return float(out.stdout.strip())
