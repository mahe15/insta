"""Scalable multi-account Instagram Graph API client, OAuth manager, and token lifecycle service."""
from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import json
import logging
import os
import re
import secrets
import time
import uuid
from pathlib import Path
from typing import Any
from urllib.parse import urlencode, urlsplit, urlunsplit

import httpx

from .storage import Store

log = logging.getLogger("cliper.instagram_graph")

INSTAGRAM_LOGIN_SCOPES = [
    "instagram_business_basic",
    "instagram_business_content_publish",
    "instagram_business_manage_comments",
    "instagram_business_manage_messages",
    "instagram_business_manage_insights",
]

FACEBOOK_LOGIN_SCOPES = [
    "instagram_basic",
    "instagram_content_publish",
    "instagram_manage_comments",
    "instagram_manage_insights",
    "instagram_manage_messages",
    "pages_show_list",
    "pages_read_engagement",
    "business_management",
]

DEFAULT_GRAPH_VERSION = "v23.0"


def _project_root(project_root: Path | str | None = None) -> Path:
    if project_root is not None:
        return Path(project_root).resolve()
    return Path(__file__).resolve().parent.parent


def _slugify_account_key(raw: str) -> str:
    cleaned = re.sub(r"[^a-z0-9_]+", "_", (raw or "").strip().lower()).strip("_")
    return (cleaned or "ig_account")[:48]


def _graph_base(login_type: str, version: str) -> str:
    if not re.fullmatch(r"v\d+\.\d+", version or ""):
        raise ValueError("Invalid Instagram Graph API version")
    host = "graph.facebook.com" if login_type in {"facebook", "unified"} else "graph.instagram.com"
    return f"https://{host}/{version}"


def _mask_token(token: str) -> str:
    if not token:
        return ""
    if len(token) <= 10:
        return "***"
    return f"{token[:6]}...{token[-4:]}"


def _normalize_app_id(raw: Any, label: str) -> str:
    """Validate and normalize an App ID, collapsing accidental pasted duplicates."""
    val = str(raw or "").strip()
    if not val:
        return ""
    if any(c.isspace() for c in val) or not re.fullmatch(r"[A-Za-z0-9_-]{2,64}", val):
        raise ValueError(f"Invalid {label}: expected a single App ID without spaces or query characters")
    dup = re.fullmatch(r"(\d{10,22})\1", val)
    if dup:
        log.warning("Detected duplicated %s (%s chars); collapsing to single App ID", label, len(val))
        return dup.group(1)
    return val


def get_instagram_app_config(project_root: Path | str | None = None) -> dict[str, Any]:
    """Load Meta/Instagram App OAuth configuration from JSON file + environment fallbacks."""
    root = _project_root(project_root)
    cfg_path = Path(os.getenv("INSTAGRAM_APP_CONFIG_FILE", str(root / "config" / "instagram_app.json")))
    data: dict[str, Any] = {}
    if cfg_path.is_file():
        try:
            loaded = json.loads(cfg_path.read_text("utf-8"))
            if isinstance(loaded, dict):
                data = loaded
        except Exception as exc:
            log.warning("Could not read %s: %s", cfg_path, exc)

    graph_version = (
        str(data.get("graph_version") or "").strip()
        or os.getenv("INSTAGRAM_GRAPH_VERSION", DEFAULT_GRAPH_VERSION).strip()
        or DEFAULT_GRAPH_VERSION
    )
    if not re.fullmatch(r"v\d+\.\d+", graph_version):
        graph_version = DEFAULT_GRAPH_VERSION

    scopes = data.get("scopes")
    if not isinstance(scopes, list) or not scopes:
        env_scopes = os.getenv("INSTAGRAM_SCOPES", "").strip()
        scopes = [s.strip() for s in env_scopes.split(",") if s.strip()] if env_scopes else list(INSTAGRAM_LOGIN_SCOPES)

    def _cfg_val(json_key: str, env_key: str) -> str:
        if json_key in data and data[json_key] is not None:
            return str(data[json_key]).strip()
        return os.getenv(env_key, "").strip()

    raw_ig_id = _cfg_val("instagram_app_id", "INSTAGRAM_APP_ID")
    raw_meta_id = _cfg_val("meta_app_id", "META_APP_ID")
    try:
        ig_app_id = _normalize_app_id(raw_ig_id, "instagram_app_id")
    except ValueError:
        ig_app_id = str(raw_ig_id).strip()
    try:
        meta_app_id = _normalize_app_id(raw_meta_id, "meta_app_id")
    except ValueError:
        meta_app_id = str(raw_meta_id).strip()

    return {
        "instagram_app_id": ig_app_id,
        "instagram_app_secret": _cfg_val("instagram_app_secret", "INSTAGRAM_APP_SECRET"),
        "meta_app_id": meta_app_id,
        "meta_app_secret": _cfg_val("meta_app_secret", "META_APP_SECRET"),
        "unified_config_id": _cfg_val("unified_config_id", "INSTAGRAM_UNIFIED_CONFIG_ID"),
        "redirect_uri": _cfg_val("redirect_uri", "INSTAGRAM_REDIRECT_URI"),
        "fb_redirect_uri": _cfg_val("fb_redirect_uri", "INSTAGRAM_FB_REDIRECT_URI"),
        "webhook_verify_token": _cfg_val("webhook_verify_token", "INSTAGRAM_WEBHOOK_VERIFY_TOKEN"),
        "public_media_base_url": _cfg_val("public_media_base_url", "PUBLIC_MEDIA_BASE_URL").rstrip("/"),
        "graph_version": graph_version,
        "scopes": scopes,
    }


def save_instagram_app_config(updates: dict[str, Any], project_root: Path | str | None = None) -> dict[str, Any]:
    """Persist Meta/Instagram App OAuth configuration safely."""
    root = _project_root(project_root)
    cfg_path = Path(os.getenv("INSTAGRAM_APP_CONFIG_FILE", str(root / "config" / "instagram_app.json")))
    current = get_instagram_app_config(root)

    allowed_str = {
        "instagram_app_id",
        "instagram_app_secret",
        "meta_app_id",
        "meta_app_secret",
        "unified_config_id",
        "redirect_uri",
        "fb_redirect_uri",
        "webhook_verify_token",
        "public_media_base_url",
        "graph_version",
    }
    for field in allowed_str:
        if field in updates and updates[field] is not None:
            val = str(updates[field]).strip()
            if any(c in val for c in "\r\n"):
                raise ValueError(f"Invalid value for {field}")
            if field in {"instagram_app_id", "meta_app_id"} and val:
                val = _normalize_app_id(val, field)
            if field == "graph_version" and val and not re.fullmatch(r"v\d+\.\d+", val):
                raise ValueError("Graph API version must look like v23.0")
            if field in {"redirect_uri", "fb_redirect_uri", "public_media_base_url"} and val:
                if not val.startswith(("https://", "http://localhost", "http://127.0.0.1")):
                    raise ValueError(f"{field} must be an https:// URL (or localhost for local dev)")
            current[field] = val.rstrip("/") if field == "public_media_base_url" else val

    if "scopes" in updates and isinstance(updates["scopes"], list):
        clean_scopes = [str(s).strip() for s in updates["scopes"] if str(s).strip()]
        if clean_scopes:
            current["scopes"] = clean_scopes

    cfg_path.parent.mkdir(parents=True, exist_ok=True)
    cfg_path.write_text(json.dumps(current, indent=2), encoding="utf-8")
    return current


