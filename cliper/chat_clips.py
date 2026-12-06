"""Chat-based clip finder: downloads live stream / VOD chat (Twitch, Kick, YouTube)
and discovers peak clip moments using either algorithmic detection (offline) or AI.
"""
from __future__ import annotations

import asyncio
import datetime
import html
import json
import logging
import math
import re
import time
from collections import defaultdict
from pathlib import Path
from typing import Any, Literal
from urllib.parse import urlparse

import httpx
from pydantic import BaseModel, Field

log = logging.getLogger("cliper.chat_clips")

# ---------------------------------------------------------------------------
# Models
# ---------------------------------------------------------------------------

class ChatMessage(BaseModel):
    """Normalized chat message with relative offset in seconds."""
    timestamp: float  # seconds into the stream / VOD
    author: str = ""
    text: str = ""
    is_emote: bool = False
    badges: list[str] = Field(default_factory=list)


class ChatMoment(BaseModel):
    """A detected highlight moment from chat analysis."""
    id: int = 0
    timestamp: float  # peak second of the spike
    start: float  # suggested clip start in seconds
    end: float  # suggested clip end in seconds
    duration: float = 60.0
    score: float = 0.0  # 1 to 100
    headline: str = ""
    reason: str = ""
    peak_mps: float = 0.0  # peak messages per second
    intensity: str = "medium"  # "extreme", "high", "medium"
    sample_messages: list[str] = Field(default_factory=list)
    top_emotes: list[str] = Field(default_factory=list)
    method: Literal["algorithmic", "ai"] = "algorithmic"


class ChatAnalysis(BaseModel):
    """Full analysis result of a stream's chat."""
    url: str = ""
    platform: str = ""
    stream_title: str = ""
    channel: str = ""
    total_messages: int = 0
    duration_seconds: float = 0.0
    avg_mps: float = 0.0
    peak_mps: float = 0.0
    moments: list[ChatMoment] = Field(default_factory=list)
    method: Literal["algorithmic", "ai"] = "algorithmic"
    ai_provider: str | None = None
    ai_model: str | None = None


# ---------------------------------------------------------------------------
# Platform Detection & URL Helpers
# ---------------------------------------------------------------------------

def detect_platform(url: str) -> str:
    parsed = urlparse(url.strip())
    domain = (parsed.netloc or "").lower()
    if "kick.com" in domain:
        return "kick"
    elif "twitch.tv" in domain:
        return "twitch"
    elif any(d in domain for d in ("youtube.com", "youtu.be")):
        return "youtube"
    elif any(d in domain for d in ("facebook.com", "fb.watch")):
        return "facebook"
    return "unknown"


# ---------------------------------------------------------------------------
# Kick Chat Downloader (Native REST API with Cursor Pagination)
# ---------------------------------------------------------------------------

