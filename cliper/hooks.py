"""Visual hook banner generation and video overlay.
Ported from OpenShorts with full pill/classic/dark/yellow/outline typography and emoji support.
"""
from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

from .ffmpeg_presets import escape_filter_value, video_encode_args

ASSETS_FONTS = Path(__file__).parent / "assets" / "fonts"
FONT_PATH = str((ASSETS_FONTS / "NotoSerif-Bold.ttf").resolve())
PILL_FONT_PATH = str((ASSETS_FONTS / "Montserrat-ExtraBold.ttf").resolve())
ANTON_FONT_PATH = str((ASSETS_FONTS / "Anton-Regular.ttf").resolve())

HOOK_FONTS = {
    "montserrat": (PILL_FONT_PATH, 0.064),
    "anton": (ANTON_FONT_PATH, 0.08),
    "serif": (FONT_PATH, 0.05),
}

HOOK_STYLES: Dict[str, Dict[str, Any]] = {
    "pill": {
        "box": (255, 255, 255, 255),
        "text": (0, 0, 0),
        "outline": None,
        "shadow": False,
        "pills": True,
        "font": PILL_FONT_PATH,
    },
    "classic": {
        "box": (255, 255, 255, 255),
        "text": (0, 0, 0),
        "outline": None,
        "shadow": True,
    },
    "dark": {
        "box": (20, 20, 20, 230),
        "text": (255, 255, 255),
        "outline": None,
        "shadow": True,
    },
    "yellow": {
        "box": (255, 222, 0, 255),
        "text": (0, 0, 0),
        "outline": None,
        "shadow": True,
    },
    "red": {
        "box": (220, 38, 38, 255),
        "text": (255, 255, 255),
        "outline": None,
        "shadow": True,
    },
    "outline": {
        "box": (0, 0, 0, 0),
        "text": (255, 255, 255),
        "outline": ((0, 0, 0), 8),
        "shadow": False,
    },
    "outline_yellow": {
        "box": (0, 0, 0, 0),
        "text": (255, 214, 0),
        "outline": ((0, 0, 0), 8),
        "shadow": False,
    },
}

_EMOJI_RE = re.compile(
    "["
    "\U0001F000-\U0001FAFF"
    "\U00002600-\U000027BF"
    "\U0001F1E6-\U0001F1FF"
    "\U00002B00-\U00002BFF"
    "\U0000FE0E\U0000FE0F"
    "\U0000200D"
    "\U000020E3"
    "]+"
)

_EMOJI_FONT_CANDIDATES = [
    "C:\\Windows\\Fonts\\seguiemj.ttf",
    "/System/Library/Fonts/Apple Color Emoji.ttc",
    "/usr/share/fonts/truetype/noto/NotoColorEmoji.ttf",
]


