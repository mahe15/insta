import httpx
import re
import json

url = "https://kick.com/sayeed/videos/01a1d053-a4a8-7232-b729-f91349ce753e"
headers = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
}

with httpx.Client(headers=headers, follow_redirects=True, timeout=15.0) as client:
    r = client.get(url)
    print("Page status:", r.status_code)
    html = r.text
    
    # Extract json-ld
    stream_title = ""
    start_time_iso = None
    duration_sec = 0.0
    channel_name = ""
    channel_id = None
    
    for s in re.findall(r'<script[^>]*type=["\']application/ld\+json["\'][^>]*>(.*?)</script>', html, re.DOTALL):
        try:
            data = json.loads(s)
            graph = data.get("@graph", [data])
            for item in graph:
                if item.get("@type") == "VideoObject":
                    stream_title = item.get("name") or ""
                    start_time_iso = item.get("uploadDate")
                    dur_str = item.get("duration") or ""
                    # Parse PT2H44M24S
                    m = re.match(r"PT(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?", dur_str)
                    if m:
                        h = int(m.group(1) or 0)
                        mins = int(m.group(2) or 0)
                        sec = int(m.group(3) or 0)
                        duration_sec = float(h * 3600 + mins * 60 + sec)
                elif item.get("@type") == "Person":
                    channel_name = item.get("name") or channel_name
        except Exception:
            pass

    # Extract channelId from script / Next data if available
    m_chan = re.search(r'\"channelId\":\s*(\d+)', html) or re.search(r'\"channel_id\":\s*(\d+)', html)
    if m_chan:
        channel_id = int(m_chan.group(1))

    print("Extracted:")
    print("  title:", stream_title)
    print("  start_time_iso:", start_time_iso)
    print("  duration_sec:", duration_sec)
    print("  channel_name:", channel_name)
    print("  channel_id:", channel_id)
