from __future__ import annotations

import re
from pathlib import Path

from .edit_layout import fit_text, font_source, layout
from .models import Clip, Preferences, Transcript, Word
from .subtitles_engine import (
    CAPTION_PRESETS,
    ass_time,
    dim_hex_color,
    hex_to_ass_color,
    hex_to_ass_inline_color,
    luminance,
    resolve_style_config,
    resolve_style_key,
)


def srt_time(t: float) -> str:
    millis = max(0, round(t * 1000))
    return f"{millis // 3600000:02}:{millis // 60000 % 60:02}:{millis // 1000 % 60:02},{millis % 1000:03}"


def safe_ass(text: str) -> str:
    # Source text must never become ASS overrides or drawing commands.
    return re.sub(r"[\x00-\x1f]", " ", text).replace("\\", "／").replace("{", "(").replace("}", ")")


def chunks(
    transcript: Transcript,
    clip: Clip,
    max_words: int = 5,
    max_chars: int = 30,
    max_duration: float = 2.5
) -> list[list[Word]]:
    groups, group = [], []
    words = []
    for segment in transcript.segments:
        for w in segment.words:
            if w.end <= clip.start or w.start >= clip.end or not w.text.strip():
                continue
            words.append(Word(start=round(max(0, w.start - clip.start), 2),
                              end=round(min(clip.end, w.end) - clip.start, 2), text=" ".join(w.text.split())))
    words.sort(key=lambda word: word.start)
    unique = []
    for word in words:
        if unique and word.start == unique[-1].start:
            if word.text != unique[-1].text:
                unique[-1].text += " " + word.text
            unique[-1].end = max(unique[-1].end, word.end)
        else:
            unique.append(word)
    words = unique
    for index, word in enumerate(words):
        # Resolve overlapping segments/equal timestamps before emitting ASS or SRT.
        if index + 1 < len(words):
            word.end = min(word.end, words[index + 1].start)
        if word.end <= word.start:
            continue
        if group and (len(group) >= max_words or sum(len(x.text) + 1 for x in group) + len(word.text) > max_chars
                      or word.start - group[-1].end > .5 or word.end - group[0].start > max_duration
                      or re.search(r"[.!?。！？][\"'’”]*$", group[-1].text)):
            groups.append(group)
            group = []
        group.append(word)
    if group:
        groups.append(group)
    return groups


def write_captions(directory: Path, transcript: Transcript, clip: Clip, prefs: Preferences, geometry=None):
    if geometry is None:
        geometry = layout(prefs)
    width, height = prefs.width, prefs.width * 16 // 9
    is_four_three = prefs.layout == "four_three_hook"
    
    # Resolve preset and styling configuration
    preset_key = resolve_style_key(prefs)
    style_cfg = resolve_style_config(preset_key)

    hook_font = font_source()[1]
    font_name = "Sequel" if is_four_three else style_cfg.get("font_name", hook_font)
    scale_factor = width / 1080.0
    font_size = round(style_cfg.get("font_size", 44) * scale_factor)
    outline_w = max(0, round(style_cfg.get("border_width", 4) * scale_factor))
    shadow_w = int(style_cfg.get("shadow", 0))

    base_opacity = float(style_cfg.get("base_opacity", 1.0))
    bg_opacity = float(style_cfg.get("bg_opacity", 0.0))
    bg_color = style_cfg.get("bg_color", "#000000")
    border_color = style_cfg.get("border_color", "#000000")
    font_color = style_cfg.get("font_color", "#FFFFFF")
    hl_color = style_cfg.get("highlight_color", "#FFE500")

    display_font_color = dim_hex_color(font_color, base_opacity) if base_opacity < 1.0 else font_color
    primary_c = hex_to_ass_color(display_font_color, 1.0)
    
    if bg_opacity > 0:
        default_border_style = 3
        outline_c = hex_to_ass_color(bg_color, bg_opacity)
        outline_w = 1
    else:
        default_border_style = 1
        outline_c = hex_to_ass_color(border_color, 1.0)
        outline_w = int(outline_w) if shadow_w else max(1, int(outline_w))

    back_c = hex_to_ass_color("#000000", 0.55 if shadow_w else 0.0)
    hl_color_inline = hex_to_ass_inline_color(hl_color)

    # Alignment and margins
    caption_bottom = geometry.get("caption_bottom", round(height * 0.82))
    margin_v = max(10, height - caption_bottom)

    effect = style_cfg.get("effect", "none")
    active_style_line = ""
    if effect == "highlight":
        box_c = hex_to_ass_color(hl_color, 1.0)
        on_box = "#000000" if luminance(hl_color) > 0.6 else font_color
        on_box_c = hex_to_ass_color(on_box, 1.0)
        pad = max(2, round(font_size * 0.12))
        active_style_line = (
            f"Style: Active,{font_name},{font_size},{on_box_c},{on_box_c},"
            f"{box_c},{box_c},1,0,0,0,100,100,0,0,3,"
            f"{pad},{shadow_w},2,{round(width * .08)},{round(width * .08)},{margin_v},1\n"
        )

    header = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {width}
