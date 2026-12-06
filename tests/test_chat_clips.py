"""Tests for the Chat-Based Clip Finder engine and API."""
from pathlib import Path
from contextlib import asynccontextmanager
import pytest
from cliper.chat_clips import (
    ChatMessage,
    ChatMoment,
    algorithmic_detect,
    detect_platform,
    ai_detect,
)


def test_detect_platform():
    assert detect_platform("https://kick.com/video/371f0495-9aaa-4e7a-b88e-22b50c6194b0") == "kick"
    assert detect_platform("https://kick.com/xqc") == "kick"
    assert detect_platform("https://www.twitch.tv/videos/123456789") == "twitch"
    assert detect_platform("https://twitch.tv/shroud") == "twitch"
    assert detect_platform("https://www.youtube.com/watch?v=dQw4w9WgXcQ") == "youtube"
    assert detect_platform("https://youtu.be/dQw4w9WgXcQ") == "youtube"
    assert detect_platform("https://unknown-streaming.com/video") == "unknown"


def test_algorithmic_spike_detection():
    # Build synthetic chat stream with a baseline and a huge spike
    messages = []
    # 0s to 300s: baseline (1 message every 5s)
    for t in range(0, 300, 5):
        messages.append(ChatMessage(
            timestamp=float(t),
            author=f"user_{t}",
            text="regular chat conversation here",
        ))

    # At 150s: a massive burst of 50 messages in 10s with high excitement and emotes
    for i in range(50):
        messages.append(ChatMessage(
            timestamp=150.0 + (i * 0.2),
            author=f"hype_user_{i}",
            text="LETS GOOOOO KEKW POG WHAT A CLUTCH NO WAY OMG!!!",
            is_emote=True,
        ))

    messages.sort(key=lambda m: m.timestamp)

    moments = algorithmic_detect(messages, clip_duration=60.0, max_moments=5)

    assert len(moments) >= 1
    # Ranked by score: top moment is the massive 150s spike
    top = moments[0]
    assert 140.0 <= top.timestamp <= 165.0
    assert top.score >= 80.0
    assert top.peak_mps >= 3.0
    assert any("POG" in e or "KEKW" in e for e in top.top_emotes)
    assert top.method == "algorithmic"
    assert top.start <= top.timestamp <= top.end


@pytest.mark.asyncio
async def test_ai_detect_with_mock(monkeypatch):
    from cliper.config import Config
    cfg = Config(data_dir=Path("scratch/test_chat_api_tmp"), provider="heuristic")

    messages = [
        ChatMessage(timestamp=100.0, author="user1", text="LETS GO POG"),
        ChatMessage(timestamp=101.0, author="user2", text="OMG WHAT A PLAY"),
        ChatMessage(timestamp=102.0, author="user3", text="KEKW NO WAY"),
    ]
    # Add surrounding context
    for i in range(30):
        messages.append(ChatMessage(timestamp=float(i * 10), author=f"u_{i}", text="chatting"))
    messages.sort(key=lambda m: m.timestamp)

    mock_ai_json = '{"moments": [{"timestamp": 101.0, "headline": "Insane Clutch", "reason": "Chat went crazy", "score": 95, "top_emotes": ["POG", "KEKW"]}]}'

    class MockClient:
        async def text(self, instructions, prompt, max_tokens):
            return mock_ai_json

    @asynccontextmanager
    async def mock_editorial_client(cfg, settings):
        yield MockClient()

    monkeypatch.setattr("cliper.providers.editorial_client", mock_editorial_client)

    moments = await ai_detect(
        messages=messages,
        meta={"platform": "kick", "title": "Test Stream"},
        cfg=cfg,
        provider="heuristic",
        clip_duration=60.0,
        max_moments=3,
    )

    assert len(moments) == 1
    assert moments[0].timestamp == 101.0
    assert moments[0].headline == "Insane Clutch"
    assert moments[0].method == "ai"
    assert moments[0].score == 95.0


def test_api_chat_clips_endpoints():
    from cliper.config import Config
    from cliper.storage import Store
    from cliper.web import create_app
    from fastapi.testclient import TestClient

    base_dir = Path("scratch/test_chat_api_tmp")
    base_dir.mkdir(parents=True, exist_ok=True)

    cfg = Config(data_dir=base_dir / "data", token="test-token", owners={0})
    store = Store(cfg.data_dir)
    store.save_prefs(0, store.prefs(0))

    app = create_app(cfg, start_engine=False, token="test-token")
    client = TestClient(app, cookies={"cliper_session": "test-session"})

    # Session auth
    res_login = client.post("/api/session", json={"key": "test-token"})
    assert res_login.status_code == 200
    csrf = res_login.json()["csrf"]

    # Test jobs listing
    res_jobs = client.get("/api/chat-clips/jobs", headers={"X-CSRF-Token": csrf})
    assert res_jobs.status_code == 200
    assert isinstance(res_jobs.json(), list)
