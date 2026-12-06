"""SCREENCAST layout: full-width screen content on top, speaker underneath.
Ported from OpenShorts for slide, tutorial, code and screen-share vertical reframing.
"""
from __future__ import annotations

import os
from typing import Any, Dict, List, Optional, Tuple

import cv2
import numpy as np

from .ffmpeg_presets import blurred_backdrop
from .split_layout import detect_face_candidates

ENABLED = os.environ.get("SCREENCAST_LAYOUT", "1") == "1"

MIN_WIDTH_FRACTION = 0.5
STACK_MAX_WIDTH_FRACTION = 0.85
MIN_OVERLAP_SECONDS = 0.25
MIN_FACE_WIDTH = 0.05
MIN_CONTENT_SIDE = 0.3
PERSON_GAP = 0.02
MAX_CONTENT_BAND = 0.55
FILMED_PERSON_HEIGHT = 0.6
BODY_FACE_WIDTHS = 3.0


def speaker_crop(orig_w: int, orig_h: int, out_w: int, speaker_h: int,
                 face_centre: Tuple[float, float],
                 face_size: Optional[Tuple[float, float]] = None) -> Tuple[int, int, int, int]:
    """Crop box (w, h, x, y) for the speaker band, framed with the face at the top."""
    aspect = out_w / float(speaker_h)

    # Size crop_h tighter than orig_h so the speaker's face is prominently framed at top.
    # If face_size is available, frame around ~3.2x face height, bounded sensibly.
    if face_size and len(face_size) >= 2 and face_size[1] > 0:
        fh = face_size[1]
        target_h = int(round(max(fh * 2.8, min(orig_h * 0.80, fh * 4.2))))
    else:
        target_h = int(round(orig_h * 0.60))

    target_h = min(orig_h, max(int(orig_h * 0.35), target_h))
    crop_h = target_h
    crop_w = int(round(crop_h * aspect))
    if crop_w > orig_w:
        crop_w = orig_w
        crop_h = int(round(crop_w / aspect))

    crop_w -= crop_w % 2
    crop_h -= crop_h % 2

    cx, cy = face_centre
    x = int(round(cx - crop_w / 2.0))
    x = max(0, min(x, orig_w - crop_w))

    # Keep the face at the top of the frame with natural portrait headroom (eye line ~35% from top of crop box)
    y = int(round(cy - crop_h * 0.35))
    y = max(0, min(y, orig_h - crop_h))

    return crop_w, crop_h, x - (x % 2), y - (y % 2)


def content_side(frame_w: int, person_left: float, person_right: float) -> Optional[Tuple[int, int]]:
    """(x, w) of the columns beside the presenter, or None when none exist."""
    gap = frame_w * PERSON_GAP
    centre = (person_left + person_right) / 2.0
    if centre >= frame_w / 2.0:
        x, w = 0, int(person_left - gap)
    else:
        x = int(person_right + gap)
        w = frame_w - x
    if w < frame_w * MIN_CONTENT_SIDE:
        return None
    x += x % 2
    w -= w % 2
    return x, w


def screencast_filtergraph(orig_w: int, orig_h: int, out_w: int, out_h: int,
                           face_centre: Tuple[float, float],
                           content: Tuple[int, int],
                           face_on_top: bool = False,
                           face_size: Optional[Tuple[float, float]] = None) -> str:
    """The content columns and face-framed speaker, supporting both face-below and face-on-top."""
    cx_, cw_ = content
    max_h = int(out_h * MAX_CONTENT_BAND)
    scale = min(out_w / float(cw_), max_h / float(orig_h))
    sw = min(out_w, int(round(cw_ * scale)))
    sh = min(max_h, int(round(orig_h * scale)))
    sw -= sw % 2
    sh -= sh % 2
    speaker_h = out_h - sh
    cw, ch, cx, cy = speaker_crop(orig_w, orig_h, out_w, speaker_h, face_centre, face_size=face_size)

    if face_on_top:
        return (
            f"[0:v]split=3[bga][ca][sa];"
            f"[bga]{blurred_backdrop(out_w, out_h, 14)}[bg];"
            f"[sa]crop=w={cw}:h={ch}:x={cx}:y={cy},scale={out_w}:{speaker_h}[speaker];"
            f"[ca]crop=w={cw_}:h={orig_h}:x={cx_}:y=0,scale={sw}:{sh}[content];"
            f"[bg][speaker]overlay=x=0:y=0[top];"
            f"[top][content]overlay=x={(out_w - sw) // 2}:y={speaker_h},setsar=1[v]"
        )

    return (
        f"[0:v]split=3[bga][ca][sa];"
        f"[bga]{blurred_backdrop(out_w, out_h, 14)}[bg];"
        f"[ca]crop=w={cw_}:h={orig_h}:x={cx_}:y=0,scale={sw}:{sh}[content];"
        f"[sa]crop=w={cw}:h={ch}:x={cx}:y={cy},scale={out_w}:{speaker_h}[speaker];"
        f"[bg][content]overlay=x={(out_w - sw) // 2}:y=0[top];"
        f"[top][speaker]overlay=x=0:y={sh},setsar=1[v]"
    )


def detect_faces_full_res(frame: np.ndarray) -> List[Dict[str, Any]]:
    """Face boxes from unscaled frame in original coordinates."""
    return detect_face_candidates(frame)


def face_centre(candidates: List[Dict[str, Any]], frame_w: int) -> Optional[Tuple[float, float]]:
    """Centre of the biggest usable face in a frame, or None."""
    big = [c for c in candidates if c["box"][2] >= MIN_FACE_WIDTH * frame_w]
    if not big:
        return None
    box = max(big, key=lambda c: c["score"])["box"]
    return box[0] + box[2] / 2.0, box[1] + box[3] / 2.0
