import asyncio
from pathlib import Path
from unittest.mock import AsyncMock

import pytest
from PIL import Image

from cliper.instagram_browser import InstagramBrowser, normalize_caption


def test_normalize_caption():
    text = "First line\u200b with “smart quotes” and — dash\xa0\n\n\nSecond line #reel #viral"
    normalized = normalize_caption(text)
    assert "\u200b" not in normalized
    assert "\xa0" not in normalized
    assert '"smart quotes"' in normalized
    assert "-- dash" in normalized
    assert "#reel #viral" in normalized


@pytest.mark.parametrize("handle", ["fixture_ig", "wrong_user"])
async def test_instagram_browser_publish_and_account_guard(cfg, handle):
    from playwright.async_api import async_playwright
    page_html = '''
    <div aria-label="Home" style="display:block;width:24px;height:24px;">Home</div>
    <a href="/fixture_ig/" role="link"><img alt="fixture_ig profile picture" src="data:image/gif;base64,R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7" style="display:block;width:30px;height:30px;"></a>
    <div aria-label="Create" role="button" style="display:block;width:60px;height:30px;" onclick="document.getElementById('modal').style.display='block'">Create</div>
    <div id="modal" role="dialog" style="display:none">
        <input type="file" onchange="document.getElementById('step1').style.display='block'">
        <div id="step1" style="display:none">
            <button id="next1" role="button" style="display:block;width:60px;height:30px;" onclick="document.getElementById('step1').style.display='none';document.getElementById('caption_step').style.display='block'">Next</button>
        </div>
        <div id="caption_step" style="display:none">
            <div role="textbox" aria-label="Write a caption..." contenteditable="true" style="display:block;width:200px;height:80px;"></div>
            <button id="share" role="button" style="display:block;width:60px;height:30px;" onclick="document.getElementById('caption_step').style.display='none';document.getElementById('shared').style.display='block'">Share</button>
        </div>
        <div id="shared" style="display:none">
            <span style="display:block;width:200px;height:30px;">Your reel has been shared.</span>
            <a href="/reel/DB123456789/" style="display:block;width:100px;height:30px;">View post</a>
        </div>
    </div>
    '''
    path = cfg.data_dir / "upload_reel.mp4"
    path.write_bytes(b"\x00" * 1024)  # mock mp4 file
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
        await context.route("https://www.instagram.com/**", lambda route: route.fulfill(status=200, content_type="text/html", body=page_html))
        adapter = InstagramBrowser(cfg)
        adapter.context = context

        if handle == "fixture_ig":
            url = await adapter.publish(
                handle,
                "Check out this cool new Reel! #clips #reels",
                path,
                "",
                lambda: submitted.append(True)
            )
            assert url == "https://www.instagram.com/reel/DB123456789/"
            assert submitted == [True]
        else:
            with pytest.raises(ValueError, match="Wrong Instagram account"):
                await adapter.publish(
                    handle,
                    "Check out this cool new Reel!",
                    path,
                    "",
                    lambda: submitted.append(True)
                )
            assert not submitted

        await browser.close()
