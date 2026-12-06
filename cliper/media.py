from __future__ import annotations

import asyncio
import json
import os
import re
import shutil
import sys
from pathlib import Path
from urllib.parse import urlsplit

from .captions import write_captions
from .config import Config
from .edit_layout import layout
from .ffmpeg_presets import LOUDNORM_FILTER, METADATA_SCRUB, escape_filter_value
from .models import Clip, Preferences, Transcript
from .process import run
from .storage import write_json
from .vision import center_expression


def validate_url(url: str, cfg: Config) -> str:
    if len(url) > 2048 or any(ord(c) < 32 for c in url):
        raise ValueError("Invalid video URL")
    url = url.strip()
    if not re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*://", url):
        url = "https://" + url
    elif url.startswith("http://") and any(h in url.lower() for h in ("kick.com", "twitch.tv")):
        url = "https://" + url[7:]
    parsed = urlsplit(url)
    host = (parsed.hostname or "").lower().rstrip(".")
    if (parsed.scheme != "https" or parsed.username or parsed.password or parsed.port not in (None, 443)
            or not any(host == h or host.endswith("." + h) for h in cfg.allowed_hosts)):
        raise ValueError("Send an HTTPS link from: " + ", ".join(cfg.allowed_hosts)
                         + ". For other sources, upload a video or use the local CLI.")
    return url


def dimensions(source: Path) -> dict:
    import cv2
    cap = cv2.VideoCapture(str(source))
    try:
        fps = cap.get(cv2.CAP_PROP_FPS)
        info = {"fps": fps, "width": int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)),
                "height": int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT)),
                "duration": cap.get(cv2.CAP_PROP_FRAME_COUNT) / fps if fps else 0}
        if min(info.values()) <= 0:
            raise ValueError("Could not read the video. Use a playable MP4/MOV/MKV file with audio.")
        return info
    finally:
        cap.release()


async def download(url: str, directory: Path, cfg: Config, cancelled, allow_live: bool = False, live_duration: int = 900, live_from_start: bool = False) -> Path:
    validate_url(url, cfg)
    if allow_live:
        from .remote_media import capture_livestream
        captured, _ = await capture_livestream(url, directory, cfg, cancelled, duration_seconds=live_duration, live_from_start=live_from_start)
        return captured
    # Ignore user/global yt-dlp configs and plugins; never interpolate user text into a shell.
    args = [sys.executable, "-m", "yt_dlp", "--ignore-config", "--no-plugin-dirs", "--no-playlist",
            "--playlist-items", "1",
            "--no-progress", "--no-warnings", "--socket-timeout", "45", "--retries", "3",
            "--extractor-retries", "3", "--retry-sleep", "2", "--max-filesize", f"{cfg.max_download_mb}M",
            "--match-filters", f"duration <= {cfg.max_source_minutes * 60} & !is_live",
            "--format", "bv*[height<=1080]+ba/b[height<=1080]", "--merge-output-format", "mp4",
            "--ffmpeg-location", cfg.ffmpeg(), "--write-info-json", "--no-write-playlist-metafiles",
            "--output", "source.%(ext)s", "--restrict-filenames"]
    if shutil.which("node"):
        args += ["--js-runtimes", "node"]
    elif shutil.which("deno"):
        args += ["--js-runtimes", "deno"]
    if any(h in url.lower() for h in ("youtube.com", "youtu.be")):
        args += ["--extractor-args", "youtube:player_client=android,web"]

    def bounded():
        if cancelled():
            return True
        # Bounds the total job download, including separate video/audio fragments and merged output.
        size = sum(p.stat().st_size for p in directory.glob("source*") if p.is_file())
        if size > cfg.max_download_mb * 1024**2 * 2.2:
            raise ValueError("Download exceeded the configured disk budget")
        return False

    await run(args + ["--", url], cwd=directory, timeout=2400, cancelled=bounded)
    files = [p for p in directory.glob("source.*") if p.suffix.lower() in {".mp4", ".mkv", ".webm", ".mov"}]
    if not files:
        raise ValueError("No video downloaded: source may be live, private, unavailable or over the duration limit")
    source = max(files, key=lambda p: p.stat().st_size)
    if source.stat().st_size > cfg.max_download_mb * 1024**2:
        raise ValueError("Source exceeds MAX_DOWNLOAD_MB")
    return source


