"""Tests for scalable multi-account Instagram OAuth, Graph API publishing, and public connect routes."""
import base64
import hashlib
import hmac
import json
import time
from unittest.mock import AsyncMock, patch

import httpx
import pytest
from fastapi.testclient import TestClient

from cliper.instagram_graph import (
    InstagramAccountStore,
    InstagramGraphClient,
    build_instagram_auth_url,
    refresh_expiring_tokens,
    save_instagram_app_config,
)
from cliper.publishing import InstagramPublisher, PublishStore
from cliper.storage import Store
from cliper.web import create_app


def _make_signed_request(payload: dict, secret: str) -> str:
    raw_payload = base64.urlsafe_b64encode(json.dumps(payload).encode("utf-8")).decode("ascii").rstrip("=")
    sig = hmac.new(secret.encode("utf-8"), raw_payload.encode("utf-8"), hashlib.sha256).digest()
    raw_sig = base64.urlsafe_b64encode(sig).decode("ascii").rstrip("=")
    return f"{raw_sig}.{raw_payload}"


@pytest.fixture
def ig_web(cfg, monkeypatch):
    monkeypatch.delenv("INSTAGRAM_APP_ID", raising=False)
    monkeypatch.delenv("INSTAGRAM_APP_SECRET", raising=False)
    monkeypatch.delenv("META_APP_ID", raising=False)
    monkeypatch.delenv("META_APP_SECRET", raising=False)
    monkeypatch.delenv("PUBLIC_MEDIA_BASE_URL", raising=False)
    cfg.owners = {7}
    app = create_app(cfg, start_engine=False, token="test-key", project_root=cfg.data_dir)
    save_instagram_app_config(
        {
            "instagram_app_id": "ig-app-123",
            "instagram_app_secret": "ig-secret-xyz",
            "meta_app_id": "meta-app-456",
            "meta_app_secret": "meta-secret-abc",
            "unified_config_id": "cfg-999",
            "redirect_uri": "https://studio.example.com/ig/callback",
            "webhook_verify_token": "verify-me-123",
            "graph_version": "v23.0",
        },
        cfg.data_dir,
    )
    with TestClient(app) as client:
        res = client.post("/api/session", json={"key": "test-key"})
        assert res.status_code == 200
        client.headers["X-CSRF-Token"] = res.json()["csrf"]
        yield client, app.state.store, cfg


def test_account_store_scales_to_120_accounts_and_masks_tokens(cfg):
    store = Store(cfg.data_dir)
    ig_store = InstagramAccountStore(store)
    for i in range(120):
        ig_store.upsert_account(
            ig_user_id=str(17841400000000000 + i),
            access_token=f"IGAA_SECRET_TOKEN_{i}_LONG_VALUE",
            username=f"creator_{i}",
            name=f"Creator {i}",
            niche="finance" if i % 2 == 0 else "tech",
            tags=["batch1"] if i < 60 else ["batch2"],
            token_expires_at=time.time() + (5 * 86400 if i < 10 else 45 * 86400),
        )

    counts = ig_store.count_accounts()
    assert counts["total"] == 120
    assert counts["active"] == 120
    assert counts["expiring_soon"] == 10

    listed = ig_store.list_accounts(search="creator_11", limit=500)
    assert any(a["username"] == "creator_11" for a in listed)
    for row in listed:
        assert "access_token" not in row
        assert row["token_preview"].startswith("IGAA_S")
        assert "IGAA_SECRET_TOKEN_" not in json.dumps(row)

    finance = ig_store.list_accounts(tag="finance", limit=500)
    assert len(finance) == 60


async def test_batch_token_refresh_refreshes_expiring_accounts(cfg):
    store = Store(cfg.data_dir)
    ig_store = InstagramAccountStore(store)
    for i in range(3):
        ig_store.upsert_account(
            ig_user_id=str(9000 + i),
            access_token=f"old-tok-{i}",
            username=f"user_{i}",
            token_expires_at=time.time() + 3 * 86400,
        )
        # Pretend last refresh was 2 days ago
        with store.connect() as db:
            db.execute("UPDATE instagram_accounts SET last_refreshed_at=? WHERE ig_user_id=?", (time.time() - 2 * 86400, str(9000 + i)))

    def handler(req: httpx.Request) -> httpx.Response:
        assert req.url.path == "/refresh_access_token"
        old = req.url.params["access_token"]
        return httpx.Response(200, json={"access_token": f"new-{old}", "expires_in": 5184000})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        summary = await refresh_expiring_tokens(ig_store, http_client=client)

    assert summary == {"checked": 3, "refreshed": 3, "failed": 0}
    creds = ig_store.get_credentials("user_0")
    assert creds["access_token"] == "new-old-tok-0"


