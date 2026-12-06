"""Audio-first source acquisition and exact selected-range video downloads."""
from __future__ import annotations

import json
import math
import shutil
import sys
import wave
from pathlib import Path

from .config import Config
from .media import probe, validate_url, video_encoder_args
from .process import run
from .storage import write_json


def arguments(url: str, cfg: Config, stem: str, filter_duration: bool = True, allow_live: bool = False) -> list[str]:
    validate_url(url, cfg)
    args = [sys.executable, "-m", "yt_dlp", "--no-update", "--ignore-config", "--no-plugin-dirs", "--no-playlist",
            "--playlist-items", "1", "--no-progress", "--socket-timeout", "45", "--retries", "3",
            "--extractor-retries", "3", "--retry-sleep", "2"]
    if filter_duration:
        cond = f"duration <= {cfg.max_source_minutes * 60}"
        if not allow_live:
            cond += " & !is_live"
        args += ["--match-filters", cond]
    args += ["--ffmpeg-location", cfg.ffmpeg(),
             "--write-info-json", "--no-write-playlist-metafiles", "--restrict-filenames",
             "--output", stem + ".%(ext)s"]
    for runtime in ("node", "deno"):
        if shutil.which(runtime):
            args += ["--js-runtimes", runtime]
            break
    if any(h in url.lower() for h in ("youtube.com", "youtu.be")):
        if cfg.ytdl_player_client:
            args += ["--extractor-args", f"youtube:player_client={cfg.ytdl_player_client}"]
    if cfg.ytdl_cookies_file and Path(cfg.ytdl_cookies_file).is_file():
        args += ["--cookies", cfg.ytdl_cookies_file]
    elif cfg.ytdl_cookies_browser:
        args += ["--cookies-from-browser", cfg.ytdl_cookies_browser]
    return args


async def execute(args, directory, cfg, cancelled, timeout: int = 600):
    directory.mkdir(parents=True, exist_ok=True)

    def bounded():
        if cancelled():
            return True
        cfg.check_disk()
        if sum(p.stat().st_size for p in directory.iterdir() if p.is_file()) > cfg.max_download_mb * 1024**2 * 2.2:
            raise ValueError("Download exceeded the disk budget")
        return False

    try:
        await run(args, cwd=directory, timeout=timeout, cancelled=bounded)
    except Exception as exc:
        msg = str(exc).lower()
        is_yt = any(h in str(args).lower() for h in ("youtube", "youtu.be"))
        is_bot_or_429 = any(term in msg for term in (
            "sign in to confirm you’re not a bot",
            "sign in to confirm you're not a bot",
            "http error 429",
            "too many requests"
        ))
        has_client = any("player_client" in str(a) for a in args)
        if is_yt and is_bot_or_429 and not has_client:
            fallback_args = []
            for a in args:
                if a == "--":
                    fallback_args.extend(["--extractor-args", "youtube:player_client=android", "--"])
                else:
                    fallback_args.append(a)
            if "--" not in args:
                fallback_args.extend(["--extractor-args", "youtube:player_client=android"])
            await run(fallback_args, cwd=directory, timeout=timeout, cancelled=bounded)
        else:
            raise


async def audio(url: str, directory: Path, cfg: Config, cancelled) -> tuple[Path, dict]:
    args = arguments(url, cfg, "audio-source") + ["--max-filesize", f"{cfg.max_download_mb}M",
                                                "--format", "bestaudio", "--", url]
    await execute(args, directory, cfg, cancelled)
    info_path = directory / "audio-source.info.json"
    if not info_path.is_file():
        raise ValueError("Source metadata unavailable; audio download was not completed")
    info = json.loads(info_path.read_text("utf-8"))
    duration = float(info.get("duration") or 0)
    if not math.isfinite(duration) or not 0 < duration <= cfg.max_source_minutes * 60 or info.get("is_live"):
        raise ValueError("Source duration is missing, live, or exceeds the configured limit")
    files = [p for p in directory.glob("audio-source.*") if p.suffix in {".m4a", ".webm", ".mp3", ".opus", ".ogg", ".aac", ".wav", ".flac", ".mp4", ".mkv"}]
    if len(files) != 1:
        raise ValueError("No unambiguous audio source was downloaded")
    return files[0].resolve(), {"duration": duration, "audio": True, "title": info.get("title", "Video")}


