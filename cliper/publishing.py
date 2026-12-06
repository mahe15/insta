"""Durable approval/scheduling and official Instagram Graph API publishing."""
from __future__ import annotations

import asyncio
import hashlib
import json
import os
import re
import shutil
import time
import uuid
from pathlib import Path
from urllib.parse import urlsplit

import httpx

from .storage import Store


def asset_hash(path):
    with Path(path).open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def caption_text(caption: str, hashtags: list[str]) -> str:
    text = re.sub(r"#[\w]+", "", caption).strip()
    tags = list(dict.fromkeys(re.sub(r"\W", "", t) for t in hashtags))
    suffix = " ".join("#" + t for t in tags if t)[:500]
    suffix = " ".join(suffix.split()[:5])
    return (text[:max(0, 2198 - len(suffix))] + "\n\n" + suffix).strip()


class PublishStore:
    def __init__(self, store: Store, *, web_only=False):
        self.store = store
        self.web_only = web_only
        with store.connect() as db:
            db.executescript('''
                CREATE TABLE IF NOT EXISTS publications (
                    id TEXT PRIMARY KEY, owner INTEGER NOT NULL, chat INTEGER NOT NULL,
                    origin TEXT NOT NULL, feature TEXT NOT NULL, account TEXT NOT NULL,
                    state TEXT NOT NULL, due REAL NOT NULL, predecessor TEXT, gap REAL NOT NULL DEFAULT 0,
                    payload TEXT NOT NULL, container TEXT, target_id TEXT, media_id TEXT,
                    error TEXT NOT NULL DEFAULT '', published_at REAL, created REAL NOT NULL,
                    platform TEXT NOT NULL DEFAULT 'instagram',
                    UNIQUE(owner,origin));
                CREATE INDEX IF NOT EXISTS publish_due ON publications(state,due);
            ''')
            if "platform" not in {r[1] for r in db.execute("PRAGMA table_info(publications)")}:
                db.execute("ALTER TABLE publications ADD COLUMN platform TEXT NOT NULL DEFAULT 'instagram'")

    def add(self, owner, chat, origin, feature, account, paths, caption, hashtags, *, auto=False,
            predecessor=None, gap=0, due=None, niche=None, review_note="", platform="instagram",
            extra_payload: dict | None = None):
        identity = uuid.uuid4().hex[:12]
        payload_dict = {"paths": [str(Path(p).resolve()) for p in paths],
                        "caption": caption_text(caption, hashtags), "automatic": auto, "niche": niche,
                        "review_note": review_note,
                        "platform": platform,
                        "asset_hashes": [asset_hash(p) if Path(p).is_file() else None for p in paths]}
        if extra_payload:
            payload_dict.update(extra_payload)
        payload = json.dumps(payload_dict)
        with self.store.connect() as db:
            db.execute("INSERT OR IGNORE INTO publications (id,owner,chat,origin,feature,account,state,due,"
                       "predecessor,gap,payload,created,platform) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                       (identity, owner, chat, origin, feature, account, "queued" if auto else "approval",
                        due if due is not None else time.time(), predecessor, gap, payload, time.time(), platform))
            row = db.execute("SELECT id FROM publications WHERE owner=? AND origin=?", (owner, origin)).fetchone()
        return self.get(row[0], owner)

    def cancel(self, identity, owner=None):
        with self.store.connect() as db:
            owner_clause = " AND owner=?" if owner is not None else ""
            params = ("rejected", identity, owner) if owner is not None else ("rejected", identity)
            result = db.execute(f"UPDATE publications SET state=? WHERE id=?{owner_clause} AND state IN ('approval','failed','queued','preparing')",
                                params)
            return result.rowcount > 0

    def get(self, identity, owner=None):
        with self.store.connect() as db:
            row = db.execute("SELECT * FROM publications WHERE id=?", (identity,)).fetchone()
        if row is None or (owner is not None and owner != row["owner"]):
            raise ValueError("Publication not found")
        return dict(row)

    def recent(self, owner):
        with self.store.connect() as db:
            return [dict(r) for r in db.execute("SELECT * FROM publications WHERE owner=? ORDER BY created DESC LIMIT 20", (owner,))]

    def update(self, identity, **values):
        if not values.keys() <= {"state", "container", "target_id", "media_id", "error", "published_at", "payload", "platform", "due"}:
            raise ValueError("Invalid publication update")
        with self.store.connect() as db:
            db.execute(f"UPDATE publications SET {','.join(k + '=?' for k in values)} WHERE id=?",
                       (*values.values(), identity))

    def decide(self, identity, owner, approved):
        post = self.get(identity, owner)
        payload = json.loads(post["payload"])
        payload["automatic"] = False
        target_name = "YouTube Studio" if post.get("platform") == "youtube" else "Instagram"
        with self.store.connect() as db:
            result = db.execute("UPDATE publications SET state=?,due=?,predecessor=CASE WHEN ? THEN NULL ELSE predecessor END,"
                                "gap=CASE WHEN ? THEN 0 ELSE gap END,error='',payload=? "
                                "WHERE id=? AND owner=? AND state IN ('approval','failed','queued')",
                                ("queued" if approved else "rejected", time.time(), approved, approved, json.dumps(payload), identity, owner))
            if not result.rowcount:
                raise ValueError(f"Already publishing/published, or outcome uncertain; inspect {target_name} before retrying")

    def hold_auto(self, owner, feature):
        with self.store.connect() as db:
            db.execute("UPDATE publications SET state='approval' WHERE owner=? AND feature=? AND state='queued' "
                       "AND json_extract(payload,'$.automatic')=1",
                       (owner, feature))

    def claim(self, platform="instagram"):
        with self.store.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            scope = " AND chat=0" if self.web_only else ""
            plat_scope = " AND platform=?" if platform else ""
            params = (time.time(), platform) if platform else (time.time(),)
            rows = db.execute(f"SELECT * FROM publications WHERE state='queued' AND due<=?{plat_scope}{scope} ORDER BY due,created",
                              params).fetchall()
            for row in rows:
                if row["predecessor"]:
                    identity, visited, ready = row["predecessor"], {row["id"]}, False
                    while identity and identity not in visited:
                        visited.add(identity)
                        prev = db.execute("SELECT state,published_at,predecessor FROM publications WHERE id=?", (identity,)).fetchone()
                        if not prev:
                            break
                        if prev["state"] == "rejected":
                            identity = prev["predecessor"]
                            if not identity:
                                ready = True
                            continue
                        ready = (prev["state"] == "published" and prev["published_at"] is not None
                                 and prev["published_at"] + row["gap"] <= time.time())
                        break
                    if not ready:
                        continue
                db.execute("UPDATE publications SET state='preparing' WHERE id=?", (row["id"],))
                return dict(row) | {"state": "preparing"}
        return None

    def recover(self, platform="instagram"):
        with self.store.connect() as db:
            scope = " AND chat=0" if self.web_only else ""
            if platform:
                scope += f" AND platform='{platform}'"
            db.execute("UPDATE publications SET state='queued' WHERE state='preparing'" + scope)
            target_name = "YouTube Studio" if platform == "youtube" else ("X (Twitter)" if platform in ("twitter", "x") else "Instagram")
            db.execute(f"UPDATE publications SET state='uncertain',error='Interrupted during publish; inspect {target_name}' "
                       f"WHERE state='publishing'" + scope)