async def download_kick_chat(url: str, output_dir: Path, progress=None) -> tuple[list[ChatMessage], dict]:
    """Download chat history for a Kick video (VOD) or channel."""
    parsed = urlparse(url.strip())
    path = parsed.path.strip("/")
    parts = path.split("/")

    video_uuid = None
    channel_slug = None

    if "video" in parts:
        idx = parts.index("video")
        if idx + 1 < len(parts):
            video_uuid = parts[idx + 1]
    elif len(parts) >= 1 and parts[0]:
        channel_slug = parts[0]

    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
        "Accept": "application/json, text/plain, */*",
    }

    async with httpx.AsyncClient(headers=headers, timeout=25.0) as client:
        start_time_iso = None
        duration_sec = 0.0
        stream_title = ""
        channel_id = None
        channel_name = channel_slug or ""

        if video_uuid:
            if progress:
                await progress(f"Fetching Kick video metadata for {video_uuid[:8]}…")
            r = await client.get(f"https://kick.com/api/v1/video/{video_uuid}")
            if r.status_code == 200:
                vdata = r.json()
                livestream = vdata.get("livestream") or {}
                channel_info = livestream.get("channel") or {}
                channel_id = livestream.get("channel_id") or channel_info.get("id")
                channel_name = channel_info.get("slug") or channel_name
                stream_title = livestream.get("session_title") or vdata.get("slug") or "Kick Stream"
                start_time_iso = vdata.get("created_at") or livestream.get("start_time")
                duration_ms = livestream.get("duration") or 0
                duration_sec = duration_ms / 1000.0 if duration_ms else 0.0

        if not channel_id and channel_slug:
            if progress:
                await progress(f"Fetching Kick channel details for {channel_slug}…")
            r = await client.get(f"https://kick.com/api/v1/channels/{channel_slug}")
            if r.status_code == 200:
                cdata = r.json()
                channel_id = cdata.get("id")
                channel_name = cdata.get("slug") or channel_slug
                stream_title = cdata.get("user", {}).get("username", channel_slug)

        if not channel_id:
            raise ValueError(f"Could not resolve Kick channel ID for {url}. Please check the URL.")

        # Determine start timestamp for relative offset
        base_epoch = 0.0
        if start_time_iso:
            try:
                # E.g. "2026-11-14T22:41:50.000000Z"
                cleaned = start_time_iso.replace("Z", "+00:00")
                dt = datetime.datetime.fromisoformat(cleaned)
                base_epoch = dt.timestamp()
            except Exception:
                base_epoch = 0.0

        if progress:
            await progress(f"Downloading chat for Kick channel {channel_name} (ID: {channel_id})…")

        messages: list[ChatMessage] = []
        cursor = None
        if base_epoch > 0:
            cursor = int(base_epoch * 1_000_000)

        # Download batches (up to 120 pages = ~3,000 messages)
        max_pages = 150
        for page in range(max_pages):
            req_url = f"https://kick.com/api/v2/channels/{channel_id}/messages"
            if cursor:
                req_url += f"?cursor={cursor}"

            try:
                resp = await client.get(req_url)
                if resp.status_code != 200:
                    break
                data = resp.json().get("data", {})
                batch = data.get("messages", [])
                if not batch:
                    break

                for m in batch:
                    content = m.get("content", "") or ""
                    # Clean emote tokens like [emote:1730754:emojiAwake] -> emojiAwake
                    clean_text = re.sub(r"\[emote:\d+:([A-Za-z0-9_]+)\]", r"\1", content)
                    sender = m.get("sender", {})
                    author = sender.get("username") or sender.get("slug") or "anonymous"
                    created_str = m.get("created_at") or ""

                    msg_epoch = 0.0
                    if created_str:
                        try:
                            msg_dt = datetime.datetime.fromisoformat(created_str.replace("Z", "+00:00"))
                            msg_epoch = msg_dt.timestamp()
                        except Exception:
                            msg_epoch = 0.0

                    rel_ts = max(0.0, msg_epoch - base_epoch) if base_epoch > 0 else float(len(messages))

                    messages.append(ChatMessage(
                        timestamp=round(rel_ts, 2),
                        author=author,
                        text=clean_text.strip(),
                        is_emote=bool("[emote:" in content),
                    ))

                next_cursor = data.get("cursor")
                if not next_cursor or next_cursor == cursor:
                    break
                cursor = next_cursor

                if progress and (page % 10 == 0 or page == max_pages - 1):
                    await progress(f"Fetched {len(messages)} Kick chat messages…")

                await asyncio.sleep(0.08)  # Gentle rate limit
            except Exception as e:
                log.warning("Kick chat pagination error at page %d: %s", page, e)
                break

        if not messages:
            raise ValueError(f"No chat messages found for Kick stream: {url}")

        messages.sort(key=lambda m: m.timestamp)
        first_ts = messages[0].timestamp
        last_ts = messages[-1].timestamp
        calc_duration = max(duration_sec, last_ts - first_ts, 60.0)

        meta = {
            "platform": "kick",
            "url": url,
            "channel": channel_name,
            "title": stream_title,
            "total_messages": len(messages),
            "duration_seconds": calc_duration,
        }
        return messages, meta


# ---------------------------------------------------------------------------
# Twitch / YouTube Chat Downloader (chat-downloader library)
# ---------------------------------------------------------------------------

