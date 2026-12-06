import asyncio
from pathlib import Path
from cliper.config import Config
from cliper.remote_media import metadata

async def main():
    cfg = Config(data_dir=Path("scratch/test_kick_meta"), min_free_disk_mb=1)
    url = "https://kick.com/sayeed/videos/01a1d053-a4a8-7232-b729-f91349ce753e"
    print("Calling metadata for Kick VOD...")
    meta = await metadata(url, Path("scratch/test_kick_meta"), cfg, lambda: False)
    print("Success! Metadata:")
    for k, v in meta.items():
        print(f"  {k}: {v}")

asyncio.run(main())
