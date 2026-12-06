"""Conservative face-aware reframing. This is not active-speaker diarization."""
from __future__ import annotations

import argparse
from itertools import pairwise
from pathlib import Path

from .storage import write_json


def smooth_center(previous, observed, missing, cut=False):
    if cut:
        return observed if observed is not None else .5
    if observed is None:
        if missing <= 4:
            return previous
        # Smoothly decay towards 0.5 without sudden jerk
        decay = min(1.0, (missing - 4) * 0.1)
        target = previous * (1.0 - decay) + 0.5 * decay
    else:
        target = observed
    delta = target - previous
    return previous if abs(delta) < .025 else previous + max(-.045, min(.045, delta * .4))


def inspect(source: Path, start: float, end: float, model: Path | None = None) -> dict:
    import os
    if os.environ.get("CLIPER_MOCK_VISION") == "1" or str(model).lower() == "mock":
        from .mock_vision import generate_mock_face_data
        pattern = os.environ.get("CLIPER_MOCK_VISION_PATTERN", "single")
        return generate_mock_face_data(start, end, pattern=pattern)

    import cv2
    import numpy as np

    cap = cv2.VideoCapture(str(source))
    detector = None
    if hasattr(cv2, "CascadeClassifier") and hasattr(cv2, "data") and hasattr(cv2.data, "haarcascades"):
        try:
            cascade_xml = cv2.data.haarcascades + "haarcascade_frontalface_default.xml"
            if os.path.isfile(cascade_xml):
                detector = cv2.CascadeClassifier(cascade_xml)
        except Exception:
            detector = None

    neural, detector_name = None, "haar_fallback" if detector is not None else "center_fallback"
    detector_warning = "YuNet model missing; run python -m cliper.face_model" if detector is not None else "Face detector unavailable"
    
    # Auto-resolve default YuNet model if not passed
    if model is None or not model.is_file():
        from .config import Config
        cfg = Config()
        if cfg.face_model_path.is_file():
            model = cfg.face_model_path

    if model and model.is_file() and hasattr(cv2, "FaceDetectorYN"):
        try:
            neural = cv2.FaceDetectorYN.create(str(model), "", (640, 360), score_threshold=.85, nms_threshold=.3)
            detector_name, detector_warning = "yunet_2023mar", None
        except Exception:
            detector_warning = "YuNet model could not be loaded; fallback used."
    width, height = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)), int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    samples, scenes, previous = [], [], None
    square_centers, wide_groups = [], 0
    all_face_boxes: list[list[float]] = []
    all_x_centers: list[float] = []
    all_y_centers: list[float] = []
    two_speaker_samples: list[tuple[list[float], list[float]]] = []
    corner_insets: list[list[float]] = []
    if width <= 0 or height <= 0 or end <= start:
        cap.release()
        raise ValueError("Face analysis requires a readable video and valid interval")
    fps = cap.get(cv2.CAP_PROP_FPS) or 30
    step_frames = max(1, round(fps * .5))
    missing, last_center = 0, .5
    cap.set(cv2.CAP_PROP_POS_MSEC, start * 1000)
    try:
        t = start
        while t < end:
            ok, frame = cap.read()
            if not ok:
                break
            scale_width = min(640, width)
            small = cv2.resize(frame, (scale_width, max(1, round(height * scale_width / width))))
            gray = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)
            if neural is not None:
                neural.setInputSize((small.shape[1], small.shape[0]))
                _, found = neural.detect(small)
                faces = [row[:4] for row in found] if found is not None else []
            elif detector is not None:
                faces = detector.detectMultiScale(gray, 1.1, 5, minSize=(24, 24))
            else:
                faces = []
            faces = [face for face in faces if face[2] * face[3] >= small.shape[0] * small.shape[1] * .0015]

            # Scale detected faces to original frame coordinates for composite layout telemetry
            scale_x = width / float(small.shape[1])
            scale_y = height / float(small.shape[0])
            frame_boxes = []
            for face in faces:
                fx, fy, fw, fh = face
                orig_box = [round(fx * scale_x, 1), round(fy * scale_y, 1),
                            round(fw * scale_x, 1), round(fh * scale_y, 1)]
                frame_boxes.append(orig_box)
                all_face_boxes.append(orig_box)
                all_x_centers.append((orig_box[0] + orig_box[2] / 2.0) / width)
                all_y_centers.append((orig_box[1] + orig_box[3] / 2.0) / height)

            if len(frame_boxes) >= 2:
                sorted_boxes = sorted(frame_boxes, key=lambda b: b[0])
                two_speaker_samples.append((sorted_boxes[0], sorted_boxes[-1]))

            for ob in frame_boxes:
                cx_n = (ob[0] + ob[2] / 2.0) / width
                cy_n = (ob[1] + ob[3] / 2.0) / height
                if ob[3] <= height * 0.40 and (abs(cx_n - 0.5) >= 0.18 or abs(cy_n - 0.5) >= 0.18):
                    corner_insets.append(ob)

            hist = cv2.calcHist([gray], [0], None, [32], [0, 256])
            cv2.normalize(hist, hist)
            if previous is not None and cv2.compareHist(previous, hist, cv2.HISTCMP_BHATTACHARYYA) > .55:
                scenes.append(round(t - start, 2))
            previous = hist
            center, fits = .5, False
            if len(faces) == 1:
                x, y, w, h = faces[0]
                center = float((x + w / 2) / small.shape[1])
                crop_width = small.shape[0] * 9 / 16
                left = max(0, min(small.shape[1] - crop_width, center * small.shape[1] - crop_width / 2))
                # Include a margin around the whole face, including when near a frame edge.
                fits = bool(x >= left + 5 and x + w <= left + crop_width - 5)
            samples.append({"time": round(t - start, 2), "faces": len(faces), "center": center, "fits": fits})
            square_center = None
            if len(faces):
                left_face = min(x for x, y, w, h in faces)
                right_face = max(x + w for x, y, w, h in faces)
                square_center = float((left_face + right_face) / (2 * small.shape[1]))
                if right_face - left_face + 30 > small.shape[0]:
                    wide_groups += 1
            # Reset at scene cuts rather than panning between unrelated shots.
            missing = missing + 1 if not len(faces) else 0
            cut = round(t - start, 2) in scenes
            square_center = smooth_center(last_center, square_center, missing, cut)
            if cut and square_centers:
                square_centers.append([round(t - start - .01, 3), last_center])
            square_centers.append([round(t - start, 2), round(square_center, 4)])
            last_center = square_center
            for _ in range(step_frames - 1):
                if not cap.grab():
                    break
            t += step_frames / fps
    finally:
        cap.release()
    coverage = sum(x["fits"] for x in samples) / max(1, len(samples))
    # Multiple faces/slides/no reliable detection => preserve the complete frame with blur.
    safe = bool(samples) and coverage >= .8 and all(s["faces"] <= 1 for s in samples)
    centers = []
    for index in range(0, len(samples), 3):
        group = samples[index:index + 3]
        good = [x["center"] for x in group if x["fits"]]
        center = float(np.median(good)) if good else (centers[-1][1] if centers else .5)
        if centers:
            center = .65 * center + .35 * centers[-1][1]
        centers.append([group[0]["time"], round(center, 4)])
    good_x = [x["center"] for x in samples if x["fits"]]
    if good_x:
        overall_x = round(float(np.median(good_x)), 4)
    elif all_x_centers:
        overall_x = round(float(np.median(all_x_centers)), 4)
    else:
        overall_x = 0.5

    if all_y_centers:
        overall_y = round(float(np.median(all_y_centers)), 4)
    else:
        overall_y = 0.38

    median_fw = float(np.median([b[2] for b in all_face_boxes])) if all_face_boxes else width * 0.15
    median_fh = float(np.median([b[3] for b in all_face_boxes])) if all_face_boxes else height * 0.20
    face_centre = [round(overall_x * width, 1), round(overall_y * height, 1)]
    face_size = [round(median_fw, 1), round(median_fh, 1)]

    # Screencast content box: content columns beside presenter
    p_left = max(0.0, face_centre[0] - median_fw * 1.5)
    p_right = min(float(width), face_centre[0] + median_fw * 1.5)
    from .screencast_layout import content_side
    cnt = content_side(width, p_left, p_right)
    content_box = [int(cnt[0]), int(cnt[1])] if cnt else [0, width]

    # Two-speaker split layout: left and right speakers
    if two_speaker_samples:
        lb = [p[0] for p in two_speaker_samples]
        rb = [p[1] for p in two_speaker_samples]
        split_left = [
            round(float(np.median([b[0] + b[2] / 2.0 for b in lb])), 1),
            round(float(np.median([b[1] + b[3] / 2.0 for b in lb])), 1),
            round(float(np.median([b[2] for b in lb])), 1),
            round(float(np.median([b[3] for b in lb])), 1),
        ]
        split_right = [
            round(float(np.median([b[0] + b[2] / 2.0 for b in rb])), 1),
            round(float(np.median([b[1] + b[3] / 2.0 for b in rb])), 1),
            round(float(np.median([b[2] for b in rb])), 1),
            round(float(np.median([b[3] for b in rb])), 1),
        ]
    else:
        split_left = [round(width * 0.32, 1), round(height * 0.38, 1), round(width * 0.20, 1), round(height * 0.25, 1)]
        split_right = [round(width * 0.68, 1), round(height * 0.38, 1), round(width * 0.20, 1), round(height * 0.25, 1)]

    # Corner webcam inset box
    if corner_insets:
        from .camera_inset import inset_box as calc_inset_box
        med_box = [float(np.median([b[i] for b in corner_insets])) for i in range(4)]
        inset_box = list(calc_inset_box(med_box, width, height, face=True))
    else:
        inset_box = [int(width * 0.68), int(height * 0.65), int(width * 0.30), int(height * 0.32)]

    return {"safe_crop": safe, "face_coverage": round(coverage, 3), "centers": centers,
            "detector": detector_name, "sample_step": step_frames / fps, "tracking": "dead-zone, dropout hold, velocity limit, scene reset",
            "detector_warning": detector_warning,
            "square_centers": square_centers, "square_mode": "fit" if wide_groups else "track",
            "wide_face_group_samples": wide_groups,
            "face_centre_x": overall_x,
            "face_centre_y": overall_y,
            "face_centre": face_centre,
            "face_size": face_size,
            "content_box": content_box,
            "split_left": split_left,
            "split_right": split_right,
            "inset_box": inset_box,
            "scene_changes": scenes, "sample_count": len(samples), "width": width, "height": height}


