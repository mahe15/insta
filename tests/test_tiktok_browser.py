import asyncio
from pathlib import Path
import pytest

from cliper.tiktok_browser import TikTokBrowser, normalize_caption


def test_normalize_caption_tiktok():
    raw = "Viral video \u200bwith “smart quotes” and — dash\xa0\n\n\nNext line #tiktok #viral"
    clean = normalize_caption(raw)
    assert "\u200b" not in clean
    assert "\xa0" not in clean
    assert '"smart quotes"' in clean
    assert "-- dash" in clean
    assert "#tiktok #viral" in clean


def test_tiktok_browser_profile_path_and_lock(cfg):
    browser = TikTokBrowser(cfg, profile_name="bro-3")
    assert browser.profile_name == "bro-3"
    assert browser.profile == cfg.data_dir / "browsers" / "bro-3"
    assert "bro-3.lock" in str(browser.lock.lock_file)


@pytest.mark.parametrize("handle", ["tiktok_fixture", "wrong_account"])
async def test_tiktok_browser_publish_and_account_guard(cfg, handle):
    from playwright.async_api import async_playwright
    page_html = '''
    <div data-e2e="profile-icon">
        <a href="/@tiktok_fixture" role="link">Profile</a>
    </div>
    <div id="upload-box">
        <input type="file" onchange="document.getElementById('caption_step').style.display='block'">
        <div id="caption_step" style="display:none">
            <div role="textbox" contenteditable="true" data-placeholder="Add a caption..."></div>
            <button id="post-btn" role="button" onclick="document.getElementById('success').style.display='block'">Post</button>
        </div>
        <div id="success" style="display:none">
            <span>Your video is being uploaded to TikTok</span>
            <a href="/@tiktok_fixture">Manage your posts</a>
        </div>
    </div>
    '''
    path = cfg.data_dir / "tiktok_test.mp4"
    path.write_bytes(b"\x00" * 1024)
    submitted = []

    chrome_installed = (
        Path(r"C:\Program Files\Google\Chrome\Application\chrome.exe").exists()
        or Path(r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe").exists()
    )
    edge_installed = Path(r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe").exists()
    channel = "chrome" if chrome_installed else ("msedge" if edge_installed else None)
    launch_kwargs = {"headless": True}
    if channel:
        launch_kwargs["channel"] = channel

    async with async_playwright() as pw:
        browser = await pw.chromium.launch(**launch_kwargs)
        context = await browser.new_context()
        await context.route("https://www.tiktok.com/**", lambda route: route.fulfill(status=200, content_type="text/html", body=page_html))
        adapter = TikTokBrowser(cfg, profile_name="bro-2")
        adapter.context = context

        if handle == "tiktok_fixture":
            url = await adapter.publish(
                handle,
                "Check out this viral TikTok! #fyp #cliper",
                path,
                "",
                lambda: submitted.append(True)
            )
            assert "@tiktok_fixture" in url
            assert submitted == [True]
        else:
            with pytest.raises(ValueError, match="Wrong TikTok account"):
                await adapter.publish(
                    handle,
                    "Check out this viral TikTok!",
                    path,
                    "",
                    lambda: submitted.append(True)
                )
            assert not submitted

        await browser.close()
