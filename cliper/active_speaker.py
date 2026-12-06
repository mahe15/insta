"""Who is talking, from mouth movement plus audio energy.
Ported from OpenShorts for broadcast-grade active speaker detection and diarisation-free speaker cuts.
"""
from __future__ import annotations

import os
import subprocess
from typing import Any, List, Optional, Tuple

import numpy as np

# Seconds per decision window. Short enough to catch a one-word interjection,
# long enough that a single blurred frame cannot flip the answer.
WINDOW_SECONDS = 0.4

# Off by default like every other new routing signal here.
ENABLED = os.environ.get("SPEAKER_SIGNAL", "0") == "1"
CUT_MODE = os.environ.get("SPEAKER_CUT", "0") == "1"

# A window counts as speech only if its audio RMS clears this fraction of the
# scene's loudest window. Silence and room tone sit far below it.
AUDIO_FLOOR = 0.18

# The winner's mouth must be this much more active than the other's, relative to
# the pair's total, before the window is attributed. Below it the window is
# "unclear" and simply does not vote.
MIN_MARGIN = 0.15

# Share of attributed windows each speaker needs before a two-shot counts as a conversation.
MIN_SHARE = float(os.environ.get("SPLIT_MIN_SHARE", "0.2"))

ANALYSIS_WIDTH = 480


def mouth_region(box: List[float], frame_w: int, frame_h: int, scale: float = 1.0) -> Tuple[int, int, int, int]:
    """Pixel rect (x0, y0, x1, y1) around the mouth of a face box."""
    x, y, w, h = [v / scale for v in box]
    cx = x + w / 2.0
    mouth_y = y + h * 0.72
    half_w = w * 0.36
    half_h = h * 0.22

    x0 = int(max(0, min(cx - half_w, frame_w - 1)))
    x1 = int(max(x0 + 1, min(cx + half_w, frame_w)))
    y0 = int(max(0, min(mouth_y - half_h, frame_h - 1)))
    y1 = int(max(y0 + 1, min(mouth_y + half_h, frame_h)))
    return x0, y0, x1, y1


def audio_envelope(video_path: str, start_s: float, duration_s: float, window_s: float = WINDOW_SECONDS) -> List[float]:
    """Per-window RMS of the clip's audio, normalised to its own peak.
    Returns [] when the source has no audio track.
    """
    try:
        raw = subprocess.run(
            ["ffmpeg", "-v", "error", "-ss", f"{start_s:.4f}",
             "-t", f"{duration_s:.4f}", "-i", str(video_path),
             "-vn", "-ac", "1", "-ar", "8000", "-f", "s16le", "-"],
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            timeout=300).stdout
    except (subprocess.SubprocessError, OSError):
        return []
    if not raw:
        return []

    samples = np.frombuffer(raw, dtype=np.int16).astype(np.float32)
    per_window = max(1, int(8000 * window_s))
    n = len(samples) // per_window
    if n < 1:
        return []

    windows = samples[:n * per_window].reshape(n, per_window)
    rms = np.sqrt(np.mean(windows ** 2, axis=1))
    peak = rms.max()
    return (rms / peak).tolist() if peak > 0 else [0.0] * n


def normalise_activity(activity: List[List[float]]) -> List[List[float]]:
    """Rescale each speaker's mouth activity onto its own quiet-to-loud range."""
    if not activity:
        return []
    columns = np.asarray(activity, dtype=float)
    if columns.ndim != 2 or columns.shape[1] < 2:
        return activity

    low = np.percentile(columns, 20, axis=0)
    high = np.percentile(columns, 80, axis=0)
    spread = np.where(high - low > 1e-6, high - low, 1.0)
    return np.clip((columns - low) / spread, 0.0, None).tolist()


def attribute_windows(activity: List[List[float]], loudness: List[float], min_margin: float = MIN_MARGIN) -> List[Optional[int]]:
    """Which speaker owns each window, or None when it is not clear."""
    verdicts: List[Optional[int]] = []
    for i, pair in enumerate(activity):
        if loudness and i < len(loudness) and loudness[i] < AUDIO_FLOOR:
            verdicts.append(None)
            continue
        a, b = pair
        total = a + b
        if total <= 0:
            verdicts.append(None)
            continue
        margin = abs(a - b) / total
        verdicts.append(None if margin < min_margin else (0 if a > b else 1))
    return verdicts


def shares(verdicts: List[Optional[int]]) -> Tuple[float, float]:
    """Fraction of attributed windows held by each speaker: (share0, share1)."""
    counted = [v for v in verdicts if v is not None]
    if not counted:
        return 0.0, 0.0
    n = float(len(counted))
    return counted.count(0) / n, counted.count(1) / n


