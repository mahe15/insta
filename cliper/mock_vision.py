"""Mock face detection and tracking for testing and pipeline development.
Generates deterministic face tracking, zoom curves, and multi-face layouts
without requiring heavy neural network downloads or camera video files.
"""
from __future__ import annotations

import math
from pathlib import Path
from typing import Any, Dict, List, Literal


def generate_mock_face_data(
    start: float,
    end: float,
    fps: float = 30.0,
    pattern: Literal["single", "panning", "two_speaker", "screencast", "none"] = "single",
    width: int = 1920,
    height: int = 1080,
    step_s: float = 0.5,
) -> Dict[str, Any]:
    """Generate realistic, deterministic face tracking telemetry."""
    duration = max(0.1, end - start)
    n_samples = max(1, int(math.ceil(duration / step_s)))

    samples: List[Dict[str, Any]] = []
    centers: List[List[float]] = []
    square_centers: List[List[float]] = []
    scenes: List[float] = []

    for i in range(n_samples):
        t = round(i * step_s, 2)
        if pattern == "single":
            # Natural subtle breathing/movement around frame center
            c = round(0.50 + 0.02 * math.sin(t * 0.8), 4)
            faces_count = 1
            fits = True
        elif pattern == "panning":
            # Speaker walks from 0.35 to 0.65 across the clip
            progress = min(1.0, t / max(1.0, duration))
            c = round(0.35 + 0.30 * progress, 4)
            faces_count = 1
            fits = True
        elif pattern == "two_speaker":
            # Two speakers: left at 0.32, right at 0.68
            faces_count = 2
            c = 0.50
            fits = False
        elif pattern == "screencast":
            # Screen with corner webcam
            faces_count = 1
            c = 0.85
            fits = False
        else:  # "none"
            faces_count = 0
            c = 0.50
            fits = False

        samples.append({"time": t, "faces": faces_count, "center": c, "fits": fits})
        centers.append([t, c])
        square_centers.append([t, c])

    safe = pattern in {"single", "panning"}
    coverage = 1.0 if safe else 0.0

    if pattern == "screencast":
        fc = [round(width * 0.85, 1), round(height * 0.70, 1)]
        fsize = [round(width * 0.18, 1), round(height * 0.22, 1)]
        c_box = [0, int(width * 0.65)]
        i_box = [int(width * 0.70), int(height * 0.60), int(width * 0.28), int(height * 0.35)]
        s_left = [round(width * 0.32, 1), round(height * 0.38, 1), round(width * 0.20, 1), round(height * 0.25, 1)]
        s_right = [round(width * 0.68, 1), round(height * 0.38, 1), round(width * 0.20, 1), round(height * 0.25, 1)]
    elif pattern == "two_speaker":
        fc = [round(width * 0.50, 1), round(height * 0.38, 1)]
        fsize = [round(width * 0.20, 1), round(height * 0.25, 1)]
        c_box = [0, width]
        i_box = [int(width * 0.68), int(height * 0.65), int(width * 0.30), int(height * 0.32)]
        s_left = [round(width * 0.32, 1), round(height * 0.38, 1), round(width * 0.20, 1), round(height * 0.25, 1)]
        s_right = [round(width * 0.68, 1), round(height * 0.38, 1), round(width * 0.20, 1), round(height * 0.25, 1)]
    else:
        fc = [round(width * 0.50, 1), round(height * 0.38, 1)]
        fsize = [round(width * 0.20, 1), round(height * 0.25, 1)]
        c_box = [0, width]
        i_box = [int(width * 0.68), int(height * 0.65), int(width * 0.30), int(height * 0.32)]
        s_left = [round(width * 0.32, 1), round(height * 0.38, 1), round(width * 0.20, 1), round(height * 0.25, 1)]
        s_right = [round(width * 0.68, 1), round(height * 0.38, 1), round(width * 0.20, 1), round(height * 0.25, 1)]

    return {
        "safe_crop": safe,
        "face_coverage": coverage,
        "centers": centers,
        "square_centers": square_centers,
        "square_mode": "track" if safe else "fit",
        "wide_face_group_samples": 0 if safe else 1,
        "scene_changes": scenes,
        "sample_count": len(samples),
        "width": width,
        "height": height,
        "face_centre_x": 0.5,
        "face_centre_y": 0.38,
        "face_centre": fc,
        "face_size": fsize,
        "content_box": c_box,
        "split_left": s_left,
        "split_right": s_right,
        "inset_box": i_box,
        "sample_step": step_s,
        "detector": "mock_vision_engine",
        "detector_warning": None,
        "tracking": "deterministic mock tracking (smooth, dead-zone, velocity clamp)",
    }
