"""Multi-account browser session manager for CLIPER.

Manages 5 distinct, isolated Chromium browser profiles (bro-1, bro-2, bro-3, bro-4, bro-5)
hosting up to 15 social media accounts (5 TikTok, 5 X/Twitter, 5 Instagram) with zero
session collision, dedicated lock files, and automated clip upload routing.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import shutil
from dataclasses import replace
from pathlib import Path

from .browser_provider import BrowserBusyError, BrowserProviderError, STEALTH_SCRIPT
from .config import Config

log = logging.getLogger(__name__)

BROWSER_PROFILES = ("bro-1", "bro-2", "bro-3", "bro-4", "bro-5")
SUPPORTED_PLATFORMS = ("instagram", "twitter", "tiktok")

PLATFORM_LOGIN_URLS = {
    "instagram": "https://www.instagram.com/",
    "twitter": "https://x.com/login",
    "x": "https://x.com/login",
    "tiktok": "https://www.tiktok.com/login",
}

DEFAULT_CONFIG_PATH = Path("config/social_accounts.json")


def default_social_config() -> dict:
    """Return default scaffold for the 5 browser sessions and 15 accounts."""
    config = {"profiles": {}}
    for i, prof in enumerate(BROWSER_PROFILES, 1):
        config["profiles"][prof] = {
            "name": f"Browser Session {i}",
            "description": f"Dedicated browser profile for Account #{i}",
            "instagram": {
                "handle": "",
                "status": "unconfigured",
                "notes": f"Instagram Account #{i}",
            },
            "twitter": {
                "handle": "",
                "status": "unconfigured",
                "notes": f"X / Twitter Account #{i}",
            },
            "tiktok": {
                "handle": "",
                "status": "unconfigured",
                "notes": f"TikTok Account #{i}",
            },
        }
    return config


def load_social_config(root: Path | None = None) -> dict:
    """Load config/social_accounts.json, initializing defaults if missing."""
    target = (root / DEFAULT_CONFIG_PATH) if root else DEFAULT_CONFIG_PATH
    if not target.is_file():
        cfg = default_social_config()
        save_social_config(cfg, root)
        return cfg
    try:
        data = json.loads(target.read_text("utf-8"))
        # Ensure all 5 profiles and 3 platforms exist in the structure
        default = default_social_config()
        for p in BROWSER_PROFILES:
            if p not in data.get("profiles", {}):
                data.setdefault("profiles", {})[p] = default["profiles"][p]
            else:
                for plat in ("instagram", "twitter", "tiktok"):
                    if plat not in data["profiles"][p]:
                        data["profiles"][p][plat] = default["profiles"][p][plat]
        return data
    except Exception as exc:
        log.warning("Failed to parse %s: %s; using defaults", target, exc)
        return default_social_config()


def save_social_config(data: dict, root: Path | None = None) -> None:
    """Save social account configuration to config/social_accounts.json."""
    target = (root / DEFAULT_CONFIG_PATH) if root else DEFAULT_CONFIG_PATH
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")


def ensure_browser_profiles(cfg: Config) -> dict[str, Path]:
    """Ensure directory structure exists for all 5 browser profiles."""
    browsers_dir = cfg.data_dir / "browsers"
    browsers_dir.mkdir(parents=True, exist_ok=True)
    profiles = {}
    for p in BROWSER_PROFILES:
        prof_dir = browsers_dir / p
        prof_dir.mkdir(parents=True, exist_ok=True)
        profiles[p] = prof_dir
    return profiles


def resolve_profile(
    platform: str,
    account_or_profile: str | None = None,
    payload: dict | None = None,
    root: Path | None = None,
) -> str:
    """Resolve which browser profile (bro-1 .. bro-5) to use for uploading.

    Precedence:
    1. Explicit 'profile' in payload (e.g. payload["profile"] = "bro-2")
    2. Explicit bro-1..bro-5 passed in account parameter
    3. Alias like '1', 'bro1', 'acc1' -> mapped to bro-1
    4. Account matching a configured handle for this platform in social_accounts.json
    5. Default fallback to 'bro-1' (or 'chatgpt-profile' if bro-1 is completely untouched)
    """
    clean_platform = "twitter" if platform in ("twitter", "x") else platform.lower().strip()

    # 1. Payload explicitly designates profile
    if payload and isinstance(payload, dict):
        p_val = payload.get("profile") or payload.get("browser_profile")
        if p_val and str(p_val).strip().lower() in BROWSER_PROFILES:
            return str(p_val).strip().lower()

    acc = (account_or_profile or "").strip().lower().lstrip("@")

    # 2. Account is explicitly bro-1 .. bro-5
    if acc in BROWSER_PROFILES:
        return acc

    # 3. Numeric or shortcut alias
    alias_map = {
        "1": "bro-1", "bro1": "bro-1", "acc1": "bro-1", "account1": "bro-1",
        "2": "bro-2", "bro2": "bro-2", "acc2": "bro-2", "account2": "bro-2",
        "3": "bro-3", "bro3": "bro-3", "acc3": "bro-3", "account3": "bro-3",
        "4": "bro-4", "bro4": "bro-4", "acc4": "bro-4", "account4": "bro-4",
        "5": "bro-5", "bro5": "bro-5", "acc5": "bro-5", "account5": "bro-5",
    }
    if acc in alias_map:
        return alias_map[acc]

    # 4. Check configured accounts in social_accounts.json
    social_cfg = load_social_config(root)
    profiles = social_cfg.get("profiles", {})
    if acc:
        for prof_key, prof_data in profiles.items():
            plat_data = prof_data.get(clean_platform, {})
            configured_handle = (plat_data.get("handle") or "").strip().lower().lstrip("@")
            if configured_handle and configured_handle == acc:
                return prof_key

    # 5. Default fallback
    return "bro-1"


def get_profiles_status(cfg: Config, root: Path | None = None) -> list[dict]:
    """Inspect and report the status of all 5 browser profiles and 15 accounts."""
    ensure_browser_profiles(cfg)
    social_cfg = load_social_config(root)
    browsers_dir = cfg.data_dir / "browsers"

    results = []
    for prof in BROWSER_PROFILES:
        prof_dir = browsers_dir / prof
        lock_file = browsers_dir / f"{prof}.lock"
        is_locked = False
        if lock_file.exists():
            try:
                # Try acquiring lock briefly to see if another process holds it
                from filelock import FileLock, Timeout
                fl = FileLock(str(lock_file), timeout=0.05)
                fl.acquire()
                fl.release()
            except Timeout:
                is_locked = True
            except Exception:
                pass

        size_bytes = 0
        file_count = 0
        if prof_dir.exists():
            try:
                for entry in prof_dir.rglob("*"):
                    if entry.is_file():
                        file_count += 1
                        size_bytes += entry.stat().st_size
            except Exception:
                pass

        prof_meta = social_cfg.get("profiles", {}).get(prof, {})
        results.append({
            "profile": prof,
            "name": prof_meta.get("name", prof),
            "description": prof_meta.get("description", ""),
            "path": str(prof_dir),
            "is_locked": is_locked,
            "size_mb": round(size_bytes / (1024 * 1024), 2),
            "file_count": file_count,
            "has_data": file_count > 10,
            "instagram": prof_meta.get("instagram", {}),
            "twitter": prof_meta.get("twitter", {}),
            "tiktok": prof_meta.get("tiktok", {}),
        })
    return results


async def open_browser_session(
    cfg: Config,
    profile_name: str,
    platform: str = "all",
    timeout_minutes: int = 60,
) -> None:
    """Launch an interactive Chromium browser window with the requested profile and platform tabs.

    Injects stealth scripts and keeps the browser session open until the user closes it.
    """
    if profile_name not in BROWSER_PROFILES:
        raise ValueError(f"Unknown browser profile '{profile_name}'. Must be one of {BROWSER_PROFILES}")

    from .browser_provider import BrowserEditorialClient
    ensure_browser_profiles(cfg)

    # Use visible non-headless browser
    client_cfg = replace(cfg, browser_headless=False)
    client = BrowserEditorialClient(client_cfg, profile_name=profile_name)

    async with client as browser:
        context = browser.context

        # Determine target URLs to open in tabs
        target_platform = platform.lower().strip()
        urls_to_open: list[str] = []
        if target_platform in ("all", "both", "full"):
            urls_to_open = [
                PLATFORM_LOGIN_URLS["instagram"],
                PLATFORM_LOGIN_URLS["twitter"],
                PLATFORM_LOGIN_URLS["tiktok"],
            ]
        elif target_platform in PLATFORM_LOGIN_URLS:
            urls_to_open = [PLATFORM_LOGIN_URLS[target_platform]]
        else:
            urls_to_open = [
                PLATFORM_LOGIN_URLS["instagram"],
                PLATFORM_LOGIN_URLS["twitter"],
                PLATFORM_LOGIN_URLS["tiktok"],
            ]

        opened_pages = []
        for i, url in enumerate(urls_to_open):
            page = await context.new_page() if i > 0 else context.pages[0] if context.pages else await context.new_page()
            try:
                await page.add_init_script(STEALTH_SCRIPT)
            except Exception:
                pass
            try:
                await page.goto(url, wait_until="domcontentloaded", timeout=45000)
            except Exception as exc:
                log.warning("Navigation to %s failed: %s", url, exc)
            opened_pages.append(page)

        print(f"\n=======================================================================", flush=True)
        print(f" Browser '{profile_name}' is now open!                                 ", flush=True)
        print(f" Log into your 1 Instagram, 1 X (Twitter), and 1 TikTok account here.  ", flush=True)
        print(f" When finished, simply close the browser window.                       ", flush=True)
        print(f"=======================================================================\n", flush=True)

        # Wait until user closes all browser tabs/windows
        start_time = asyncio.get_event_loop().time()
        max_duration = timeout_minutes * 60
        while context.pages:
            await asyncio.sleep(0.5)
            if (asyncio.get_event_loop().time() - start_time) > max_duration:
                break