def _download_chat_downloader_sync(url: str, max_messages: int = 15000) -> list[ChatMessage]:
    from chat_downloader import ChatDownloader

    downloader = ChatDownloader()
    messages: list[ChatMessage] = []

    try:
        chat = downloader.get_chat(url, message_groups=["messages"], max_messages=max_messages)
        for item in chat:
            try:
                # time_in_seconds is offset in VOD
                ts = item.get("time_in_seconds")
                if ts is None:
                    # Some platforms provide relative timestamp in microseconds or epoch
                    ts = item.get("timestamp")
                    if isinstance(ts, (int, float)) and ts > 1e12:
                        ts = ts / 1e6
                    elif isinstance(ts, (int, float)) and ts > 1e9:
                        ts = 0.0
                if ts is None:
                    ts = float(len(messages))

                author_obj = item.get("author") or {}
                author = author_obj.get("name") if isinstance(author_obj, dict) else str(author_obj)
                text = item.get("message") or ""
                emotes = item.get("emotes") or []

                messages.append(ChatMessage(
                    timestamp=round(float(ts), 2),
                    author=author or "viewer",
                    text=text.strip(),
                    is_emote=bool(emotes),
                ))
            except Exception:
                continue
    except Exception as e:
        log.warning("chat-downloader error for %s: %s", url, e)
        if not messages:
            raise ValueError(f"Could not download chat from stream: {e}")

    messages.sort(key=lambda m: m.timestamp)
    return messages


async def download_generic_chat(url: str, output_dir: Path, progress=None) -> tuple[list[ChatMessage], dict]:
    platform = detect_platform(url)
    if progress:
        await progress(f"Downloading {platform.capitalize()} stream chat replay…")

    messages = await asyncio.to_thread(_download_chat_downloader_sync, url)
    if not messages:
        raise ValueError(f"No chat messages could be retrieved for {url}.")

    first_ts = messages[0].timestamp
    last_ts = messages[-1].timestamp
    duration = max(last_ts - first_ts, 60.0)

    meta = {
        "platform": platform,
        "url": url,
        "channel": "",
        "title": f"{platform.capitalize()} Stream",
        "total_messages": len(messages),
        "duration_seconds": duration,
    }
    return messages, meta


# ---------------------------------------------------------------------------
# Unified Chat Fetcher (with caching)
# ---------------------------------------------------------------------------

async def fetch_stream_chat(url: str, cache_dir: Path, progress=None) -> tuple[list[ChatMessage], dict]:
    cache_dir.mkdir(parents=True, exist_ok=True)
    cache_file = cache_dir / "chat_dump.json"
    if cache_file.exists():
        try:
            data = json.loads(cache_file.read_text("utf-8"))
            msgs = [ChatMessage.model_validate(m) for m in data.get("messages", [])]
            meta = data.get("metadata", {})
            if msgs:
                if progress:
                    await progress(f"Loaded {len(msgs):,} cached chat messages.")
                return msgs, meta
        except Exception:
            pass

    platform = detect_platform(url)
    if platform == "kick":
        msgs, meta = await download_kick_chat(url, cache_dir, progress)
    else:
        msgs, meta = await download_generic_chat(url, cache_dir, progress)

    # Save cache
    try:
        cache_data = {
            "metadata": meta,
            "messages": [m.model_dump() for m in msgs],
        }
        cache_file.write_text(json.dumps(cache_data, ensure_ascii=False), "utf-8")
    except Exception as e:
        log.warning("Could not cache chat messages: %s", e)

    return msgs, meta


# ---------------------------------------------------------------------------
# Algorithmic Highlight Finder (No AI - Pure Chat Velocity & Sentiment)
# ---------------------------------------------------------------------------

EXCITEMENT_TERMS = {
    # Emotes
    "kekw", "pog", "pogchamp", "poggers", "omegalul", "lul", "lulw",
    "catjam", "monkaw", "pepega", "pepehands", "sadge", "copium", "ayaya",
    "gachihyper", "sheesh", "w", "l", "w in the chat", "l in the chat",
    # Reactions
    "wtf", "omg", "holy", "insane", "crazy", "no way", "clutch", "lets go",
    "let's go", "brooo", "bruh", "what", "how", "dead", "rip", "gg", "goat",
    "clip it", "clip that", "clipped", "he did it", "unbelievable", "omfg",
    "whaaaaat", "naaah", "hahaha", "loool",
}