PlayResY: {height}
WrapStyle: 0
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Default,{font_name},{font_size},{primary_c},{primary_c},{outline_c},{back_c},1,0,0,0,100,100,0,0,{default_border_style},{outline_w},{shadow_w},2,{round(width * .08)},{round(width * .08)},{margin_v},1
{active_style_line}
[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    events, srt = [], []
    if prefs.overlay_text:
        # Branding stays separate from speech and is visible even when subtitles are off.
        lines, size = fit_text(safe_ass(prefs.overlay_text), width * .82, round(width * .034), round(width * .022), 2)
        is_composite_or_blur = prefs.reframe in ("split", "screencast", "screencast_top", "inset", "blur") or prefs.layout in ("split", "screencast", "screencast_top", "inset")
        y = min(round(height * .90), geometry['video_y'] + geometry['video_height'] + round(width * .05)) if (prefs.layout in ("square_hook", "four_three_hook") and not is_composite_or_blur) else round(height * .87)
        events.append(f"Dialogue: 2,0:00:00.00,{ass_time(clip.end - clip.start)},Default,,0,0,0,,"
                      + f"{{\\an8\\q2\\pos({width // 2},{y})\\fs{size}\\1c&H00FFFFFF&}}" + r"\N".join(lines))
    if is_four_three:
        # Top banner: "Guess The Movi name" (golden yellow Sequel font above the 4:3 video)
        top_text = getattr(prefs, "fast_cut_top_text", "") or "Guess The Movi name"
        top_lines, top_size = fit_text(safe_ass(top_text), width * .92, round(width * .055), round(width * .030), 2, font_name="Sequel")
        top_body = r"\N".join(top_lines)
        top_y = geometry.get("hook_top", geometry["video_y"] - round(width * .075))
        events.append(f"Dialogue: 1,0:00:00.00,{ass_time(clip.end - clip.start)},Default,,0,0,0,,"
                      + f"{{\\an2\\q2\\pos({width // 2},{top_y})"
                      + f"\\fn{font_name}\\fs{top_size}\\b1\\1c&H0010D4FF&\\3c&H00000000&\\bord2\\shad0}}{top_body}")

        # Bottom banner: "Part-1", "Part-2" (pure white bold Sequel font below the 4:3 video)
        bottom_lines, bottom_size = fit_text(safe_ass(clip.title), width * .90, round(width * .068), round(width * .036), 2, font_name="Sequel")
        bottom_body = r"\N".join(bottom_lines)
        bottom_y = geometry.get("hook_bottom", geometry["video_y"] + geometry["video_height"] + round(width * .095))
        events.append(f"Dialogue: 1,0:00:00.00,{ass_time(clip.end - clip.start)},Default,,0,0,0,,"
                      + f"{{\\an5\\q2\\pos({width // 2},{bottom_y})"
                      + f"\\fn{font_name}\\fs{bottom_size}\\b1\\1c&H00FFFFFF&\\3c&H00000000&\\bord2\\shad0}}{bottom_body}")
    elif prefs.layout == "square_hook" and not (prefs.reframe in ("split", "screencast", "screencast_top", "inset", "blur")):
        title_lines, title_size = fit_text(safe_ass(clip.title), width * .86, round(width * .056), round(width * .028), 3)
        title = r"\N".join(title_lines)
        events.append(f"Dialogue: 1,0:00:00.00,{ass_time(clip.end - clip.start)},Default,,0,0,0,,"
                      + f"{{\\an2\\q2\\pos({width // 2},{geometry['hook_bottom']})"
                      + f"\\fn{hook_font}\\fs{title_size}\\b1\\1c&H00FFFFFF&\\bord0\\shad0}}{title}")

    # Build SRT and ASS subtitle events
    preset_max_chars = style_cfg.get("max_chars", 16)
    preset_max_words = 1 if preset_max_chars <= 1 else (3 if prefs.editorial_profile == "ishowspeed" else (3 if preset_max_chars <= 9 else 5))
    preset_max_dur = style_cfg.get("max_duration", 2.0)
    uppercase = style_cfg.get("uppercase", False)

    chunk_list = chunks(transcript, clip, max_words=preset_max_words, max_chars=preset_max_chars, max_duration=preset_max_dur) if prefs.captions else []
    for group in chunk_list:
        plain_srt = " ".join(w.text for w in group)
        srt.append(f"{len(srt) + 1}\n{srt_time(group[0].start)} --> {srt_time(group[-1].end)}\n{plain_srt}\n")

        display_group = [Word(start=w.start, end=w.end, text=w.text.upper()) for w in group] if uppercase else group
        plain = " ".join(w.text for w in display_group)
        safe = safe_ass(plain)
        lines, size = fit_text(safe, width * .82, font_size, round(width * .030), 2)
        prefix = f"{{\\q2\\fs{size}\\an2\\pos({width // 2},{caption_bottom})}}"
        phrase = r"\N".join(lines)

        reveal = style_cfg.get("reveal", False)
        dim_alpha = f"&H{max(0, min(255, round((1.0 - base_opacity) * 255))):02X}&" if base_opacity < 1.0 else ""

        if effect == "highlight":
            active_tag = r"{\rActive}"
            reset_tag = r"{\rDefault}"
        elif effect == "glow":
            glow_bord = max(3, outline_w + 2)
            active_tag = f"{{\\1c&HFFFFFF&\\3c{hl_color_inline}\\bord{glow_bord}\\blur4}}"
            reset_tag = r"{\rDefault}"
        elif effect == "box":
            box_bord = max(4, outline_w + 3)
            active_tag = f"{{\\1c&HFFFFFF&\\3c{hl_color_inline}\\bord{box_bord}\\blur0}}"
            reset_tag = r"{\rDefault}"
        elif effect == "pop":
            active_tag = f"{{\\1c{hl_color_inline}}}{{\\fscx108\\fscy108\\t(0,60,\\fscx100\\fscy100)}}"
            reset_tag = r"{\rDefault}"
        else:
            active_tag = f"{{\\1c{hl_color_inline}}}"
            reset_tag = r"{\rDefault}"

        if prefs.style == "minimal" or any(len(w.text.split()) > 1 for w in display_group):
            events.append(f"Dialogue: 0,{ass_time(display_group[0].start)},{ass_time(display_group[-1].end)},"
                          f"Default,,0,0,0,,{prefix}{phrase}")
        else:
            for i, word in enumerate(display_group):
                left = sum(len(safe_ass(w.text)) + 1 for w in display_group[:i])
                right = left + len(safe_ass(word.text))
                pieces, cursor = [], 0
                for line in lines:
                    offset = safe.find(line, cursor)
                    a, b = max(0, left - offset), min(len(line), right - offset)
                    if a < b:
                        pieces.append(line[:a] + active_tag + line[a:b] + reset_tag + line[b:])
                    else:
                        if reveal and right <= offset:
                            # Hormozi reveal: future line
                            pieces.append(r"{\alpha&HFF&}" + line + r"{\alpha&H00&}")
                        elif dim_alpha and right <= offset:
                            pieces.append(f"{{\\alpha{dim_alpha}}}" + line + r"{\alpha&H00&}")
                        else:
                            pieces.append(line)
                    cursor = offset + len(line)
                events.append(f"Dialogue: 0,{ass_time(word.start)},{ass_time(word.end)},Default,,0,0,0,,"
                              + prefix + r"\N".join(pieces))
                if i + 1 < len(display_group) and word.end < display_group[i + 1].start:
                    events.append(f"Dialogue: 0,{ass_time(word.end)},{ass_time(display_group[i+1].start)},Default,,0,0,0,,{prefix}{phrase}")

    ass = directory / f"clip_{clip.id:02}.ass"
    ass.write_text(header + "\n".join(events) + "\n", encoding="utf-8-sig")
    (directory / f"clip_{clip.id:02}.srt").write_text("\n".join(srt), encoding="utf-8")
    return ass