def test_public_connect_page_accessible_over_tunnel_while_api_stays_locked(cfg):
    app = create_app(cfg, start_engine=False, token="test-key", project_root=cfg.data_dir)
    save_instagram_app_config(
        {"instagram_app_id": "ig-1", "instagram_app_secret": "sec-1", "redirect_uri": "https://tunnel.trycloudflare.com/ig/callback"},
        cfg.data_dir,
    )
    with TestClient(app) as client:
        # Public connect page works even with an external tunnel Host and no session cookie
        r = client.get("/ig/connect", headers={"Host": "tunnel.trycloudflare.com"})
        assert r.status_code == 200
        assert "Continue with Instagram" in r.text

        # Admin Studio API still strictly blocks external Host and unauthenticated access
        assert client.get("/api/instagram/accounts", headers={"Host": "tunnel.trycloudflare.com"}).status_code == 403
        assert client.get("/api/instagram/accounts").status_code == 401

    # Also verify connect page renders an enabled primary Facebook button when only Meta App ID/Secret are set
    app2 = create_app(cfg, start_engine=False, token="test-key", project_root=cfg.data_dir)
    save_instagram_app_config(
        {
            "instagram_app_id": "",
            "instagram_app_secret": "",
            "meta_app_id": "meta-1",
            "meta_app_secret": "meta-sec-1",
            "redirect_uri": "https://localhost:8788/ig/callback",
        },
        cfg.data_dir,
    )
    with TestClient(app2) as client2:
        r2 = client2.get("/ig/connect")
        assert r2.status_code == 200
        assert 'value="facebook" class="btn primary"' in r2.text
        assert "disabled>" not in r2.text
        assert "OAuth App is not configured yet" not in r2.text


def test_oauth_authorize_and_callback_flow_and_state_replay_protection(ig_web):
    client, store, cfg = ig_web

    # Start OAuth via /ig/authorize (no redirect follow)
    auth_resp = client.get("/ig/authorize?account=mybrand&niche=money&login_type=instagram", follow_redirects=False)
    assert auth_resp.status_code == 302
    loc = auth_resp.headers["location"]
    assert "https://www.instagram.com/oauth/authorize?" in loc
    assert "client_id=ig-app-123" in loc

    # Extract state from location
    from urllib.parse import parse_qs, urlsplit
    state = parse_qs(urlsplit(loc).query)["state"][0]

    mock_exchange = AsyncMock(
        return_value={
            "access_token": "long-lived-ig-token-999",
            "token_type": "bearer",
            "expires_at": time.time() + 5184000,
            "ig_user_id": "17841499999999",
            "login_type": "instagram",
            "profile": {
                "user_id": "17841499999999",
                "username": "wealth_daily",
                "name": "Wealth Daily",
                "account_type": "BUSINESS",
                "profile_picture_url": "https://cdn.example.com/pic.jpg",
                "followers_count": 42000,
                "media_count": 180,
            },
        }
    )

    with patch.object(InstagramGraphClient, "exchange_instagram_code", mock_exchange):
        cb = client.get(f"/ig/callback?code=AUTH_CODE_123%23_&state={state}")
    assert cb.status_code == 200
    assert "@wealth_daily" in cb.text

    # Replaying same state must fail
    replay = client.get(f"/ig/callback?code=AUTH_CODE_123&state={state}")
    assert replay.status_code == 400

    # Account appears in authenticated Studio API with masked token
    acc_resp = client.get("/api/instagram/accounts")
    assert acc_resp.status_code == 200
    accts = acc_resp.json()["accounts"]
    assert len(accts) == 1
    assert accts[0]["account_key"] == "mybrand"
    assert accts[0]["username"] == "wealth_daily"
    assert "long-lived-ig-token-999" not in acc_resp.text


def test_unified_login_auth_url_uses_config_id(cfg):
    url, redirect = build_instagram_auth_url(
        {"meta_app_id": "meta-1", "unified_config_id": "cfg-77", "redirect_uri": "https://app.example.com/ig/callback", "graph_version": "v23.0"},
        state="st-1",
        login_type="unified",
    )
    assert "https://www.facebook.com/v23.0/dialog/oauth?" in url
    assert "config_id=cfg-77" in url
    assert redirect == "https://app.example.com/ig/callback"


