"""Visible X composer automation in CLIPER's existing shared Chromium profile."""
from __future__ import annotations

import asyncio
import random
import re
from pathlib import Path
from urllib.parse import urlsplit

from .browser_provider import BrowserEditorialClient, BrowserProviderError, STEALTH_SCRIPT


def normalize_text(s: str) -> str:
    """Normalize text extracted from rich contenteditable DOM or drafts."""
    if not s:
        return ""
    # Strip zero-width and invisible unicode characters
    s = re.sub(r"[\u200b\u200c\u200d\u200e\u200f\ufeff]", "", s)
    # Replace non-breaking spaces with regular space
    s = s.replace("\xa0", " ")
    # Normalize typographic smart quotes and dashes that Twitter composer may auto-convert
    s = s.replace("“", '"').replace("”", '"').replace("‘", "'").replace("’", "'")
    s = s.replace("…", "...").replace("—", "--").replace("–", "-")
    # Normalize line breaks
    s = s.replace("\r\n", "\n").replace("\r", "\n")
    # Normalize horizontal whitespace
    s = re.sub(r"[ \t]+", " ", s)
    # Normalize multiple newlines
    s = re.sub(r"\n\s*\n+", "\n\n", s)
    return "\n".join(line.strip() for line in s.splitlines()).strip()


def text_matches(actual: str, expected: str) -> bool:
    """Check if composer content matches the expected draft, ignoring editor quirks."""
    norm_actual = normalize_text(actual)
    norm_expected = normalize_text(expected)
    if norm_actual == norm_expected:
        return True
    # Strip all whitespace for a whitespace-insensitive check
    clean_actual = re.sub(r"\s+", "", norm_actual)
    clean_expected = re.sub(r"\s+", "", norm_expected)
    if clean_actual == clean_expected:
        return True
    return False


