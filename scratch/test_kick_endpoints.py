from curl_cffi import requests
import json
import re

uuid = "01a1d053-a4a8-7232-b729-f91349ce753e"

endpoints = [
    f"https://kick.com/api/v1/video/{uuid}",
    f"https://kick.com/api/v1/videos/{uuid}",
    f"https://kick.com/api/v2/video/{uuid}",
    f"https://kick.com/api/v2/videos/{uuid}",
    f"https://web.kick.com/api/v1/video/{uuid}",
    f"https://web.kick.com/api/v1/videos/{uuid}",
    f"https://web.kick.com/api/v2/video/{uuid}",
    f"https://web.kick.com/api/v2/videos/{uuid}",
]

for ep in endpoints:
    try:
        r = requests.get(ep, impersonate="chrome")
        print(f"{ep} -> {r.status_code} ({len(r.text)} bytes)")
        if r.status_code == 200:
            print("  Preview:", r.text[:300])
    except Exception as e:
        print(f"{ep} -> Error: {e}")