class InstagramAccountStore:
    """SQLite-backed multi-account registry for 100+ OAuth-connected Instagram accounts."""

    def __init__(self, store: Store):
        self.store = store
        with store.connect() as db:
            db.executescript(
                """
                CREATE TABLE IF NOT EXISTS instagram_accounts (
                    account_key TEXT PRIMARY KEY,
                    ig_user_id TEXT NOT NULL UNIQUE,
                    username TEXT NOT NULL DEFAULT '',
                    name TEXT NOT NULL DEFAULT '',
                    account_type TEXT NOT NULL DEFAULT 'BUSINESS',
                    profile_picture_url TEXT NOT NULL DEFAULT '',
                    followers_count INTEGER NOT NULL DEFAULT 0,
                    media_count INTEGER NOT NULL DEFAULT 0,
                    login_type TEXT NOT NULL DEFAULT 'instagram',
                    page_id TEXT NOT NULL DEFAULT '',
                    access_token TEXT NOT NULL,
                    token_type TEXT NOT NULL DEFAULT 'bearer',
                    scopes TEXT NOT NULL DEFAULT '[]',
                    token_expires_at REAL,
                    last_refreshed_at REAL,
                    status TEXT NOT NULL DEFAULT 'active',
                    last_error TEXT NOT NULL DEFAULT '',
                    rate_limit_usage TEXT NOT NULL DEFAULT '{}',
                    niche TEXT NOT NULL DEFAULT '',
                    tags TEXT NOT NULL DEFAULT '[]',
                    owner INTEGER NOT NULL DEFAULT 0,
                    created_at REAL NOT NULL,
                    updated_at REAL NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_ig_accounts_status ON instagram_accounts(status);
                CREATE INDEX IF NOT EXISTS idx_ig_accounts_expires ON instagram_accounts(token_expires_at);

                CREATE TABLE IF NOT EXISTS instagram_oauth_states (
                    state TEXT PRIMARY KEY,
                    account_key TEXT NOT NULL DEFAULT '',
                    niche TEXT NOT NULL DEFAULT '',
                    tags TEXT NOT NULL DEFAULT '[]',
                    login_type TEXT NOT NULL DEFAULT 'instagram',
                    redirect_uri TEXT NOT NULL DEFAULT '',
                    owner INTEGER NOT NULL DEFAULT 0,
                    expires_at REAL NOT NULL
                );

                CREATE TABLE IF NOT EXISTS instagram_audit_log (
                    id TEXT PRIMARY KEY,
                    account_key TEXT NOT NULL DEFAULT '',
                    ig_user_id TEXT NOT NULL DEFAULT '',
                    action TEXT NOT NULL,
                    status TEXT NOT NULL,
                    detail TEXT NOT NULL DEFAULT '',
                    created_at REAL NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_ig_audit_created ON instagram_audit_log(created_at DESC);
                """
            )

    def _public_row(self, row: Any) -> dict[str, Any]:
        item = dict(row)
        raw_token = item.pop("access_token", "")
        item["token_preview"] = _mask_token(raw_token)
        item["token_configured"] = bool(raw_token)
        for json_col, default in (("scopes", []), ("tags", []), ("rate_limit_usage", {})):
            try:
                item[json_col] = json.loads(item.get(json_col) or json.dumps(default))
            except ValueError:
                item[json_col] = default
        expires_at = item.get("token_expires_at")
        item["expires_in_days"] = (
            round(max(0.0, (float(expires_at) - time.time()) / 86400.0), 1)
            if expires_at
            else None
        )
        return item

    def create_oauth_state(
        self,
        *,
        account_key: str = "",
        niche: str = "",
        tags: list[str] | None = None,
        login_type: str = "instagram",
        redirect_uri: str = "",
        owner: int = 0,
        ttl_seconds: int = 900,
    ) -> str:
        state = secrets.token_urlsafe(24)
        now = time.time()
        with self.store.connect() as db:
            db.execute("DELETE FROM instagram_oauth_states WHERE expires_at < ?", (now,))
            db.execute(
                """
                INSERT INTO instagram_oauth_states
                (state, account_key, niche, tags, login_type, redirect_uri, owner, expires_at)
                VALUES (?,?,?,?,?,?,?,?)
                """,
                (
                    state,
                    _slugify_account_key(account_key) if account_key.strip() else "",
                    niche.strip()[:64],
                    json.dumps(tags or []),
                    login_type if login_type in {"instagram", "facebook", "unified"} else "instagram",
                    redirect_uri,
                    owner,
                    now + ttl_seconds,
                ),
            )
        return state

    def consume_oauth_state(self, state: str) -> dict[str, Any] | None:
        if not state:
            return None
        now = time.time()
        with self.store.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT * FROM instagram_oauth_states WHERE state=?", (state,)).fetchone()
            if not row:
                return None
            db.execute("DELETE FROM instagram_oauth_states WHERE state=?", (state,))
            if row["expires_at"] < now:
                return None
            result = dict(row)
            try:
                result["tags"] = json.loads(result.get("tags") or "[]")
            except ValueError:
                result["tags"] = []
            return result

    def _allocate_account_key(self, db: Any, desired: str, ig_user_id: str) -> str:
        existing = db.execute(
            "SELECT account_key FROM instagram_accounts WHERE ig_user_id=?",
            (ig_user_id,),
        ).fetchone()
        if existing:
            return existing["account_key"]

        base = _slugify_account_key(desired)
        candidate = base
        idx = 2
        while db.execute("SELECT 1 FROM instagram_accounts WHERE account_key=?", (candidate,)).fetchone():
            suffix = f"_{idx}"
            candidate = base[: 48 - len(suffix)] + suffix
            idx += 1
        return candidate

    def upsert_account(
        self,
        *,
        ig_user_id: str,
        access_token: str,
        username: str = "",
        name: str = "",
        account_type: str = "BUSINESS",
        profile_picture_url: str = "",
        followers_count: int = 0,
        media_count: int = 0,
        login_type: str = "instagram",
        page_id: str = "",
        token_type: str = "bearer",
        scopes: list[str] | None = None,
        token_expires_at: float | None = None,
        account_key: str = "",
        niche: str = "",
        tags: list[str] | None = None,
        owner: int = 0,
    ) -> dict[str, Any]:
        if not re.fullmatch(r"\d+", str(ig_user_id or "")):
            raise ValueError("Instagram user ID must be numeric")
        if not access_token:
            raise ValueError("Access token cannot be empty")
        now = time.time()
        with self.store.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            existing = db.execute(
                "SELECT * FROM instagram_accounts WHERE ig_user_id=?",
                (str(ig_user_id),),
            ).fetchone()
            resolved_key = self._allocate_account_key(db, account_key or username or str(ig_user_id), str(ig_user_id))
            merged_tags = sorted(
                set(json.loads(existing["tags"]) if existing else [])
                | set(str(t).strip() for t in (tags or []) if str(t).strip())
            )
            resolved_niche = niche.strip() or (existing["niche"] if existing else "")
            if existing:
                db.execute(
                    """
                    UPDATE instagram_accounts
                    SET username=?, name=?, account_type=?, profile_picture_url=?,
                        followers_count=?, media_count=?, login_type=?, page_id=?,
                        access_token=?, token_type=?, scopes=?, token_expires_at=?,
                        last_refreshed_at=?, status='active', last_error='',
                        niche=?, tags=?, owner=?, updated_at=?
                    WHERE ig_user_id=?
                    """,
                    (
                        username or existing["username"],
                        name or existing["name"],
                        account_type or existing["account_type"],
                        profile_picture_url or existing["profile_picture_url"],
                        int(followers_count or 0),
                        int(media_count or 0),
                        login_type,
                        page_id,
                        access_token,
                        token_type,
                        json.dumps(scopes or json.loads(existing["scopes"] or "[]")),
                        token_expires_at,
                        now,
                        resolved_niche,
                        json.dumps(merged_tags),
                        owner,
                        now,
                        str(ig_user_id),
                    ),
                )
            else:
                db.execute(
                    """
                    INSERT INTO instagram_accounts (
                        account_key, ig_user_id, username, name, account_type, profile_picture_url,
                        followers_count, media_count, login_type, page_id, access_token, token_type,
                        scopes, token_expires_at, last_refreshed_at, status, last_error,
                        rate_limit_usage, niche, tags, owner, created_at, updated_at
                    ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,'active','','{}',?,?,?,?,?)
                    """,
                    (
                        resolved_key,
                        str(ig_user_id),
                        username,
                        name,
                        account_type,
                        profile_picture_url,
                        int(followers_count or 0),
                        int(media_count or 0),
                        login_type,
                        page_id,
                        access_token,
                        token_type,
                        json.dumps(scopes or []),
                        token_expires_at,
                        now,
                        resolved_niche,
                        json.dumps(merged_tags),
                        owner,
                        now,
                        now,
                    ),
                )
        self.log_event(resolved_key, str(ig_user_id), "oauth_connect", "ok", f"Connected @{username or ig_user_id} via {login_type}")
        return self.get_account(resolved_key)

    def get_account(self, account_key: str) -> dict[str, Any]:
        with self.store.connect() as db:
            row = db.execute("SELECT * FROM instagram_accounts WHERE account_key=?", (account_key,)).fetchone()
        if not row:
            raise ValueError(f"Instagram account '{account_key}' not found")
        return self._public_row(row)

    def find_account(self, key_or_username: str) -> dict[str, Any] | None:
        clean = (key_or_username or "").strip().lstrip("@").lower()
        if not clean:
            return None
        with self.store.connect() as db:
            row = db.execute(
                """
                SELECT * FROM instagram_accounts
                WHERE lower(account_key)=? OR lower(username)=? OR ig_user_id=?
                LIMIT 1
                """,
                (clean, clean, clean),
            ).fetchone()
        return self._public_row(row) if row else None

    def get_credentials(self, key_or_username: str) -> dict[str, Any]:
        """Internal helper returning raw token and routing metadata for Graph API calls."""
        clean = (key_or_username or "").strip().lstrip("@").lower()
        with self.store.connect() as db:
            row = db.execute(
                """
                SELECT * FROM instagram_accounts
                WHERE lower(account_key)=? OR lower(username)=? OR ig_user_id=?
                LIMIT 1
                """,
                (clean, clean, clean),
            ).fetchone()
        if not row:
            raise ValueError(f"Instagram account '{key_or_username}' is not connected via OAuth")
        return dict(row)

    def list_accounts(
        self,
        *,
        search: str = "",
        status: str = "",
        tag: str = "",
        limit: int = 500,
        offset: int = 0,
    ) -> list[dict[str, Any]]:
        clauses = []
        params: list[Any] = []
        if search.strip():
            q = f"%{search.strip().lower()}%"
            clauses.append("(lower(account_key) LIKE ? OR lower(username) LIKE ? OR lower(name) LIKE ? OR ig_user_id LIKE ?)")
            params.extend([q, q, q, q])
        if status.strip():
            clauses.append("status=?")
            params.append(status.strip())
        if tag.strip():
            clauses.append("(lower(niche)=? OR EXISTS (SELECT 1 FROM json_each(tags) WHERE lower(value)=?))")
            params.extend([tag.strip().lower(), tag.strip().lower()])
        where = ("WHERE " + " AND ".join(clauses)) if clauses else ""
        sql = f"SELECT * FROM instagram_accounts {where} ORDER BY updated_at DESC LIMIT ? OFFSET ?"
        params.extend([max(1, min(limit, 1000)), max(0, offset)])
        with self.store.connect() as db:
            rows = db.execute(sql, params).fetchall()
        return [self._public_row(r) for r in rows]

    def count_accounts(self) -> dict[str, int]:
        with self.store.connect() as db:
            total = db.execute("SELECT count(*) FROM instagram_accounts").fetchone()[0]
            active = db.execute("SELECT count(*) FROM instagram_accounts WHERE status='active'").fetchone()[0]
            expiring = db.execute(
                "SELECT count(*) FROM instagram_accounts WHERE status='active' AND token_expires_at IS NOT NULL AND token_expires_at < ?",
                (time.time() + 7 * 86400,),
            ).fetchone()[0]
        return {"total": total, "active": active, "expiring_soon": expiring}

    def update_metadata(self, account_key: str, *, niche: str | None = None, tags: list[str] | None = None) -> dict[str, Any]:
        self.get_account(account_key)
        sets = ["updated_at=?"]
        params: list[Any] = [time.time()]
        if niche is not None:
            sets.append("niche=?")
            params.append(niche.strip()[:64])
        if tags is not None:
            clean_tags = sorted({str(t).strip() for t in tags if str(t).strip()})
            sets.append("tags=?")
            params.append(json.dumps(clean_tags))
        params.append(account_key)
        with self.store.connect() as db:
            db.execute(f"UPDATE instagram_accounts SET {','.join(sets)} WHERE account_key=?", params)
        return self.get_account(account_key)

    def update_token(self, account_key: str, access_token: str, token_expires_at: float | None) -> None:
        now = time.time()
        with self.store.connect() as db:
            db.execute(
                """
                UPDATE instagram_accounts
                SET access_token=?, token_expires_at=?, last_refreshed_at=?, status='active', last_error='', updated_at=?
                WHERE account_key=?
                """,
                (access_token, token_expires_at, now, now, account_key),
            )

    def update_profile(self, account_key: str, profile: dict[str, Any]) -> None:
        with self.store.connect() as db:
            db.execute(
                """
                UPDATE instagram_accounts
                SET username=COALESCE(NULLIF(?,''), username),
                    name=COALESCE(NULLIF(?,''), name),
                    account_type=COALESCE(NULLIF(?,''), account_type),
                    profile_picture_url=COALESCE(NULLIF(?,''), profile_picture_url),
                    followers_count=?,
                    media_count=?,
                    updated_at=?
                WHERE account_key=?
                """,
                (
                    str(profile.get("username") or ""),
                    str(profile.get("name") or ""),
                    str(profile.get("account_type") or ""),
                    str(profile.get("profile_picture_url") or ""),
                    int(profile.get("followers_count") or 0),
                    int(profile.get("media_count") or 0),
                    time.time(),
                    account_key,
                ),
            )

    def update_rate_limit(self, account_key: str, quota_info: dict[str, Any]) -> None:
        payload = quota_info | {"checked_at": time.time()}
        with self.store.connect() as db:
            db.execute(
                "UPDATE instagram_accounts SET rate_limit_usage=?, updated_at=? WHERE account_key=?",
                (json.dumps(payload), time.time(), account_key),
            )

    def mark_status(self, account_key: str, status: str, error: str = "") -> None:
        with self.store.connect() as db:
            db.execute(
                "UPDATE instagram_accounts SET status=?, last_error=?, updated_at=? WHERE account_key=?",
                (status, error[:500], time.time(), account_key),
            )

    def mark_deauthorized_by_ig_user_id(self, ig_user_id: str) -> int:
        with self.store.connect() as db:
            res = db.execute(
                "UPDATE instagram_accounts SET status='deauthorized', last_error='User revoked app access', updated_at=? WHERE ig_user_id=?",
                (time.time(), str(ig_user_id)),
            )
            return res.rowcount

    def delete_account(self, account_key: str) -> bool:
        with self.store.connect() as db:
            res = db.execute("DELETE FROM instagram_accounts WHERE account_key=?", (account_key,))
            return res.rowcount > 0

    def delete_by_ig_user_id(self, ig_user_id: str) -> bool:
        with self.store.connect() as db:
            res = db.execute("DELETE FROM instagram_accounts WHERE ig_user_id=?", (str(ig_user_id),))
            return res.rowcount > 0

    def accounts_needing_refresh(self, within_seconds: int = 14 * 86400, min_age_seconds: int = 86400) -> list[dict[str, Any]]:
        now = time.time()
        with self.store.connect() as db:
            rows = db.execute(
                """
                SELECT * FROM instagram_accounts
                WHERE status='active' AND login_type='instagram'
                  AND token_expires_at IS NOT NULL
                  AND token_expires_at <= ?
                  AND (last_refreshed_at IS NULL OR last_refreshed_at <= ?)
                ORDER BY token_expires_at ASC
                """,
                (now + within_seconds, now - min_age_seconds),
            ).fetchall()
        return [dict(r) for r in rows]

    def log_event(self, account_key: str, ig_user_id: str, action: str, status: str, detail: str = "") -> None:
        with self.store.connect() as db:
            db.execute(
                "INSERT INTO instagram_audit_log (id, account_key, ig_user_id, action, status, detail, created_at) VALUES (?,?,?,?,?,?,?)",
                (uuid.uuid4().hex[:12], account_key, ig_user_id, action, status, detail[:1000], time.time()),
            )
            db.execute(
                "DELETE FROM instagram_audit_log WHERE id NOT IN (SELECT id FROM instagram_audit_log ORDER BY created_at DESC LIMIT 500)"
            )

    def recent_events(self, limit: int = 50) -> list[dict[str, Any]]:
        with self.store.connect() as db:
            rows = db.execute("SELECT * FROM instagram_audit_log ORDER BY created_at DESC LIMIT ?", (limit,)).fetchall()
        return [dict(r) for r in rows]


