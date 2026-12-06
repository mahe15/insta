from curl_cffi import requests
import re
import json

url = "https://kick.com/sayeed/videos/01a1d053-a4a8-7232-b729-f91349ce753e"
r = requests.get(url, impersonate="chrome")
html = r.text

scripts = re.findall(r'<script[^>]*>(.*?)</script>', html, re.DOTALL)
for i, s in enumerate(scripts):
    if "stream.kick.com" in s:
        print(f"--- Script {i} (len {len(s)}) ---")
        print(s[:2000])
        print("...")
        print(s[-1000:])
