import re

from cliper.captions import chunks, write_captions
from cliper.edit_layout import fit_text, layout
from cliper.media import filter_graph
from cliper.models import Preferences, Segment, Transcript, Word


def test_hook_follows_visible_frame_not_square_container(tmp_path, transcript, clip):
    prefs = Preferences(preserve_wide_groups=True)
    wide = layout(prefs, {"width": 1920, "height": 1080, "square_mode": "fit"})
    square = layout(prefs, {"width": 1080, "height": 1080})
    assert wide["video_y"] > square["video_y"]
    assert wide["video_y"] - wide["hook_bottom"] == 27
    assert wide["caption_bottom"] < wide["video_y"] + wide["video_height"]
    ass = write_captions(tmp_path, transcript, clip, prefs, wide).read_text("utf-8-sig")
    assert f"\\pos(540,{wide['hook_bottom']})" in ass
    assert f"\\pos(540,{wide['caption_bottom']})" in ass


def test_overlap_and_equal_word_times_preserve_text_without_invalid_cues(clip):
    source = Transcript(language="en", duration=3, segments=[Segment(start=0, end=3, text="One two three",
        words=[Word(start=0, end=1.2, text="One"), Word(start=0, end=1.2, text="two"), Word(start=.8, end=2, text="three")])])
    words = [w for group in chunks(source, clip) for w in group]
    assert " ".join(w.text for w in words) == "One two three"
    assert all(a.end <= b.start for a, b in zip(words, words[1:], strict=False))
    assert all(w.start < w.end for w in words)


def test_long_romanized_caption_is_wrapped_without_dropping_characters():
    text = "Yeh galti karne se pehle ek baar sochna zaroori hai"
    lines, size = fit_text(text, 880, 68, 32)
    assert len(lines) <= 2 and " ".join(lines) == text
    assert 32 <= size <= 68


def test_grading_and_zoom_happen_before_canvas_and_text():
    graph, _ = filter_graph(Preferences(), {"width": 1920, "height": 1080}, "x.ass",
                            zoom=[{"start": 1, "end": 1.65}])
    assert graph.index("eq=") < graph.index("[graded];") < graph.index("pad=") < graph.index("ass=")
    assert "fps=60" in graph and "pow(sin" in graph and "flags=lanczos" in graph
    assert "tonemap=" in filter_graph(Preferences(), {}, "x.ass", hdr=True)[0]


def test_caption_events_never_reverse_after_clipping(tmp_path, clip):
    source = Transcript(language="en", duration=3, segments=[Segment(start=0, end=3, text="One two",
        words=[Word(start=0, end=1.2, text="One"), Word(start=.8, end=2, text="two")])])
    ass = write_captions(tmp_path, source, clip.model_copy(update={"start": .5, "end": 2}), Preferences()).read_text("utf-8-sig")
    for start, end in re.findall(r"Dialogue: \d,([^,]+),([^,]+),", ass):
        assert start < end


def test_filter_graph_chains_valid_semicolons_and_quoted_fontsdir():
    # Regression test for FFmpeg filtergraph syntax error when concatenating layout frames
    # and escaping paths containing spaces (e.g. 'Mahendra desai')
    face = {
        "width": 1920,
        "height": 1080,
        "face_centre": (1600.0, 600.0),
        "content_box": (0, 1200),
        "split_left": (500, 450, 200, 200),
        "split_right": (1400, 450, 200, 200),
        "inset_box": (1500, 750, 300, 200),
    }

    test_layouts = [
        ("screencast", "screencast"),
        ("split", "split"),
        ("inset", "inset"),
        ("square_hook", "auto"),
        ("four_three_hook", "auto"),
        ("legacy", "auto"),
        ("legacy", "blur"),
    ]

    for layout_name, reframe_mode in test_layouts:
        prefs = Preferences(layout=layout_name, reframe=reframe_mode, captions=True, width=1080, fps=60)
        graph, mode = filter_graph(prefs, face, "clip_01.ass")

        # Must never concatenate pads directly without semicolon delimiter
        assert "[framed][framed]" not in graph, f"Double framed pad without semicolon in layout: {layout_name}"
        assert "[framed];[framed]" in graph or "[framed];" in graph

        # ass filter must have filename and quoted fontsdir to support spaces in Windows paths
        assert "ass=filename=clip_01.ass" in graph
        if ":fontsdir=" in graph:
            assert ":fontsdir='" in graph