def resolve_login_type(app_cfg: dict[str, Any], requested: str = "auto") -> str:
    """Validate OAuth credentials for the requested login flow or auto-select the configured one."""
    req = (requested or "auto").strip().lower()
    ig_id = str(app_cfg.get("instagram_app_id") or "").strip()
    ig_secret = str(app_cfg.get("instagram_app_secret") or "").strip()
    meta_id = str(app_cfg.get("meta_app_id") or "").strip()
    meta_secret = str(app_cfg.get("meta_app_secret") or "").strip()
    unified_cfg = str(app_cfg.get("unified_config_id") or "").strip()

    ig_ready = bool(ig_id and ig_secret)
    meta_ready = bool(meta_id and meta_secret)
    unified_ready = bool(meta_ready and unified_cfg)

    if req in {"", "auto"}:
        if ig_ready:
            return "instagram"
        if unified_ready:
            return "unified"
        if meta_ready:
            return "facebook"
        if ig_id and not ig_secret:
            raise ValueError("Instagram App Secret is missing. Open Instagram Hub -> Meta App Setup and save your Instagram App Secret.")
        if meta_id and not meta_secret:
            raise ValueError(
                "Meta App Secret is missing. Save your Meta App Secret in Instagram Hub -> Meta App Setup "
                "(or enter your Instagram App ID & Secret for Business Login for Instagram)."
            )
        raise ValueError("No Instagram/Meta OAuth credentials configured yet. Open Instagram Hub -> Meta App Setup first.")

    if req == "instagram":
        if not ig_id:
            if meta_id:
                raise ValueError(
                    "Instagram Login requires your Instagram App ID (from Meta Developer App -> Instagram -> API setup with Instagram login), "
                    "not your Meta App ID. Enter Instagram App ID & Secret, or use Facebook / Unified Login with your Meta App Secret."
                )
            raise ValueError("Instagram App ID is not configured. Open Instagram Hub -> Meta App Setup.")
        if not ig_secret:
            raise ValueError("Instagram App Secret is not configured. Open Instagram Hub -> Meta App Setup.")
        return "instagram"

    if req in {"facebook", "unified"}:
        if not meta_id:
            raise ValueError("Meta App ID is not configured. Open Instagram Hub -> Meta App Setup.")
        if not meta_secret:
            raise ValueError("Meta App Secret is not configured. Open Instagram Hub -> Meta App Setup.")
        if req == "unified" and not unified_cfg:
            raise ValueError("Unified Login Config ID is not configured. Save it in Meta App Setup or use Facebook Login.")
        return req

    raise ValueError(f"Unsupported Instagram login_type '{requested}'")


