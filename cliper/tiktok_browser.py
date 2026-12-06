"""Visible TikTok creator upload automation in CLIPER's isolated Chromium profiles."""
from __future__ import annotations

import asyncio
import logging
import random
import re
from pathlib import Path
from urllib.parse import urlsplit

from .browser_provider import BrowserEditorialClient, BrowserProviderError, STEALTH_SCRIPT
from .config import Config

log = logging.getLogger(__name__)


def normalize_caption(s: str) -> str:
    """Normalize caption text, hashtags, and whitespace for TikTok."""
    if not s:
        return ""
    s = re.sub(r"[\u200b\u200c\u200d\u200e\u200f\ufeff]", "", s)
    s = s.replace("\xa0", " ")
    s = s.replace("“", '"').replace("”", '"').replace("‘", "'").replace("’", "'")
    s = s.replace("…", "...").replace("—", "--").replace("–", "-")
    s = s.replace("\r\n", "\n").replace("\r", "\n")
    s = re.sub(r"[ \t]+", " ", s)
    s = re.sub(r"\n\s*\n+", "\n\n", s)
    return "\n".join(line.strip() for line in s.splitlines()).strip()


class TikTokBrowser(BrowserEditorialClient):
    """Automates publishing TikTok videos through the visible web UI in an isolated profile."""

    def __init__(self, cfg: Config, profile_name: str | None = None):
        super().__init__(cfg, profile_name=profile_name)

    async def account(self, page, expected: str = "") -> str:
        """Verifies an authenticated TikTok session and detects current account handle."""
        # Check if clearly on a login page
        if "tiktok.com/login" in page.url or "tiktok.com/signup" in page.url:
            raise BrowserProviderError(
                f"Sign in to TikTok in browser profile '{self.profile_name}' using scripts/browser-session.ps1"
            )

        # Look for user profile links or avatar indicators
        profile_icon = page.locator(
            '[data-e2e="profile-icon"], img[class*="avatar" i], '
            'a[href*="/@"][role="link"], a[href*="/@"], '
            'div[class*="user-avatar" i], div[class*="avatar" i]'
        ).first

        login_button = page.locator(
            'button:has-text("Log in"), a:has-text("Log in"), '
            'button[data-e2e="top-login-button"], a[data-e2e="login-button"]'
        ).first

        actual_username = None
        try:
            # Check for avatar or profile link
            user_links = page.locator('a[href*="/@"]')
            count = await user_links.count()
            for i in range(min(5, count)):
                link = user_links.nth(i)
                href = await link.get_attribute("href") or ""
                match = re.search(r"/@([A-Za-z0-9_.-]+)", href)
                if match and match.group(1).lower() not in {"login", "signup", "explore"}:
                    actual_username = match.group(1)
                    break
        except Exception:
            pass

        # If login button is prominently visible and no profile indicator is present
        try:
            if not actual_username and await login_button.is_visible() and not await profile_icon.is_visible():
                raise BrowserProviderError(
                    f"Sign in to TikTok in browser profile '{self.profile_name}' using scripts/browser-session.ps1"
                )
        except BrowserProviderError:
            raise
        except Exception:
            pass

        clean_expected = (expected or "").strip().lstrip("@")
        if clean_expected and clean_expected.lower() not in {"default", "main", "clips", "tiktok", "account", ""}:
            if actual_username and actual_username.lower() != clean_expected.lower():
                raise ValueError(
                    f"Wrong TikTok account signed in. Expected @{clean_expected}, but detected @{actual_username}. "
                    f"Switch accounts in browser profile '{self.profile_name}' before publishing."
                )

        return actual_username or clean_expected or "user"

    async def dismiss_popups(self, page):
        """Dismiss common TikTok modals, cookies, or onboarding popups."""
        popups = [
            'button:has-text("Not now")',
            'button:has-text("Cancel")',
            'button:has-text("Dismiss")',
            'button:has-text("Got it")',
            'button:has-text("Accept all")',
            'div[role="dialog"] button:has-text("Cancel")',
            'div[role="dialog"] [aria-label="Close"]',
            'button[aria-label="Close"]',
        ]
        for sel in popups:
            try:
                btn = page.locator(sel).first
                if await btn.is_visible():
                    await btn.click()
                    await asyncio.sleep(0.3)
            except Exception:
                pass

    async def publish(self, handle: str, text: str, media: Path, alt: str, submitting: callable) -> str:
        """Upload and post a video to TikTok via the Creator upload center."""
        if not media.is_file():
            raise ValueError(f"Media asset not found: {media}")

        clean_text = normalize_caption(text)
        page = await self.context.new_page()
        try:
            await self.context.grant_permissions(["clipboard-read", "clipboard-write"], origin="https://www.tiktok.com")
        except Exception:
            pass
        try:
            await page.add_init_script(STEALTH_SCRIPT)
        except Exception:
            pass

        try:
            # Navigate to TikTok Creator Center upload
            upload_url = "https://www.tiktok.com/creator-center/upload?from=upload"
            await page.goto(upload_url, wait_until="domcontentloaded", timeout=45000)
            await asyncio.sleep(random.uniform(1.0, 2.0))

            # If redirected to login, verify
            if "tiktok.com/login" in page.url:
                raise BrowserProviderError(
                    f"Sign in to TikTok in browser profile '{self.profile_name}' using scripts/browser-session.ps1"
                )

            active_handle = await self.account(page, handle)
            await self.dismiss_popups(page)

            # Locate file input - may be on main page or inside an iframe
            file_input = page.locator('input[type="file"]').first
            target_frame = None

            if not await file_input.count():
                # Check frames for embedded upload widget
                for frame in page.frames:
                    cand = frame.locator('input[type="file"]').first
                    if await cand.count():
                        file_input = cand
                        target_frame = frame
                        break

            if not await file_input.count():
                # Fallback to direct upload url
                await page.goto("https://www.tiktok.com/upload?lang=en", wait_until="domcontentloaded", timeout=45000)
                await asyncio.sleep(random.uniform(1.0, 2.0))
                file_input = page.locator('input[type="file"]').first
                if not await file_input.count():
                    for frame in page.frames:
                        cand = frame.locator('input[type="file"]').first
                        if await cand.count():
                            file_input = cand
                            target_frame = frame
                            break

            await file_input.wait_for(state="attached", timeout=25000)
            await file_input.set_input_files(str(media.resolve()))
            await asyncio.sleep(random.uniform(1.5, 2.5))

            context_elem = target_frame if target_frame else page

            # Wait for upload to complete / caption editor to become ready
            caption_box = context_elem.locator(
                'div[contenteditable="true"], '
                'div[class*="DraftEditor" i], '
                'div[class*="notranslate" i][contenteditable="true"], '
                '[data-placeholder*="caption" i], '
                'div[class*="caption" i] [contenteditable="true"]'
            ).first

            await caption_box.wait_for(state="visible", timeout=30000)
            await caption_box.click()
            await asyncio.sleep(random.uniform(0.3, 0.6))

            # Clear any default text
            try:
                await page.keyboard.press("ControlOrMeta+A")
                await page.keyboard.press("Backspace")
                await asyncio.sleep(0.1)
            except Exception:
                pass

            # Insert caption & hashtags
            try:
                await page.keyboard.insert_text(clean_text)
                await asyncio.sleep(random.uniform(0.5, 1.0))
            except Exception:
                try:
                    await page.evaluate("(t) => navigator.clipboard.writeText(t)", clean_text)
                    await page.keyboard.press("ControlOrMeta+V")
                except Exception:
                    await caption_box.press_sequentially(clean_text, delay=random.randint(5, 12))

            # Dismiss hashtag popup if open
            try:
                await page.keyboard.press("Escape")
                await asyncio.sleep(0.2)
            except Exception:
                pass

            # Wait for Post button to become enabled
            post_btn = context_elem.locator(
                'button:has-text("Post"), '
                'button[data-e2e="post_video_button"], '
                'div[role="button"]:has-text("Post"), '
                'button[class*="btn-post" i]'
            ).first

            await post_btn.wait_for(state="visible", timeout=30000)

            # Wait up to 60 seconds if upload is still progressing (disabled button)
            for _ in range(60):
                is_disabled = await post_btn.get_attribute("disabled")
                aria_disabled = await post_btn.get_attribute("aria-disabled")
                classes = await post_btn.get_attribute("class") or ""
                if not is_disabled and aria_disabled != "true" and "disabled" not in classes.lower():
                    break
                await asyncio.sleep(1.0)

            submitting()
            await post_btn.click()
            await asyncio.sleep(random.uniform(2.0, 3.5))

            # Check for success indicators
            # TikTok often displays "Manage your posts" button or modal, or "Your video is being uploaded"
            success_elem = context_elem.locator(
                'button:has-text("Manage your posts"), '
                'button:has-text("Upload another video"), '
                'div:has-text("uploaded"), '
                'div:has-text("Your video is being uploaded"), '
                'a:has-text("Manage your posts")'
            ).first

            try:
                await success_elem.wait_for(state="visible", timeout=25000)
            except Exception:
                pass

            post_url = f"https://www.tiktok.com/@{active_handle}"
            return post_url
        finally:
            if not page.is_closed():
                await page.close()


async def login(cfg: Config, profile_name: str | None = None):
    """Interactive login to TikTok in the specified browser profile."""
    from dataclasses import replace
    target_profile = profile_name or "bro-1"
    async with TikTokBrowser(replace(cfg, browser_headless=False), profile_name=target_profile) as browser:
        page = await browser.context.new_page()
        try:
            await page.add_init_script(STEALTH_SCRIPT)
        except Exception:
            pass
        await page.goto("https://www.tiktok.com/login", wait_until="domcontentloaded", timeout=45000)
        print(f"Sign in to your TikTok account in browser profile '{target_profile}'. Close the browser window when finished.", flush=True)
        while browser.context.pages:
            await asyncio.sleep(0.5)