def test_meta_deauth_delete_and_webhook_callbacks(ig_web):
    client, store, cfg = ig_web
    ig_store = InstagramAccountStore(store)
    ig_store.upsert_account(ig_user_id="555000111", access_token="tok-1", username="target_acct")

    # Webhook verification
    assert client.get("/ig/webhook?hub.mode=subscribe&hub.verify_token=wrong&hub.challenge=abc").status_code == 403
    ok_hook = client.get("/ig/webhook?hub.mode=subscribe&hub.verify_token=verify-me-123&hub.challenge=xyz987")
    assert ok_hook.status_code == 200 and ok_hook.text == "xyz987"

    # Deauth callback with valid signature
    sr_deauth = _make_signed_request({"user_id": "555000111"}, "ig-secret-xyz")
    assert client.post("/ig/deauth", data={"signed_request": sr_deauth}).status_code == 200
    assert ig_store.get_account("target_acct")["status"] == "deauthorized"

    # Data deletion callback removes account completely
    sr_del = _make_signed_request({"user_id": "555000111"}, "ig-secret-xyz")
    del_resp = client.post("/ig/delete", data={"signed_request": sr_del})
    assert del_resp.status_code == 200
    body = del_resp.json()
    assert "confirmation_code" in body and "/ig/delete/status/" in body["url"]
    assert ig_store.find_account("target_acct") is None
    assert client.get(f"/ig/delete/status/{body['confirmation_code']}").status_code == 200


def test_bulk_schedule_across_105_accounts(ig_web, tmp_path):
    client, store, cfg = ig_web
    ig_store = InstagramAccountStore(store)
    for i in range(105):
        ig_store.upsert_account(
            ig_user_id=str(800000 + i),
            access_token=f"tok-{i}",
            username=f"scale_{i}",
        )

    video = tmp_path / "reel.mp4"
    video.write_bytes(b"mp4bytes")
    start_ts = time.time() + 3600
    res = client.post(
        "/api/instagram/bulk-schedule",
        json={
            "accounts": "all",
            "paths": [str(video)],
            "caption": "Scaled Reel",
            "hashtags": ["growth", "ai"],
            "start_at": start_ts,
            "stagger_seconds": 30,
        },
    )
    assert res.status_code == 200
    data = res.json()
    assert data["scheduled_count"] == 105
    assert data["publications"][0]["due"] == pytest.approx(start_ts)
    assert data["publications"][104]["due"] == pytest.approx(start_ts + 104 * 30)


async def test_oauth_resumable_reel_publish_without_public_url(cfg, monkeypatch):
    monkeypatch.delenv("PUBLIC_MEDIA_BASE_URL", raising=False)
    store = Store(cfg.data_dir)
    pub = PublishStore(store)
    ig_store = InstagramAccountStore(store)
    ig_store.upsert_account(
        ig_user_id="178414000099",
        access_token="oauth-tok-abc",
        username="reel_tester",
        token_expires_at=time.time() + 30 * 86400,
    )
    video = cfg.data_dir / "clip.mp4"
    video.write_bytes(b"0" * 128)
    post = pub.add(0, 0, "resumable-test", "f1", "reel_tester", [str(video)], "Hello IG", ["reels"], auto=True)
    claimed = pub.claim(platform="instagram")
    assert claimed is not None

    with patch.object(InstagramGraphClient, "publish_reel", AsyncMock(return_value="media-resumable-1")) as mock_pub:
        publisher = InstagramPublisher(pub, cfg=cfg)
        media_id = await publisher.process(claimed)

    assert media_id == "media-resumable-1"
    assert pub.get(post["id"])["state"] == "published"
    assert mock_pub.await_args.kwargs["video_path"] == video.resolve()


def test_instagram_login_never_falls_back_to_meta_app_id(cfg, monkeypatch):
    monkeypatch.delenv("INSTAGRAM_APP_ID", raising=False)
    monkeypatch.delenv("INSTAGRAM_APP_SECRET", raising=False)
    monkeypatch.delenv("META_APP_ID", raising=False)
    monkeypatch.delenv("META_APP_SECRET", raising=False)

    with pytest.raises(ValueError, match="Instagram App ID"):
        build_instagram_auth_url(
            {"meta_app_id": "1173873158419318", "redirect_uri": "https://studio.example.com/ig/callback"},
            state="st-bad",
            login_type="instagram",
        )


