"""Verification tests for ported OpenShorts editing and caption pipeline."""
import os
from pathlib import Path

import numpy as np
import pytest

from cliper.active_speaker import (
    MIN_MARGIN,
    attribute_windows,
    hold,
    is_conversation,
    mouth_region,
    normalise_activity,
    shares,
)
from cliper.burned_subtitles import band_top, crop_filter
from cliper.camera_inset import (
    inset_box,
    inset_filtergraph,
    is_cornered,
    nearest_corner,
    stable_box,
    usable,
)
from cliper.ffmpeg_presets import (
    LOUDNORM_FILTER,
    METADATA_SCRUB,
    blurred_backdrop,
    escape_filter_value,
    video_encode_args,
)
from cliper.hooks import HOOK_STYLES, create_hook_image
from cliper.models import Clip, Preferences, Ratings, Segment, Transcript, Word
from cliper.punch_in import crop_boxes, sendcmd_lines, zoom_curve
from cliper.screencast_layout import content_side, screencast_filtergraph, speaker_crop
from cliper.split_layout import (
    analyze_scene,
    as_box,
    dedupe_faces,
    split_filtergraph,
    split_geometry,
)
from cliper.captions import write_captions
from cliper.subtitles_engine import (
    CAPTION_PRESETS,
    ass_time,
    collect_word_blocks,
    generate_styled_ass,
    hex_to_ass_color,
    hex_to_ass_inline_color,
    resolve_style_config,
    resolve_style_key,
)


def test_ffmpeg_presets():
    assert "loudnorm" in LOUDNORM_FILTER
    assert "-14" in LOUDNORM_FILTER
    assert "-map_metadata" in METADATA_SCRUB
    bg = blurred_backdrop(1080, 1920, 14)
    assert "gblur=sigma=3.5" in bg
    assert "scale=1080:1920" in bg
    assert video_encode_args("x264")
    assert escape_filter_value("C:\\test\\sub.ass") == "C\\:/test/sub.ass"


def test_caption_presets_and_styles():
    presets = ["default", "hormozi", "pill", "lime", "oneword", "clean", "studio", "bold", "minimal"]
    for p in presets:
        cfg = resolve_style_config(p)
        assert cfg["font_name"]
        assert cfg["font_size"] > 0
        assert cfg["highlight_color"].startswith("#")

    # Hex to ASS
    assert hex_to_ass_color("#FFFFFF", 1.0) == "&H00FFFFFF"
    assert hex_to_ass_color("#7C3AED", 1.0) == "&H00ED3A7C"
    assert hex_to_ass_inline_color("#FFE500") == "&H00E5FF&"
    assert ass_time(65.42) == "0:01:05.42"


def test_styled_ass_generation(tmp_path):
    transcript = Transcript(
        language="en",
        duration=10.0,
        segments=[
            Segment(
                start=0.0,
                end=5.0,
                text="Welcome to the future of editing",
                words=[
                    Word(start=0.0, end=0.8, text="Welcome"),
                    Word(start=0.9, end=1.5, text="to"),
                    Word(start=1.6, end=2.0, text="the"),
                    Word(start=2.1, end=3.0, text="future"),
                    Word(start=3.1, end=3.5, text="of"),
                    Word(start=3.6, end=4.5, text="editing"),
                ],
            )
        ],
    )
    clip = Clip(
        id=1,
        start=0.0,
        end=5.0,
        title="Future of Editing",
        reason="Viral moment",
        hook_text="Check this out",
        score=95,
        ratings=Ratings(hook=95, payoff=90, standalone=90, emotion=85, usefulness=90),
        text="Welcome to the future of editing",
        selection_method="ai",
    )
    prefs = Preferences(caption_preset="hormozi", style="hormozi")

    out_file = tmp_path / "styled.ass"
    res = generate_styled_ass(transcript, clip, out_file, prefs, preset="hormozi")
    assert res.is_file()
    content = res.read_text(encoding="utf-8-sig")
    assert "[Script Info]" in content
    assert "Montserrat ExtraBold" in content
    assert "Dialogue:" in content
    assert "{\\1c&H00E5FF&}" in content  # #FFE500 in inline ASS BGR