def _load_font(path: str, size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    try:
        return ImageFont.truetype(path, size)
    except Exception:
        return ImageFont.load_default()


def _measure_width(draw: ImageDraw.ImageDraw, text: str, font: Any) -> float:
    try:
        return draw.textlength(text, font=font)
    except Exception:
        bbox = draw.textbbox((0, 0), text, font=font)
        return bbox[2] - bbox[0]


def create_hook_image(text: str, target_width: int,
                      output_image_path: str = "hook_overlay.png",
                      font_scale: float = 1.0,
                      style: str = "pill",
                      font_name: Optional[str] = None) -> Tuple[str, int, int]:
    """Generates a high-resolution hook overlay image with pill or banner styling."""
    look = HOOK_STYLES.get(style, HOOK_STYLES["pill"])
    box_fill = look["box"]
    text_fill = look["text"]
    outline = look["outline"]
    has_box = box_fill[3] > 0
    draw_shadow = look["shadow"]

    padding_x = 30
    padding_y = 25
    cornerradius = 20

    default_font = "montserrat" if look.get("font") == PILL_FONT_PATH else "serif"
    f_key = font_name or default_font
    font_path, size_factor = HOOK_FONTS.get(f_key, HOOK_FONTS[default_font])
    base_font_size = int(target_width * size_factor)
    font_size = max(16, int(base_font_size * font_scale))
    font = _load_font(font_path, font_size)

    # Clean emojis if font lacks them
    clean_text = _EMOJI_RE.sub("", text).strip() if not os.path.exists("C:\\Windows\\Fonts\\seguiemj.ttf") else text

    # Wrap text
    dummy_img = Image.new("RGBA", (1, 1))
    probe = ImageDraw.Draw(dummy_img)
    max_text_w = max(100, target_width - (2 * padding_x))

    paragraphs = clean_text.split("\n")
    lines: List[str] = []
    for p in paragraphs:
        words = p.split()
        if not words:
            continue
        cur = words[0]
        for w in words[1:]:
            cand = f"{cur} {w}"
            if _measure_width(probe, cand, font) <= max_text_w:
                cur = cand
            else:
                lines.append(cur)
                cur = w
        lines.append(cur)

    if not lines:
        lines = [clean_text]

    # Measure total height & widths
    line_bboxes = [probe.textbbox((0, 0), ln, font=font) for ln in lines]
    line_heights = [(b[3] - b[1]) for b in line_bboxes]
    line_widths = [_measure_width(probe, ln, font) for ln in lines]
    max_w = max(line_widths) if line_widths else max_text_w
    line_h = max(line_heights) if line_heights else font_size

    # Pill style: multiple rounded boxes
    if look.get("pills"):
        pad_x = int(font_size * 0.48)
        pad_y = int(font_size * 0.24)
        radius = int(font_size * 0.36)
        total_line_h = line_h + 2 * pad_y
        canvas_w = int(max(line_widths) + 2 * pad_x + 40)
        canvas_h = int(total_line_h * len(lines) + 40)

        img = Image.new("RGBA", (canvas_w, canvas_h), (0, 0, 0, 0))
        draw = ImageDraw.Draw(img)
        for i, (ln, w) in enumerate(zip(lines, line_widths)):
            box_w = w + 2 * pad_x
            x0 = (canvas_w - box_w) // 2
            y0 = 20 + i * total_line_h
            draw.rounded_rectangle([x0, y0, x0 + box_w, y0 + total_line_h], radius=radius, fill=box_fill)
            draw.text((x0 + pad_x, y0 + pad_y), ln, font=font, fill=text_fill)
        img.save(output_image_path)
        return output_image_path, canvas_w, canvas_h

    # Single banner box
    content_w = int(max_w + 2 * padding_x)
    content_h = int(sum(line_heights) + (len(lines) - 1) * 15 + 2 * padding_y)
    canvas_w = content_w + 40
    canvas_h = content_h + 40

    img = Image.new("RGBA", (canvas_w, canvas_h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    bx0 = 20
    by0 = 20
    bx1 = bx0 + content_w
    by1 = by0 + content_h

    if draw_shadow:
        shadow_img = Image.new("RGBA", (canvas_w, canvas_h), (0, 0, 0, 0))
        s_draw = ImageDraw.Draw(shadow_img)
        s_draw.rounded_rectangle([bx0 + 6, by0 + 6, bx1 + 6, by1 + 6], radius=cornerradius, fill=(0, 0, 0, 100))
        shadow_img = shadow_img.filter(ImageFilter.GaussianBlur(8))
        img.paste(shadow_img, (0, 0), shadow_img)

    if has_box:
        draw.rounded_rectangle([bx0, by0, bx1, by1], radius=cornerradius, fill=box_fill)

    # Render lines
    cur_y = by0 + padding_y
    for ln in lines:
        lw = _measure_width(draw, ln, font)
        lx = bx0 + (content_w - lw) / 2.0
        if outline:
            col, width = outline
            for dx in range(-width, width + 1):
                for dy in range(-width, width + 1):
                    if dx * dx + dy * dy <= width * width:
                        draw.text((lx + dx, cur_y + dy), ln, font=font, fill=col)
        draw.text((lx, cur_y), ln, font=font, fill=text_fill)
        cur_y += line_h + 15

    img.save(output_image_path)
    return output_image_path, canvas_w, canvas_h


def add_hook_to_video(video_path: str, text: str, output_path: str,
                      position: str = "top", font_scale: float = 1.0,
                      duration: Optional[float] = None, style: str = "pill",
                      font_name: Optional[str] = None) -> bool:
    """Overlays visual hook banner onto video file."""
    import cv2
    cap = cv2.VideoCapture(str(video_path))
    vw = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
    vh = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    cap.release()
    if not vw or not vh:
        return False

    tmp_png = str(Path(output_path).with_suffix(".hook.png"))
    target_box_w = int(vw * 0.85)
    _, cw, ch = create_hook_image(text, target_box_w, output_image_path=tmp_png,
                                  font_scale=font_scale, style=style, font_name=font_name)

    ox = (vw - cw) // 2
    if position == "bottom":
        oy = int(vh * 0.75 - ch // 2)
    elif position == "center":
        oy = (vh - ch) // 2
    else:
        oy = int(vh * 0.12)

    overlay_filter = f"overlay=x={ox}:y={oy}"
    if duration:
        overlay_filter += f":enable='between(t,0,{duration:.3f})'"

    enc_args = video_encode_args("auto")
    cmd = [
        "ffmpeg", "-y", "-i", str(video_path), "-i", tmp_png,
        "-filter_complex", f"[0:v][1:v]{overlay_filter}[v]",
        "-map", "[v]", "-map", "0:a?",
        *enc_args, "-c:a", "copy", str(output_path)
    ]
    try:
        subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return True
    except Exception:
        return False
    finally:
        if os.path.exists(tmp_png):
            try:
                os.remove(tmp_png)
            except OSError:
                pass
