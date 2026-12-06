"""Find and crop subtitles already burned into the source video.
Ported from OpenShorts to prevent duplicate or stacked subtitle collisions.
"""
from __future__ import annotations

import os
from typing import List, Optional

ENABLED = os.environ.get("SUBTITLE_BAND_CHECK", "1").strip() != "0"

MIN_PRESENCE = 0.4
HIGHEST_BAND = 0.75
LOWEST_BAND = 0.97
MARGIN = 0.02


def band_top(answers: List[Optional[float]]) -> Optional[float]:
    """Calculate crop threshold fraction (0..1) from per-frame top readings."""
    if not answers:
        return None
    tops = []
    for value in answers:
        try:
            v = float(value)  # type: ignore
        except (TypeError, ValueError):
            continue
        if 0.0 < v < 1.0:
            tops.append(v)
    if len(tops) < MIN_PRESENCE * len(answers):
        return None
    tops.sort()
    top = tops[1] if len(tops) >= 4 else tops[0]
    cut = top - MARGIN
    if cut < HIGHEST_BAND or cut > LOWEST_BAND:
        return None
    return round(cut, 3)


def crop_filter(band: float) -> str:
    """FFmpeg filter keeping the picture above the burned subtitle band with even height."""
    return f"crop=iw:trunc(ih*{float(band):.4f}/2)*2:0:0"