def test_auto_login_type_uses_meta_when_instagram_id_absent_and_requires_secret(cfg, monkeypatch):
    monkeypatch.delenv("INSTAGRAM_APP_ID", raising=False)
    monkeypatch.delenv("INSTAGRAM_APP_SECRET", raising=False)
    monkeypatch.delenv("META_APP_ID", raising=False)
    monkeypatch.delenv("META_APP_SECRET", raising=False)
    monkeypatch.delenv("INSTAGRAM_REDIRECT_URI", raising=False)

    app = create_app(cfg, start_engine=False, token="test-key", project_root=cfg.data_dir)
    save_instagram_app_config(
        {
            "instagram_app_id": "",
            "instagram_app_secret": "",
            "meta_app_id": "1173873158419318",
            "meta_app_secret": "",
            "redirect_uri": "https://localhost:8788/ig/callback",
        },
        cfg.data_dir,
    )
    with TestClient(app) as client:
        res = client.post("/api/session", json={"key": "test-key"})
        client.headers["X-CSRF-Token"] = res.json()["csrf"]

        # Missing secret fails cleanly before redirecting to Instagram/Meta
        bad_auth = client.get("/api/instagram/auth-url?login_type=auto")
        assert bad_auth.status_code == 400
        assert "Meta App Secret" in bad_auth.json()["detail"]

        # Public /ig/connect shows missing secret + localhost SSL warning
        page = client.get("/ig/connect")
        assert page.status_code == 200
        assert "Meta App Secret" in page.text
        assert "Invalid platform app" in page.text
        assert "https://localhost" in page.text

        # Saving Meta App Secret + http://localhost redirect makes Facebook login auto-selected
        put_res = client.put(
            "/api/instagram/config",
            json={"meta_app_secret": "meta-sec-999", "redirect_uri": "http://localhost:8788/ig/callback"},
        )
        assert put_res.status_code == 200

        cfg_res = client.get("/api/instagram/config")
        assert cfg_res.status_code == 200
        cfg_json = cfg_res.json()
        assert cfg_json["meta_login_ready"] is True
        assert cfg_json["ig_login_ready"] is False
        assert cfg_json["recommended_login_type"] == "facebook"

        auth_res = client.get("/api/instagram/auth-url?login_type=auto")
        assert auth_res.status_code == 200
        assert auth_res.json()["login_type"] == "facebook"
        assert "https://www.facebook.com/" in auth_res.json()["auth_url"]
        assert "instagram.com/oauth/authorize" not in auth_res.json()["auth_url"]


def test_instagram_auth_url_single_client_id_encoding_validation_and_logging(caplog):
    from urllib.parse import parse_qs, urlsplit

    secret = "super-secret-ig-value-999"
    cfg_dict = {
        "instagram_app_id": "17421550779212541742155077921254",
        "instagram_app_secret": secret,
        "meta_app_id": "1173873158419318",
        "redirect_uri": "https://studio.example.com/ig/callback",
    }
    with caplog.at_level("INFO", logger="cliper.instagram_graph"):
        auth_url, resolved_redirect = build_instagram_auth_url(
            cfg_dict,
            state="state-abc-123",
            login_type="instagram",
        )

    assert resolved_redirect == "https://studio.example.com/ig/callback"
    parsed = urlsplit(auth_url)
    assert parsed.scheme == "https"
    assert parsed.netloc == "www.instagram.com"
    assert parsed.path == "/oauth/authorize"

    query_params = parse_qs(parsed.query)
    # client_id occurs exactly once and contains only the single deduplicated Instagram App ID
    assert query_params["client_id"] == ["1742155077921254"]
    assert parsed.query.count("client_id=") == 1
    assert "17421550779212541742155077921254" not in auth_url
    assert "1173873158419318" not in auth_url
    assert "redirect_uri=https%3A%2F%2Fstudio.example.com%2Fig%2Fcallback" in parsed.query
    assert query_params["redirect_uri"] == ["https://studio.example.com/ig/callback"]
    assert query_params["state"] == ["state-abc-123"]
    assert query_params["response_type"] == ["code"]

    # Generated URL is logged without leaking App Secret
    assert auth_url in caplog.text
    assert secret not in caplog.text