def account_config(key: str, owner: int):
    path = Path(os.getenv("INSTAGRAM_ACCOUNTS_FILE", "config/instagram.json"))
    if not path.is_file():
        raise ValueError("Configure config/instagram.json and the referenced token in .env before publishing")
    account = json.loads(path.read_text("utf-8")).get(key)
    if not account or owner not in account.get("owners", []):
        raise ValueError(f"Instagram account '{key}' is not configured for this Telegram owner")
    if not re.fullmatch(r"\d+", str(account.get("ig_user_id", ""))):
        raise ValueError("Configure the numeric Instagram professional account ID")
    token = os.getenv(account.get("token_env", ""), "")
    if not token:
        raise ValueError("The Instagram token environment variable is empty")
    host = {"instagram": "graph.instagram.com", "facebook": "graph.facebook.com"}.get(account.get("login", "instagram"))
    version = os.getenv("INSTAGRAM_GRAPH_VERSION", "v23.0")
    if not host or not re.fullmatch(r"v\d+\.\d+", version):
        raise ValueError("Invalid Instagram API login type or graph version")
    return account, token, f"https://{host}/{version}"


def stage_assets(paths: list[str], identity: str, expected_hashes=None) -> list[str]:
    if not re.fullmatch(r"[0-9a-f]{12}", identity):
        raise ValueError("Invalid publication identity")
    base = os.getenv("PUBLIC_MEDIA_BASE_URL", "").rstrip("/")
    url = urlsplit(base)
    if url.scheme != "https" or not url.hostname or url.username or url.password or url.query or url.fragment:
        raise ValueError("Set PUBLIC_MEDIA_BASE_URL to your public HTTPS media directory")
    root = Path(os.getenv("PUBLIC_MEDIA_DIR", "data/public-media")).resolve()
    folder = root / identity
    folder.mkdir(parents=True, exist_ok=True)
    if folder.is_symlink() or folder.resolve().parent != root:
        raise ValueError("Publication directory must stay inside the media root")
    use_supabase_storage = (
        url.hostname.endswith(".supabase.co")
        and "/storage/v1/object/public/" in url.path
        and bool(os.getenv("SUPABASE_SERVICE_ROLE_KEY", "").strip())
    )
    urls = []
    for n, name in enumerate(paths):
        path = Path(name)
        if not path.is_file() or path.suffix.lower() not in {".mp4", ".jpg", ".jpeg"}:
            raise ValueError("Publication asset is missing or has an unsupported format")
        target = folder / f"{n + 1}{path.suffix.lower()}"
        current_hash = asset_hash(path)
        if expected_hashes and n < len(expected_hashes) and expected_hashes[n] and expected_hashes[n] != current_hash:
            raise ValueError("A publication asset changed after review; generate a new publication")
        if target.is_symlink() or target.exists() and asset_hash(target) != current_hash:
            raise ValueError("Staged media differs from the approved asset; refusing a stale publication")
        if not target.exists():
            temporary = target.with_suffix(target.suffix + ".tmp")
            shutil.copy2(path, temporary)
            temporary.replace(target)
        if use_supabase_storage:
            from .instagram_graph import upload_file_to_supabase_storage

            urls.append(upload_file_to_supabase_storage(target, f"{identity}/{target.name}"))
        else:
            urls.append(f"{base}/{identity}/{target.name}")
    return urls