def test_reframe_overrides_default_square_hook_layout():
    """When a user selects Screencast, Split, or Inset in the Reframing dropdown,
    the default square_hook layout must not hijack the render."""
    face = {
        "width": 1920,
        "height": 1080,
        "face_centre": (1600.0, 600.0),
        "content_box": (0, 1200),
        "split_left": (500, 450, 200, 200),
        "split_right": (1400, 450, 200, 200),
        "inset_box": (1500, 750, 300, 200),
    }

    # 1. Screencast: Screen on top, face below
    prefs = Preferences(reframe="screencast", captions=True)
    graph, mode = filter_graph(prefs, face, "clip.ass")
    assert mode == "screencast"
    assert "[bg][content]overlay=x=" in graph
    assert "[top][speaker]overlay=x=0:y=" in graph

    # 2. Screencast: Face on top, screen below
    prefs_top = Preferences(reframe="screencast_top", captions=True)
    graph_top, mode_top = filter_graph(prefs_top, face, "clip.ass")
    assert mode_top == "screencast_top"
    assert "[bg][speaker]overlay=x=0:y=0[top];" in graph_top
    assert "[top][content]overlay=x=" in graph_top

    # 3. Split Stack (2-speaker podcast)
    prefs_split = Preferences(reframe="split", captions=True)
    graph_split, mode_split = filter_graph(prefs_split, face, "clip.ass")
    assert mode_split == "split"
    assert "vstack=inputs=2" in graph_split

    # 4. Webcam Inset (OBS corner camera)
    prefs_inset = Preferences(reframe="inset", captions=True)
    graph_inset, mode_inset = filter_graph(prefs_inset, face, "clip.ass")
    assert mode_inset == "inset"
    assert "[withscreen][cam]overlay" in graph_inset

    # 5. Preserve frame + blur
    prefs_blur = Preferences(reframe="blur", layout="legacy", captions=True)
    graph_blur, mode_blur = filter_graph(prefs_blur, face, "clip.ass")
    assert mode_blur == "blur"
    assert "boxblur=20:2" in graph_blur


def test_screencast_keeps_face_at_top_with_headroom():
    from cliper.screencast_layout import speaker_crop

    orig_w, orig_h = 1920, 1080
    out_w, speaker_h = 1080, 960

    # Face located in upper-middle (e.g. cy = 400)
    cw, ch, cx, cy = speaker_crop(orig_w, orig_h, out_w, speaker_h, (960.0, 400.0), face_size=(200.0, 200.0))
    # Crop height must be tighter than original height so vertical framing works
    assert ch < orig_h
    # Top of crop box (cy) should place face at ~35% headroom from top
    face_offset_from_top = 400.0 - cy
    assert 0.25 <= (face_offset_from_top / ch) <= 0.45

    # Face located in lower-middle (e.g. webcam in bottom corner, cy = 750)
    cw2, ch2, cx2, cy2 = speaker_crop(orig_w, orig_h, out_w, speaker_h, (1500.0, 750.0), face_size=(250.0, 200.0))
    assert ch2 < orig_h
    # y must have shifted down so the face is kept in frame and closer to top than bottom
    assert cy2 > cy
    assert (750.0 - cy2) < ch2


def test_mock_vision_telemetry_keys():
    from cliper.mock_vision import generate_mock_face_data

    for pattern in ["single", "screencast", "two_speaker"]:
        data = generate_mock_face_data(0, 10, pattern=pattern)
        assert "face_centre" in data
        assert "face_size" in data
        assert "content_box" in data
        assert "split_left" in data
        assert "split_right" in data
        assert "inset_box" in data


