"""Fast frame reading without repeated seek overhead.
Ported from OpenShorts for rapid sampling and face/layout analysis.
"""
from __future__ import annotations

import os
import subprocess
import tempfile
from typing import Generator, Iterable, List, Optional, Tuple

import cv2
import numpy as np

MAX_FORWARD = 300


def read_at(cap: cv2.VideoCapture, indices: Iterable[int], max_forward: int = MAX_FORWARD) -> Generator[Optional[np.ndarray], None, None]:
    """Yield cap.read()'s frame for each index in indices in order.
    Avoids re-seeking from keyframes when advancing forward.
    """
    pos = 0
    last: Tuple[Optional[int], Optional[np.ndarray]] = (None, None)
    for raw_idx in indices:
        idx = int(raw_idx)
        if idx == last[0]:
            yield last[1]
            continue
        if idx < pos or idx - pos > max_forward:
            cap.set(cv2.CAP_PROP_POS_FRAMES, idx)
            pos = idx
        frame = None
        while pos < idx:
            if not cap.grab():
                break
            pos += 1
        if pos == idx:
            ok, frame = cap.read()
            pos += 1
            if not ok:
                frame = None
        last = (idx, frame)
        yield frame


def read_at_path(video_path: str, cap: cv2.VideoCapture, indices: List[int], max_forward: int = MAX_FORWARD) -> Generator[Optional[np.ndarray], None, None]:
    """Yield sampled frames, gracefully using CPU sequential reading."""
    # Direct reliable CPU path with grab optimization
    yield from read_at(cap, indices, max_forward)