async def probe(source: Path, cfg: Config, cancelled=lambda: False) -> dict:
    info = await asyncio.to_thread(dimensions, source)
    output = await run([cfg.ffmpeg(), "-hide_banner", "-nostdin", "-i", str(source),
                        "-t", "0.05", "-f", "null", "-"], timeout=60, cancelled=cancelled)
    info["audio"] = "Audio:" in output
    if not info["audio"]:
        raise ValueError("The video has no audio stream")
    if info["duration"] > cfg.max_source_minutes * 60 + 1:
        raise ValueError("Video is longer than MAX_SOURCE_MINUTES")
    return info


async def transcribe(source: Path, directory: Path, prefs: Preferences, cfg: Config, cancelled) -> Transcript:
    audio = directory / "audio.wav"
    await run([cfg.ffmpeg(), "-hide_banner", "-loglevel", "error", "-nostdin", "-y", "-i", str(source),
               "-map", "0:a:0", "-vn", "-ac", "1", "-ar", "16000", str(audio)], cancelled=cancelled)
    target = directory / "transcript.json"
    await run([sys.executable, "-m", "cliper.transcribe", str(audio), str(target),
               "--model", cfg.whisper_model, "--device", cfg.whisper_device,
               "--compute", cfg.whisper_compute, "--language", prefs.language,
               "--beam-size", str(cfg.whisper_beam_size),
               "--device-index", str(cfg.gpu_device_index),
               "--cache", str(cfg.data_dir / "models")], timeout=14400, cancelled=cancelled)
    return Transcript.model_validate_json(target.read_text(encoding="utf-8"))