async def metadata(url: str, directory: Path, cfg: Config, cancelled, prefs=None) -> dict:
    """Read extractor metadata without downloading video or audio streams."""
    (directory / "source.info.json").unlink(missing_ok=True)
    try:
        await execute(arguments(url, cfg, "source", filter_duration=False, allow_live=True) + ["--skip-download", "--", url], directory, cfg, cancelled)
    except Exception as exc:
        msg = str(exc).lower()
        if "not currently live" in msg:
            raise ValueError("The channel is not currently live. Send a link when the streamer is live, or provide a link to a saved VOD or clip.")
        if "offline" in msg or "is not available" in msg:
            raise ValueError("This stream or video is currently offline or unavailable.")
        raise
    path = directory / "source.info.json"
    if not path.is_file():
        raise ValueError("Video metadata is unavailable. Send a public, saved VOD, live stream or clip URL.")
    info = json.loads(path.read_text("utf-8"))
    
    is_live = bool(info.get("is_live") or info.get("live_status") == "is_live" or (isinstance(info.get("live_status"), str) and "live" in info.get("live_status").lower() and info.get("live_status") != "not_live"))
    if info.get("live_status") == "is_upcoming":
        raise ValueError("Source stream is upcoming / scheduled and has not started broadcasting yet.")

    duration = float(info.get("duration") or 0)
    elapsed_seconds = None
    stream_epoch = info.get("release_timestamp") or info.get("timestamp")
    if stream_epoch and isinstance(stream_epoch, (int, float)) and stream_epoch > 0:
        import time
        elapsed_seconds = max(0.0, time.time() - float(stream_epoch))

    live_mode = getattr(prefs, "live_mode", "past")
    if is_live:
        is_twitch_or_kick = any(domain in url.lower() for domain in ("kick.com", "twitch.tv"))
        if is_twitch_or_kick and live_mode == "past":
            past_mins = getattr(prefs, "live_past_minutes", 30) if prefs else 30
            duration = min(float(past_mins * 60), 180.0)
        elif live_mode == "past":
            past_mins = getattr(prefs, "live_past_minutes", 30) if prefs else 30
            target_secs = float(past_mins * 60)
            duration = min(target_secs, elapsed_seconds) if elapsed_seconds and elapsed_seconds > 60 else target_secs
        else:
            capture_mins = getattr(prefs, "live_capture_minutes", 15) if prefs else 15
            duration = float(capture_mins * 60)
    elif not math.isfinite(duration) or duration <= 0:
        raise ValueError("Source video duration is missing or unavailable.")
    elif duration > cfg.max_source_minutes * 60:
        raise ValueError(f"Source duration ({round(duration / 60, 1)}m) exceeds MAX_SOURCE_MINUTES ({cfg.max_source_minutes}m). Set MAX_SOURCE_MINUTES={math.ceil(duration / 60)} in your .env to process this video.")

    return {
        "duration": duration,
        "title": info.get("title", "Live Stream" if is_live else "Video"),
        "id": info.get("id"),
        "audio": True,
        "is_live": is_live,
        "live_mode": live_mode,
        "elapsed_seconds": elapsed_seconds,
        "extractor": info.get("extractor_key", info.get("extractor", "unknown")),
        "chapters": info.get("chapters") or [],
        "heatmap": info.get("heatmap") or [],
        "language": info.get("language") or "auto",
        "subtitles": list((info.get("subtitles") or {}).keys()),
        "automatic_captions": list((info.get("automatic_captions") or {}).keys())
    }