def redirect_uri_warnings(redirect_uri: str, *, has_ig: bool = True, has_meta: bool = False) -> list[str]:
    """Return human-readable warnings when a redirect URI is likely to fail in local dev or Meta OAuth."""
    uri = (redirect_uri or "").strip()
    if not uri:
        return []
    warnings: list[str] = []
    lower = uri.lower()
    if lower.startswith(("https://localhost", "https://127.0.0.1")):
        warnings.append(
            "Studio runs on plain HTTP locally, so https://localhost callbacks will fail with an SSL error unless an HTTPS proxy terminates TLS on that port. "
            "Use http://localhost:8788/ig/callback for local Facebook Login, or use a Cloudflare Tunnel / ngrok https:// URL for Instagram Login."
        )
    elif lower.startswith("http://") and has_ig:
        warnings.append(
            "Instagram Login (instagram.com/oauth/authorize) requires an https:// Redirect URI (for example via Cloudflare Tunnel or ngrok). "
            "Local http://localhost callbacks only work with Facebook Login in Meta Development mode."
        )
    elif lower.startswith("http://") and has_meta and not lower.startswith(("http://localhost", "http://127.0.0.1")):
        warnings.append("Meta OAuth requires an https:// Redirect URI for non-localhost domains.")
    return warnings