class InstagramPublisher:
    def __init__(self, store: PublishStore, client=None, cfg=None, *, max_concurrency: int = 8):
        from .config import Config
        self.store, self.client, self.cfg = store, client, cfg or Config.load()
        self.max_concurrency = max(1, max_concurrency)
        self._account_locks: dict[str, asyncio.Lock] = {}

    def _account_lock(self, account_key: str) -> asyncio.Lock:
        lock = self._account_locks.get(account_key)
        if lock is None:
            lock = asyncio.Lock()
            self._account_locks[account_key] = lock
        return lock

    async def process_browser(self, post):
        handle = post["account"] or "clips"
        payload = json.loads(post["payload"])
        paths = payload.get("paths", [])
        if not paths:
            raise ValueError("No video media path in publication payload")
        video_path = Path(paths[0])
        if not video_path.is_file():
            raise ValueError(f"Publication video asset not found: {video_path}")
        caption = payload.get("caption") or payload.get("title") or "New Reel"
        alt = payload.get("title", "")
        self.store.update(post["id"], state="publishing")

        def submitting():
            self.store.update(post["id"], state="publishing")

        from .social_browsers import resolve_profile
        profile_name = resolve_profile("instagram", handle, payload)
        from .instagram_browser import InstagramBrowser
        async with InstagramBrowser(self.cfg, profile_name=profile_name) as browser:
            url = await browser.publish(handle, caption, video_path, alt, submitting)

        self.store.update(post["id"], state="published", media_id=url, published_at=time.time(), error="")
        return url

    async def process(self, post):
        payload = json.loads(post["payload"])
        if payload.get("delivery") == "browser":
            return await self.process_browser(post)
        if self.client is not None:
            return await self.process_graph_api(post)

        from .instagram_graph import InstagramAccountStore
        ig_store = InstagramAccountStore(self.store.store)
        if ig_store.find_account(post["account"]):
            return await self.process_oauth_graph_api(post, ig_store)
        try:
            account_config(post["account"], post["owner"])
        except ValueError:
            return await self.process_browser(post)
        return await self.process_graph_api(post)

    async def process_oauth_graph_api(self, post, ig_store):
        from .instagram_graph import InstagramGraphClient, get_instagram_app_config

        creds = ig_store.get_credentials(post["account"])
        if creds.get("status") == "deauthorized":
            raise ValueError(
                f"Instagram account '@{creds.get('username') or post['account']}' was deauthorized; reconnect via OAuth"
            )

        app_cfg = get_instagram_app_config()
        graph = InstagramGraphClient(graph_version=app_cfg["graph_version"], http_client=self.client)
        token = creds["access_token"]
        login_type = creds.get("login_type", "instagram")
        ig_user_id = str(creds["ig_user_id"])

        expires_at = creds.get("token_expires_at")
        last_ref = creds.get("last_refreshed_at") or 0
        if (
            login_type == "instagram"
            and expires_at
            and expires_at - time.time() < 14 * 86400
            and time.time() - last_ref >= 86400
        ):
            try:
                refreshed = await graph.refresh_long_lived_token(token)
                token = refreshed["access_token"]
                ig_store.update_token(creds["account_key"], token, refreshed["expires_at"])
            except Exception as exc:
                ig_store.log_event(creds["account_key"], ig_user_id, "token_refresh", "error", str(exc))

        if post["target_id"] and post["target_id"] != ig_user_id:
            raise ValueError("Instagram account mapping changed after preparation; refusing to publish to a different account")
        self.store.update(post["id"], target_id=ig_user_id)

        payload = json.loads(post["payload"])
        caption = payload.get("caption") or ""
        media_kind = str(payload.get("media_kind") or "").upper()
        media_urls = payload.get("media_urls") or []
        paths = payload.get("paths") or []
        share_to_feed = bool(payload.get("share_to_feed", True))

        if not media_urls and paths:
            is_single_video = len(paths) == 1 and str(paths[0]).lower().endswith(".mp4")
            if is_single_video and not os.getenv("PUBLIC_MEDIA_BASE_URL", "").strip() and media_kind != "STORIES":
                self.store.update(post["id"], state="publishing")
                try:
                    media_id = await graph.publish_reel(
                        ig_user_id,
                        token,
                        video_path=Path(paths[0]),
                        caption=caption,
                        share_to_feed=share_to_feed,
                        cover_url=payload.get("cover_url"),
                        login_type=login_type,
                    )
                except BaseException as exc:
                    self.store.update(
                        post["id"],
                        state="uncertain",
                        error="Publish outcome uncertain. Inspect Instagram; do not blindly retry.",
                    )
                    ig_store.log_event(creds["account_key"], ig_user_id, "publish_reel", "error", str(exc))
                    raise
                self.store.update(post["id"], state="published", media_id=media_id, published_at=time.time(), error="")
                ig_store.log_event(creds["account_key"], ig_user_id, "publish_reel", "ok", f"media_id={media_id}")
                return media_id
            media_urls = await asyncio.to_thread(stage_assets, paths, post["id"], payload.get("asset_hashes"))

        if not media_urls:
            raise ValueError("No media paths or HTTPS media URLs provided")

        self.store.update(post["id"], state="publishing")
        try:
            if media_kind == "STORIES":
                media_id = await graph.publish_image(
                    ig_user_id,
                    token,
                    image_url=media_urls[0],
                    is_story=True,
                    login_type=login_type,
                )
            elif len(media_urls) == 1 and media_urls[0].lower().split("?", 1)[0].endswith(".mp4"):
                media_id = await graph.publish_reel(
                    ig_user_id,
                    token,
                    video_url=media_urls[0],
                    caption=caption,
                    share_to_feed=share_to_feed,
                    cover_url=payload.get("cover_url"),
                    login_type=login_type,
                )
            elif len(media_urls) == 1:
                media_id = await graph.publish_image(
                    ig_user_id,
                    token,
                    image_url=media_urls[0],
                    caption=caption,
                    alt_text=payload.get("alt_text"),
                    login_type=login_type,
                )
            else:
                media_id = await graph.publish_carousel(
                    ig_user_id,
                    token,
                    media_urls=media_urls,
                    caption=caption,
                    login_type=login_type,
                )
        except BaseException as exc:
            self.store.update(
                post["id"],
                state="uncertain",
                error="Publish outcome uncertain. Inspect Instagram; do not blindly retry.",
            )
            ig_store.log_event(creds["account_key"], ig_user_id, "publish", "error", str(exc))
            raise

        self.store.update(post["id"], state="published", media_id=media_id, published_at=time.time(), error="")
        ig_store.log_event(creds["account_key"], ig_user_id, "publish", "ok", f"media_id={media_id}")
        return media_id

    async def process_graph_api(self, post):
        account, token, base = account_config(post["account"], post["owner"])
        target = str(account["ig_user_id"])
        if post["target_id"] and post["target_id"] != target:
            raise ValueError("Instagram account mapping changed after preparation; refusing to publish to a different account")
        self.store.update(post["id"], target_id=target)
        payload = json.loads(post["payload"])
        urls = await asyncio.to_thread(stage_assets, payload["paths"], post["id"], payload.get("asset_hashes"))
        client = self.client or httpx.AsyncClient(timeout=60, follow_redirects=False)

        async def request(method, path, **params):
            response = await client.request(method, base + "/" + path,
                                            headers={"Authorization": "Bearer " + token},
                                            **({"data": params} if method == "POST" else {"params": params}))
            try:
                value = response.json()
            except ValueError:
                raise ValueError("Instagram returned a non-JSON response") from None
            if response.is_error or "error" in value:
                code = value.get("error", {}).get("code", response.status_code)
                raise ValueError(f"Instagram API error {code}. Check permissions, token, account limits and public media URLs.")
            return value

        async def wait_ready(identity):
            for _ in range(60):
                value = await request("GET", identity, fields="status_code")
                if value.get("status_code") == "FINISHED":
                    return
                status = value.get("status_code")
                if status in {"ERROR", "EXPIRED"}:
                    payload.pop("children", None)
                    self.store.update(post["id"], container=None, payload=json.dumps(payload))
                    raise ValueError(f"Instagram container {status.lower()}; retry will prepare fresh media")
                if status == "PUBLISHED":
                    self.store.update(post["id"], state="uncertain",
                                      error="Instagram reports this container already published; inspect Instagram")
                    raise ValueError("Container already published; inspect Instagram before any further action")
                await asyncio.sleep(3)
            raise ValueError("Instagram media processing timed out")

        try:
            container = post["container"]
            if not container:
                if len(urls) == 1 and payload["paths"][0].lower().endswith(".mp4"):
                    result = await request("POST", target + "/media", media_type="REELS", video_url=urls[0],
                                           caption=payload["caption"], share_to_feed="true")
                else:
                    if not 4 <= len(urls) <= 7:
                        raise ValueError("A Feature 2 carousel needs 4–7 slides")
                    children = payload.get("children", [])
                    for url in urls[len(children):]:
                        child = await request("POST", target + "/media", image_url=url, is_carousel_item="true")
                        children.append(child["id"])
                        payload["children"] = children
                        self.store.update(post["id"], payload=json.dumps(payload))
                    for child in children:
                        await wait_ready(child)
                    result = await request("POST", target + "/media", media_type="CAROUSEL",
                                           children=",".join(children), caption=payload["caption"])
                container = result["id"]
                self.store.update(post["id"], container=container)
            await wait_ready(container)
            if payload.get("automatic"):
                current = self.store.store.prefs(post["owner"])
                allowed = (current.f1_enabled and current.auto_publish) if post["feature"] == "f1" else (
                    current.f2_enabled and current.f2_auto_publish and payload.get("niche") in current.enabled_niches)
                if not allowed:
                    self.store.update(post["id"], state="approval", error="Automatic publishing was paused before publish")
                    raise ValueError("Automatic publishing is paused; approve this item manually when ready")
            # Persist before the external side effect. An ambiguous outcome is never blindly resent.
            self.store.update(post["id"], state="publishing")
            try:
                published = await request("POST", target + "/media_publish", creation_id=container)
                if not published.get("id"):
                    raise ValueError("Publish response has no media ID")
            except BaseException:
                self.store.update(post["id"], state="uncertain", error="Publish outcome uncertain. Inspect Instagram; do not blindly retry.")
                raise
            self.store.update(post["id"], state="published", media_id=published["id"], published_at=time.time(), error="")
            return published["id"]
        finally:
            if self.client is None:
                await client.aclose()

    async def _handle_claimed(self, post, notify, sem: asyncio.Semaphore):
        async with sem, self._account_lock(post["account"] or "default"):
            try:
                media_id = await self.process(post)
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                if self.store.get(post["id"])["state"] not in {"uncertain", "approval"}:
                    err_text = str(exc).strip() or type(exc).__name__
                    self.store.update(post["id"], state="failed", error=err_text[:500])
                message = f"Instagram {post['id']}: {self.store.get(post['id'])['error']}"
            else:
                message = f"Published to Instagram · {post['id']} · media {media_id}"
            try:
                await notify(post, message)
            except Exception:
                pass  # Publication state must not depend on Telegram notification delivery.

    async def run(self, notify):
        self.store.recover(platform="instagram")
        sem = asyncio.Semaphore(self.max_concurrency)
        active: set[asyncio.Task] = set()
        try:
            while True:
                while len(active) < self.max_concurrency:
                    post = self.store.claim(platform="instagram")
                    if not post:
                        break
                    task = asyncio.create_task(self._handle_claimed(post, notify, sem))
                    active.add(task)
                    task.add_done_callback(active.discard)
                if not active:
                    await asyncio.sleep(2)
                else:
                    await asyncio.sleep(0.5)
        except asyncio.CancelledError:
            for t in list(active):
                t.cancel()
            if active:
                await asyncio.gather(*active, return_exceptions=True)
            raise