def test_split_layout_math():
    w, h = 1920, 1080
    left_c = (500.0, 450.0, 150.0, 150.0)
    right_c = (1400.0, 450.0, 150.0, 150.0)

    top_w, top_h, top_x, top_y, half_h = split_geometry(w, h, 1080, 1920, left_c)
    assert half_h == 960
    assert top_w > 0 and top_h > 0
    assert top_x >= 0 and top_y >= 0

    graph = split_filtergraph(w, h, 1080, 1920, left_c, right_c)
    assert "[0:v]split=2[ta][ba];" in graph
    assert "vstack=inputs=2" in graph
    assert "pad=1080:1920:0:0,setsar=1[v]" in graph

    # Test analyze scene
    f1 = [{"box": [300, 300, 100, 100], "score": 10000}, {"box": [1200, 300, 100, 100], "score": 10000}]
    candidates = [f1] * 5
    res = analyze_scene(candidates, w)
    assert res is not None
    left, right = res
    assert left[0] < right[0]
    box = as_box(left)
    assert len(box) == 4


def test_screencast_layout():
    orig_w, orig_h = 1920, 1080
    out_w, out_h = 1080, 1920
    cw, ch, cx, cy = speaker_crop(orig_w, orig_h, out_w, 960, (960.0, 540.0))
    assert cw > 0 and ch > 0
    assert cx >= 0 and cy >= 0

    content = content_side(orig_w, 1400, 1800)
    assert content is not None
    x, w = content
    assert x == 0
    assert w > 0

    graph = screencast_filtergraph(orig_w, orig_h, out_w, out_h, (1600.0, 600.0), (0, 1200))
    assert "[0:v]split=3[bga][ca][sa];" in graph
    assert "[top][speaker]overlay=x=0:y=" in graph


def test_camera_inset():
    orig_w, orig_h = 1920, 1080
    box = [1500, 750, 300, 200]
    assert is_cornered(box, orig_w, orig_h)
    assert nearest_corner(box, orig_w, orig_h) == ("right", "bottom")

    ibox = inset_box(box, orig_w, orig_h, face=False)
    assert len(ibox) == 4
    assert usable(ibox, orig_h)

    graph = inset_filtergraph(orig_w, orig_h, 1080, 1920, ibox)
    assert "[0:v]split=3[bga][sa][ca];" in graph
    assert "[withscreen][cam]overlay" in graph


def test_punch_in():
    fps = 30.0
    times = [2.0]
    zooms = zoom_curve(120, fps, times, max_zoom=1.12)
    assert len(zooms) == 120
    assert max(zooms) == pytest.approx(1.12, rel=1e-2)
    assert zooms[0] == 1.0

    boxes = crop_boxes([400] * 120, zooms, 608, 1080, 1920, 1080)
    assert len(boxes) == 120
    lines = sendcmd_lines(boxes, fps)
    assert any("crop@c w" in line for line in lines)


def test_visual_hook_banner(tmp_path):
    out_img = str(tmp_path / "hook.png")
    path, cw, ch = create_hook_image("Wait for the end!", 800, output_image_path=out_img, style="pill")
    assert Path(path).is_file()
    assert cw > 0 and ch > 0

    out_classic = str(tmp_path / "hook_classic.png")
    c_path, cw2, ch2 = create_hook_image("10x Engineering", 800, output_image_path=out_classic, style="classic")
    assert Path(c_path).is_file()


def test_burned_subtitles():
    answers = [0.85, 0.86, 0.84, 0.85, None, 0.85, 0.84, None, 0.86, 0.85]
    top = band_top(answers)
    assert top is not None
    assert 0.80 <= top <= 0.85
    c_filter = crop_filter(top)
    assert "crop=iw:trunc" in c_filter


def test_active_speaker():
    r = mouth_region([100, 100, 80, 80], 480, 270)
    assert len(r) == 4
    assert r[0] < r[1] or r[2] < r[3]

    activity = [[10.0, 2.0], [9.0, 3.0], [2.0, 12.0]]
    loudness = [0.5, 0.6, 0.7]
    verdicts = attribute_windows(activity, loudness)
    assert len(verdicts) == 3
    assert verdicts[0] == 0
    assert verdicts[2] == 1

    held = hold(verdicts, min_windows=1)
    assert len(held) == 3
    s0, s1 = shares(held)
    assert s0 > 0 and s1 > 0
    assert is_conversation(held, min_share=0.2)