def center_expression(points: list[list[float]]) -> str:
    if not points:
        return "0.5"
    spans = list(pairwise(points))
    def branch(left, right):
        if right - left == 1:
            (t0, x0), (t1, x1) = spans[left]
            dt = max(.01, t1 - t0)
            return f"({x0:.4f}+({x1 - x0:.4f})*min(1,max(0,(t-{t0:.2f})/{dt:.2f})))"
        middle = (left + right) // 2
        return f"if(lt(t,{spans[middle][0][0]:.2f}),{branch(left, middle)},{branch(middle, right)})"
    # Balanced decisions keep FFmpeg expression parser depth logarithmic. A linear
    # chain fails on ordinary 45–60 second face tracks in newer FFmpeg builds.
    last = f"{points[-1][1]:.4f}"
    return f"if(lt(t,{points[-1][0]:.2f}),{branch(0, len(spans))},{last})" if spans else last


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("source", type=Path)
    parser.add_argument("start", type=float)
    parser.add_argument("end", type=float)
    parser.add_argument("output", type=Path)
    parser.add_argument("--model", type=str, default=None)
    parser.add_argument("--mock", action="store_true", help="Use mock face detection")
    args = parser.parse_args()
    model = Path(args.model) if args.model and args.model != "mock" else "mock" if args.mock or args.model == "mock" else None
    write_json(args.output, inspect(args.source, args.start, args.end, model))


if __name__ == "__main__":
    main()