async def capture_livestream(
    url: str,
    directory: Path,
    cfg: Config,
    cancelled,
    duration_seconds: int = 900,
    live_from_start: bool = False,
    live_mode: str = "past",
    elapsed_seconds: float | None = None,
    progress=None
) -> tuple[Path, dict]:
    """Capture an ongoing live stream segment into a local playable MP4.
    
    Supports DVR catch-up mode (downloading past broadcasted minutes/hours)
    as well as real-time live-edge recording.
    """
    directory.mkdir(parents=True, exist_ok=True)
    out_stem = str((directory / "live_capture").resolve())
    for old in directory.glob("live_capture*"):
        old.unlink(missing_ok=True)

    is_twitch_or_kick = any(domain in url.lower() for domain in ("kick.com", "twitch.tv"))
    if is_twitch_or_kick and live_mode == "past" and duration_seconds > 180:
        if progress:
            try:
                await progress("⚠️ Kick/Twitch live manifests keep ~30s of rolling buffer (no past DVR). Capping capture to recent 3m to avoid real-time recording. Use saved VOD for past hours.")
            except Exception:
                pass
        duration_seconds = 180

    ffmpeg_downloader_args: list[str] = []

    if live_mode == "past":
        if live_from_start:
            # Capture from the beginning of the stream DVR buffer
            ffmpeg_downloader_args = [f"ffmpeg_i:-live_start_index 0 -t {int(duration_seconds)}"]
        else:
            # Capture past broadcast window ending at current time
            if elapsed_seconds and elapsed_seconds < duration_seconds:
                eff_dur = max(30, int(elapsed_seconds))
                ffmpeg_downloader_args = [f"ffmpeg_i:-live_start_index 0 -t {eff_dur}"]
            else:
                ffmpeg_downloader_args = [f"ffmpeg_i:-sseof -{int(duration_seconds)} -t {int(duration_seconds)}"]
    else:
        # Record from live edge (from now into future)
        ffmpeg_downloader_args = [f"ffmpeg:-t {int(duration_seconds)}"]

    args = [
        sys.executable, "-m", "yt_dlp",
        "--ignore-config", "--no-plugin-dirs", "--no-playlist",
        "--playlist-items", "1", "--no-progress", "--no-warnings",
        "--socket-timeout", "45", "--retries", "5", "--retry-sleep", "2",
        "--format", "bv*[height<=1080]+ba/b[height<=1080]/best",
        "--merge-output-format", "mp4",
        "--ffmpeg-location", cfg.ffmpeg(),
        "--downloader", "all:ffmpeg",
        "--downloader-args", *ffmpeg_downloader_args,
        "--output", out_stem + ".%(ext)s",
        "--force-overwrites",
        "--restrict-filenames",
        "--no-live-from-start"
    ]

    for runtime in ("node", "deno"):
        if shutil.which(runtime):
            args += ["--js-runtimes", runtime]
            break

    if any(h in url.lower() for h in ("youtube.com", "youtu.be")):
        args += ["--extractor-args", "youtube:player_client=android"]

    def bounded():
        if cancelled():
            return True
        cfg.check_disk()
        size = sum(p.stat().st_size for p in directory.glob("live_capture*") if p.is_file())
        if size > cfg.max_download_mb * 1024**2 * 2.2:
            raise ValueError("Live stream capture exceeded the configured disk budget")
        return False

    timeout = max(1800, int(duration_seconds) + 300)
    try:
        await run(args + ["--", url], cwd=directory, timeout=timeout, cancelled=bounded)
    except Exception:
        # Check if partial recording was captured before cancel/stream end
        pass

    candidates = [p for p in directory.glob("live_capture.*") if p.suffix.lower() in {".mp4", ".mkv", ".webm", ".mov", ".ts"} and "zero" not in p.name]
    if not candidates:
        raise ValueError("Failed to capture live stream: stream may be offline, restricted, or unavailable.")

    captured = max(candidates, key=lambda p: p.stat().st_size)
    if captured.stat().st_size < 100 * 1024:
        raise ValueError("Captured live stream segment is too small or incomplete.")

    final_mp4 = (directory / "live_capture.mp4").resolve()
    temp_remux = (directory / "live_capture_zero.mp4").resolve()
    # Ensure starting timestamp is normalized to zero for accurate clipping and sync
    await run([cfg.ffmpeg(), "-v", "error", "-nostdin", "-y", "-i", str(captured.resolve()),
               "-c", "copy", "-avoid_negative_ts", "make_zero", str(temp_remux)], cancelled=cancelled)
    if temp_remux.exists():
        if captured.resolve() != final_mp4 and captured.exists():
            captured.unlink(missing_ok=True)
        if final_mp4.exists():
            final_mp4.unlink(missing_ok=True)
        temp_remux.rename(final_mp4)
        captured = final_mp4

    info = await probe(captured, cfg, cancelled)
    info["is_live"] = True
    info["title"] = info.get("title") or "Live Stream"
    return captured.resolve(), info


async def captions(url, directory, info, language, cfg, cancelled):
    """Fetch one advertised text track, not media, with a bounded response on disk."""
    manual = info.get("subtitles", [])
    automatic = info.get("automatic_captions", [])
    wanted = language if language != "auto" else info.get("language")
    candidates = [wanted, (wanted or "").split("-")[0], "en", "en-orig"]
    available = manual + automatic
    chosen = next((x for x in candidates if x and x in available), None)
    if chosen is None and language == "auto":
        chosen = next((x for x in available if x != "live_chat"), None)
    if chosen is None:
        return None
    directory.mkdir(parents=True, exist_ok=True)
    for path in directory.glob("captions.*.vtt"):
        path.unlink()
    args = arguments(url, cfg, "captions", filter_duration=False) + ["--skip-download", "--sub-format", "vtt",
        "--sub-langs", re_escape(chosen), "--write-subs" if chosen in manual else "--write-auto-subs", "--", url]
    await execute(args, directory, cfg, cancelled, timeout=180)
    paths = list(directory.glob("captions.*.vtt"))
    if len(paths) != 1 or paths[0].stat().st_size > 10 * 1024**2:
        return None
    return paths[0], chosen