def test_preferences_sync_caption_styles():
    p1 = Preferences(style="pill")
    assert p1.style == "pill"
    assert p1.caption_preset == "pill"

    p2 = Preferences(caption_preset="lime")
    assert p2.style == "lime"
    assert p2.caption_preset == "lime"

    p3 = Preferences(style="hormozi", caption_preset="default")
    assert p3.style == "hormozi"
    assert p3.caption_preset == "hormozi"

    p4 = Preferences(style="default", caption_preset="clean")
    assert p4.style == "clean"
    assert p4.caption_preset == "clean"


def test_all_18_caption_presets_render(tmp_path):
    all_presets = [
        "default", "hormozi", "pill", "lime", "oneword", "clean", "karaoke",
        "studio", "bold", "minimal", "tiktok", "reels", "shorts", "gold",
        "neon", "cyber", "beast", "boxed", "classic"
    ]
    transcript = Transcript(
        language="en",
        duration=10.0,
        segments=[
            Segment(
                start=0.0,
                end=4.0,
                text="Turn your videos into viral shorts",
                words=[
                    Word(start=0.0, end=0.8, text="Turn"),
                    Word(start=0.9, end=1.5, text="your"),
                    Word(start=1.6, end=2.2, text="videos"),
                    Word(start=2.3, end=2.8, text="into"),
                    Word(start=2.9, end=3.4, text="viral"),
                    Word(start=3.5, end=4.0, text="shorts"),
                ],
            )
        ],
    )
    clip = Clip(
        id=1,
        start=0.0,
        end=4.0,
        title="Viral Shorts",
        reason="Viral moment",
        hook_text="Check this out",
        score=90,
        ratings=Ratings(hook=90, payoff=90, standalone=90, emotion=90, usefulness=90),
        text="Turn your videos into viral shorts",
        selection_method="ai",
    )

    for p in all_presets:
        prefs = Preferences(style=p)
        assert resolve_style_key(prefs) == p
        cfg = resolve_style_config(p)
        assert cfg["font_name"]

        out_ass = tmp_path / f"test_{p}.ass"
        res = generate_styled_ass(transcript, clip, out_ass, prefs, preset=p)
        assert res.is_file()
        content = res.read_text(encoding="utf-8-sig")
        assert "[Script Info]" in content
        assert "[V4+ Styles]" in content
        assert "Style: Default" in content
        assert "[Events]" in content
        assert "Dialogue:" in content

        # Check preset-specific behaviors
        if p in ("pill", "lime"):
            assert "Style: Active" in content
            assert "{\\rActive}" in content
            assert "{\\rDefault}" in content
        elif p == "hormozi":
            assert "{\\alpha&HFF&}" in content
        elif p in ("gold", "neon", "cyber"):
            assert "\\blur4" in content
        elif p == "boxed":
            assert "\\bord" in content


def test_write_captions_pill_and_lime(tmp_path):
    transcript = Transcript(
        language="en",
        duration=5.0,
        segments=[
            Segment(
                start=0.0,
                end=3.0,
                text="High contrast captions test",
                words=[
                    Word(start=0.0, end=0.8, text="High"),
                    Word(start=0.9, end=1.5, text="contrast"),
                    Word(start=1.6, end=2.2, text="captions"),
                    Word(start=2.3, end=3.0, text="test"),
                ],
            )
        ],
    )
    clip = Clip(
        id=1,
        start=0.0,
        end=3.0,
        title="Test Clip",
        reason="Testing",
        hook_text="Look",
        score=85,
        ratings=Ratings(hook=85, payoff=85, standalone=85, emotion=85, usefulness=85),
        text="High contrast captions test",
        selection_method="ai",
    )

    for preset_name in ("pill", "lime"):
        prefs = Preferences(style=preset_name)
        ass_path = write_captions(tmp_path, transcript, clip, prefs)
        assert ass_path.is_file()
        ass_text = ass_path.read_text(encoding="utf-8-sig")

        # Default style must retain BorderStyle: 1 (not solid box)
        assert "Style: Default" in ass_text
        assert ",1,0,0,0,100,100,0,0,1," in ass_text

        # Active style must exist with BorderStyle: 3
        assert "Style: Active" in ass_text
        assert ",1,0,0,0,100,100,0,0,3," in ass_text

        # Dialogue events must use {\rActive} for highlighted word and {\rDefault} to reset
        assert "{\\rActive}" in ass_text
        assert "{\\rDefault}" in ass_text