def algorithmic_detect(
    messages: list[ChatMessage],
    clip_duration: float = 60.0,
    max_moments: int = 10,
    bucket_size: float = 5.0,
) -> list[ChatMoment]:
    """Finds chat spikes by computing chat velocity and excitement bursts in sliding windows."""
    if not messages:
        return []

    min_ts = messages[0].timestamp
    max_ts = messages[-1].timestamp
    span = max(max_ts - min_ts, 1.0)

    num_buckets = max(1, int(math.ceil(span / bucket_size)))
    msg_counts = [0] * num_buckets
    excitement_scores = [0.0] * num_buckets
    bucket_samples: dict[int, list[str]] = defaultdict(list)
    bucket_emotes: dict[int, list[str]] = defaultdict(list)

    for m in messages:
        rel = m.timestamp - min_ts
        idx = min(int(rel / bucket_size), num_buckets - 1)
        msg_counts[idx] += 1

        text = m.text
        text_lower = text.lower()
        score = 1.0

        # Caps boost
        if len(text) > 4 and text.isupper():
            score += 1.5

        # Punctuation bursts (!!!, ???)
        if "!" in text or "?" in text:
            score += min(text.count("!") + text.count("?"), 3) * 0.5

        # Emote / excitement keyword match
        matched_emotes = []
        for term in EXCITEMENT_TERMS:
            if re.search(r"\b" + re.escape(term) + r"\b", text_lower):
                score += 2.0
                matched_emotes.append(term.upper())

        excitement_scores[idx] += score
        if len(bucket_samples[idx]) < 8 and len(text) > 2:
            bucket_samples[idx].append(f"{m.author}: {text}")
        if matched_emotes:
            bucket_emotes[idx].extend(matched_emotes)

    # Average baseline
    avg_msgs_per_bucket = sum(msg_counts) / num_buckets
    avg_mps = avg_msgs_per_bucket / bucket_size

    # Sliding window of clip_duration
    window_buckets = max(1, int(round(clip_duration / bucket_size)))
    candidates = []

    for i in range(num_buckets - window_buckets + 1):
        window_msgs = sum(msg_counts[i:i + window_buckets])
        window_excitement = sum(excitement_scores[i:i + window_buckets])
        mps = window_msgs / clip_duration

        # Score formula: ratio to average + excitement density
        velocity_multiplier = (mps / max(avg_mps, 0.05))
        density = window_excitement / max(window_msgs, 1)

        # Ignore flat baseline regions
        if velocity_multiplier < 1.2 and density < 1.8:
            continue

        raw_score = (velocity_multiplier * 20.0) + (density * 10.0)

        # Peak bucket inside the window
        peak_idx = i
        peak_val = 0
        for b in range(i, i + window_buckets):
            if msg_counts[b] > peak_val:
                peak_val = msg_counts[b]
                peak_idx = b

        peak_ts = min_ts + (peak_idx + 0.5) * bucket_size
        start_ts = max(min_ts, peak_ts - (clip_duration * 0.35))
        end_ts = min(max_ts, start_ts + clip_duration)

        # Collect sample messages and top emotes
        samples = []
        emotes_counter: dict[str, int] = defaultdict(int)
        for b in range(i, i + window_buckets):
            samples.extend(bucket_samples.get(b, []))
            for em in bucket_emotes.get(b, []):
                emotes_counter[em] += 1

        top_emotes = sorted(emotes_counter.keys(), key=lambda k: emotes_counter[k], reverse=True)[:5]

        candidates.append({
            "peak_ts": peak_ts,
            "start": round(start_ts, 1),
            "end": round(end_ts, 1),
            "score": raw_score,
            "peak_mps": round(peak_val / bucket_size, 1),
            "velocity_mult": velocity_multiplier,
            "samples": samples[:10],
            "top_emotes": top_emotes,
        })

    # Deduplicate overlapping candidates (keep highest score)
    candidates.sort(key=lambda c: c["score"], reverse=True)
    selected = []

    for cand in candidates:
        if len(selected) >= max_moments:
            break
        # Ensure at least 45 seconds distance between moment peaks
        if any(abs(cand["peak_ts"] - s["peak_ts"]) < 45.0 for s in selected):
            continue
        selected.append(cand)

    # Keep ranked by score (highest excitement first)
    selected.sort(key=lambda s: s["score"], reverse=True)

    # Normalize scores between 60 and 99
    max_raw = max((s["score"] for s in selected), default=1.0)
    moments = []
    for i, s in enumerate(selected, 1):
        norm_score = round(min(99.0, max(60.0, (s["score"] / max(max_raw, 0.01)) * 40.0 + 59.0)), 1)
        intensity = "extreme" if norm_score >= 90 else "high" if norm_score >= 78 else "medium"

        headline = f"Chat Activity Surge ({s['velocity_mult']:.1f}× normal speed)"
        if s["top_emotes"]:
            headline = f"Chat Reaction ({', '.join(s['top_emotes'][:3])})"

        reason = (
            f"Chat reached {s['peak_mps']} messages/sec ({s['velocity_mult']:.1f}× above stream baseline). "
            f"Audience erupted with high excitement reactions."
        )

        moments.append(ChatMoment(
            id=i,
            timestamp=round(s["peak_ts"], 1),
            start=s["start"],
            end=s["end"],
            duration=round(s["end"] - s["start"], 1),
            score=norm_score,
            headline=headline,
            reason=reason,
            peak_mps=s["peak_mps"],
            intensity=intensity,
            sample_messages=s["samples"][:6],
            top_emotes=s["top_emotes"],
            method="algorithmic",
        ))

    return moments