def re_escape(value):
    import re
    return re.escape(value)


async def audio_window(url, directory, start, end, cfg, cancelled):
    """Accurately decode only this interval's audio; never save a whole VOD video."""
    if not all(math.isfinite(x) for x in (start, end)) or not 0 <= start < end <= cfg.max_source_minutes * 60:
        raise ValueError("Invalid scan interval")
    directory.mkdir(parents=True, exist_ok=True)
    marker, target = directory / "audio-range.json", directory / "scan.wav"
    expected = {"version": 1, "url": url, "start": start, "end": end}
    def valid():
        try:
            with wave.open(str(target)) as wav:
                return abs(wav.getnframes() / wav.getframerate() - (end - start)) <= .75
        except (OSError, EOFError, wave.Error):
            return False
    if marker.exists() and json.loads(marker.read_text("utf-8")) == expected and valid():
        return target.resolve()
    acquired = directory / "scan-input.m4a"
    acquired.unlink(missing_ok=True)
    args = arguments(url, cfg, "scan-input.m4a")
    # A fixed filename is intentional: the downloader output is explicitly an audio-only MP4 container.
    args[args.index("--output") + 1] = acquired.name
    args += ["--format", "bestaudio/b[height<=360]/worst", "--fixup", "never", "--force-overwrites",
             "--downloader", "ffmpeg", "--download-sections", f"*{start:.3f}-{end:.3f}",
             "--downloader-args", "ffmpeg_o:-vn -c:a aac -b:a 64k -ac 1 -ar 16000 -f ipod", "--", url]
    await execute(args, directory, cfg, cancelled, timeout=max(600, int(end - start) * 3))
    await run([cfg.ffmpeg(), "-v", "error", "-nostdin", "-y", "-i", str(acquired), "-map", "0:a:0",
               "-vn", "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", str(target)], cancelled=cancelled)
    if not valid():
        raise ValueError("Audio scan duration does not match its requested interval; refusing misaligned timestamps")
    write_json(marker, expected)
    acquired.unlink(missing_ok=True)
    return target.resolve()


async def section(url: str, directory: Path, start: float, end: float, cfg: Config, cancelled) -> Path:
    if not all(math.isfinite(x) for x in (start, end)) or not 0 <= start < end <= cfg.max_source_minutes * 60:
        raise ValueError("Invalid video range")
    marker = directory / "range.json"
    expected = {"url": url, "start": start, "end": end}
    if marker.exists() and json.loads(marker.read_text("utf-8")) == expected:
        cached = directory / "range.mp4"
        if cached.exists() and abs((await probe(cached, cfg, cancelled))["duration"] - (end - start)) <= .65:
            return cached
    # A skipped/failed extraction must not relabel an old range as the new request.
    for extension in ("mp4", "webm", "mkv", "mov"):
        (directory / f"range.{extension}").unlink(missing_ok=True)
    # The extractor's filesize describes the entire source, not the selected range.
    # execute() bounds the actual range download on disk instead.
    args = arguments(url, cfg, "range") + [
        "--format", "bv*[protocol^=m3u8][height<=1080]+ba[protocol^=m3u8]/b[protocol^=m3u8][height<=1080]/bv*[height<=1080]+ba/b[height<=1080]",
        "--merge-output-format", "mp4",
        "--download-sections", f"*{start:.3f}-{end:.3f}", "--force-keyframes-at-cuts",
        "--force-overwrites",
        "--downloader-args", "ffmpeg_i:-reconnect 1 -reconnect_streamed 1 -reconnect_delay_max 5 -timeout 15000000",
        "--downloader-args", "ffmpeg_o:" + " ".join(video_encoder_args(cfg, 6500, fast=True) + ["-c:a", "aac"]),
        "--", url]
    await execute(args, directory, cfg, cancelled)
    source = directory / "range.mp4"
    if not source.exists():
        matches = [p for p in directory.glob("range.*") if p.suffix in {".webm", ".mkv", ".mov"}]
        if len(matches) != 1:
            raise ValueError("Selected video range was not downloaded; no full-video fallback was attempted")
        await run([cfg.ffmpeg(), "-v", "error", "-nostdin", "-y", "-i", str(matches[0]),
                   "-c", "copy", str(source)], cancelled=cancelled)
    actual = await probe(source, cfg, cancelled)
    if abs(actual["duration"] - (end - start)) > .65:
        raise ValueError("The host did not return the exact requested video range. No misaligned clip will be rendered.")
    write_json(marker, expected)
    return source.resolve()
