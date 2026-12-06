from curl_cffi import requests
import re
import json

url = "https://kick.com/sayeed/videos/01a1d053-a4a8-7232-b729-f91349ce753e"
r = requests.get(url, impersonate="chrome")
html = r.text

# Extract ld+json VideoObject
video_obj = None
for s in re.findall(r'<script[^>]*type=["\']application/ld\+json["\'][^>]*>(.*?)</script>', html, re.DOTALL):
    try:
        data = json.loads(s)
        graph = data.get("@graph", [data])
        for item in graph:
            if item.get("@type") == "VideoObject":
                video_obj = item
                break
    except Exception:
        pass

print("VideoObject found:", video_obj is not None)
if video_obj:
    print("Name:", video_obj.get("name"))
    print("ContentURL:", video_obj.get("contentUrl"))
    print("Duration:", video_obj.get("duration"))
    print("Thumbnail:", video_obj.get("thumbnailUrl"))
    print("UploadDate:", video_obj.get("uploadDate"))
    print("Creator:", video_obj.get("creator"))

# Also og meta tags
og_video = re.search(r'<meta[^>]+property=["\']og:video["\'][^>]+content=["\']([^"\']+)["\']', html)
og_title = re.search(r'<meta[^>]+property=["\']og:title["\'][^>]+content=["\']([^"\']+)["\']', html)
print("OG video:", og_video.group(1) if og_video else None)
print("OG title:", og_title.group(1) if og_title else None)