# ---------------------------------------------------------------------------
# AI Analysis (Evaluates Context, Emotion, and Climax of Chat)
# ---------------------------------------------------------------------------

AI_PROMPT_TEMPLATE = """You are an elite live stream clip curator. Analyze this stream chat log to pinpoint the top {count} clip moments where something extraordinary, funny, hype, or shocking happened on stream.

STREAM CONTEXT:
Platform: {platform}
Title: {title}
Total Chat Messages: {total_msgs}

CHAT SUMMARY OF HIGHEST ACTIVITY INTERVALS:
{chat_intervals}

Identify the top {count} distinct moments where the streamer did something incredible, shocking, or hilarious based on what the chat is saying.
For each moment provide:
- timestamp: central second of the peak (float)
- headline: punchy 4-8 word title of what occurred
- reason: 1-2 sentence explanation of the streamer's action based on chat cues
- score: rating from 70 to 99 based on virality and climax
- top_emotes: list of 1-3 prominent reactions/emotes

Respond ONLY with valid JSON:
{{
  "moments": [
    {{
      "timestamp": 1245.0,
      "headline": "Clutch 1v5 Victory Reaction",
      "reason": "Chat exploded in disbelief when the streamer secured an impossible round clutch.",
      "score": 96.0,
      "top_emotes": ["W", "POG", "LETS GO"]
    }}
  ]
}}
"""

