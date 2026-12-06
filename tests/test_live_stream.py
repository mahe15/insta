import asyncio
import json
from pathlib import Path
from unittest.mock import AsyncMock, patch

import pytest
from cliper import media, remote_media
from cliper.config import Config
from cliper.models import Analysis, Clip, Preferences, Transcript
from cliper.pipeline import Pipeline


def test_preferences_live_stream_fields():
    prefs = Preferences()
    assert prefs.live_mode == "past"
    assert prefs.live_past_minutes == 30
    assert prefs.live_capture_minutes == 15
    assert prefs.live_from_start is False

    custom = Preferences(live_mode="past", live_past_minutes=45, live_capture_minutes=30, live_from_start=True)
    assert custom.live_mode == "past"
    assert custom.live_past_minutes == 45
    assert custom.live_capture_minutes == 30
    assert custom.live_from_start is True

    with pytest.raises(Exception):
        Preferences(live_capture_minutes=0)  # ge=1

    with pytest.raises(Exception):
        Preferences(live_past_minutes=0)  # ge=1

    with pytest.raises(Exception):
        Preferences(live_capture_minutes=200)  # le=180


def test_remote_media_arguments_live_filtering(cfg):
    url = "https://youtube.com/watch?v=live123"
    args_normal = remote_media.arguments(url, cfg, "test", filter_duration=True, allow_live=False)
    assert any("!is_live" in arg for arg in args_normal)

    args_live = remote_media.arguments(url, cfg, "test", filter_duration=True, allow_live=True)
    assert not any("!is_live" in arg for arg in args_live)


@pytest.mark.asyncio
async def test_remote_media_metadata_detects_live(cfg, tmp_path, monkeypatch):
    url = "https://youtube.com/watch?v=live123"
    info_json = {
        "id": "live123",
        "title": "🔴 Epic 24/7 Gaming Live Stream",
        "is_live": True,
        "live_status": "is_live",
        "duration": None,
        "extractor": "youtube",
        "language": "en",
    }

    async def mock_execute(args, directory, cfg, cancelled, timeout=600):
        (directory / "source.info.json").write_text(json.dumps(info_json), encoding="utf-8")

    monkeypatch.setattr(remote_media, "execute", mock_execute)

    prefs = Preferences(live_mode="live_edge", live_capture_minutes=20)
    meta = await remote_media.metadata(url, tmp_path, cfg, lambda: False, prefs=prefs)

    assert meta["is_live"] is True
    assert meta["duration"] == 20 * 60
    assert meta["title"] == "🔴 Epic 24/7 Gaming Live Stream"
    assert meta["id"] == "live123"


@pytest.mark.asyncio
async def test_remote_media_metadata_past_mode(cfg, tmp_path, monkeypatch):
    url = "https://youtube.com/watch?v=live123"
    info_json = {
        "id": "live123",
        "title": "🔴 Epic 24/7 Gaming Live Stream",
        "is_live": True,
        "live_status": "is_live",
        "duration": None,
        "extractor": "youtube",
        "language": "en",
    }

    async def mock_execute(args, directory, cfg, cancelled, timeout=600):
        (directory / "source.info.json").write_text(json.dumps(info_json), encoding="utf-8")

    monkeypatch.setattr(remote_media, "execute", mock_execute)

    prefs = Preferences(live_mode="past", live_past_minutes=45)
    meta = await remote_media.metadata(url, tmp_path, cfg, lambda: False, prefs=prefs)

    assert meta["is_live"] is True
    assert meta["duration"] == 45 * 60


@pytest.mark.asyncio
async def test_remote_media_metadata_rejects_upcoming_stream(cfg, tmp_path, monkeypatch):
    url = "https://youtube.com/watch?v=upcoming123"
    info_json = {
        "id": "upcoming123",
        "title": "Scheduled Live Event",
        "is_live": False,
        "live_status": "is_upcoming",
        "duration": None,
    }

    async def mock_execute(args, directory, cfg, cancelled, timeout=600):
        (directory / "source.info.json").write_text(json.dumps(info_json), encoding="utf-8")

    monkeypatch.setattr(remote_media, "execute", mock_execute)

    with pytest.raises(ValueError, match="upcoming / scheduled"):
        await remote_media.metadata(url, tmp_path, cfg, lambda: False)


@pytest.mark.asyncio
async def test_capture_livestream_generates_correct_args(cfg, tmp_path, monkeypatch):
    url = "https://youtube.com/watch?v=streamer"
    captured_args = []

    async def mock_run(args, cwd=None, timeout=None, cancelled=None):
        captured_args.extend(args)
        # Create dummy live_capture.mp4
        out_file = tmp_path / "live_capture.mp4"
        out_file.write_bytes(b"dummy video data " * 10000)

    monkeypatch.setattr(remote_media, "run", mock_run)
    monkeypatch.setattr(remote_media, "probe", AsyncMock(return_value={"duration": 600, "audio": True, "width": 1920, "height": 1080}))

    captured_file, info = await remote_media.capture_livestream(
        url, tmp_path, cfg, lambda: False, duration_seconds=600, live_from_start=False, live_mode="past"
    )

    assert captured_file.name == "live_capture.mp4"
    assert info["is_live"] is True
    assert "--downloader" in captured_args
    assert "all:ffmpeg" in captured_args
    assert "ffmpeg_i:-sseof -600 -t 600" in captured_args
    assert "--no-live-from-start" in captured_args