def is_conversation(verdicts: List[Optional[int]], min_share: Optional[float] = None) -> bool:
    """True when both speakers hold enough of the attributed windows."""
    min_s = MIN_SHARE if min_share is None else min_share
    a, b = shares(verdicts)
    return min(a, b) >= min_s


def hold(verdicts: List[Optional[int]], min_windows: int = 3) -> List[Optional[int]]:
    """Smooth the per-window verdicts so the answer does not flap rapidly."""
    out: List[Optional[int]] = []
    current = None
    pending = None
    run = 0
    for v in verdicts:
        if v is None or v == current:
            if v == current:
                pending, run = None, 0
            out.append(current)
            continue
        if v == pending:
            run += 1
        else:
            pending, run = v, 1
        if current is None or run >= min_windows:
            current, pending, run = v, None, 0
        out.append(current)

    if all(v is None for v in out):
        return out

    first = next(v for v in out if v is not None)
    return [first if v is None else v for v in out]


def speaker_xs(held: List[Optional[int]], centres: List[Tuple[float, float, float, float]],
               crop_w: int, orig_w: int, n_frames: int, fps: float,
               window_s: float = WINDOW_SECONDS) -> List[int]:
    """Per-frame crop x that cuts to whoever is speaking."""
    xs = []
    for f in range(n_frames):
        idx = min(int((f / fps) / window_s), len(held) - 1) if held else 0
        who = held[idx] if held else 0
        cx = centres[who if who is not None else 0][0]
        x = int(round(cx - crop_w / 2.0))
        xs.append(max(0, min(x, orig_w - crop_w)))
    return xs


def verdicts_for_scene(video_path: str, start_f: int, end_f: int, fps: float, centres: List[Any]) -> List[Optional[int]]:
    """Per-window speaker verdicts for one scene, from its two face centres."""
    from . import split_layout

    start_s = start_f / fps
    duration_s = (end_f - start_f) / fps
    boxes = [split_layout.as_box(c) for c in centres]
    activity = decode_activity(video_path, start_s, duration_s, boxes, fps)
    loudness = audio_envelope(video_path, start_s, duration_s)
    return attribute_windows(normalise_activity(activity), loudness)


def decode_activity(video_path: str, start_s: float, duration_s: float,
                    boxes: List[List[float]], fps: float,
                    window_s: float = WINDOW_SECONDS) -> List[List[float]]:
    """Mouth-movement score per speaker per window over one scene."""
    import cv2

    probe = cv2.VideoCapture(str(video_path))
    orig_w = int(probe.get(cv2.CAP_PROP_FRAME_WIDTH))
    orig_h = int(probe.get(cv2.CAP_PROP_FRAME_HEIGHT))
    probe.release()
    if not orig_w or not orig_h:
        return []

    small_w = min(ANALYSIS_WIDTH, orig_w)
    small_w -= small_w % 2
    small_h = max(int(orig_h * small_w / orig_w), 2)
    small_h += small_h % 2
    scale = orig_w / float(small_w)

    regions = [mouth_region(b, small_w, small_h, scale) for b in boxes]

    proc = subprocess.Popen(
        ["ffmpeg", "-v", "error", "-ss", f"{start_s:.4f}",
         "-t", f"{duration_s:.4f}", "-i", str(video_path),
         "-vf", f"scale={small_w}:{small_h}", "-f", "rawvideo",
         "-pix_fmt", "gray", "-"],
        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
        bufsize=small_w * small_h * 4)

    per_window = max(1, int(round(fps * window_s)))
    activity, bucket, prev = [], [], None
    try:
        while True:
            buf = proc.stdout.read(small_w * small_h)
            if len(buf) < small_w * small_h:
                break
            frame = np.frombuffer(buf, dtype=np.uint8).reshape(small_h, small_w)
            if prev is not None:
                bucket.append([
                    float(np.mean(np.abs(
                        frame[y0:y1, x0:x1].astype(np.int16)
                        - prev[y0:y1, x0:x1].astype(np.int16))))
                    for x0, y0, x1, y1 in regions])
            prev = frame
            if len(bucket) >= per_window:
                activity.append(np.mean(bucket, axis=0).tolist())
                bucket = []
    finally:
        if proc.stdout:
            proc.stdout.close()
        proc.wait()

    if bucket:
        activity.append(np.mean(bucket, axis=0).tolist())
    return activity