def build_instagram_auth_url(
    app_cfg: dict[str, Any],
    *,
    state: str,
    redirect_uri: str | None = None,
    login_type: str = "instagram",
) -> tuple[str, str]:
    """Build the Meta/Instagram OAuth authorization URL and resolved redirect URI."""
    resolved_redirect = (redirect_uri or "").strip()
    if login_type in {"facebook", "unified"}:
        client_id = app_cfg.get("meta_app_id")
        if not client_id:
            raise ValueError("META_APP_ID is not configured")
        resolved_redirect = resolved_redirect or app_cfg.get("fb_redirect_uri") or app_cfg.get("redirect_uri")
        if not resolved_redirect:
            raise ValueError("Redirect URI is required for Meta/Facebook Login")
        version = app_cfg.get("graph_version") or DEFAULT_GRAPH_VERSION
        params: dict[str, str] = {
            "client_id": client_id,
            "redirect_uri": resolved_redirect,
            "state": state,
            "response_type": "code",
        }
        config_id = app_cfg.get("unified_config_id")
        if login_type == "unified" or (config_id and login_type == "facebook"):
            if not config_id:
                raise ValueError("INSTAGRAM_UNIFIED_CONFIG_ID is required for Unified Login")
            params["config_id"] = config_id
            params["override_default_response_type"] = "true"
        else:
            params["scope"] = ",".join(FACEBOOK_LOGIN_SCOPES)
        return f"https://www.facebook.com/{version}/dialog/oauth?{urlencode(params)}", resolved_redirect

    client_id = _normalize_app_id(app_cfg.get("instagram_app_id"), "instagram_app_id")
    if not client_id:
        if app_cfg.get("meta_app_id"):
            raise ValueError(
                "Instagram Login requires your Instagram App ID (from Meta App -> Instagram -> API setup with Instagram login), "
                "not your Meta App ID."
            )
        raise ValueError("Configure Instagram App ID and Instagram App Secret first")
    if not str(app_cfg.get("instagram_app_secret") or "").strip():
        raise ValueError("Instagram App Secret is not configured. Open Instagram Hub -> Meta App Setup.")

    configured_redirect = str(app_cfg.get("redirect_uri") or "").strip()
    resolved_redirect = resolved_redirect or configured_redirect
    if not resolved_redirect:
        raise ValueError("Redirect URI is required for Instagram Login")
    parsed_redirect = urlsplit(resolved_redirect)
    if (
        parsed_redirect.scheme.lower() != "https"
        or not parsed_redirect.netloc
        or parsed_redirect.fragment
        or any(c.isspace() for c in resolved_redirect)
    ):
        raise ValueError("Instagram Login Redirect URI must be an https:// URL matching the URI registered in Meta")
    if configured_redirect and resolved_redirect != configured_redirect:
        raise ValueError("Instagram Login Redirect URI must match the Redirect URI registered in Meta")

    scopes = app_cfg.get("scopes") or INSTAGRAM_LOGIN_SCOPES
    params = {
        "enable_fb_login": "0",
        "force_authentication": "1",
        "client_id": client_id,
        "redirect_uri": resolved_redirect,
        "response_type": "code",
        "scope": ",".join(scopes),
        "state": state,
    }
    auth_url = urlunsplit(("https", "www.instagram.com", "/oauth/authorize", urlencode(params), ""))
    log.info("Generated Instagram OAuth authorization URL: %s", auth_url)
    return auth_url, resolved_redirect


def verify_signed_request(signed_request: str, app_secret: str) -> dict[str, Any]:
    """Verify and decode Meta signed_request payloads for deauth & data deletion callbacks."""
    if not signed_request or "." not in signed_request or not app_secret:
        raise ValueError("Invalid signed_request or missing app secret")
    encoded_sig, payload = signed_request.split(".", 1)
    pad = "=" * (-len(encoded_sig) % 4)
    sig = base64.urlsafe_b64decode(encoded_sig + pad)
    expected = hmac.new(app_secret.encode("utf-8"), payload.encode("utf-8"), hashlib.sha256).digest()
    if not hmac.compare_digest(sig, expected):
        raise ValueError("Invalid signed_request signature")
    payload_pad = "=" * (-len(payload) % 4)
    return json.loads(base64.urlsafe_b64decode(payload + payload_pad).decode("utf-8"))


