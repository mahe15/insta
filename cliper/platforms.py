"""Explicit public video/VOD destinations, backed by installed yt-dlp extractors."""
PLATFORMS = {
    "YouTube": ("youtube.com", "youtu.be"), "Twitch": ("twitch.tv",), "Kick": ("kick.com",),
    "Vimeo": ("vimeo.com",), "Facebook": ("facebook.com", "fb.watch"), "Instagram": ("instagram.com",),
    "TikTok": ("tiktok.com",), "X / Twitter": ("x.com", "twitter.com"),
    "Dailymotion": ("dailymotion.com", "dai.ly"), "Rumble": ("rumble.com",),
    "Bilibili": ("bilibili.com", "b23.tv"), "Odysee": ("odysee.com",),
}
DEFAULT_HOSTS = tuple(host for hosts in PLATFORMS.values() for host in hosts)


def help_text():
    return ("Normal clipping accepts public videos, saved broadcasts, ongoing live streams, and clips from: " + ", ".join(PLATFORMS)
        + ".\nOngoing live streams from YouTube, Twitch, Kick, Rumble, etc. are automatically captured via past DVR catch-up (default past 30 minutes) or live-edge recording and clipped. DRM and private "
          "videos are not captured. Platform availability depends on yt-dlp and the host.\n"
          "Long VODs: captions first, then budgeted audio windows. /scan 24 sets a 24-minute scan budget; "
          "/focus 01:20:00 08:10:00 prioritizes known moments. Partial scans can miss highlights.")