class XTwitterPublisher:
    """Processes queued publications for X (Twitter) destinations."""

    def __init__(self, store: PublishStore, cfg=None):
        self.store = store
        self.cfg = cfg

    async def process(self, post: dict) -> str:
        handle = post["account"]
        payload = json.loads(post["payload"])
        paths = payload.get("paths", [])
        if not paths:
            raise ValueError("No video media path in publication payload")
        video_path = Path(paths[0])
        if not video_path.is_file():
            raise ValueError(f"Publication video asset not found: {video_path}")
        text = payload.get("caption") or payload.get("title") or "New clip"
        alt = payload.get("title", "")
        self.store.update(post["id"], state="publishing")

        def submitting():
            self.store.update(post["id"], state="publishing")

        from .social_browsers import resolve_profile
        profile_name = resolve_profile("twitter", handle, payload)
        from .x_browser import XBrowser
        async with XBrowser(self.cfg, profile_name=profile_name) as browser:
            url = await browser.publish(handle, text, video_path, alt, submitting)

        self.store.update(post["id"], state="published", media_id=url, published_at=time.time(), error="")
        return url

    async def run(self, notify):
        self.store.recover(platform="twitter")
        while True:
            post = self.store.claim(platform="twitter")
            if not post:
                await asyncio.sleep(2)
                continue
            try:
                url = await self.process(post)
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                if self.store.get(post["id"])["state"] not in {"uncertain", "approval"}:
                    self.store.update(post["id"], state="failed", error=str(exc)[:500])
                message = f"X (Twitter) {post['id']}: {self.store.get(post['id'])['error']}"
            else:
                message = f"Published to X (Twitter) · {post['id']} · {url}"
            try:
                await notify(post, message)
            except Exception:
                pass



