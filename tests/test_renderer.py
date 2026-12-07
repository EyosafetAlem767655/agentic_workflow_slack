from app.render.audio import silence, write_wav
from app.render.renderer import CaptionCue, SceneRenderer, element_state, parse_color, probe_duration, render_video
from app.schemas import Background, Element, SceneSpec, VideoSpec


def test_parse_color():
    assert parse_color("#fff") == (255, 255, 255, 255)
    assert parse_color("#10203040") == (16, 32, 48, 64)
    assert parse_color("nonsense", (1, 2, 3, 4)) == (1, 2, 3, 4)


def test_element_visibility_window():
    el = Element(kind="text", content="hi", x=0.5, y=0.2, size=0.05, start=0.2, end=0.8, animation="fade_in")
    assert element_state(el, 0.1) is None
    assert element_state(el, 0.9) is None
    alpha, *_ = element_state(el, 0.5)
    assert 0.9 <= alpha <= 1.0


def test_render_video_duration_matches_audio(tmp_path):
    spec = VideoSpec(style_notes="t", scenes=[
        SceneSpec(index=i, camera=cam, background=Background(kind="gradient", colors=["#000000", "#ff0000"]),
                  elements=[Element(kind=k, content=c, x=0.5, y=0.3, size=0.2, animation="pop")
                            for k, c in [("emoji", "🔥"), ("text", "Hello"), ("chat_bubble", "hey you"), ("shape", "circle")]]
                  + [Element(kind="progress_bar", content="", x=0.5, y=0.97, size=0.9, animation="none")])
        for i, cam in enumerate(["zoom_in", "pan_left"])
    ])
    durations = [1.5, 1.0]
    wav = write_wav(tmp_path / "a.wav", silence(sum(durations)))
    renderers = [SceneRenderer(sc, durations[i], [CaptionCue(0, durations[i], "some caption words")], spec, 216, 384, 8)
                 for i, sc in enumerate(spec.scenes)]
    assert renderers[0].keyframe_png().startswith(b"\x89PNG")
    out = render_video(renderers, wav, tmp_path / "v.mp4", 8)
    assert abs(probe_duration(out) - 2.5) < 0.3