class InstagramGraphClient:
    """Async Graph API client supporting Instagram Login, Facebook Login, Resumable Uploads, Comments, DMs & Insights."""

    def __init__(self, *, graph_version: str = DEFAULT_GRAPH_VERSION, http_client: httpx.AsyncClient | None = None):
        self.graph_version = graph_version
        self._external_client = http_client

    def _client(self) -> httpx.AsyncClient:
        return self._external_client or httpx.AsyncClient(timeout=90, follow_redirects=False)

    async def _request(
        self,
        method: str,
        url: str,
        *,
        token: str = "",
        params: dict[str, Any] | None = None,
        data: dict[str, Any] | None = None,
        json_body: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        req_headers = dict(headers or {})
        if token and "Authorization" not in req_headers:
            req_headers["Authorization"] = f"Bearer {token}"

        close_after = self._external_client is None
        client = self._client()
        try:
            resp = await client.request(
                method,
                url,
                params=params,
                data=data,
                json=json_body,
                headers=req_headers,
            )
        finally:
            if close_after:
                await client.aclose()

        try:
            body = resp.json()
        except ValueError:
            raise ValueError(f"Instagram returned non-JSON response (HTTP {resp.status_code})") from None

        if resp.is_error or "error" in body:
            err = body.get("error")
            if isinstance(err, dict):
                code = err.get("code", resp.status_code)
                sub = err.get("error_subcode")
                msg = err.get("message") or body.get("error_message") or "Unknown Instagram API error"
                sub_part = f" (subcode {sub})" if sub else ""
                raise ValueError(f"Instagram API error {code}{sub_part}: {msg}")
            raise ValueError(f"Instagram API error ({resp.status_code}): {body.get('error_message') or err or 'Unknown error'}")
        return body

    # ---- OAuth Token Exchange & Refresh ----

    async def exchange_instagram_code(
        self,
        *,
        code: str,
        redirect_uri: str,
        app_id: str,
        app_secret: str,
    ) -> dict[str, Any]:
        """Exchange an Instagram Login authorization code for a 60-day long-lived token + profile."""
        clean_code = code.strip()
        if clean_code.endswith("#_"):
            clean_code = clean_code[:-2]
        short = await self._request(
            "POST",
            "https://api.instagram.com/oauth/access_token",
            data={
                "client_id": app_id,
                "client_secret": app_secret,
                "grant_type": "authorization_code",
                "redirect_uri": redirect_uri,
                "code": clean_code,
            },
        )
        short_token = short.get("access_token")
        if not short_token:
            raise ValueError("Instagram did not return a short-lived access token")

        long_res = await self._request(
            "GET",
            "https://graph.instagram.com/access_token",
            params={
                "grant_type": "ig_exchange_token",
                "client_secret": app_secret,
                "access_token": short_token,
            },
        )
        long_token = long_res.get("access_token") or short_token
        expires_in = int(long_res.get("expires_in") or 5184000)
        profile = await self.get_profile("me", long_token, login_type="instagram")
        ig_user_id = str(profile.get("user_id") or profile.get("id") or short.get("user_id") or "")
        return {
            "access_token": long_token,
            "token_type": long_res.get("token_type", "bearer"),
            "expires_at": time.time() + expires_in,
            "ig_user_id": ig_user_id,
            "profile": profile,
            "login_type": "instagram",
        }

    async def exchange_facebook_code(
        self,
        *,
        code: str,
        redirect_uri: str,
        app_id: str,
        app_secret: str,
        is_unified: bool = False,
    ) -> list[dict[str, Any]]:
        """Exchange a Facebook / Unified Login code for token(s) and discover linked IG accounts."""
        short = await self._request(
            "GET",
            f"https://graph.facebook.com/{self.graph_version}/oauth/access_token",
            params={
                "client_id": app_id,
                "redirect_uri": redirect_uri,
                "client_secret": app_secret,
                "code": code.strip(),
            },
        )
        short_token = short.get("access_token")
        if not short_token:
            raise ValueError("Meta did not return an access token")

        if is_unified:
            # Unified Login returns a Business Integration System User Access Token (non-expiring unless revoked)
            long_token = short_token
            expires_at = None
        else:
            long_res = await self._request(
                "GET",
                f"https://graph.facebook.com/{self.graph_version}/oauth/access_token",
                params={
                    "grant_type": "fb_exchange_token",
                    "client_id": app_id,
                    "client_secret": app_secret,
                    "fb_exchange_token": short_token,
                },
            )
            long_token = long_res.get("access_token") or short_token
            expires_in = int(long_res.get("expires_in") or 5184000)
            expires_at = time.time() + expires_in

        discovered: list[dict[str, Any]] = []
        seen_ig_ids: set[str] = set()
        pages_res = await self._request(
            "GET",
            f"https://graph.facebook.com/{self.graph_version}/me/accounts",
            token=long_token,
            params={
                "fields": "id,name,access_token,instagram_business_account{id,username,name,profile_picture_url,followers_count,media_count}",
                "limit": 100,
            },
        )
        for page in pages_res.get("data", []):
            ig = page.get("instagram_business_account")
            if not ig or not ig.get("id"):
                continue
            ig_id = str(ig["id"])
            seen_ig_ids.add(ig_id)
            discovered.append(
                {
                    "access_token": long_token,
                    "token_type": "bearer",
                    "expires_at": expires_at,
                    "ig_user_id": ig_id,
                    "page_id": str(page.get("id", "")),
                    "profile": {
                        "user_id": ig_id,
                        "username": ig.get("username", ""),
                        "name": ig.get("name", page.get("name", "")),
                        "account_type": "BUSINESS",
                        "profile_picture_url": ig.get("profile_picture_url", ""),
                        "followers_count": ig.get("followers_count", 0),
                        "media_count": ig.get("media_count", 0),
                    },
                    "login_type": "unified" if is_unified else "facebook",
                }
            )

        if is_unified and not discovered:
            # Unified Login also allows Instagram accounts without a linked Page via granular_scopes target_ids
            dbg = await self._request(
                "GET",
                f"https://graph.facebook.com/{self.graph_version}/debug_token",
                params={"input_token": long_token, "access_token": f"{app_id}|{app_secret}"},
            )
            for scope_entry in dbg.get("data", {}).get("granular_scopes", []):
                for tid in scope_entry.get("target_ids", []):
                    ig_id = str(tid)
                    if ig_id in seen_ig_ids:
                        continue
                    try:
                        prof = await self.get_profile(ig_id, long_token, login_type="facebook")
                    except Exception:
                        continue
                    if prof.get("username"):
                        seen_ig_ids.add(ig_id)
                        discovered.append(
                            {
                                "access_token": long_token,
                                "token_type": "bearer",
                                "expires_at": expires_at,
                                "ig_user_id": ig_id,
                                "page_id": "",
                                "profile": prof | {"user_id": ig_id, "account_type": "BUSINESS"},
                                "login_type": "unified",
                            }
                        )

        if not discovered:
            raise ValueError("No Instagram Professional account was granted during login")
        return discovered

    async def refresh_long_lived_token(self, token: str) -> dict[str, Any]:
        res = await self._request(
            "GET",
            "https://graph.instagram.com/refresh_access_token",
            params={"grant_type": "ig_refresh_token", "access_token": token},
        )
        new_token = res.get("access_token")
        if not new_token:
            raise ValueError("Instagram did not return a refreshed access token")
        expires_in = int(res.get("expires_in") or 5184000)
        return {"access_token": new_token, "expires_at": time.time() + expires_in}

    # ---- Profile & Publishing Quota ----

    async def get_profile(self, ig_user_id: str, token: str, *, login_type: str = "instagram") -> dict[str, Any]:
        base = _graph_base(login_type, self.graph_version)
        fields = (
            "user_id,username,name,account_type,profile_picture_url,followers_count,media_count"
            if login_type == "instagram"
            else "id,username,name,profile_picture_url,followers_count,media_count"
        )
        endpoint = f"{base}/me" if ig_user_id == "me" and login_type == "instagram" else f"{base}/{ig_user_id}"
        return await self._request("GET", endpoint, token=token, params={"fields": fields})

    async def get_publishing_limit(self, ig_user_id: str, token: str, *, login_type: str = "instagram") -> dict[str, Any]:
        base = _graph_base(login_type, self.graph_version)
        res = await self._request(
            "GET",
            f"{base}/{ig_user_id}/content_publishing_limit",
            token=token,
            params={"fields": "config,quota_usage"},
        )
        data = res.get("data") or []
        return data[0] if data else res

    # ---- Media Publishing (Reels, Photos, Carousels, Stories + Resumable Upload) ----

    async def wait_for_container(
        self,
        container_id: str,
        token: str,
        *,
        login_type: str = "instagram",
        timeout_seconds: int = 180,
    ) -> str:
        base = _graph_base(login_type, self.graph_version)
        deadline = time.time() + timeout_seconds
        while time.time() < deadline:
            res = await self._request(
                "GET",
                f"{base}/{container_id}",
                token=token,
                params={"fields": "status_code,status"},
            )
            status = res.get("status_code")
            if status == "FINISHED":
                return container_id
            if status == "PUBLISHED":
                return container_id
            if status in {"ERROR", "EXPIRED"}:
                detail = res.get("status") or status
                raise ValueError(f"Instagram media container failed ({detail})")
            await asyncio.sleep(3)
        raise ValueError("Instagram media processing timed out")

    async def upload_resumable_video(
        self,
        *,
        upload_uri: str,
        video_path: Path,
        token: str,
    ) -> dict[str, Any]:
        if not video_path.is_file():
            raise ValueError(f"Video file not found: {video_path}")
        size = video_path.stat().st_size
        if size <= 0:
            raise ValueError("Video file is empty")
        data = await asyncio.to_thread(video_path.read_bytes)

        close_after = self._external_client is None
        client = self._client()
        try:
            resp = await client.post(
                upload_uri,
                content=data,
                headers={
                    "Authorization": f"OAuth {token}",
                    "offset": "0",
                    "file_size": str(size),
                    "Content-Type": "application/octet-stream",
                },
            )
        finally:
            if close_after:
                await client.aclose()

        try:
            body = resp.json()
        except ValueError:
            body = {"raw": resp.text}
        if resp.is_error or (isinstance(body, dict) and body.get("success") is False):
            raise ValueError(f"Resumable video upload failed (HTTP {resp.status_code}): {body}")
        return body

    async def create_container(
        self,
        ig_user_id: str,
        token: str,
        *,
        login_type: str = "instagram",
        **params: Any,
    ) -> dict[str, Any]:
        base = _graph_base(login_type, self.graph_version)
        clean = {k: v for k, v in params.items() if v is not None and v != ""}
        return await self._request("POST", f"{base}/{ig_user_id}/media", token=token, data=clean)

    async def publish_container(
        self,
        ig_user_id: str,
        container_id: str,
        token: str,
        *,
        login_type: str = "instagram",
    ) -> str:
        base = _graph_base(login_type, self.graph_version)
        res = await self._request(
            "POST",
            f"{base}/{ig_user_id}/media_publish",
            token=token,
            data={"creation_id": container_id},
        )
        media_id = res.get("id")
        if not media_id:
            raise ValueError("Instagram publish response did not include a media ID")
        return str(media_id)

    async def publish_reel(
        self,
        ig_user_id: str,
        token: str,
        *,
        video_path: Path | None = None,
        video_url: str | None = None,
        caption: str = "",
        share_to_feed: bool = True,
        cover_url: str | None = None,
        thumb_offset: int | None = None,
        login_type: str = "instagram",
    ) -> str:
        if video_url:
            container = await self.create_container(
                ig_user_id,
                token,
                login_type=login_type,
                media_type="REELS",
                video_url=video_url,
                caption=caption,
                share_to_feed="true" if share_to_feed else "false",
                cover_url=cover_url,
                thumb_offset=thumb_offset,
            )
            container_id = container["id"]
        elif video_path is not None:
            container = await self.create_container(
                ig_user_id,
                token,
                login_type=login_type,
                media_type="REELS",
                upload_type="resumable",
                caption=caption,
                share_to_feed="true" if share_to_feed else "false",
                cover_url=cover_url,
                thumb_offset=thumb_offset,
            )
            container_id = container["id"]
            upload_uri = container.get("uri") or f"https://rupload.facebook.com/ig-api-upload/{self.graph_version}/{container_id}"
            await self.upload_resumable_video(upload_uri=upload_uri, video_path=video_path, token=token)
        else:
            raise ValueError("Provide either video_url or local video_path to publish a Reel")

        await self.wait_for_container(container_id, token, login_type=login_type)
        return await self.publish_container(ig_user_id, container_id, token, login_type=login_type)

    async def publish_image(
        self,
        ig_user_id: str,
        token: str,
        *,
        image_url: str,
        caption: str = "",
        alt_text: str | None = None,
        is_story: bool = False,
        login_type: str = "instagram",
    ) -> str:
        kwargs: dict[str, Any] = {"image_url": image_url}
        if is_story:
            kwargs["media_type"] = "STORIES"
        else:
            kwargs["caption"] = caption
            if alt_text:
                kwargs["alt_text"] = alt_text
        container = await self.create_container(ig_user_id, token, login_type=login_type, **kwargs)
        container_id = container["id"]
        await self.wait_for_container(container_id, token, login_type=login_type)
        return await self.publish_container(ig_user_id, container_id, token, login_type=login_type)

    async def publish_carousel(
        self,
        ig_user_id: str,
        token: str,
        *,
        media_urls: list[str],
        caption: str = "",
        login_type: str = "instagram",
    ) -> str:
        if not 2 <= len(media_urls) <= 10:
            raise ValueError("Instagram carousels require 2 to 10 items")
        child_ids: list[str] = []
        for url in media_urls:
            is_video = url.lower().split("?", 1)[0].endswith(".mp4")
            kwargs = (
                {"media_type": "VIDEO", "video_url": url, "is_carousel_item": "true"}
                if is_video
                else {"image_url": url, "is_carousel_item": "true"}
            )
            child = await self.create_container(ig_user_id, token, login_type=login_type, **kwargs)
            child_ids.append(child["id"])
        for cid in child_ids:
            await self.wait_for_container(cid, token, login_type=login_type)
        parent = await self.create_container(
            ig_user_id,
            token,
            login_type=login_type,
            media_type="CAROUSEL",
            children=",".join(child_ids),
            caption=caption,
        )
        await self.wait_for_container(parent["id"], token, login_type=login_type)
        return await self.publish_container(ig_user_id, parent["id"], token, login_type=login_type)

    # ---- Media, Comments, Messaging & Insights ----

    async def list_media(self, ig_user_id: str, token: str, *, limit: int = 25, after: str = "", login_type: str = "instagram") -> dict[str, Any]:
        base = _graph_base(login_type, self.graph_version)
        params: dict[str, Any] = {
            "fields": "id,caption,media_type,media_product_type,media_url,thumbnail_url,permalink,timestamp,like_count,comments_count",
            "limit": max(1, min(limit, 100)),
        }
        if after:
            params["after"] = after
        return await self._request("GET", f"{base}/{ig_user_id}/media", token=token, params=params)

    async def list_comments(self, media_id: str, token: str, *, limit: int = 50, login_type: str = "instagram") -> dict[str, Any]:
        base = _graph_base(login_type, self.graph_version)
        return await self._request(
            "GET",
            f"{base}/{media_id}/comments",
            token=token,
            params={"fields": "id,text,username,timestamp,like_count,hidden,replies{id,text,username,timestamp}", "limit": limit},
        )

    async def reply_comment(self, comment_id: str, token: str, *, message: str, login_type: str = "instagram") -> dict[str, Any]:
        if not message.strip():
            raise ValueError("Reply message cannot be empty")
        base = _graph_base(login_type, self.graph_version)
        return await self._request("POST", f"{base}/{comment_id}/replies", token=token, data={"message": message.strip()})

    async def toggle_comment_visibility(self, comment_id: str, token: str, *, hide: bool, login_type: str = "instagram") -> dict[str, Any]:
        base = _graph_base(login_type, self.graph_version)
        return await self._request("POST", f"{base}/{comment_id}", token=token, data={"hide": "true" if hide else "false"})

    async def delete_comment(self, comment_id: str, token: str, *, login_type: str = "instagram") -> dict[str, Any]:
        base = _graph_base(login_type, self.graph_version)
        return await self._request("DELETE", f"{base}/{comment_id}", token=token)

    async def list_conversations(self, ig_user_id: str, token: str, *, limit: int = 25, login_type: str = "instagram") -> dict[str, Any]:
        base = _graph_base(login_type, self.graph_version)
        return await self._request(
            "GET",
            f"{base}/{ig_user_id}/conversations",
            token=token,
            params={"platform": "instagram", "fields": "id,updated_time,participants,messages.limit(5){id,message,from,created_time}", "limit": limit},
        )

    async def send_message(self, ig_user_id: str, token: str, *, recipient_id: str, text: str, login_type: str = "instagram") -> dict[str, Any]:
        if not recipient_id.strip() or not text.strip():
            raise ValueError("Recipient ID and message text are required")
        base = _graph_base(login_type, self.graph_version)
        return await self._request(
            "POST",
            f"{base}/{ig_user_id}/messages",
            token=token,
            json_body={"recipient": {"id": recipient_id.strip()}, "message": {"text": text.strip()}},
        )

    async def get_account_insights(
        self,
        ig_user_id: str,
        token: str,
        *,
        period: str = "day",
        metrics: list[str] | None = None,
        since: int | None = None,
        until: int | None = None,
        login_type: str = "instagram",
    ) -> dict[str, Any]:
        base = _graph_base(login_type, self.graph_version)
        metric_list = metrics or ["reach", "profile_views", "accounts_engaged", "total_interactions"]
        params: dict[str, Any] = {
            "metric": ",".join(metric_list),
            "period": period,
            "metric_type": "total_value",
        }
        if since:
            params["since"] = int(since)
        if until:
            params["until"] = int(until)
        return await self._request("GET", f"{base}/{ig_user_id}/insights", token=token, params=params)

    async def get_media_insights(self, media_id: str, token: str, *, metrics: list[str] | None = None, login_type: str = "instagram") -> dict[str, Any]:
        base = _graph_base(login_type, self.graph_version)
        metric_list = metrics or ["views", "reach", "likes", "comments", "shares", "saved", "total_interactions"]
        return await self._request(
            "GET",
            f"{base}/{media_id}/insights",
            token=token,
            params={"metric": ",".join(metric_list)},
        )


async def refresh_expiring_tokens(
    account_store: InstagramAccountStore,
    *,
    graph_version: str = DEFAULT_GRAPH_VERSION,
    http_client: httpx.AsyncClient | None = None,
) -> dict[str, int]:
    """Refresh all 60-day Instagram Login tokens nearing expiry across 100+ accounts."""
    due = account_store.accounts_needing_refresh()
    if not due:
        return {"checked": 0, "refreshed": 0, "failed": 0}
    client = InstagramGraphClient(graph_version=graph_version, http_client=http_client)
    refreshed = 0
    failed = 0
    sem = asyncio.Semaphore(8)

    async def _refresh_one(row: dict[str, Any]) -> None:
        nonlocal refreshed, failed
        async with sem:
            key = row["account_key"]
            try:
                res = await client.refresh_long_lived_token(row["access_token"])
                account_store.update_token(key, res["access_token"], res["expires_at"])
                account_store.log_event(key, row["ig_user_id"], "token_refresh", "ok", "Refreshed 60-day token")
                refreshed += 1
            except Exception as exc:
                err = str(exc)[:400]
                account_store.mark_status(key, "error", err)
                account_store.log_event(key, row["ig_user_id"], "token_refresh", "error", err)
                failed += 1

    await asyncio.gather(*(_refresh_one(row) for row in due))
    return {"checked": len(due), "refreshed": refreshed, "failed": failed}


async def run_token_refresh_loop(account_store: InstagramAccountStore, interval_seconds: int = 6 * 3600) -> None:
    """Background daemon loop keeping all connected account tokens fresh indefinitely."""
    while True:
        try:
            app_cfg = get_instagram_app_config()
            result = await refresh_expiring_tokens(account_store, graph_version=app_cfg["graph_version"])
            if result["checked"]:
                log.info("Instagram token refresh sweep: %s", result)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            log.warning("Instagram token refresh sweep failed: %s", exc)
        await asyncio.sleep(interval_seconds)


def get_supabase_config() -> dict[str, Any]:
    """Read Supabase Edge Function and Storage settings from environment variables."""
    supabase_url = os.getenv("SUPABASE_URL", "").strip().rstrip("/")
    service_key = os.getenv("SUPABASE_SERVICE_ROLE_KEY", "").strip()
    bucket = os.getenv("SUPABASE_IG_BUCKET", "cliper-ig-media").strip() or "cliper-ig-media"
    function_url = os.getenv("SUPABASE_IG_FUNCTION_URL", "").strip().rstrip("/")
    if not function_url and supabase_url:
        function_url = f"{supabase_url}/functions/v1/cliper-ig"
    sync_secret = os.getenv("CLIPER_SYNC_SECRET", "").strip()
    media_base_url = f"{supabase_url}/storage/v1/object/public/{bucket}" if supabase_url else ""
    return {
        "supabase_url": supabase_url,
        "service_role_key": service_key,
        "bucket": bucket,
        "function_url": function_url,
        "sync_secret": sync_secret,
        "media_base_url": media_base_url,
        "configured": bool(supabase_url and function_url and sync_secret),
        "storage_configured": bool(supabase_url and service_key),
    }


def _content_type_for_path(path: Path) -> str:
    ext = path.suffix.lower()
    if ext == ".mp4":
        return "video/mp4"
    if ext == ".png":
        return "image/png"
    if ext == ".webp":
        return "image/webp"
    return "image/jpeg"


def upload_file_to_supabase_storage(
    file_path: Path,
    object_path: str,
    *,
    http_client: httpx.Client | None = None,
) -> str:
    """Upload a local media asset to Supabase public Storage and return its HTTPS URL."""
    scfg = get_supabase_config()
    if not scfg["storage_configured"]:
        raise ValueError("Configure SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY to upload media to Supabase Storage")
    src = Path(file_path)
    if not src.is_file():
        raise ValueError(f"Media file not found: {src}")
    clean_obj = object_path.lstrip("/")
    if not re.fullmatch(r"[A-Za-z0-9._/-]+", clean_obj) or ".." in clean_obj:
        raise ValueError("Invalid Supabase storage object path")
    upload_url = f"{scfg['supabase_url']}/storage/v1/object/{scfg['bucket']}/{clean_obj}"
    headers = {
        "Authorization": f"Bearer {scfg['service_role_key']}",
        "apikey": scfg["service_role_key"],
        "Content-Type": _content_type_for_path(src),
        "x-upsert": "true",
    }
    data = src.read_bytes()
    close_after = http_client is None
    client = http_client or httpx.Client(timeout=120)
    try:
        resp = client.post(upload_url, content=data, headers=headers)
    finally:
        if close_after:
            client.close()
    if resp.is_error:
        raise ValueError(f"Supabase Storage upload failed (HTTP {resp.status_code}): {resp.text[:300]}")
    return f"{scfg['media_base_url']}/{clean_obj}"


async def sync_accounts_from_supabase(
    account_store: InstagramAccountStore,
    *,
    owner: int = 0,
    http_client: httpx.AsyncClient | None = None,
) -> dict[str, Any]:
    """Pull OAuth-connected Instagram creator accounts from the hosted Supabase Edge Function."""
    scfg = get_supabase_config()
    if not scfg["configured"]:
        raise ValueError("Supabase integration is not configured (set SUPABASE_URL, SUPABASE_IG_FUNCTION_URL, CLIPER_SYNC_SECRET)")
    close_after = http_client is None
    client = http_client or httpx.AsyncClient(timeout=30, follow_redirects=False)
    try:
        resp = await client.get(
            f"{scfg['function_url']}/api/accounts",
            params={"include_tokens": "1"},
            headers={"x-cliper-key": scfg["sync_secret"]},
        )
    finally:
        if close_after:
            await client.aclose()
    if resp.is_error:
        raise ValueError(f"Supabase sync failed (HTTP {resp.status_code}): {resp.text[:300]}")
    payload = resp.json()
    remote_accounts = payload.get("accounts") or []
    synced: list[dict[str, Any]] = []
    for row in remote_accounts:
        ig_user_id = str(row.get("ig_user_id") or "")
        token = str(row.get("access_token") or "")
        if not ig_user_id or not token:
            continue
        status = str(row.get("status") or "active")
        if status == "deauthorized":
            account_store.mark_deauthorized_by_ig_user_id(ig_user_id)
            continue
        saved = account_store.upsert_account(
            ig_user_id=ig_user_id,
            access_token=token,
            username=str(row.get("username") or ""),
            name=str(row.get("name") or ""),
            account_type=str(row.get("account_type") or "BUSINESS"),
            profile_picture_url=str(row.get("profile_picture_url") or ""),
            followers_count=int(row.get("followers_count") or 0),
            media_count=int(row.get("media_count") or 0),
            login_type=str(row.get("login_type") or "instagram"),
            page_id=str(row.get("page_id") or ""),
            token_type=str(row.get("token_type") or "bearer"),
            scopes=list(row.get("scopes") or INSTAGRAM_LOGIN_SCOPES),
            token_expires_at=row.get("token_expires_at"),
            account_key=str(row.get("account_key") or ""),
            niche=str(row.get("niche") or ""),
            tags=list(row.get("tags") or []),
            owner=owner,
        )
        synced.append(saved)
    return {"synced_count": len(synced), "accounts": synced}


async def publish_via_supabase(
    *,
    account: str,
    media_urls: list[str],
    media_kind: str = "",
    caption: str = "",
    share_to_feed: bool = True,
    cover_url: str | None = None,
    alt_text: str | None = None,
    http_client: httpx.AsyncClient | None = None,
) -> dict[str, Any]:
    """Execute a light-task Instagram Graph publish through the hosted Supabase Edge Function."""
    scfg = get_supabase_config()
    if not scfg["configured"]:
        raise ValueError("Supabase integration is not configured")
    close_after = http_client is None
    client = http_client or httpx.AsyncClient(timeout=120, follow_redirects=False)
    try:
        resp = await client.post(
            f"{scfg['function_url']}/api/publish",
            headers={"x-cliper-key": scfg["sync_secret"]},
            json={
                "account": account,
                "media_urls": media_urls,
                "media_kind": media_kind,
                "caption": caption,
                "share_to_feed": share_to_feed,
                "cover_url": cover_url,
                "alt_text": alt_text,
            },
        )
    finally:
        if close_after:
            await client.aclose()
    data = resp.json()
    if resp.is_error:
        raise ValueError(data.get("detail") or f"Supabase publish failed (HTTP {resp.status_code})")
    return data
