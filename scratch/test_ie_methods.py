from yt_dlp.extractor.kick import KickVODIE
from yt_dlp import YoutubeDL
import json

ie = KickVODIE(YoutubeDL())
url = "https://kick.com/sayeed/videos/01a1d053-a4a8-7232-b729-f91349ce753e"
webpage = ie._download_webpage(url, "01a1d053-a4a8-7232-b729-f91349ce753e")

json_ld = ie._search_json_ld(webpage, "01a1d053-a4a8-7232-b729-f91349ce753e", default={})
og_video = ie._og_search_video_url(webpage, default=None)
og_title = ie._og_search_title(webpage, default=None)

print("json_ld keys:", list(json_ld.keys()))
print("json_ld title:", json_ld.get("title"))
print("json_ld duration:", json_ld.get("duration"))
print("json_ld url (contentUrl):", json_ld.get("url"))
print("og_video:", og_video)
print("og_title:", og_title)
