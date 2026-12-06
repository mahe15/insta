"""Punch-in: dynamic audio-beat and emphasis push-in zooms.
Ported from OpenShorts for professional visual cadence on key spoken moments.
"""
from __future__ import annotations

import os
from typing import List, Optional, Tuple

import numpy as np

from . import active_speaker

ENABLED = os.environ.get("PUNCH_IN", "1") == "1"

MAX_ZOOM = float(os.environ.get("PUNCH_IN_ZOOM", "1.12"))
RISE_SECONDS = 0.25
HOLD_SECONDS = 1.30
FALL_SECONDS = 0.55
BEAT_WINDOW = 0.2
MIN_GAP_SECONDS = 18.0
BEAT_PROMINENCE = 0.60


def _ease(t: float) -> float:
    """Smoothstep on [0, 1]."""
    t = min(max(t, 0.0), 1.0)
    return t * t * (3.0 - 2.0 * t)


def zoom_curve(n_frames: int, fps: float, emphasis_times: List[float],
               max_zoom: Optional[float] = None,
               start_offset: float = 0.0) -> List[float]:
    """Per-frame zoom factor (1.0 = normal) for one scene."""
    m_zoom = MAX_ZOOM if max_zoom is None else max_zoom
    zooms = [1.0] * max(0, n_frames)
    if not zooms or m_zoom <= 1.0:
        return zooms

    span = RISE_SECONDS + HOLD_SECONDS + FALL_SECONDS
    for t in emphasis_times:
        local = t - start_offset
        if local <= -span or local >= n_frames / fps:
            continue
        for f in range(max(0, int(local * fps)),
                       min(n_frames, int((local + span) * fps) + 1)):
            dt = f / fps - local
            if dt < 0:
                continue
            if dt < RISE_SECONDS:
                amount = _ease(dt / RISE_SECONDS)
            elif dt < RISE_SECONDS + HOLD_SECONDS:
                amount = 1.0
            elif dt < span:
                amount = 1.0 - _ease((dt - RISE_SECONDS - HOLD_SECONDS) / FALL_SECONDS)
            else:
                continue
            zooms[f] = max(zooms[f], 1.0 + (m_zoom - 1.0) * amount)
    return zooms


def crop_boxes(xs: List[int], zooms: List[float],
               crop_w: int, crop_h: int,
               orig_w: int, orig_h: int) -> List[Tuple[int, int, int, int]]:
    """Per-frame (w, h, x, y), zooming around the tracked crop's centre."""
    boxes = []
    for i, x in enumerate(xs):
        z = zooms[i] if i < len(zooms) else 1.0
        w = int(crop_w / z)
        h = int(crop_h / z)
        w -= w % 2
        h -= h % 2
        w = max(2, min(w, orig_w))
        h = max(2, min(h, orig_h))

        cx = x + crop_w / 2.0
        cy = crop_h / 2.0
        nx = int(round(cx - w / 2.0))
        ny = int(round(cy - h / 2.0))
        nx = max(0, min(nx, orig_w - w))
        ny = max(0, min(ny, orig_h - h))
        boxes.append((w, h, nx - (nx % 2), ny - (ny % 2)))
    return boxes


def sendcmd_lines(boxes: List[Tuple[int, int, int, int]], fps: float,
                  target: str = "crop@c") -> List[str]:
    """sendcmd lines for per-frame w/h/x/y, deduped to change-points."""
    lines = []
    prev = None
    for i, box in enumerate(boxes):
        if box == prev:
            continue
        t = i / fps
        w, h, x, y = box
        pw, ph, px, py = prev if prev else (None, None, None, None)
        if w != pw:
            lines.append(f"{t:.4f} {target} w {w};")
        if h != ph:
            lines.append(f"{t:.4f} {target} h {h};")
        if x != px:
            lines.append(f"{t:.4f} {target} x {x};")
        if y != py:
            lines.append(f"{t:.4f} {target} y {y};")
        prev = box
    return lines


def find_emphasis_times(video_path: str, duration: float, window: float = BEAT_WINDOW,
                        min_gap: float = MIN_GAP_SECONDS, prominence: float = BEAT_PROMINENCE) -> List[float]:
    """Seconds where the audio leapfrogs above baseline energy."""
    envelope = active_speaker.audio_envelope(video_path, 0.0, duration, window_s=window)
    if not envelope:
        return []

    values = np.asarray(envelope, dtype=float)
    baseline = float(np.median(values))
    peak = float(values.max())
    if peak - baseline <= 1e-6:
        return []

    threshold = baseline + (peak - baseline) * prominence
    times = []
    last = -1e9
    for i, v in enumerate(values):
        t = i * window
        if v >= threshold and t - last >= min_gap:
            times.append(round(t, 3))
            last = t
    return times