class TikTokPublisher:
    """Processes queued publications for TikTok destinations via isolated browser profiles."""

    def __init__(self, store: PublishStore, cfg=None):
        from .config import Config
        self.store = store
        self.cfg = cfg or Config.load()

    async def process(self, post: dict) -> str:
        handle = post["account"] or "clips"
        payload = json.loads(post["payload"])
        paths = payload.get("paths", [])
        if not paths:
            raise ValueError("No video media path in publication payload")
        video_path = Path(paths[0])
        if not video_path.is_file():
            raise ValueError(f"Publication video asset not found: {video_path}")
        caption = payload.get("caption") or payload.get("title") or "New clip"
        alt = payload.get("title", "")
        self.store.update(post["id"], state="publishing")

        def submitting():
            self.store.update(post["id"], state="publishing")

        from .social_browsers import resolve_profile
        profile_name = resolve_profile("tiktok", handle, payload)

        from .tiktok_browser import TikTokBrowser
        async with TikTokBrowser(self.cfg, profile_name=profile_name) as browser:
            url = await browser.publish(handle, caption, video_path, alt, submitting)

        self.store.update(post["id"], state="published", media_id=url, published_at=time.time(), error="")
        return url

    async def run(self, notify):
        self.store.recover(platform="tiktok")
        while True:
            post = self.store.claim(platform="tiktok")
            if not post:
                await asyncio.sleep(2)
                continue
            try:
                url = await self.process(post)
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                if self.store.get(post["id"])["state"] not in {"uncertain", "approval"}:
                    self.store.update(post["id"], state="failed", error=str(exc)[:500])
                message = f"TikTok {post['id']}: {self.store.get(post['id'])['error']}"
            else:
                message = f"Published to TikTok · {post['id']} · {url}"
            try:
                await notify(post, message)
            except Exception:
                pass