async def ai_detect(
    messages: list[ChatMessage],
    meta: dict,
    cfg,
    provider: str | None = None,
    model: str | None = None,
    clip_duration: float = 60.0,
    max_moments: int = 10,
    progress=None,
) -> list[ChatMoment]:
    """Uses LLM (Gemini, ChatGPT, Grok, etc.) to understand chat context and pick the best moments."""
    from .config import normalize_provider
    from .providers import editorial_client

    # Pre-select candidate clusters via fast algorithm to feed AI the most juicy context
    algo_moments = algorithmic_detect(messages, clip_duration=clip_duration, max_moments=max_moments * 2)
    if not algo_moments:
        return []

    if progress:
        await progress("Structuring chat highlights for AI review…")

    # Build concise interval transcript
    intervals_text = []
    for m in algo_moments[:12]:
        start = m.start
        end = m.end
        in_range = [msg for msg in messages if start <= msg.timestamp <= end]
        # Sample every Nth message if dense
        step = max(1, len(in_range) // 15)
        sampled = in_range[::step]
        lines = [f"  [{msg.timestamp:.0f}s] {msg.author}: {msg.text}" for msg in sampled]
        intervals_text.append(f"Interval around {m.timestamp:.0f}s ({m.start:.0f}s - {m.end:.0f}s):\n" + "\n".join(lines))

    chat_intervals = "\n\n".join(intervals_text)
    prompt = AI_PROMPT_TEMPLATE.format(
        count=max_moments,
        platform=meta.get("platform", "stream"),
        title=meta.get("title", "Live Stream"),
        total_msgs=len(messages),
        chat_intervals=chat_intervals,
    )

    from .providers import editorial_client
    prov_key = normalize_provider(provider) if provider else cfg.provider
    ai_settings = cfg.ai(prov_key, model)

    if progress:
        await progress(f"Analyzing chat dynamics with {ai_settings.model}…")

    async with editorial_client(cfg, ai_settings) as client:
        raw_resp = await client.text(
            instructions="You are an elite live stream clip curator. Analyze chat intervals and return JSON with top highlight moments.",
            prompt=prompt,
            max_tokens=2500,
        )

    # Parse AI response
    clean_text = raw_resp.strip()
    match = re.search(r"\{[\s\S]*\}", clean_text)
    if not match:
        raise ValueError("AI did not return structured JSON.")

    data = json.loads(match.group())
    raw_moments = data.get("moments", [])
    if not isinstance(raw_moments, list) or not raw_moments:
        raise ValueError("AI returned empty moments list.")

    moments: list[ChatMoment] = []
    min_ts = messages[0].timestamp
    max_ts = messages[-1].timestamp

    for idx, rm in enumerate(raw_moments[:max_moments], 1):
        ts = float(rm.get("timestamp") or 0.0)
        if ts < min_ts or ts > max_ts:
            continue
        start_ts = max(min_ts, ts - (clip_duration * 0.35))
        end_ts = min(max_ts, start_ts + clip_duration)
        score = float(rm.get("score") or 85.0)

        # Get actual sample messages around this timestamp
        in_range = [m for m in messages if start_ts <= m.timestamp <= end_ts]
        samples = [f"{m.author}: {m.text}" for m in in_range[:6]]

        moments.append(ChatMoment(
            id=idx,
            timestamp=round(ts, 1),
            start=round(start_ts, 1),
            end=round(end_ts, 1),
            duration=round(end_ts - start_ts, 1),
            score=round(score, 1),
            headline=rm.get("headline") or f"Highlight Moment {idx}",
            reason=rm.get("reason") or "AI identified major audience climax.",
            peak_mps=0.0,
            intensity="extreme" if score >= 90 else "high" if score >= 80 else "medium",
            sample_messages=samples,
            top_emotes=rm.get("top_emotes") or [],
            method="ai",
        ))

    moments.sort(key=lambda m: m.timestamp)
    return moments


# ---------------------------------------------------------------------------
# Master Pipeline Function
# ---------------------------------------------------------------------------

async def analyze_chat_stream(
    url: str,
    output_dir: Path,
    cfg,
    use_ai: bool = False,
    ai_provider: str | None = None,
    ai_model: str | None = None,
    clip_duration: float = 60.0,
    max_moments: int = 10,
    progress=None,
) -> ChatAnalysis:
    """Main orchestrator for chat download and highlight moment detection."""
    messages, meta = await fetch_stream_chat(url, output_dir, progress)

    first_ts = messages[0].timestamp if messages else 0.0
    last_ts = messages[-1].timestamp if messages else 0.0
    duration = max(meta.get("duration_seconds", 0.0), last_ts - first_ts, 60.0)
    avg_mps = round(len(messages) / max(duration, 1.0), 2)

    method_used: Literal["algorithmic", "ai"] = "algorithmic"
    active_model = None

    if use_ai:
        try:
            moments = await ai_detect(
                messages, meta, cfg,
                provider=ai_provider, model=ai_model,
                clip_duration=clip_duration, max_moments=max_moments,
                progress=progress,
            )
            method_used = "ai"
            active_model = cfg.ai(ai_provider or cfg.provider, ai_model).model
        except Exception as e:
            log.warning("AI chat analysis failed, falling back to algorithmic: %s", e)
            if progress:
                await progress(f"AI analysis note ({e}). Using algorithmic spike analysis…")
            moments = algorithmic_detect(messages, clip_duration=clip_duration, max_moments=max_moments)
    else:
        if progress:
            await progress("Running algorithmic chat velocity & sentiment detection…")
        moments = algorithmic_detect(messages, clip_duration=clip_duration, max_moments=max_moments)

    peak_mps = max((m.peak_mps for m in moments), default=0.0)

    analysis = ChatAnalysis(
        url=url,
        platform=meta.get("platform", detect_platform(url)),
        stream_title=meta.get("title", ""),
        channel=meta.get("channel", ""),
        total_messages=len(messages),
        duration_seconds=duration,
        avg_mps=avg_mps,
        peak_mps=peak_mps,
        moments=moments,
        method=method_used,
        ai_provider=ai_provider or cfg.provider if method_used == "ai" else None,
        ai_model=active_model,
    )

    # Persist summary
    summary_file = output_dir / f"analysis_{method_used}.json"
    summary_file.write_text(json.dumps(analysis.model_dump(), indent=2, ensure_ascii=False), "utf-8")

    return analysis