class XBrowser(BrowserEditorialClient):
    def __init__(self, cfg: Config, profile_name: str | None = None):
        super().__init__(cfg, profile_name=profile_name)

    async def account(self, page, expected: str = "") -> str:
        """Verifies an active X session in the browser profile without enforcing a specific username."""
        link = page.locator('a[data-testid="AppTabBar_Profile_Link"]')
        try:
            await link.wait_for(state="visible", timeout=20000)
        except Exception:
            arkose = page.locator('iframe[src*="arkoselabs"], iframe[title*="challenge" i]')
            if await arkose.count() and await arkose.first.is_visible():
                raise BrowserProviderError(
                    "X presented a bot verification challenge (Arkose). Open scripts/x-login.ps1 to solve it in the browser."
                ) from None
            raise BrowserProviderError("Sign in to X in the shared Chromium profile using scripts/x-login.ps1") from None
        href = await link.get_attribute("href") or ""
        actual = urlsplit(href).path.strip("/")
        return actual or "user"

    async def publish(self, handle: str, text: str, media: Path, alt: str, submitting: callable) -> str:
        clean_text = normalize_text(text)
        if len(clean_text) > 280:
            clean_text = clean_text[:277] + "..."

        page = await self.context.new_page()
        try:
            await self.context.grant_permissions(["clipboard-read", "clipboard-write"], origin="https://x.com")
        except Exception:
            pass
        try:
            await page.add_init_script(STEALTH_SCRIPT)
        except Exception:
            pass
        try:
            await page.goto("https://x.com/home", wait_until="domcontentloaded", timeout=45000)
            active_handle = await self.account(page, handle)
            await asyncio.sleep(random.uniform(0.3, 0.6))
            await page.goto("https://x.com/compose/post", wait_until="domcontentloaded", timeout=45000)
            editor = page.locator('[data-testid="tweetTextarea_0"], div[role="textbox"][data-testid^="tweetTextarea"]').first
            await editor.wait_for(state="visible", timeout=15000)
            try:
                await editor.hover()
                await asyncio.sleep(random.uniform(0.1, 0.2))
                await editor.click()
            except Exception:
                pass

            # Clear any pre-existing text or leftover draft in the composer
            try:
                await page.keyboard.press("ControlOrMeta+A")
                await asyncio.sleep(0.05)
                await page.keyboard.press("Backspace")
                await asyncio.sleep(random.uniform(0.1, 0.2))
            except Exception:
                pass

            # Insert text cleanly without triggering typeahead autocomplete.
            inserted = False
            # Method 1: Clipboard paste (fastest, cleanest in Lexical, zero typeahead trigger)
            try:
                await page.evaluate("(t) => navigator.clipboard.writeText(t)", clean_text)
                await page.keyboard.press("ControlOrMeta+V")
                await asyncio.sleep(random.uniform(0.2, 0.4))
                if text_matches(await editor.inner_text(), clean_text):
                    inserted = True
            except Exception:
                pass

            # Method 2: Single-block insert_text (bypasses keypress listeners)
            if not inserted:
                try:
                    await page.keyboard.press("ControlOrMeta+A")
                    await page.keyboard.press("Backspace")
                    await page.keyboard.insert_text(clean_text)
                    await asyncio.sleep(random.uniform(0.2, 0.4))
                    if text_matches(await editor.inner_text(), clean_text):
                        inserted = True
                except Exception:
                    pass

            # Method 3: Fallback sequential typing if editor is still empty
            if not inserted:
                curr = await editor.inner_text()
                if not curr.strip():
                    try:
                        await editor.press_sequentially(clean_text, delay=random.randint(5, 10))
                        await asyncio.sleep(random.uniform(0.2, 0.4))
                    except Exception:
                        pass

            # Dismiss any typeahead dropdown (hashtag / mention suggestions) if one opened
            try:
                typeahead = page.locator('[role="listbox"], [data-testid*="typeahead" i], [data-testid="Typeahead"]')
                if await typeahead.count() and await typeahead.first.is_visible():
                    await page.keyboard.press("Escape")
                    await asyncio.sleep(0.1)
            except Exception:
                pass

            await asyncio.sleep(random.uniform(0.3, 0.6))
            await page.locator('input[data-testid="fileInput"]').first.set_input_files(str(media.resolve()))
            attachments = page.locator('[data-testid="attachments"]').first
            await attachments.wait_for(state="visible", timeout=60000)
            if media.suffix.lower() in {".jpg", ".jpeg", ".png"} and alt:
                description = page.get_by_role("button", name=re.compile("Add description|Add image description", re.I)).first
                if await description.is_visible():
                    try:
                        await description.hover()
                        await asyncio.sleep(random.uniform(0.1, 0.2))
                    except Exception:
                        pass
                    await description.click()
                    field = page.get_by_role("textbox", name=re.compile("description", re.I)).first
                    await field.fill(alt[:1000])
                    await asyncio.sleep(random.uniform(0.1, 0.3))
                    await page.get_by_role("button", name="Save", exact=True).click()

            button = page.locator('[data-testid="tweetButton"], [data-testid="tweetButtonInline"]').first
            deadline = asyncio.get_running_loop().time() + 180
            while not await button.is_enabled():
                if asyncio.get_running_loop().time() > deadline:
                    raise ValueError("X did not finish preparing the attachment; nothing was submitted")
                await asyncio.sleep(.5)

            # Dismiss any leftover typeahead dropdown if present
            try:
                typeahead = page.locator('[role="listbox"], [data-testid*="typeahead" i], [data-testid="Typeahead"]')
                if await typeahead.count() and await typeahead.first.is_visible():
                    await page.keyboard.press("Escape")
                    await asyncio.sleep(0.1)
            except Exception:
                pass

            current_raw = await editor.inner_text()
            if not text_matches(current_raw, clean_text):
                try:
                    await editor.click()
                    await page.keyboard.press("ControlOrMeta+A")
                    await page.keyboard.press("Backspace")
                    await page.evaluate("(t) => navigator.clipboard.writeText(t)", clean_text)
                    await page.keyboard.press("ControlOrMeta+V")
                    await asyncio.sleep(0.2)
                    typeahead = page.locator('[role="listbox"], [data-testid*="typeahead" i], [data-testid="Typeahead"]')
                    if await typeahead.count() and await typeahead.first.is_visible():
                        await page.keyboard.press("Escape")
                except Exception:
                    pass

            if await page.locator('[data-testid="toast"]').filter(has_text=re.compile("failed|error|unsupported", re.I)).count():
                raise ValueError("X reported an attachment error; nothing was submitted")
            arkose = page.locator('iframe[src*="arkoselabs"], iframe[title*="challenge" i]')
            if await arkose.count() and await arkose.first.is_visible():
                raise BrowserProviderError("X triggered an Arkose bot verification challenge; submission held.")
            await asyncio.sleep(random.uniform(0.5, 1.0))
            try:
                await button.hover()
                await asyncio.sleep(random.uniform(0.2, 0.4))
            except Exception:
                pass
            # Commit submission intent before the sole irreversible UI action.
            submitting()
            await button.click(timeout=10000)

            # Wait for confirmation URL with graceful fallback
            url = None
            sent = page.locator('[data-testid="toast"] a[href*="/status/"]').first
            try:
                await sent.wait_for(state="visible", timeout=15000)
                href = await sent.get_attribute("href")
                if href:
                    url = "https://x.com" + href if href.startswith("/") else href
            except Exception:
                pass

            if not url:
                try:
                    await editor.wait_for(state="detached", timeout=10000)
                except Exception:
                    pass
                url = f"https://x.com/{active_handle}"

            return url
        finally:
            if not page.is_closed():
                await page.close()


async def login(cfg, profile_name: str | None = None):
    from dataclasses import replace
    target_profile = profile_name or "bro-1"
    async with XBrowser(replace(cfg, browser_headless=False), profile_name=target_profile) as browser:
        page = await browser.context.new_page()
        try:
            await page.add_init_script(STEALTH_SCRIPT)
        except Exception:
            pass
        await page.goto("https://x.com/home", wait_until="domcontentloaded", timeout=45000)
        print(f"Sign in to the intended X account in browser profile '{target_profile}'. Close this browser when finished.", flush=True)
        while browser.context.pages:
            await asyncio.sleep(.5)