def test_instagram_auth_url_validation_errors():
    # Missing Instagram App ID
    with pytest.raises(ValueError, match="Configure Instagram App ID"):
        build_instagram_auth_url(
            {"instagram_app_id": "", "instagram_app_secret": "sec", "redirect_uri": "https://studio.example.com/ig/callback"},
            state="st-1",
            login_type="instagram",
        )

    # Missing Instagram App Secret
    with pytest.raises(ValueError, match="Instagram App Secret"):
        build_instagram_auth_url(
            {"instagram_app_id": "1742155077921254", "instagram_app_secret": "", "redirect_uri": "https://studio.example.com/ig/callback"},
            state="st-1",
            login_type="instagram",
        )

    # Non-HTTPS redirect URI rejected for Instagram Login
    with pytest.raises(ValueError, match="https://"):
        build_instagram_auth_url(
            {"instagram_app_id": "1742155077921254", "instagram_app_secret": "sec", "redirect_uri": "http://localhost:8788/ig/callback"},
            state="st-1",
            login_type="instagram",
        )

    # Redirect URI mismatch with registered Meta URI rejected
    with pytest.raises(ValueError, match="match"):
        build_instagram_auth_url(
            {"instagram_app_id": "1742155077921254", "instagram_app_secret": "sec", "redirect_uri": "https://studio.example.com/ig/callback"},
            state="st-1",
            redirect_uri="https://other.example.com/ig/callback",
            login_type="instagram",
        )


def test_save_instagram_app_config_deduplicates_pasted_app_id(cfg, monkeypatch):
    monkeypatch.delenv("INSTAGRAM_APP_ID", raising=False)
    saved = save_instagram_app_config(
        {"instagram_app_id": "17421550779212541742155077921254", "instagram_app_secret": "sec-1"},
        cfg.data_dir,
    )
    assert saved["instagram_app_id"] == "1742155077921254"


async def test_supabase_account_sync_and_auth_routing(cfg, monkeypatch):
    from cliper.instagram_graph import sync_accounts_from_supabase

    monkeypatch.setenv("SUPABASE_URL", "https://demo123.supabase.co")
    monkeypatch.setenv("SUPABASE_IG_FUNCTION_URL", "https://demo123.supabase.co/functions/v1/cliper-ig")
    monkeypatch.setenv("SUPABASE_SERVICE_ROLE_KEY", "srv-key-123")
    monkeypatch.setenv("CLIPER_SYNC_SECRET", "sync-secret-123")

    store = Store(cfg.data_dir)
    ig_store = InstagramAccountStore(store)

    def handler(req: httpx.Request) -> httpx.Response:
        assert req.headers.get("x-cliper-key") == "sync-secret-123"
        assert req.url.path.endswith("/api/accounts")
        assert req.url.params.get("include_tokens") == "1"
        return httpx.Response(
            200,
            json={
                "ok": True,
                "accounts": [
                    {
                        "account_key": "creator_one",
                        "ig_user_id": "17841411112222",
                        "username": "creator_one",
                        "name": "Creator One",
                        "account_type": "CREATOR",
                        "login_type": "instagram",
                        "access_token": "IG_TOKEN_REMOTE_1",
                        "scopes": ["instagram_business_basic", "instagram_business_content_publish"],
                        "token_expires_at": int(time.time() + 45 * 86400),
                        "status": "active",
                        "niche": "tech",
                        "tags": ["tech"],
                    }
                ],
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        res = await sync_accounts_from_supabase(ig_store, http_client=client)

    assert res["synced_count"] == 1
    creds = ig_store.get_credentials("creator_one")
    assert creds["ig_user_id"] == "17841411112222"
    assert creds["access_token"] == "IG_TOKEN_REMOTE_1"
    assert creds["niche"] == "tech"

    # Studio API routes /api/instagram/auth-url through Supabase when redirect_uri matches Supabase callback
    app = create_app(cfg, start_engine=False, token="test-key", project_root=cfg.data_dir)
    save_instagram_app_config(
        {
            "instagram_app_id": "1742155077921254",
            "instagram_app_secret": "ig-sec-123",
            "redirect_uri": "https://demo123.supabase.co/functions/v1/cliper-ig/ig/callback",
        },
        cfg.data_dir,
    )
    with TestClient(app) as client:
        sess = client.post("/api/session", json={"key": "test-key"})
        client.headers["X-CSRF-Token"] = sess.json()["csrf"]
        cfg_resp = client.get("/api/instagram/config").json()
        assert cfg_resp["supabase_configured"] is True
        assert cfg_resp["supabase_connect_url"] == "https://demo123.supabase.co/functions/v1/cliper-ig/ig/connect"
        auth_resp = client.get("/api/instagram/auth-url?login_type=instagram").json()
        assert auth_resp["via"] == "supabase"
        assert auth_resp["auth_url"].startswith("https://demo123.supabase.co/functions/v1/cliper-ig/ig/authorize?")
        assert "return_to=" in auth_resp["auth_url"]
