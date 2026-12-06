"""SPLIT layout: two speakers stacked one above the other in the 9:16 vertical frame.
Ported from OpenShorts with full multi-face detection, stable median tracking, and stacked 9:16 filtergraph.
"""
from __future__ import annotations

import os
from typing import Any, Dict, List, Optional, Tuple

import cv2
import numpy as np

from . import frame_sampler

ENABLED = os.environ.get("SPLIT_LAYOUT", "1") == "1"

MIN_COEXISTENCE = 0.5
MIN_SEPARATION = 0.20
MIN_FACE_WIDTH = 0.045
MIN_SCENE_SECONDS = 2.0
SPLIT_TIGHTNESS = float(os.environ.get("SPLIT_TIGHTNESS", "0.8"))
MAX_FACE_OVERLAP = 0.30

# Reusable face detectors
_HAAR_DETECTOR = None
_YUNET_DETECTOR = None


def _get_yunet_detector(w: int, h: int) -> Optional[Any]:
    global _YUNET_DETECTOR
    if not hasattr(cv2, "FaceDetectorYN"):
        return None
    if _YUNET_DETECTOR is None:
        from .config import Config
        cfg = Config()
        if cfg.face_model_path.is_file():
            try:
                _YUNET_DETECTOR = cv2.FaceDetectorYN.create(str(cfg.face_model_path), "", (w, h), score_threshold=0.6, nms_threshold=0.3)
            except Exception:
                _YUNET_DETECTOR = None
    if _YUNET_DETECTOR is not None:
        try:
            _YUNET_DETECTOR.setInputSize((w, h))
        except Exception:
            pass
    return _YUNET_DETECTOR


def _get_haar_detector() -> Optional[Any]:
    global _HAAR_DETECTOR
    if _HAAR_DETECTOR is None and hasattr(cv2, "CascadeClassifier") and hasattr(cv2, "data") and hasattr(cv2.data, "haarcascades"):
        try:
            cascade_path = cv2.data.haarcascades + "haarcascade_frontalface_default.xml"
            if os.path.isfile(cascade_path):
                _HAAR_DETECTOR = cv2.CascadeClassifier(cascade_path)
        except Exception:
            _HAAR_DETECTOR = None
    return _HAAR_DETECTOR


def detect_face_candidates(frame: np.ndarray) -> List[Dict[str, Any]]:
    """Detect faces in frame, returning [{'box': [x, y, w, h], 'score': area_or_conf}, ...]."""
    if frame is None or frame.size == 0:
        return []
    h, w = frame.shape[:2]
    # 1. Check if MediaPipe is available
    try:
        import mediapipe as mp
        if hasattr(mp, "solutions") and hasattr(mp.solutions, "face_detection"):
            with mp.solutions.face_detection.FaceDetection(model_selection=0, min_detection_confidence=0.5) as fd:
                rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
                res = fd.process(rgb)
                if res and res.detections:
                    out = []
                    for d in res.detections:
                        bb = d.location_data.relative_bounding_box
                        box = [int(bb.xmin * w), int(bb.ymin * h), int(bb.width * w), int(bb.height * h)]
                        score = float(d.score[0]) if d.score else float(box[2] * box[3])
                        out.append({"box": box, "score": score})
                    return out
    except Exception:
        pass

    # 2. Check YuNet neural detector
    neural = _get_yunet_detector(w, h)
    if neural is not None:
        try:
            _, found = neural.detect(frame)
            if found is not None and len(found):
                candidates = []
                for row in found:
                    box = [int(row[0]), int(row[1]), int(row[2]), int(row[3])]
                    score = float(row[14]) if len(row) > 14 else float(box[2] * box[3])
                    candidates.append({"box": box, "score": score})
                return candidates
        except Exception:
            pass

    # 3. OpenCV Haar cascade fallback if available
    detector = _get_haar_detector()
    if detector is not None:
        try:
            gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
            found = detector.detectMultiScale(gray, scaleFactor=1.1, minNeighbors=4, minSize=(24, 24))
            candidates = []
            if len(found):
                for (x, y, fw, fh) in found:
                    candidates.append({"box": [int(x), int(y), int(fw), int(fh)], "score": float(fw * fh)})
            return candidates
        except Exception:
            pass

    return []


def _iou(a: List[float], b: List[float]) -> float:
    """Intersection over union of two [x, y, w, h] boxes."""
    ax, ay, aw, ah = a
    bx, by, bw, bh = b
    ix = max(0.0, min(ax + aw, bx + bw) - max(ax, bx))
    iy = max(0.0, min(ay + ah, by + bh) - max(ay, by))
    inter = ix * iy
    union = aw * ah + bw * bh - inter
    return inter / union if union > 0 else 0.0


def dedupe_faces(candidates: List[Dict[str, Any]], threshold: float = MAX_FACE_OVERLAP) -> List[Dict[str, Any]]:
    """Drop duplicate detections of the same face, keeping the biggest."""
    kept: List[Dict[str, Any]] = []
    for cand in sorted(candidates, key=lambda c: c["box"][2] * c["box"][3], reverse=True):
        if all(_iou(cand["box"], k["box"]) <= threshold for k in kept):
            kept.append(cand)
    return kept


def _two_largest(candidates: List[Dict[str, Any]], frame_w: int) -> Optional[Tuple[Dict[str, Any], Dict[str, Any]]]:
    """The two biggest faces in a frame, left first, or None."""
    big = [c for c in dedupe_faces(candidates) if c["box"][2] >= MIN_FACE_WIDTH * frame_w]
    if len(big) < 2:
        return None
    big.sort(key=lambda c: c["score"], reverse=True)
    a, b = big[0], big[1]
    sorted_pair = sorted((a, b), key=lambda c: c["box"][0])
    return (sorted_pair[0], sorted_pair[1])


