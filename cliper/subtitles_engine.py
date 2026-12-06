"""Broadcast-grade subtitle styles engine ported from OpenShorts.
Supports 18+ professional short-form presets:
- hormozi (reveal word-by-word with shadow & pop)
- pill (solid purple background box behind active word)
- lime (high-contrast neon lime box behind active word)
- oneword (massive single-word focus with pop effect)
- clean (modern soft shadow, subtle opacity)
- default (Anton condensed, yellow highlight, bold border)
- tiktok, reels, shorts, gold, neon, cyber, beast, boxed, karaoke, classic
- studio, bold, minimal (Cliper classic styles)
"""
from __future__ import annotations

import math
import os
import re
from pathlib import Path
from typing import Any

from .models import Clip, Preferences, Transcript, Word


def ass_time(seconds: float) -> str:
    """Format seconds as ASS timestamp H:MM:SS.cc (centiseconds)."""
    centis = max(0, round(seconds * 100))
    hours = centis // 360000
    minutes = (centis // 6000) % 60
    secs = (centis // 100) % 60
    cs = centis % 100
    return f"{hours}:{minutes:02d}:{secs:02d}.{cs:02d}"


def hex_to_ass_color(hex_color: str, opacity: float = 1.0, fallback: str = "FFFFFF") -> str:
    """Convert #RRGGBB or RRGGBB to ASS &HAABBGGRR format.
    opacity: 0.0=transparent (alpha 255/FF), 1.0=opaque (alpha 0/00).
    """
    clean = re.sub(r"[^0-9A-Fa-f]", "", str(hex_color or ""))
    if len(clean) != 6:
        clean = fallback
    r = clean[0:2]
    g = clean[2:4]
    b = clean[4:6]
    alpha = max(0, min(255, round((1.0 - opacity) * 255)))
    return f"&H{alpha:02X}{b}{g}{r}"


def hex_to_ass_inline_color(hex_color: str, fallback: str = "FFFFFF") -> str:
    """Convert #RRGGBB to &HBBGGRR& used by inline \\c override tags."""
    clean = re.sub(r"[^0-9A-Fa-f]", "", str(hex_color or ""))
    if len(clean) != 6:
        clean = fallback
    return f"&H{clean[4:6]}{clean[2:4]}{clean[0:2]}&"


def luminance(hex_color: str) -> float:
    """Relative brightness 0-1 of #RRGGBB (Rec. 601 weights)."""
    clean = re.sub(r"[^0-9A-Fa-f]", "", str(hex_color or ""))
    if len(clean) != 6:
        return 1.0
    r = int(clean[0:2], 16)
    g = int(clean[2:4], 16)
    b = int(clean[4:6], 16)
    return (0.299 * r + 0.587 * g + 0.114 * b) / 255.0


def dim_hex_color(hex_color: str, opacity: float, fallback: str = "FFFFFF") -> str:
    """Scale RGB toward black so inactive text is dimmed crisply without muddy outline alpha."""
    clean = re.sub(r"[^0-9A-Fa-f]", "", str(hex_color or ""))
    if len(clean) != 6:
        clean = fallback
    factor = 0.5 + 0.5 * max(0.05, min(1.0, opacity))
    r = min(255, round(int(clean[0:2], 16) * factor))
    g = min(255, round(int(clean[2:4], 16) * factor))
    b = min(255, round(int(clean[4:6], 16) * factor))
    return f"#{r:02X}{g:02X}{b:02X}"


def safe_ass(text: str) -> str:
    """Neutralize characters that would break ASS override blocks."""
    return re.sub(r"[\x00-\x1f]", " ", str(text or "")).replace("\\", "／").replace("{", "(").replace("}", ")")


# Preset configurations matching OpenShorts's CAPTION_PRESETS
_PRESET_BASE = {
    "style": "karaoke",
    "font_color": "#FFFFFF",
    "bg_color": "#000000",
    "bg_opacity": 0.0,
    "base_opacity": 1.0,
    "reveal": False,
    "shadow": 0,
    "max_duration": 2.2,
}

CAPTION_PRESETS: dict[str, dict[str, Any]] = {
    "default": {
        **_PRESET_BASE,
        "font_name": "Anton",
        "font_size": 44,
        "highlight_color": "#FFE500",
        "border_color": "#000000",
        "border_width": 4,
        "effect": "pop",
        "uppercase": True,
        "max_chars": 16,
    },
    "hormozi": {
        **_PRESET_BASE,
        "font_name": "Montserrat ExtraBold",
        "font_size": 44,
        "highlight_color": "#FFE500",
        "border_color": "#000000",
        "border_width": 4,
        "shadow": 2,
        "effect": "pop",
        "uppercase": True,
        "reveal": True,
        "max_chars": 9,
    },
    "pill": {
        **_PRESET_BASE,
        "font_name": "Montserrat ExtraBold",
        "font_size": 44,
        "highlight_color": "#7C3AED",
        "border_color": "#000000",
        "border_width": 3,
        "effect": "highlight",
        "uppercase": True,
        "max_chars": 9,
    },
    "lime": {
        **_PRESET_BASE,
        "font_name": "Montserrat ExtraBold",
        "font_size": 44,
        "highlight_color": "#A3FF12",
        "border_color": "#000000",
        "border_width": 3,
        "effect": "highlight",
        "uppercase": True,
        "max_chars": 9,
    },
    "oneword": {
        **_PRESET_BASE,
        "font_name": "Anton",
        "font_size": 70,
        "highlight_color": "#FFE500",
        "border_color": "#000000",
        "border_width": 5,
        "effect": "pop",
        "uppercase": True,
        "max_chars": 1,
    },
    "clean": {
        **_PRESET_BASE,
        "font_name": "Montserrat ExtraBold",
        "font_size": 34,
        "highlight_color": "#FFFFFF",
        "border_color": "#000000",
        "border_width": 0,
        "shadow": 2,
        "effect": "none",
        "uppercase": False,
        "base_opacity": 0.7,
        "max_chars": 12,
    },
    "tiktok": {
        **_PRESET_BASE,
        "font_name": "Verdana",
        "font_size": 42,
        "highlight_color": "#FE2C55",
        "border_color": "#000000",
        "border_width": 2,
        "effect": "none",
        "uppercase": False,
        "base_opacity": 0.75,
        "max_chars": 14,
    },
    "reels": {
        **_PRESET_BASE,
        "font_name": "Verdana",
        "font_size": 42,
        "highlight_color": "#E1306C",
        "border_color": "#000000",
        "border_width": 2,
        "effect": "none",
        "uppercase": False,
        "base_opacity": 0.7,
        "max_chars": 14,
    },
    "shorts": {
        **_PRESET_BASE,
        "font_name": "Verdana",
        "font_size": 42,
        "highlight_color": "#FF0000",
        "border_color": "#000000",
        "border_width": 2,
        "effect": "pop",
        "uppercase": False,
        "base_opacity": 0.7,
        "max_chars": 14,
    },
    "gold": {
        **_PRESET_BASE,
        "font_name": "Verdana",
        "font_size": 42,
        "highlight_color": "#FFD700",
        "border_color": "#000000",
        "border_width": 2,
        "effect": "glow",
        "uppercase": False,
        "base_opacity": 0.6,
        "max_chars": 14,
    },
    "neon": {
        **_PRESET_BASE,
        "font_name": "Verdana",
        "font_size": 42,
        "highlight_color": "#00FF88",
        "border_color": "#000000",
        "border_width": 2,
        "effect": "glow",
        "uppercase": False,
        "base_opacity": 0.55,
        "max_chars": 14,
    },
    "cyber": {
        **_PRESET_BASE,
        "font_name": "Verdana",
        "font_size": 42,
        "highlight_color": "#00FFFF",
        "border_color": "#000000",
        "border_width": 2,
        "effect": "glow",
        "uppercase": False,
        "base_opacity": 0.5,
        "max_chars": 14,
    },
    "beast": {
        **_PRESET_BASE,
        "font_name": "Impact",
        "font_size": 46,
        "highlight_color": "#FFD700",
        "border_color": "#000000",
        "border_width": 3,
        "effect": "pop",
        "uppercase": True,
        "base_opacity": 1.0,
        "max_chars": 14,
    },
    "boxed": {
        **_PRESET_BASE,
        "font_name": "Verdana",
        "font_size": 42,
        "highlight_color": "#7C3AED",
        "border_color": "#000000",
        "border_width": 2,
        "effect": "box",
        "uppercase": False,
        "base_opacity": 0.85,
        "max_chars": 14,
    },
    "karaoke": {
        **_PRESET_BASE,
        "font_name": "Montserrat ExtraBold",
        "font_size": 42,
        "highlight_color": "#FF6B6B",
        "border_color": "#000000",
        "border_width": 2,
        "effect": "none",
        "uppercase": False,
        "base_opacity": 0.6,
        "max_chars": 14,
    },
    "studio": {
        **_PRESET_BASE,
        "font_name": "Montserrat ExtraBold",
        "font_size": 42,
        "highlight_color": "#00F5D4",
        "border_color": "#141210",
        "border_width": 3,
        "effect": "pop",
        "uppercase": True,
        "max_chars": 14,
    },
    "bold": {
        **_PRESET_BASE,
        "font_name": "Anton",
        "font_size": 46,
        "highlight_color": "#FFE600",
        "border_color": "#000000",
        "border_width": 4,
        "effect": "pop",
        "uppercase": True,
        "max_chars": 14,
    },
    "minimal": {
        **_PRESET_BASE,
        "font_name": "Montserrat ExtraBold",
        "font_size": 36,
        "highlight_color": "#FFFFFF",
        "border_color": "#141210",
        "border_width": 2,
        "effect": "none",
        "uppercase": False,
        "max_chars": 16,
    },
    "classic": {
        **_PRESET_BASE,
        "font_name": "Verdana",
        "font_size": 36,
        "highlight_color": "#FFD700",
        "border_color": "#000000",
        "border_width": 2,
        "effect": "none",
        "uppercase": False,
        "base_opacity": 1.0,
        "max_chars": 16,
    },
}


def resolve_style_key(prefs: Preferences | Any, preset: str | None = None) -> str:
    """Resolve the active preset name cleanly from preset argument or Preferences."""
    if preset and str(preset).strip():
        return str(preset).strip().lower()
    p_preset = getattr(prefs, "caption_preset", None)
    p_style = getattr(prefs, "style", None)
    if p_preset and str(p_preset).strip() and str(p_preset).strip() != "default":
        return str(p_preset).strip().lower()
    if p_style and str(p_style).strip() and str(p_style).strip() != "default":
        return str(p_style).strip().lower()
    return str(p_preset or p_style or "default").strip().lower()


def resolve_style_config(preset_name: str | None) -> dict[str, Any]:
    """Retrieve full style parameters for any preset name with robust fallback."""
    name = (preset_name or "default").lower().strip()
    if name in CAPTION_PRESETS:
        return dict(CAPTION_PRESETS[name])
    for k in CAPTION_PRESETS:
        if k in name or name in k:
            return dict(CAPTION_PRESETS[k])
    return dict(CAPTION_PRESETS["default"])


def collect_word_blocks(
    transcript: Transcript,
    clip: Clip,
    max_chars: int = 16,
    max_duration: float = 1.4,
    uppercase: bool = True
) -> list[list[dict]]:
    """Group word timestamps into cohesive short-form subtitle blocks."""
    words: list[dict] = []
    for segment in transcript.segments:
        for w in segment.words:
            if w.end <= clip.start or w.start >= clip.end:
                continue
            text = " ".join(w.text.split())
            if not text:
                continue
            if uppercase:
                text = text.upper()
            rel_start = max(0.0, round(w.start - clip.start, 2))
            rel_end = round(min(clip.end, w.end) - clip.start, 2)
            if rel_end > rel_start:
                words.append({"start": rel_start, "end": rel_end, "word": text})

    if not words:
        return []

    words.sort(key=lambda x: x["start"])

    # Merge duplicates and enforce monotonic timestamps
    unique = []
    for w in words:
        if unique and abs(w["start"] - unique[-1]["start"]) < 0.01:
            unique[-1]["word"] += " " + w["word"]
            unique[-1]["end"] = max(unique[-1]["end"], w["end"])
        else:
            unique.append(w)
    words = unique

    blocks: list[list[dict]] = []
    current_block: list[dict] = []

    for idx, w in enumerate(words):
        if idx + 1 < len(words):
            w["end"] = min(w["end"], words[idx + 1]["start"])
        if w["end"] <= w["start"]:
            continue

        chars = sum(len(x["word"]) + 1 for x in current_block) + len(w["word"])
        dur = w["end"] - current_block[0]["start"] if current_block else 0

        # Boundary checks
        if current_block and (chars > max_chars or dur > max_duration or (w["start"] - current_block[-1]["end"] > 0.5)):
            blocks.append(current_block)
            current_block = []
        current_block.append(w)

    if current_block:
        blocks.append(current_block)

    return blocks


def generate_styled_ass(
    transcript: Transcript,
    clip: Clip,
    output_path: Path,
    prefs: Preferences,
    preset: str | None = None,
    geometry: dict | None = None,
    split_ranges: list[tuple[float, float]] | None = None,
) -> Path:
    """Generate an advanced ASS subtitle script with professional styling tags."""
    style_key = resolve_style_key(prefs, preset)
    cfg = resolve_style_config(style_key)

    width = prefs.width
    height = prefs.width * 16 // 9
    safe_font = cfg.get("font_name", "Anton")
    font_size = round(cfg.get("font_size", 44) * (width / 1080.0))
    outline_width = max(0, round(cfg.get("border_width", 4) * (width / 1080.0)))
    shadow = int(cfg.get("shadow", 0))

    # Alignment and positioning
    caption_y = geometry.get("caption_bottom", round(height * 0.82)) if geometry else round(height * 0.82)
    margin_v = max(10, height - caption_y)

    effect = cfg.get("effect", "none")
    pop_effect = effect == "pop"
    reveal = cfg.get("reveal", False)
    base_opacity = float(cfg.get("base_opacity", 1.0))

    display_font_color = dim_hex_color(cfg.get("font_color", "#FFFFFF"), base_opacity) if base_opacity < 1.0 else cfg.get("font_color", "#FFFFFF")
    primary_col = hex_to_ass_color(display_font_color, 1.0)
    outline_col = hex_to_ass_color(cfg.get("border_color", "#000000"), 1.0)
    back_col = hex_to_ass_color(cfg.get("bg_color", "#000000"), cfg.get("bg_opacity", 0.0) if shadow == 0 else 0.55)
    border_style = 1

    hl_inline = hex_to_ass_inline_color(cfg.get("highlight_color", "#FFE500"))

    active_style = ""
    active_prefix = ""
    if effect == "highlight":
        box_col = hex_to_ass_color(cfg.get("highlight_color", "#7C3AED"), 1.0)
        on_box = "#000000" if luminance(cfg.get("highlight_color", "#7C3AED")) > 0.6 else cfg.get("font_color", "#FFFFFF")
        on_box_col = hex_to_ass_color(on_box, 1.0)
        pad = max(2, round(font_size * 0.12))
        active_style = (
            f"Style: Active,{safe_font},{font_size},{on_box_col},{on_box_col},"
            f"{box_col},{box_col},1,0,0,0,100,100,0,0,3,"
            f"{pad},0,2,10,10,{margin_v},1\n"
        )
        active_prefix = r"{\rActive}"
    elif effect == "glow":
        glow_bord = max(3, outline_width + 2)
        active_prefix = rf"{{\1c&HFFFFFF&\3c{hl_inline}\bord{glow_bord}\blur4}}"
    elif effect == "box":
        box_bord = max(4, outline_width + 3)
        active_prefix = rf"{{\1c&HFFFFFF&\3c{hl_inline}\bord{box_bord}\blur0}}"
    elif effect == "pop":
        active_prefix = rf"{{\1c{hl_inline}}}{{\fscx90\fscy90\t(0,110,\fscx108\fscy108)}}"
    else:
        active_prefix = rf"{{\1c{hl_inline}}}"

    header = (
        "[Script Info]\n"
        "ScriptType: v4.00+\n"
        f"PlayResX: {width}\n"
        f"PlayResY: {height}\n"
        "WrapStyle: 0\n"
        "ScaledBorderAndShadow: yes\n\n"
        "[V4+ Styles]\n"
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, "
        "Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, "
        "Alignment, MarginL, MarginR, MarginV, Encoding\n"
        f"Style: Default,{safe_font},{font_size},{primary_col},{primary_col},"
        f"{outline_col},{back_col},1,0,0,0,100,100,0,0,{border_style},"
        f"{outline_width},{shadow},2,10,10,{margin_v},1\n"
        f"{active_style}\n"
        "[Events]\n"
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
    )

    events: list[str] = []

    # Optional top branding or hook header
    if prefs.overlay_text:
        events.append(
            f"Dialogue: 2,0:00:00.00,{ass_time(clip.end - clip.start)},Default,,0,0,0,,"
            f"{{\\an8\\pos({width // 2},{round(height * 0.10)})\\fs{round(font_size * 0.65)}\\1c&H00FFFFFF&}}"
            f"{safe_ass(prefs.overlay_text)}"
        )

    # Word blocks
    blocks = collect_word_blocks(
        transcript,
        clip,
        max_chars=cfg.get("max_chars", 16),
        max_duration=cfg.get("max_duration", 1.4),
        uppercase=cfg.get("uppercase", True)
    )

    pos_tag = f"{{\\an2\\pos({width // 2},{caption_y})}}"

    for block in blocks:
        if not block:
            continue

        for i, word in enumerate(block):
            ev_start = block[0]["start"] if i == 0 else word["start"]
            ev_end = block[i + 1]["start"] if i < len(block) - 1 else block[-1]["end"]
            if ev_end <= ev_start:
                continue

            seam_prefix = r"{\an5}" if (split_ranges and any(a <= ev_start < b for a, b in split_ranges)) else ""

            parts = []
            for j, w in enumerate(block):
                clean_text = safe_ass(w["word"])
                if j == i:
                    parts.append(f"{active_prefix}{clean_text}{{\\rDefault}}")
                elif reveal and j > i:
                    parts.append(r"{\alpha&HFF&}" + clean_text + r"{\alpha&H00&}")
                else:
                    parts.append(clean_text)

            line_text = " ".join(parts)
            events.append(f"Dialogue: 0,{ass_time(ev_start)},{ass_time(ev_end)},Default,,0,0,0,,{seam_prefix}{pos_tag}{line_text}")

    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(header + "\n".join(events) + "\n", encoding="utf-8-sig")
    return output_path
