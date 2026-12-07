from app.agents.director import normalize_spec
from app.agents.script import normalize_script
from app.agents.validator import static_checks
from app.schemas import Background, Element, Line, SceneSpec, Script, ScriptScene, Speaker, VideoSpec


def make_script(n=2):
    return Script(
        title="t", hook="h", caption="c", hashtags=[],
        speakers=[Speaker(name="Narrator", role="narrator", voice_direction="x"),
                  Speaker(name="OP", role="character", voice_direction="y"),
                  Speaker(name="Extra", role="character", voice_direction="z")],
        scenes=[ScriptScene(index=9, summary="s", mood="m",
                            lines=[Line(speaker="Ghost", text="hello there", emotion="calm")]) for _ in range(n)],
    )


def test_normalize_script_enforces_two_speakers_and_known_names():
    s = normalize_script(make_script(3), max_scenes=2)
    assert len(s.speakers) == 2
    assert [sc.index for sc in s.scenes] == [0, 1]
    assert all(ln.speaker == "Narrator" for sc in s.scenes for ln in sc.lines)


def test_static_checks_flag_caption_band_and_count():
    script = normalize_script(make_script(2), 10)
    spec = VideoSpec(style_notes="", scenes=[SceneSpec(index=0, background=Background(kind="solid", colors=["#zzz"]),
                     elements=[Element(kind="text", content="in the band", x=0.5, y=0.7, size=0.05)])])
    problems = {i.problem.split(" ")[0] for i in static_checks(spec, script)}
    assert "scene" in problems  # count mismatch
    assert "invalid" in problems
    assert "text" in problems  # caption band overlap


def test_normalize_spec_pads_missing_scenes():
    script = normalize_script(make_script(3), 10)
    spec = normalize_spec(VideoSpec(style_notes="", scenes=[]), script)
    assert [s.index for s in spec.scenes] == [0, 1, 2]