def _centre(box: List[float]) -> Tuple[float, float, float, float]:
    """(cx, cy, w, h). The size travels with the centre for mouth region / active_speaker."""
    x, y, w, h = box
    return x + w / 2.0, y + h / 2.0, float(w), float(h)


def as_box(centre: Tuple[float, float, float, float]) -> List[float]:
    """Inverse of _centre: an [x, y, w, h] box from a (cx, cy, w, h) tuple."""
    cx, cy, w, h = centre
    return [cx - w / 2.0, cy - h / 2.0, w, h]


def analyze_scene(frames: List[List[Dict[str, Any]]], frame_w: int) -> Optional[Tuple[Tuple[float, float, float, float], Tuple[float, float, float, float]]]:
    """Decide whether sampled frames show a stackable two-shot."""
    if not frames:
        return None

    lefts, rights = [], []
    for candidates in frames:
        pair = _two_largest(candidates, frame_w)
        if not pair:
            continue
        left_c, right_c = _centre(pair[0]["box"]), _centre(pair[1]["box"])
        if (right_c[0] - left_c[0]) < MIN_SEPARATION * frame_w:
            continue
        lefts.append(left_c)
        rights.append(right_c)

    if len(lefts) < MIN_COEXISTENCE * len(frames):
        return None

    left = tuple(float(np.median([c[i] for c in lefts])) for i in range(4))
    right = tuple(float(np.median([c[i] for c in rights])) for i in range(4))
    return left, right


def split_geometry(orig_w: int, orig_h: int, out_w: int, out_h: int, centre: Tuple[float, float, float, float]) -> Tuple[int, int, int, int, int]:
    """Crop box (w, h, x, y, half_h) framing centre for one half of the vertical stack."""
    half_h = out_h // 2
    half_h -= half_h % 2
    aspect = out_w / float(half_h)

    crop_h = int(round(orig_h * max(0.3, min(SPLIT_TIGHTNESS, 1.0))))
    crop_w = int(round(crop_h * aspect))
    if crop_w > orig_w:
        crop_w = orig_w
        crop_h = int(round(crop_w / aspect))

    crop_w -= crop_w % 2
    crop_h -= crop_h % 2

    cx, cy = centre[0], centre[1]
    x = int(round(cx - crop_w / 2.0))
    x = max(0, min(x, orig_w - crop_w))

    # Frame on the face with headroom at the top
    y = int(round(cy - crop_h * 0.38))
    y = max(0, min(y, orig_h - crop_h))

    return crop_w, crop_h, x - (x % 2), y - (y % 2), half_h


def split_filtergraph(orig_w: int, orig_h: int, out_w: int, out_h: int,
                      left_centre: Tuple[float, float, float, float],
                      right_centre: Tuple[float, float, float, float]) -> str:
    """vstack of two face-framed crops. Left-hand speaker on top, right on bottom."""
    top_w, top_h, top_x, top_y, half_h = split_geometry(orig_w, orig_h, out_w, out_h, left_centre)
    bot_w, bot_h, bot_x, bot_y, _ = split_geometry(orig_w, orig_h, out_w, out_h, right_centre)

    return (
        f"[0:v]split=2[ta][ba];"
        f"[ta]crop=w={top_w}:h={top_h}:x={top_x}:y={top_y},"
        f"scale={out_w}:{half_h}[top];"
        f"[ba]crop=w={bot_w}:h={bot_h}:x={bot_x}:y={bot_y},"
        f"scale={out_w}:{half_h}[bot];"
        f"[top][bot]vstack=inputs=2,"
        f"pad={out_w}:{out_h}:0:0,setsar=1[v]"
    )


def detect_split_scenes(video_path: str, scenes: List[Tuple[float, float]],
                        samples: Optional[int] = None) -> Dict[int, Tuple[Tuple[float, float, float, float], Tuple[float, float, float, float]]]:
    """Detect qualifying two-speaker scenes for split layout."""
    if not ENABLED:
        return {}

    cap = cv2.VideoCapture(str(video_path))
    if not cap.isOpened():
        return {}

    fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
    frame_w = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
    total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT)) or 0
    found: Dict[int, Tuple[Tuple[float, float, float, float], Tuple[float, float, float, float]]] = {}
    plan = []

    try:
        for i, (start_s, end_s) in enumerate(scenes):
            duration = end_s - start_s
            if duration < MIN_SCENE_SECONDS:
                continue

            n = samples or int(min(max(duration / 1.5, 6), 18))
            s_f = int(round(start_s * fps))
            last_f = int(round(end_s * fps)) - 1
            if total_frames:
                last_f = min(last_f, total_frames - 1)
            if last_f < s_f:
                continue

            plan.append((i, n, [int(round(f)) for f in np.linspace(s_f, last_f, n)]))

        flat = [f_idx for _i, _n, idxs in plan for f_idx in idxs]
        frames_gen = frame_sampler.read_at_path(video_path, cap, flat)
        for i, n, idxs in plan:
            sampled = []
            for _f_idx in idxs:
                try:
                    frame = next(frames_gen)
                except StopIteration:
                    break
                if frame is None or frame.mean() < 16:
                    continue
                sampled.append(detect_face_candidates(frame))

            if len(sampled) < max(4, n // 2):
                continue

            pair = analyze_scene(sampled, frame_w)
            if pair:
                found[i] = pair
    finally:
        cap.release()

    return found