@pytest.mark.asyncio
async def test_pipeline_analyze_handles_live_stream(cfg, tmp_path, clip, monkeypatch):
    url = "https://youtube.com/watch?v=stream123"
    pipeline = Pipeline(cfg)
    job_dir = tmp_path / "job_1"
    job_dir.mkdir(parents=True)

    dummy_mp4 = job_dir / "live_capture.mp4"
    dummy_mp4.write_bytes(b"dummy live video stream content " * 5000)

    # Mock metadata returning live stream
    monkeypatch.setattr(
        remote_media,
        "metadata",
        AsyncMock(return_value={"id": "stream123", "title": "Championship Finals", "is_live": True, "duration": 900}),
    )
    # Mock capture_livestream
    monkeypatch.setattr(
        remote_media,
        "capture_livestream",
        AsyncMock(return_value=(dummy_mp4, {"duration": 900, "audio": True, "width": 1920, "height": 1080, "is_live": True})),
    )
    # Mock transcribe
    dummy_transcript = Transcript(
        language="en",
        duration=900,
        segments=[
            {"start": 0.0, "end": 20.0, "text": "Unbelievable play by the team right here!", "words": [
                {"start": 0.0, "end": 5.0, "text": "Unbelievable"},
                {"start": 5.0, "end": 10.0, "text": "play"},
                {"start": 10.0, "end": 20.0, "text": "here!"}
            ]}
        ],
    )
    monkeypatch.setattr(media, "transcribe", AsyncMock(return_value=dummy_transcript))
    # Mock selection
    dummy_analysis = Analysis(title="Championship Finals", duration=900, language="en", method="test", clips=[clip])
    monkeypatch.setattr("cliper.pipeline.select", AsyncMock(return_value=dummy_analysis))

    prefs = Preferences(live_capture_minutes=15)
    progress_messages = []
    async def track_progress(msg):
        progress_messages.append(msg)

    result = await pipeline.analyze(url, job_dir, prefs, track_progress, lambda: False)

    assert result.title == "Championship Finals"
    assert len(result.clips) == 1
    assert any("Live stream detected" in msg for msg in progress_messages)

    # Check that source.json was persisted with is_live: True
    source_json = json.loads((job_dir / "source.json").read_text(encoding="utf-8"))
    assert source_json["is_live"] is True
    assert source_json["kind"] == "local"
    assert source_json["path"] == str(dummy_mp4)


def test_validate_url_accepts_kick_and_twitch_without_scheme(cfg):
    assert media.validate_url("kick.com/xqc", cfg) == "https://kick.com/xqc"
    assert media.validate_url("www.twitch.tv/esl_dota2", cfg) == "https://www.twitch.tv/esl_dota2"
    assert media.validate_url("http://kick.com/streamer", cfg) == "https://kick.com/streamer"


@pytest.mark.asyncio
async def test_offline_channel_raises_clean_message(cfg, tmp_path, monkeypatch):
    async def mock_execute(args, directory, cfg, cancelled, timeout=600):
        raise RuntimeError("python.exe failed (exit 1): ERROR: [twitch:stream] channel: The channel is not currently live")

    monkeypatch.setattr(remote_media, "execute", mock_execute)

    with pytest.raises(ValueError, match="channel is not currently live"):
        await remote_media.metadata("https://twitch.tv/channel", tmp_path, cfg, lambda: False)


@pytest.mark.asyncio
async def test_kick_live_stream_past_capture(cfg, tmp_path, monkeypatch):
    url = "https://kick.com/xqc"
    captured_args = []

    async def mock_run(args, cwd=None, timeout=None, cancelled=None):
        captured_args.extend(args)
        out_file = tmp_path / "live_capture.mp4"
        out_file.write_bytes(b"dummy kick stream content " * 5000)

    monkeypatch.setattr(remote_media, "run", mock_run)
    monkeypatch.setattr(remote_media, "probe", AsyncMock(return_value={"duration": 180, "audio": True, "width": 1920, "height": 1080}))

    # Requesting 900s on Kick live in past mode is capped to 180s to prevent 15m real-time wait
    captured_file, info = await remote_media.capture_livestream(
        url, tmp_path, cfg, lambda: False, duration_seconds=900, live_mode="past", elapsed_seconds=5000.0
    )

    assert captured_file.name == "live_capture.mp4"
    assert info["is_live"] is True
    assert "--downloader" in captured_args
    assert "all:ffmpeg" in captured_args
    assert "ffmpeg_i:-sseof -180 -t 180" in captured_args