def filter_graph(prefs: Preferences, face: dict, subtitle: str, force_blur=False, zoom=None, hdr=False) -> tuple[str, str]:
    face = face or {}
    w, h = prefs.width, prefs.width * 16 // 9
    mode = prefs.reframe

    # Explicit composite reframing or layout overrides square_hook / four_three_hook
    if prefs.reframe in ("split", "screencast", "screencast_top", "inset"):
        mode = prefs.reframe
    elif prefs.layout in ("split", "screencast", "screencast_top", "inset"):
        mode = prefs.layout
    elif prefs.layout == "four_three_hook":
        mode = "four_three_hook"
    elif prefs.layout == "square_hook":
        mode = "square_hook"

    geometry = layout(prefs, face, force_blur)
    if mode == "four_three_hook":
        ch = round(w * 3 / 4 / 2) * 2
        y_pad = (h - ch) // 2
        if geometry["fit"]:
            graph = (f"[0:v]scale={w}:{ch}:force_original_aspect_ratio=decrease:force_divisible_by=2,"
                     f"pad={w}:{ch}:(ow-iw)/2:(oh-ih)/2:color=black,")
        else:
            # Clean, stable center crop for 4:3 hook framing
            graph = (f"[0:v]scale={w}:{ch}:force_original_aspect_ratio=increase,crop={w}:{ch}:"
                     f"x=(iw-ow)/2:y=(ih-oh)/2,")
        graph += f"pad={w}:{h}:0:{y_pad}:color=black[framed];"
    elif mode == "square_hook":
        if geometry["fit"]:
            graph = (f"[0:v]scale={w}:{w}:force_original_aspect_ratio=decrease:force_divisible_by=2,"
                     f"pad={w}:{w}:(ow-iw)/2:(oh-ih)/2:color=black,")
        else:
            expression = center_expression(face.get("square_centers", [])) if prefs.smart_crop else "0.5"
            graph = (f"[0:v]scale={w}:{w}:force_original_aspect_ratio=increase,crop={w}:{w}:"
                     f"x='max(0,min(iw-ow,iw*({expression})-ow/2))':y=(ih-oh)/2,")
        graph += f"pad={w}:{h}:0:{(h - w) // 2}:color=black[framed];"
    elif force_blur or (mode == "auto" and not face.get("safe_crop") and not face.get("centers")):
        mode = "blur"
    if mode in ("square_hook", "four_three_hook"):
        pass
    elif mode == "split":
        orig_w = face.get("width", w)
        orig_h = face.get("height", h)
        left_c = face.get("split_left", (orig_w * 0.35, orig_h * 0.38, orig_w * 0.2, orig_w * 0.25))
        right_c = face.get("split_right", (orig_w * 0.65, orig_h * 0.38, orig_w * 0.2, orig_w * 0.25))
        from .split_layout import split_filtergraph
        graph = split_filtergraph(orig_w, orig_h, w, h, left_c, right_c).replace("[v]", "[framed];")
    elif mode in ("screencast", "screencast_top"):
        orig_w = face.get("width", w)
        orig_h = face.get("height", h)
        fc = face.get("face_centre", (orig_w * 0.5, orig_h * 0.38))
        cnt = face.get("content_box", (0, orig_w))
        fsize = face.get("face_size", None)
        from .screencast_layout import screencast_filtergraph
        face_on_top = (mode == "screencast_top")
        graph = screencast_filtergraph(orig_w, orig_h, w, h, fc, cnt, face_on_top=face_on_top, face_size=fsize).replace("[v]", "[framed];")
    elif mode == "inset":
        orig_w = face.get("width", w)
        orig_h = face.get("height", h)
        ibox = face.get("inset_box", (int(orig_w * 0.68), int(orig_h * 0.65), int(orig_w * 0.30), int(orig_h * 0.32)))
        from .camera_inset import inset_filtergraph
        graph = inset_filtergraph(orig_w, orig_h, w, h, ibox).replace("[v]", "[framed];")
    elif mode == "blur":
        graph = (f"[0:v]split=2[bg][fg];[bg]scale={w}:{h}:force_original_aspect_ratio=increase,"
                 f"crop={w}:{h},boxblur=20:2,eq=brightness=-0.13[back];"
                 f"[fg]scale={w}:{h}:force_original_aspect_ratio=decrease[front];"
                 "[back][front]overlay=(W-w)/2:(H-h)/2:shortest=1[framed];")
    else:
        expression = center_expression(face.get("centers", [])) if mode == "auto" else "0.5"
        cy_norm = face.get("face_centre_y", 0.38) if mode == "auto" else 0.5
        y_expr = f"'max(0,min(ih-oh,ih*{cy_norm:.3f}-oh*0.38))'"
        graph = (f"[0:v]scale={w}:{h}:force_original_aspect_ratio=increase,"
                 f"crop={w}:{h}:x='max(0,min(iw-ow,iw*({expression})-ow/2))':y={y_expr}[framed];")
    # Work on the source before padding/text; grading and reaction zoom never move the hook.
    filters = ["setpts=PTS-STARTPTS", "scale=w='trunc(iw*sar/2)*2':h=ih", "setsar=1"]
    if hdr:
        filters += ["zscale=t=linear:npl=100", "format=gbrpf32le", "zscale=p=bt709",
                    "tonemap=tonemap=mobius:desat=2", "zscale=t=bt709:m=bt709:r=limited", "format=yuv420p"]
    if prefs.layout == "four_three_hook" or getattr(prefs, "fast_cut", False):
        # Enhanced high-definition cinema color finish for 1080p full HD master
        filters.append("eq=contrast=1.06:brightness=0.01:saturation=1.14:gamma=1.01")
        filters.append("unsharp=5:5:0.35:5:5:0.15")
    elif prefs.color_grade != "off":
        filters.append("eq=contrast=1.025:brightness=0:saturation=1.04:gamma=1.005" if prefs.color_grade == "natural"
                       else "eq=contrast=1.045:brightness=0:saturation=1.09:gamma=1.01")
        filters.append("unsharp=3:3:0.18:3:3:0")
    if zoom and not geometry["fit"]:
        beat = zoom[0]
        duration = max(.1, beat['end'] - beat['start'])
        factor = f"1+0.045*pow(sin(PI*min(1,max(0,(t-{beat['start']:.3f})/{duration:.3f}))),2)"
        # Animate scale centered on the face to avoid lateral camera slip
        sw = face.get("width", w)
        sh = face.get("height", h)
        fc_x = face.get("face_centre_x") or face.get("center", 0.5)
        fc_y = face.get("face_centre_y", 0.38)
        cx_val = float(fc_x) if isinstance(fc_x, (int, float)) else 0.5
        cy_val = float(fc_y) if isinstance(fc_y, (int, float)) else 0.38
        filters += [f"scale=w='ceil({sw}*({factor})/2)*2':h='ceil({sh}*({factor})/2)*2':eval=frame",
                    f"crop={sw}:{sh}:x='(in_w-{sw})*{cx_val:.3f}':y='(in_h-{sh})*{cy_val:.3f}'"]
    graph = "[0:v]" + ",".join(filters) + "[graded];" + graph.replace("[0:v]", "[graded]")
    graph = graph.replace(":force_original_aspect_ratio=", ":flags=lanczos:force_original_aspect_ratio=")
    if not graph.endswith(";"):
        graph += ";"
    graph += f"[framed]setsar=1,fps={prefs.fps}"
    if prefs.captions or prefs.layout in ("square_hook", "four_three_hook") or prefs.overlay_text:
        # Subtitle filename is generated internally, and cwd avoids Windows drive/path escaping.
        fonts_dir = (Path(__file__).parent / "assets" / "fonts").resolve()
        if fonts_dir.is_dir():
            safe_fonts_dir = escape_filter_value(fonts_dir)
            fdir_arg = f":fontsdir='{safe_fonts_dir}'"
        else:
            fdir_arg = ""
        graph += f",ass=filename={subtitle}{fdir_arg}"
    graph += "[out]"
    return graph, mode


