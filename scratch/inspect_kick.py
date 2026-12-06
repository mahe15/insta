from curl_cffi import requests
import re
import json

url = "https://kick.com/sayeed/videos/01a1d053-a4a8-7232-b729-f91349ce753e"
r = requests.get(url, impersonate="chrome")
html = r.text

print("Length:", len(html))
print("m3u8 matches:", re.findall(r'https?://[^\s"\'<>]+\.m3u8[^\s"\'<>]*', html))
print("uuid in html:", "01a1d053-a4a8-7232-b729-f91349ce753e" in html)

# Search for any json blobs in html
scripts = re.findall(r'<script[^>]*>(.*?)</script>', html, re.DOTALL)
print(f"Total script tags: {len(scripts)}")
for i, s in enumerate(scripts):
    if "01a1d053" in s:
        print(f"Found uuid in script tag {i}: len={len(s)}")
        print(s[:500])
    if "source" in s and "m3u8" in s:
        print(f"Found source & m3u8 in script tag {i}")

# Check what API endpoints kick calls
print("API references in html:")
for match in set(re.findall(r'/api/[a-zA-Z0-9_/]+', html)):
    print(" ", match)
