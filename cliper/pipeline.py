from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import Awaitable, Callable
from pathlib import Path

from . import media
from .cache import export_identity
from .config import Config
from .models import Analysis, Clip, Preferences, Transcript
from .process import JobCancelled
from .selection import select
from .storage import Store, write_json

log = logging.getLogger(__name__)


def safe_error(exc: BaseException, cfg: Config) -> str:
    message = str(exc) or type(exc).__name__
    for secret in (cfg.token, cfg.api_key, cfg.xai_api_key, cfg.gemini_api_key):
        if secret:
            message = message.replace(secret, "[REDACTED]")
    return message[-2000:]


class Pipeline:
    def __init__(self, cfg: Config):
        self.cfg = cfg

    async def analyze(self, source_input: str, directory: Path, prefs: Preferences,
                      progress: Callable[[str], Awaitable[None]], cancelled=lambda: False) -> Analysis:
        directory.mkdir(parents=True, exist_ok=True)
        self.cfg.check_disk()
        if prefs.editorial_profile == "ishowspeed" and source_input.startswith("https://") and any(h in source_input.lower() for h in ("youtube.com", "youtu.be")):
            from .gemini_clipping import youtube_url
            source_input = youtube_url(source_input)
        cache = directory / "analysis.json"
        if cache.exists():
            return Analysis.model_validate_json(cache.read_text(encoding="utf-8"))
        if prefs.fast_cut:
            return await self.analyze_fast_cut(source_input, directory, prefs, progress, cancelled)
        reference = directory / "source.json"
        if prefs.clipping_mode == "gemini_browser" and not reference.exists():
            from .gemini_clipping import analyze
            try:
                return await analyze(source_input, directory, prefs, self.cfg, progress, cancelled)
            except ValueError as exc:
                exc_str = str(exc)
                if ("could not access this video" in exc_str.lower()
                        or "returned no usable complete clips" in exc_str.lower()
                        or "accessible=false" in exc_str.lower()):
                    await progress(f"{exc_str} · Falling back to audio-first clipping")
                    log.warning("Gemini browser clipping unavailable (%s); falling back to audio-first pipeline", exc)
                    prefs = prefs.model_copy(update={"clipping_mode": "audio_first"})
                else:
                    raise

        if source_input.startswith("https://") and not reference.exists():
            from . import remote_media
            try:
                meta = await remote_media.metadata(source_input, directory / "source-metadata", self.cfg, cancelled, prefs=prefs)
            except Exception:
                meta = {}
            if meta.get("is_live"):
                live_mode = getattr(prefs, "live_mode", "past")
                live_mins = prefs.live_past_minutes if live_mode == "past" else prefs.live_capture_minutes
                capture_duration = live_mins * 60
                is_twitch_or_kick = any(domain in source_input.lower() for domain in ("kick.com", "twitch.tv"))
                if is_twitch_or_kick and live_mode == "past" and capture_duration > 180:
                    await progress("🔴 Live stream detected · Kick/Twitch live manifests keep ~30s buffer. Capping capture to recent 3m (use saved VOD for past hours)")
                    capture_duration = 180
                elif live_mode == "past":
                    await progress(f"🔴 Live stream detected · clipping past {live_mins}m of broadcast (DVR catch-up)")
                else:
                    await progress(f"🔴 Live stream detected · recording {live_mins}m live window")
                source, info = await remote_media.capture_livestream(
                    source_input, directory / "live-capture", self.cfg, cancelled,
                    duration_seconds=capture_duration,
                    live_from_start=prefs.live_from_start,
                    live_mode=live_mode,
                    elapsed_seconds=meta.get("elapsed_seconds"),
                    progress=progress
                )
                info["is_live"] = True
                write_json(reference, {"path": str(source), "media": info, "kind": "local", "url": source_input, "is_live": True})
        self.cfg.check_ai(prefs.ai_provider, prefs.ai_model)
        if source_input.startswith("https://") and (not reference.exists() or
                json.loads(reference.read_text("utf-8")).get("kind") == "remote_index"):
            from .stream_scan import analyze
            return await analyze(source_input, directory, prefs, self.cfg, progress, cancelled)
        if reference.exists():
            source = Path(json.loads(reference.read_text(encoding="utf-8"))["path"])
            if not source.is_file():
                raise ValueError("Source file was removed. Submit a new job.")
        else:
            if source_input.startswith("https://"):
                from .remote_media import audio
                await progress("Downloading audio only for analysis")
                source, info = await audio(source_input, directory / "audio-source", self.cfg, cancelled)
                write_json(reference, {"path": str(source), "media": info, "kind": "remote_audio", "url": source_input})
            else:
                source = Path(source_input).resolve()
                if not source.is_file():
                    raise ValueError("Source file does not exist")
                if source.stat().st_size > self.cfg.max_download_mb * 1024**2:
                    raise ValueError("Source exceeds MAX_DOWNLOAD_MB")
            if not reference.exists():
                await progress("Checking source video and audio")
                info = await media.probe(source, self.cfg, cancelled)
                write_json(reference, {"path": str(source), "media": info})
        transcript_path = directory / "transcript.json"
        if transcript_path.exists():
            transcript = Transcript.model_validate_json(transcript_path.read_text(encoding="utf-8"))
        else:
            await progress("Transcribing speech with word timestamps · first run may download the model")
            transcript = await media.transcribe(source, directory, prefs, self.cfg, cancelled)
        source_info = json.loads(reference.read_text(encoding="utf-8"))["media"]
        if transcript.duration > source_info["duration"] + 1:
            raise ValueError("Transcript duration exceeds the source video. Supply the matching transcript.")
        if prefs.captions and any(s.text.strip() and not s.words for s in transcript.segments):
            raise ValueError("Captions require word timestamps. Supply a word-timed transcript or disable captions.")
        if cancelled():
            raise JobCancelled()
        await progress("Selecting complete, compelling moments")
        analysis = await select(transcript, prefs, self.cfg, progress)
        write_json(cache, analysis.model_dump())
        return analysis

    async def analyze_fast_cut(self, source_input: str, directory: Path, prefs: Preferences,
                               progress: Callable[[str], Awaitable[None]], cancelled=lambda: False) -> Analysis:
        from .fast_cut import generate_fast_cut_clips
        reference = directory / "source.json"
        if source_input.startswith("https://"):
            from . import remote_media
            await progress("Inspecting video metadata · Fast Cut")
            info = await remote_media.metadata(source_input, directory / "source-metadata", self.cfg, cancelled, prefs=prefs)
            if info.get("is_live"):
                live_mode = getattr(prefs, "live_mode", "past")
                live_mins = prefs.live_past_minutes if live_mode == "past" else prefs.live_capture_minutes
                capture_duration = live_mins * 60
                is_twitch_or_kick = any(domain in source_input.lower() for domain in ("kick.com", "twitch.tv"))
                if is_twitch_or_kick and live_mode == "past" and capture_duration > 180:
                    await progress("🔴 Live stream detected · Kick/Twitch live manifests keep ~30s buffer. Capping capture to recent 3m · Fast Cut (use saved VOD for past hours)")
                    capture_duration = 180
                elif live_mode == "past":
                    await progress(f"🔴 Live stream detected · clipping past {live_mins}m of broadcast · Fast Cut")
                else:
                    await progress(f"🔴 Live stream detected · recording {live_mins}m live window · Fast Cut")
                captured_source, probed_info = await remote_media.capture_livestream(
                    source_input, directory / "live-capture", self.cfg, cancelled,
                    duration_seconds=capture_duration,
                    live_from_start=prefs.live_from_start,
                    live_mode=live_mode,
                    elapsed_seconds=info.get("elapsed_seconds"),
                    progress=progress
                )
                probed_info["is_live"] = True
                duration = float(probed_info["duration"])
                title = probed_info.get("title", "Live Stream")
                write_json(reference, {"path": str(captured_source), "media": probed_info, "kind": "local", "url": source_input, "is_live": True})
                source = captured_source
                if prefs.captions:
                    await progress("Transcribing live speech with word timestamps · Fast Cut")
                    transcript = await media.transcribe(source, directory, prefs, self.cfg, cancelled)
                else:
                    transcript = Transcript(language="en", duration=duration, segments=[])
                write_json(directory / "transcript.json", transcript.model_dump())
            else:
                duration = float(info["duration"])
                title = info.get("title", "Video")
                write_json(reference, {"path": "", "media": info, "kind": "remote_index", "url": source_input})
                transcript = None
                if prefs.captions:
                    try:
                        track = await remote_media.captions(source_input, directory / "captions", info, prefs.language, self.cfg, cancelled)
                        if track:
                            from .stream_scan import parse_vtt
                            transcript = parse_vtt(track[0].read_text("utf-8-sig"), duration, track[1])
                    except Exception:
                        transcript = None
                if transcript is None:
                    transcript = Transcript(language=prefs.language if prefs.language != "auto" else "en",
                                            duration=duration, segments=[])
                write_json(directory / "transcript.json", transcript.model_dump())
        else:
            source = Path(source_input).resolve()
            if not source.is_file():
                raise ValueError("Source file does not exist")
            await progress("Checking uploaded video duration · Fast Cut")
            info = await media.probe(source, self.cfg, cancelled)
            duration = float(info["duration"])
            title = source.stem
            write_json(reference, {"path": str(source), "media": info, "kind": "local"})
            transcript_path = directory / "transcript.json"
            if transcript_path.exists():
                transcript = Transcript.model_validate_json(transcript_path.read_text("utf-8"))
            elif prefs.captions and duration <= 300:
                await progress("Transcribing speech with word timestamps")
                transcript = await media.transcribe(source, directory, prefs, self.cfg, cancelled)
            else:
                transcript = Transcript(language="en", duration=duration, segments=[])
                write_json(transcript_path, transcript.model_dump())

        await progress(f"Slicing into {prefs.fast_cut_duration}s sequential parts · Fast Cut")
        clips = generate_fast_cut_clips(
            duration=duration,
            chunk_duration=float(prefs.fast_cut_duration),
            skip_intro=prefs.fast_cut_skip_intro,
            skip_seconds=180.0
        )
        analysis = Analysis(
            coverage={"fraction": 1.0, "source_seconds": duration, "analyzed_seconds": duration, "method": "fast_cut"},
            title=title,
            language=transcript.language,
            duration=duration,
            method="fast_cut",
            clips=clips
        )
        write_json(directory / "analysis.json", analysis.model_dump())
        return analysis

    async def render_one(self, directory: Path, clip: Clip, prefs: Preferences, cancelled=lambda: False):
        self.cfg.check_disk()
        reference = json.loads((directory / "source.json").read_text(encoding="utf-8"))
        source = Path(reference["path"]) if reference.get("path") else None
        transcript = Transcript.model_validate_json((directory / "transcript.json").read_text(encoding="utf-8"))
        from .display_text import display_clip
        clip = display_clip(clip, prefs, transcript.language)
        from .project_rules import apply
        clip = apply(clip, prefs)
        verified_transcript = None
        if (reference.get("kind") == "remote_index" or (reference.get("kind") == "remote_gemini" and prefs.gemini_verify_captions)) and not prefs.fast_cut:
            from .gemini_clipping import verify_range
            source, verified_transcript = await verify_range(reference, directory, clip, prefs, self.cfg, cancelled)
        output = directory / "clips" / f"clip_{clip.id:02}.mp4"
        fingerprint = export_identity(reference, transcript, clip, prefs, self.cfg)
        if verified_transcript is not None:
            from .cache import digest
            fingerprint = digest({"base": fingerprint, "corrected_transcript": verified_transcript.model_dump()})
        if output.exists():
            try:
                metadata = json.loads(output.with_suffix(".json").read_text("utf-8"))
                if metadata.get("fingerprint") != fingerprint:
                    raise ValueError("Source, clip, renderer or editing settings changed")
                await media.quality_check(output, clip, prefs, self.cfg, cancelled)
                return output
            except (ValueError, RuntimeError, OSError, KeyError):
                log.warning("Cached export failed validation; rendering again")
        if reference.get("kind") in {"remote_audio", "remote_gemini", "remote_index"}:
            from .models import Segment, Word
            from .remote_media import section
            if verified_transcript is None:
                source = await section(reference["url"], directory / "ranges" / f"clip_{clip.id:02}",
                                       clip.start, clip.end, self.cfg, cancelled)
            original = clip
            segments = []
            for s in transcript.segments:
                if s.end > clip.start and s.start < clip.end:
                    words = [Word(start=max(0, w.start - clip.start), end=min(clip.end, w.end) - clip.start,
                                  text=w.text, confidence=w.confidence) for w in s.words if w.end > clip.start and w.start < clip.end]
                    segments.append(Segment(start=max(0, s.start - clip.start), end=min(clip.end, s.end) - clip.start,
                                            text=s.text, words=words))
            transcript = Transcript(language=transcript.language, duration=clip.end - clip.start, segments=segments)
            if verified_transcript is not None:
                transcript = verified_transcript
            clip = clip.model_copy(update={"start": 0, "end": clip.end - clip.start,
                "payoff_time": clip.payoff_time - clip.start if clip.payoff_time is not None else None})
            output = await media.render(source, directory / "clips", transcript, clip, prefs, self.cfg, cancelled)
            meta_path = output.with_suffix(".json")
            metadata = json.loads(meta_path.read_text("utf-8"))
            metadata["clip"] = original.model_dump()
            metadata["source_range"] = {"start": original.start, "end": original.end, "local_start": 0}
            metadata["fingerprint"] = fingerprint
            write_json(meta_path, metadata)
            return output
        output = await media.render(source, directory / "clips", transcript, clip, prefs, self.cfg, cancelled)
        metadata = json.loads(output.with_suffix(".json").read_text("utf-8"))
        metadata["fingerprint"] = fingerprint
        write_json(output.with_suffix(".json"), metadata)
        return output