async def quality_check(path: Path, clip: Clip, prefs: Preferences, cfg: Config, cancelled) -> dict:
    info = await probe(path, cfg, cancelled)
    if (info["width"], info["height"]) != (prefs.width, prefs.width * 16 // 9):
        raise ValueError("Output did not pass the vertical resolution check")
    if abs(info["duration"] - (clip.end - clip.start)) > .65:
        raise ValueError("Output duration does not match the edit plan")
    if prefs.export_quality == "compact" and path.stat().st_size >= 49_000_000:
        raise ValueError("Output exceeds the Telegram delivery budget")
    if abs(info["fps"] - prefs.fps) > .1:
        raise ValueError("Output frame rate does not match the edit plan")
    # Inspect every frame. A sample cannot justify a 'full_decode' result.
    volume = await run([cfg.ffmpeg(), "-hide_banner", "-xerror", "-nostdin", "-i", str(path),
                        "-af", "volumedetect", "-f", "null", "-"], cancelled=cancelled, timeout=300)
    match = re.search(r"max_volume: ([\-\w.]+) dB", volume)
    if not match:
        raise ValueError("Output audio level could not be measured")
    if float(match[1]) < -55:
        raise ValueError("Output audio is effectively silent")
    from .quality import visual_report
    is_square = prefs.layout == "square_hook" and prefs.reframe not in ("split", "screencast", "screencast_top", "inset", "blur")
    visual = await asyncio.to_thread(visual_report, path, square=is_square, aspect_4_3=prefs.layout == "four_three_hook")
    if visual["black_fraction"] >= .98:
        raise ValueError("Output video content is effectively black")
    return info | {"bytes": path.stat().st_size, "full_decode": "passed", "audio_level": "passed",
                   "max_volume_db": float(match[1]), "visual": visual}


def video_encoder_args(cfg: Config, bitrate: int, fast: bool = False, high_quality: bool = False) -> list[str]:
    if cfg.video_encoder == "h264_nvenc":
        preset = "p1" if fast else "p6"
        tune = "ll" if fast else "hq"
        cq = "16" if high_quality else "19"
        return ["-c:v", "h264_nvenc", "-gpu", str(cfg.gpu_device_index), "-preset", preset, "-tune", tune,
                "-rc", "vbr", "-cq", cq, "-b:v", f"{bitrate}k", *([] if fast else
                ["-rc-lookahead", "24", "-spatial-aq", "1", "-temporal-aq", "1", "-aq-strength", "8", "-bf", "3"])]
    if cfg.video_encoder == "libx264":
        threads = "0" if fast else "4"
        preset = "ultrafast" if fast else "slow" if high_quality else "medium"
        crf = "17" if high_quality else "19"
        return ["-c:v", "libx264", "-threads", threads, "-preset", preset, "-crf", crf]
    raise ValueError("Unknown VIDEO_ENCODER; choose h264_nvenc or libx264")


async def render(source: Path, directory: Path, transcript: Transcript, clip: Clip,
                 prefs: Preferences, cfg: Config, cancelled) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    from .display_text import prepare
    from .speed_edit import plan
    transcript, clip, text_report = await prepare(transcript, clip, prefs, cfg, directory, cancelled)
    edit_plan = await plan(source, directory, clip, prefs, cfg, cancelled)
    source_info = await asyncio.to_thread(dimensions, source)
    color_info = await run([cfg.ffmpeg(), "-hide_banner", "-nostdin", "-ss", str(clip.start), "-i", str(source),
                            "-t", "0.01", "-f", "null", "-"], timeout=60, cancelled=cancelled)
    hdr = any(tag in color_info for tag in ("smpte2084", "arib-std-b67"))
    face_path = directory / f"clip_{clip.id:02}.vision.json"
    needs_vision = (
        prefs.reframe in ("auto", "split", "screencast", "screencast_top", "inset")
        or prefs.layout in ("split", "screencast", "screencast_top", "inset")
        or (prefs.smart_crop and not getattr(prefs, "fast_cut", False))
    )
    if needs_vision:
        await run([sys.executable, "-m", "cliper.vision", str(source), str(clip.start), str(clip.end),
                   "--model", str(cfg.face_model_path.resolve()), str(face_path)], cancelled=cancelled, timeout=300)
        face = json.loads(face_path.read_text(encoding="utf-8"))
    else:
        face = {}
    face = source_info | face
    if prefs.editorial_profile == "ishowspeed" and clip.moment_type in {"challenge", "football"}:
        face["square_mode"] = "fit"
    length = clip.end - clip.start
    from .music import choose, resolve_track, resolve_category_folder
    track_note = directory / f"clip_{clip.id:02}.music.json"
    track = None
    if prefs.music:
        req_track = getattr(prefs, "music_track", None)
        req_folder = getattr(prefs, "music_folder", None) or getattr(prefs, "music_override", None)
        target_category = req_folder or clip.music_category

        if track_note.exists():
            try:
                saved = json.loads(track_note.read_text("utf-8"))
                candidate = Path(saved["path"]) if saved.get("path") else None
                if candidate and candidate.is_file():
                    if req_track:
                        if candidate.name.lower() == Path(req_track).name.lower():
                            track = candidate
                    elif req_folder:
                        if saved.get("category") == req_folder:
                            track = candidate
                    elif saved.get("category") == clip.music_category:
                        track = candidate
            except Exception:
                pass

        if track is None:
            if req_track:
                track = resolve_track(cfg.music_dir, req_track)
            if track is None and req_folder:
                track = choose(cfg.music_dir, req_folder)
            if track is None:
                track = choose(cfg.music_dir, target_category)

        write_json(track_note, {"category": target_category, "path": str(track) if track else None,
                                "gain": prefs.music_gain, "status": "selected" if track else "category folder is empty"})
    # Limit peak video bitrate with ample mux/audio headroom for Telegram's cloud API.
    is_hq = prefs.layout == "four_three_hook" or getattr(prefs, "fast_cut", False) or prefs.export_quality == "high"
    target_max = 20000 if is_hq else 16000
    bitrate = (min(6500, int((43_000_000 * 8 / length) / 1000) - 192) if prefs.export_quality == "compact"
               else max(2400, round((target_max if prefs.fps == 60 else target_max * 0.7) * (prefs.width / 1080) ** 2)))
    target = (directory / f"clip_{clip.id:02}.mp4").resolve()
    partial = (directory / f"clip_{clip.id:02}.partial.mp4").resolve()
    fallback_fit = False
    for attempt in range(2):
        geometry = layout(prefs, face, fallback_fit)
        ass = write_captions(directory, transcript, clip, prefs, geometry)
        graph, mode = filter_graph(prefs, face, ass.name, force_blur=fallback_fit, zoom=edit_plan["zoom"], hdr=hdr)
        audio_map = ["-map", "0:a:0", "-af", LOUDNORM_FILTER if getattr(prefs, "loudnorm", True) else "loudnorm=I=-16:TP=-1.5:LRA=11"]
        audio_inputs = []
        if track or edit_plan["effects"]:
            from .speed_edit import audio_graph
            audio_filters, audio_inputs = audio_graph(track, edit_plan, length, prefs)
            graph += audio_filters
            audio_map = ["-map", "[aout]"]
        filter_threads = str(min(8, max(2, os.cpu_count() or 4)))
        await run([cfg.ffmpeg(), "-hide_banner", "-loglevel", "error", "-nostdin", "-y",
                   "-ss", f"{clip.start:.3f}", "-i", str(source),
                   *audio_inputs, "-t", f"{length:.3f}",
                   "-filter_complex_threads", filter_threads, "-filter_complex", graph,
                   "-map", "[out]", *audio_map,
                   *video_encoder_args(cfg, bitrate, high_quality=is_hq),
                   "-maxrate", f"{bitrate}k", "-bufsize", f"{bitrate * 2}k",
                   "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "320k" if is_hq else "192k", "-ar", "48000",
                   "-movflags", "+faststart", *METADATA_SCRUB, str(partial)],
                  cwd=directory, cancelled=cancelled, timeout=3600)
        try:
            qa = await quality_check(partial, clip, prefs, cfg, cancelled)
        except ValueError as exc:
            if attempt:
                raise
            if "delivery budget" in str(exc):
                bitrate = int(bitrate * .8)
            elif "effectively black" in str(exc):
                fallback_fit = True
            else:
                raise
            continue
        partial.replace(target)
        if getattr(prefs, "hook_banner", False):
            h_text = getattr(prefs, "hook_banner_text", "") or clip.hook_text or clip.title
            if h_text:
                from .hooks import add_hook_to_video
                hooked_tmp = target.with_suffix(".hooked.mp4")
                h_style = getattr(prefs, "hook_banner_style", "pill")
                h_pos = getattr(prefs, "hook_banner_position", "top")
                if add_hook_to_video(str(target), h_text, str(hooked_tmp), position=h_pos, style=h_style):
                    hooked_tmp.replace(target)
        from .quality import save_cover
        await asyncio.to_thread(save_cover, target, target.with_suffix(".cover.jpg"), qa["visual"]["suggested_cover_seconds"])
        write_json(directory / f"clip_{clip.id:02}.json", {
            "clip": clip.model_dump(), "preferences": prefs.model_dump(), "render": {"layout": mode, "captions": prefs.captions,
                                                 "style": prefs.style, "encoder": cfg.video_encoder,
                                                 "geometry": geometry, "fps": prefs.fps, "source_fps": source_info["fps"],
                                                 "color_grade": prefs.color_grade, "hdr_tonemapped": hdr,
                                                 "export_quality": prefs.export_quality,
                                                 "preserve_wide_groups": prefs.preserve_wide_groups}, "quality": qa,
            "music": {"category": clip.music_category, "file": str(track) if track else None, "gain": prefs.music_gain,
                      "normalized": bool(track and prefs.music_normalize),
                      "ducking": bool(track and prefs.music_ducking), "fades": bool(track)},
            "speed_edit": edit_plan, "display_text": text_report, "vision": face, "review_note": "Automated technical QA; editorial and face visibility review advised."})
        return target
    raise ValueError("Could not produce a valid export")


async def telegram_copy(source: Path, cfg: Config, cancelled=lambda: False) -> Path:
    """Preserve the master; compress only delivery when Telegram's cloud limit requires it."""
    if source.stat().st_size < 49_000_000:
        return source
    info = await asyncio.to_thread(dimensions, source)
    folder = source.parent / "delivery"
    folder.mkdir(exist_ok=True)
    target = folder / source.name
    partial = target.with_suffix(".partial.mp4")
    if target.is_file() and target.stat().st_mtime_ns >= source.stat().st_mtime_ns and target.stat().st_size < 49_000_000:
        return target
    bitrate = min(6500, int(42_000_000 * 8 / info["duration"] / 1000) - 192)
    for _attempt in range(2):
        await run([cfg.ffmpeg(), "-hide_banner", "-loglevel", "error", "-nostdin", "-y", "-i", str(source),
                   "-map", "0:v:0", "-map", "0:a:0", *video_encoder_args(cfg, bitrate),
                   "-maxrate", f"{bitrate}k", "-bufsize", f"{bitrate * 2}k", "-pix_fmt", "yuv420p",
                   "-c:a", "aac", "-b:a", "128k", "-movflags", "+faststart", str(partial)], cancelled=cancelled, timeout=3600)
        await run([cfg.ffmpeg(), "-hide_banner", "-loglevel", "error", "-xerror", "-i", str(partial),
                   "-f", "null", "-"], cancelled=cancelled, timeout=300)
        if partial.stat().st_size < 49_000_000:
            partial.replace(target)
            return target
        bitrate = int(bitrate * .8)
    partial.unlink(missing_ok=True)
    raise ValueError("Telegram copy exceeds its upload limit; download the full-quality master in Studio")
