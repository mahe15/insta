"""Authenticated Web routes for the Chat-Based Clip Finder."""
from __future__ import annotations

import hashlib
import json
import logging
import re
import shutil
import time
from pathlib import Path

from fastapi import HTTPException
from pydantic import Field

from .chat_clips import analyze_chat_stream
from .models import Model, Preferences

log = logging.getLogger("cliper.chat_clips_web")


class AnalyzeRequest(Model):
    url: str = Field(min_length=8, max_length=4000)
    use_ai: bool = False
    clip_duration: float = Field(default=60.0, ge=15.0, le=180.0)
    max_moments: int = Field(default=10, ge=1, le=30)
    ai_provider: str | None = None
    ai_model: str | None = None


class CreateProjectFromMoment(Model):
    url: str = Field(min_length=8, max_length=4000)
    timestamp: float = Field(ge=0.0)
    duration: float = Field(default=60.0, ge=15.0, le=180.0)
    headline: str = Field(default="", max_length=150)
    preferences: dict = Field(default_factory=dict)


def install_routes(app, cfg, store, owner):
    chat_dir = cfg.data_dir / "chat-clips"
    chat_dir.mkdir(parents=True, exist_ok=True)

    @app.post("/api/chat-clips/analyze")
    async def analyze(body: AnalyzeRequest):
        url = body.url.strip()
        url_hash = hashlib.sha256(url.encode()).hexdigest()[:16]
        job_dir = chat_dir / url_hash
        job_dir.mkdir(parents=True, exist_ok=True)

        async def progress(msg: str):
            log.info("ChatClips progress [%s]: %s", url_hash[:6], msg)

        try:
            analysis = await analyze_chat_stream(
                url=url,
                output_dir=job_dir,
                cfg=cfg,
                use_ai=body.use_ai,
                ai_provider=body.ai_provider,
                ai_model=body.ai_model,
                clip_duration=body.clip_duration,
                max_moments=body.max_moments,
                progress=progress,
            )
            return analysis.model_dump()
        except Exception as e:
            log.exception("Chat analysis failed for %s", url)
            raise HTTPException(400, f"Chat analysis failed: {e}")

    @app.get("/api/chat-clips/jobs")
    def list_jobs():
        jobs = []
        if not chat_dir.is_dir():
            return []

        for sub in sorted(chat_dir.iterdir(), key=lambda p: p.stat().st_mtime if p.exists() else 0, reverse=True):
            if not sub.is_dir():
                continue
            for fname in ("analysis_ai.json", "analysis_algorithmic.json"):
                fpath = sub / fname
                if fpath.is_file():
                    try:
                        data = json.loads(fpath.read_text("utf-8"))
                        jobs.append({
                            "id": sub.name,
                            "url": data.get("url", ""),
                            "platform": data.get("platform", ""),
                            "title": data.get("stream_title", ""),
                            "total_messages": data.get("total_messages", 0),
                            "moments_count": len(data.get("moments", [])),
                            "created": fpath.stat().st_mtime,
                            "use_ai": "ai" in fname,
                            "method": data.get("method", "algorithmic"),
                            "analysis": data,
                        })
                        break
                    except Exception:
                        continue
        return jobs[:40]

    @app.post("/api/chat-clips/create-project")
    def create_project_from_moment(body: CreateProjectFromMoment):
        from .media import validate_url
        validate_url(body.url, cfg)

        base_prefs = store.prefs(owner).model_dump()
        overrides = {
            "scan_minutes": max(15, int(math_ceil(body.duration / 60.0) + 10)),
            "focus_times": [round(body.timestamp, 1)],
            "min_seconds": max(15, int(body.duration * 0.5)),
            "max_seconds": min(120, int(body.duration * 1.2)),
            "clips": 3,
        }
        if body.preferences:
            overrides.update(body.preferences)

        new_prefs = Preferences.model_validate(base_prefs | overrides)
        job = store.create(owner, 0, body.url.strip(), cfg.snapshot_ai(new_prefs), cfg.max_active_jobs)
        return {"ok": True, "job_id": job["id"]}


def math_ceil(val: float) -> int:
    import math
    return int(math.ceil(val))