class Worker:
    """One durable worker per data directory, with cooperative cancellation at every stage."""
    def __init__(self, cfg: Config, store: Store, notify, shortlist, deliver, *, web_only=False):
        self.cfg, self.store = cfg, store
        self.pipeline = Pipeline(cfg)
        self.notify, self.shortlist, self.deliver = notify, shortlist, deliver
        self.stopping = asyncio.Event()
        self.current: asyncio.Task | None = None
        self.web_only = web_only

    async def process(self, job: dict):
        job_id = job["id"]
        directory = self.store.directory(job_id)
        prefs = Preferences.model_validate_json(job["prefs"])

        def cancelled():
            return self.stopping.is_set() or self.store.get(job_id)["state"] == "cancelled"

        async def progress(message):
            if cancelled():
                raise JobCancelled()
            self.store.update(job_id, stage=message)
            try:
                await self.notify(job, message)
            except Exception:
                # A transient Telegram outage must not lose an expensive analysis/render.
                log.warning("Progress notification unavailable for job %s", job_id)

        if job["state"] == "analyzing":
            analysis = await self.pipeline.analyze(job["source"], directory, prefs, progress, cancelled)
            if cancelled():
                raise JobCancelled()
            self.store.update(job_id, state="awaiting_selection", stage="Choose clips to render")
            if prefs.auto_render or prefs.auto_publish:
                self.store.select(job_id, job["owner"], [c.id for c in analysis.clips])
            else:
                await self.shortlist(job, analysis)
            return
        analysis = Analysis.model_validate_json((directory / "analysis.json").read_text(encoding="utf-8"))
        selected = json.loads(job["selected"])
        delivered = json.loads(job["delivered"])
        clips = [c for c in analysis.clips if c.id in selected]
        if not clips:
            raise ValueError("No clips were selected")
        delivery_task = None

        async def deliver_and_record(clip_obj, out_path, clip_num, total_count):
            from .display_text import display_clip
            clip_obj = display_clip(clip_obj, prefs, analysis.language)
            from .project_rules import apply
            clip_obj = apply(clip_obj, prefs)
            await progress(f"Sending clip {clip_num}/{total_count}")
            await self.deliver(job, clip_obj, out_path)
            delivered.append(clip_obj.id)
            self.store.update(job_id, delivered=json.dumps(delivered))

        try:
            for n, clip in enumerate(clips, 1):
                if clip.id in delivered:
                    continue
                if cancelled():
                    raise JobCancelled()
                await progress(f"Rendering and checking clip {n}/{len(clips)} · {clip.title}")
                output = await self.pipeline.render_one(directory, clip, prefs, cancelled)
                # Overlap one upload with rendering, but preserve publication/delivery order.
                if delivery_task:
                    await delivery_task
                delivery_task = asyncio.create_task(deliver_and_record(clip, output, n, len(clips)))
            if delivery_task:
                await delivery_task
        finally:
            if delivery_task:
                if not delivery_task.done():
                    delivery_task.cancel()
                await asyncio.gather(delivery_task, return_exceptions=True)

        if cancelled():
            raise JobCancelled()
        self.store.update(job_id, state="complete", stage=f"Delivered {len(clips)} clips")
        try:
            await self.notify(job, f"Done · {len(clips)} clips delivered. Use /export {job_id} for captions and metadata.")
        except Exception:
            log.warning("Completion notification unavailable for job %s", job_id)

    async def run(self):
        self.store.recover(web_only=True) if self.web_only else self.store.recover()
        while not self.stopping.is_set():
            job = self.store.claim(web_only=True) if self.web_only else self.store.claim()
            if not job:
                try:
                    await asyncio.wait_for(self.stopping.wait(), timeout=1)
                except TimeoutError:
                    pass
                continue
            self.current = asyncio.create_task(self.process(job))
            try:
                while not self.current.done():
                    if (self.stopping.is_set() or self.store.get(job["id"])["state"] == "cancelled"
                            or not self.store.prefs(job["owner"]).f1_enabled) and not self.current.cancelling():
                        self.current.cancel()
                    await asyncio.wait({self.current}, timeout=.4)
                await self.current
            except (asyncio.CancelledError, JobCancelled):
                # On shutdown leave the durable state for recovery; explicit /cancel is already saved.
                if not self.stopping.is_set() and self.store.get(job["id"])["state"] != "cancelled":
                    self.store.update(job["id"], state="queued_analysis" if job["state"] == "analyzing" else "queued_render",
                                      stage="Feature 1 paused")
                pass
            except Exception as exc:
                error = safe_error(exc, self.cfg)
                log.error("Job %s failed: %s", job["id"], error)
                self.store.update(job["id"], state="failed", stage="Needs attention", error=error)
                try:
                    await self.notify(job, f"Job paused: {error[:600]}\nUse /retry {job['id']} after fixing it.")
                except Exception:
                    log.warning("Failure notification unavailable")
            finally:
                self.current = None

    async def stop(self):
        self.stopping.set()
        if self.current:
            self.current.cancel()
