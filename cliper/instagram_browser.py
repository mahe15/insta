"""Visible Instagram Reel composer automation in CLIPER's shared Chromium profile."""
from __future__ import annotations

import asyncio
import random
import re
from pathlib import Path
from urllib.parse import urlsplit

from .browser_provider import BrowserEditorialClient, BrowserProviderError, STEALTH_SCRIPT


def normalize_caption(s: str) -> str:
    """Normalize caption text, hashtags, and whitespace."""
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


class InstagramBrowser(BrowserEditorialClient):
    """Automates publishing Instagram Reels through the visible web UI in the existing profile."""

    def __init__(self, cfg: Config, profile_name: str | None = None):
        super().__init__(cfg, profile_name=profile_name)

    async def account(self, page, expected: str) -> str:
        """Verifies an authenticated Instagram session and checks target account handle if provided."""
        # Check if redirected to login or if login form is present
        if "accounts/login" in page.url or await page.locator('input[name="username"], input[name="password"]').count():
            raise BrowserProviderError(
                "Sign in to Instagram in the shared Chromium profile using scripts/instagram-login.ps1"
            )

        # Look for the user profile link or navigation icons in the left sidebar
        profile_img = page.locator('img[alt*="profile picture" i]').first
        profile_link = page.locator('a[href^="/"][role="link"]:has(img), a:has(svg[aria-label="Profile"])').first

        actual_username = None
        try:
            if await profile_img.is_visible():
                alt_text = await profile_img.get_attribute("alt") or ""
                match = re.search(r"^(.*?)(?:'s|\s+profile)", alt_text, re.IGNORECASE)
                if match:
                    actual_username = match.group(1).strip()
            if not actual_username and await profile_link.is_visible():
                href = await profile_link.get_attribute("href") or ""
                actual_username = href.strip("/").split("/")[0]
        except Exception:
            pass

        # Check for navigation icons
        nav = page.locator(
            'svg[aria-label="Home"], svg[aria-label="New post"], svg[aria-label="Create"], '
            '[aria-label="New post"], [aria-label="Create"], a[data-testid="AppTabBar_Profile_Link"]'
        )
        try:
            await nav.first.wait_for(state="visible", timeout=20000)
        except Exception:
            # Check for checkpoint / challenge
            if "challenge" in page.url or await page.locator('iframe[src*="challenge"]').count():
                raise BrowserProviderError(
                    "Instagram presented a security verification challenge. Run scripts/instagram-login.ps1 to resolve it in the browser."
                ) from None
            raise BrowserProviderError(
                "Sign in to Instagram in the shared Chromium profile using scripts/instagram-login.ps1"
            ) from None

        clean_expected = (expected or "").strip().lstrip("@")
        bypass_handles = {"default", "main", "clips", "instagram", "account", "bro-1", "bro-2", "bro-3", "bro-4", "bro-5", "user", ""}
        if clean_expected and clean_expected.lower() not in bypass_handles and not clean_expected.lower().startswith(("bro-", "profile", "acc")):
            if actual_username and actual_username.lower() != clean_expected.lower():
                raise ValueError(
                    f"Wrong Instagram account signed in. Expected @{clean_expected}, but detected @{actual_username}. "
                    "Switch accounts in scripts/instagram-login.ps1 before publishing."
                )

        return actual_username or clean_expected or "user"

    async def dismiss_popups(self, page):
        """Dismiss common Instagram popups (notifications, save login info)."""
        popups = [
            'button:has-text("Not Now")',
            'div[role="dialog"] button:has-text("Not Now")',
            'button:has-text("Cancel")',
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
        if not media.is_file():
            raise ValueError(f"Media asset not found: {media}")

        clean_text = normalize_caption(text)
        page = await self.context.new_page()
        try:
            await self.context.grant_permissions(["clipboard-read", "clipboard-write"], origin="https://www.instagram.com")
        except Exception:
            pass
        try:
            await page.add_init_script(STEALTH_SCRIPT)
        except Exception:
            pass

        try:
            await page.goto("https://www.instagram.com/", wait_until="domcontentloaded", timeout=45000)
            active_handle = await self.account(page, handle)
            await self.dismiss_popups(page)
            await asyncio.sleep(random.uniform(0.3, 0.6))

            async def dismiss_reels_info():
                """Dismiss 'Video posts are now shared as reels' info modals."""
                for _ in range(2):
                    try:
                        ok_button = page.locator(
                            'div[role="dialog"] button:has-text("OK"), '
                            'div[role="dialog"] div[role="button"]:has-text("OK"), '
                            'button:has-text("OK")'
                        ).first
                        if await ok_button.is_visible():
                            await ok_button.click()
                            await asyncio.sleep(0.3)
                    except Exception:
                        pass

            # 1. Click Create button
            create_btn = page.locator(
                'svg[aria-label="New post"], svg[aria-label="Create"], [aria-label="New post"], '
                'a:has-text("Create"), div[role="button"]:has-text("Create"), [aria-label="Create"], span:text-is("Create"), '
                'a:has(svg[aria-label="New post"]), div[role="button"]:has(svg[aria-label="New post"])'
            ).first
            await create_btn.wait_for(state="visible", timeout=20000)
            await create_btn.click()
            await asyncio.sleep(random.uniform(0.4, 0.7))

            # If dialog did not appear directly, look for sub-menu with "Post"
            dialog = page.locator('div[role="dialog"]').last
            if not await dialog.is_visible():
                sub_post = page.locator(
                    'span:text-is("Post"), [role="menuitem"]:has-text("Post"), '
                    'div[role="button"]:has-text("Post"), a:has-text("Post"), svg[aria-label="Post"]'
                ).first
                try:
                    if await sub_post.is_visible():
                        await sub_post.click()
                        await asyncio.sleep(random.uniform(0.3, 0.6))
                except Exception:
                    pass

            # 2. Upload video file via input[type="file"]
            file_input = page.locator('div[role="dialog"] input[type="file"], input[type="file"]').first
            await file_input.wait_for(state="attached", timeout=20000)
            await file_input.set_input_files(str(media.resolve()))
            await asyncio.sleep(random.uniform(1.2, 2.0))

            # Handle "Video posts are now shared as reels" modal if shown
            await dismiss_reels_info()

            dialog = page.locator('div[role="dialog"]').last
            await dialog.wait_for(state="visible", timeout=20000)

            # 3. Step 1: Ensure full 9:16 aspect ratio (Reel format) instead of Instagram's default 1:1 square crop
            try:
                crop_btn = dialog.locator(
                    'button:has(svg[aria-label*="crop" i]), div[role="button"]:has(svg[aria-label*="crop" i]), '
                    'svg[aria-label*="crop" i], [aria-label*="crop" i], svg[aria-label*="ratio" i]'
                ).first
                if await crop_btn.is_visible():
                    await crop_btn.click()
                    await asyncio.sleep(0.3)
                    ratio_btn = dialog.locator(
                        'div[role="button"]:has-text("9:16"), button:has-text("9:16"), span:text-is("9:16"), '
                        'div[role="button"]:has-text("Original"), button:has-text("Original"), span:text-is("Original"), '
                        'svg[aria-label="Photo outline"]'
                    ).first
                    if await ratio_btn.is_visible():
                        await ratio_btn.click()
                        await asyncio.sleep(0.3)
            except Exception:
                pass

            # 4. Advance through steps: Crop -> Edit -> Caption / Share
            for _ in range(6):
                await dismiss_reels_info()

                caption_box = dialog.locator(
                    'div[aria-label*="caption" i], '
                    'div[role="textbox"][aria-label*="caption" i], '
                    'div[role="textbox"], '
                    '[contenteditable="true"]'
                ).first
                share_btn = dialog.locator(
                    'header div[role="button"]:has-text("Share"), header button:has-text("Share"), '
                    'div[role="button"]:has-text("Share"), button:has-text("Share")'
                ).first

                if await share_btn.is_visible() and await caption_box.is_visible():
                    break

                next_btn = dialog.locator(
                    'header div[role="button"]:has-text("Next"), header button:has-text("Next"), '
                    'div[role="button"]:has-text("Next"), button:has-text("Next")'
                ).first
                if await next_btn.is_visible():
                    await next_btn.click()
                    await asyncio.sleep(random.uniform(1.2, 1.8))
                else:
                    await asyncio.sleep(0.8)

                if await share_btn.is_visible() and await caption_box.is_visible():
                    break

            # 5. Enter Caption
            caption_box = dialog.locator(
                'div[aria-label*="caption" i], '
                'div[role="textbox"][aria-label*="caption" i], '
                'div[role="textbox"], '
                '[contenteditable="true"]'
            ).first
            await caption_box.wait_for(state="visible", timeout=20000)
            await caption_box.click()
            await asyncio.sleep(random.uniform(0.2, 0.4))

            # Clear any pre-existing text
            try:
                await page.keyboard.press("ControlOrMeta+A")
                await page.keyboard.press("Backspace")
                await asyncio.sleep(0.1)
            except Exception:
                pass

            # Insert caption cleanly using keyboard insert_text (or clipboard/press fallback)
            try:
                await page.keyboard.insert_text(clean_text)
                await asyncio.sleep(random.uniform(0.3, 0.6))
            except Exception:
                try:
                    await page.evaluate("(t) => navigator.clipboard.writeText(t)", clean_text)
                    await page.keyboard.press("ControlOrMeta+V")
                    await asyncio.sleep(random.uniform(0.2, 0.4))
                except Exception:
                    await caption_box.press_sequentially(clean_text, delay=random.randint(5, 12))

            # Dismiss any popup/autocomplete menu if open (e.g. hashtag listbox)
            try:
                dropdown = page.locator('[role="listbox"]').first
                if await dropdown.is_visible():
                    await page.keyboard.press("Escape")
                    await asyncio.sleep(0.2)
            except Exception:
                pass

            await asyncio.sleep(random.uniform(0.5, 0.8))

            # 6. Click "Share"
            share_btn = dialog.locator(
                'header div[role="button"]:has-text("Share"), header button:has-text("Share"), '
                'div[role="button"]:has-text("Share"), button:has-text("Share")'
            ).first
            await share_btn.wait_for(state="visible", timeout=20000)
            await share_btn.hover()
            await asyncio.sleep(random.uniform(0.2, 0.4))

            # Commit submission intent right before clicking Share
            submitting()
            await share_btn.click()

            # 7. Wait for Reel to be shared
            shared_indicator = dialog.locator(
                'span:has-text("Your reel has been shared"), '
                'span:has-text("Your post has been shared"), '
                'div:has-text("Your reel has been shared"), '
                'div:has-text("Your post has been shared"), '
                ':has-text("has been shared"), '
                'img[alt*="Animated checkmark" i], '
                'img[alt*="checkmark" i], '
                'svg[aria-label*="checkmark" i]'
            ).first

            deadline = asyncio.get_running_loop().time() + 180
            saw_sharing = False
            while True:
                if await shared_indicator.is_visible():
                    break
                if await page.locator(':has-text("Sharing")').count():
                    saw_sharing = True
                if saw_sharing and await page.locator('div[role="dialog"]').count() == 0:
                    break
                if asyncio.get_running_loop().time() > deadline:
                    if await page.locator(':has-text("Couldn\'t post"), :has-text("Upload error"), :has-text("Something went wrong")').count():
                        raise ValueError("Instagram reported an upload error; Reel was not published")
                    raise ValueError("Instagram did not confirm publishing within timeout; check your profile")
                await asyncio.sleep(0.5)

            # Check if there is a "View post" or direct reel link inside the success dialog
            post_url = None
            try:
                view_link = dialog.locator('a:has-text("View post"), a[href*="/reel/"], a[href*="/p/"]').first
                if await view_link.is_visible():
                    href = await view_link.get_attribute("href") or ""
                    if href:
                        post_url = "https://www.instagram.com" + href if href.startswith("/") else href
            except Exception:
                pass

            if not post_url:
                post_url = f"https://www.instagram.com/{active_handle}/reels/"

            return post_url
        finally:
            if not page.is_closed():
                await page.close()


async def login(cfg, profile_name: str | None = None):
    """Interactive login to Instagram in the specified browser profile."""
    from dataclasses import replace
    target_profile = profile_name or "bro-1"
    async with InstagramBrowser(replace(cfg, browser_headless=False), profile_name=target_profile) as browser:
        page = await browser.context.new_page()
        try:
            await page.add_init_script(STEALTH_SCRIPT)
        except Exception:
            pass
        await page.goto("https://www.instagram.com/", wait_until="domcontentloaded", timeout=45000)
        print(f"Sign in to your Instagram account in browser profile '{target_profile}'. Close the browser window when finished.", flush=True)
        while browser.context.pages:
            await asyncio.sleep(0.5)
