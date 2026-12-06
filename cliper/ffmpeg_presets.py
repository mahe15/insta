"""FFmpeg encoding, audio normalization and metadata helpers ported from OpenShorts."""
from __future__ import annotations

import os
from pathlib import Path

# Loudness normalisation for delivered clips matching TikTok, Reels, Shorts standard (-14 LUFS).
LOUDNORM_FILTER = "loudnorm=I=-14:TP=-2.0:LRA=11"

# Scrub Google/YouTube and encoder metadata carried over from source streams.
METADATA_SCRUB = [
    "-map_metadata", "-1",
    "-map_chapters", "-1",
    "-map_metadata:s:v", "-1",
    "-map_metadata:s:a", "-1",
]

QUALITY = "quality"
QUALITY_FAST = "quality_fast"
DELIVERY = "delivery"

_X264_ARGS = {
    QUALITY: ["-c:v", "libx264", "-preset", "medium", "-crf", "18"],
    QUALITY_FAST: ["-c:v", "libx264", "-preset", "fast", "-crf", "18"],
    DELIVERY: ["-c:v", "libx264", "-preset", "fast", "-crf", "22"],
}

_NVENC_ARGS = {
    QUALITY: [
        "-c:v", "h264_nvenc", "-preset", "p3", "-tune", "hq",
        "-rc", "vbr", "-cq", "25", "-b:v", "0",
        "-spatial-aq", "1", "-temporal-aq", "1", "-pix_fmt", "yuv420p"
    ],
    QUALITY_FAST: [
        "-c:v", "h264_nvenc", "-preset", "p3", "-tune", "hq",
        "-rc", "vbr", "-cq", "25", "-b:v", "0", "-spatial-aq", "1",
        "-pix_fmt", "yuv420p"
    ],
    DELIVERY: [
        "-c:v", "h264_nvenc", "-preset", "p3",
        "-rc", "vbr", "-cq", "29", "-b:v", "0", "-spatial-aq", "1",
        "-pix_fmt", "yuv420p"
    ],
}


def video_encode_args(encoder: str = "auto", quality: str = QUALITY) -> list[str]:
    """Return optimal video encoding arguments for CPU (x264) or GPU (NVENC)."""
    enc = (encoder or "auto").lower()
    if enc in ("nvenc", "h264_nvenc", "cuda"):
        return _NVENC_ARGS.get(quality, _NVENC_ARGS[QUALITY])
    return _X264_ARGS.get(quality, _X264_ARGS[QUALITY])


def escape_filter_value(value: str | Path) -> str:
    """Escape a path/value for safe injection inside an FFmpeg filter argument."""
    s = str(value).replace("\\", "/")
    # Escape colon for ffmpeg filter params (e.g. C:/path -> C\:/path)
    if len(s) > 1 and s[1] == ":":
        s = s[0] + "\\:" + s[2:]
    return s


def blurred_backdrop(out_w: int, out_h: int, sigma: float = 14.0) -> str:
    """Filter chain (no labels) filling out_w x out_h with a fast blurred backdrop.
    Runs at quarter size and scales back up for ~45% CPU savings.
    """
    small_w = max(2, out_w // 4 - (out_w // 4) % 2)
    small_h = max(2, out_h // 4 - (out_h // 4) % 2)
    return (
        f"scale=-2:{small_h},crop=w=min(iw\\,{small_w}):h={small_h},"
        f"gblur=sigma={sigma / 4:g},scale={out_w}:{out_h}"
    )
