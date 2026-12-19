#!/usr/bin/env python3
"""
YouTube Video Downloader
Supports: quality selection, audio-only, playlists, progress bar, safe filenames.
Requires: yt-dlp (pip) + FFmpeg (system) for HD/audio merging.
"""

import argparse
import os
import re
import sys
from pathlib import Path

try:
    import yt_dlp
except ImportError:
    sys.exit("❌ yt-dlp not installed. Run: pip install -r requirements.txt")


# ────────────────────────────── Helpers ──────────────────────────────

def sanitize_filename(name: str) -> str:
    """Remove characters invalid in filenames (Windows-safe)."""
    return re.sub(r'[<>:"/\\|?*]', "_", name).strip().rstrip(".")


def progress_hook(d):
    """Print a live progress bar during download."""
    if d["status"] == "downloading":
        pct = d.get("_percent_str", "?").strip()
        speed = d.get("_speed_str", "?").strip()
        eta = d.get("_eta_str", "?").strip()
        print(f"\r⬇️  {pct:>7}  |  {speed:>12}  |  ETA {eta:>8}", end="", flush=True)
    elif d["status"] == "finished":
        print("\r✅ Download finished, post-processing...")


def build_format(quality: str, audio_only: bool) -> str:
    """Return the yt-dlp format string based on user choice."""
    if audio_only:
        return "bestaudio/best"

    # quality is like 'best', '1080', '720', '480', '360'
    if quality == "best":
        return "bestvideo[ext=mp4]+bestaudio[ext=m4a]/best[ext=mp4]/best"

    if quality.isdigit():
        h = int(quality)
        # Prefer mp4 video + m4a audio, cap height, fall back to progressive
        return (
            f"bestvideo[height<={h}][ext=mp4]+bestaudio[ext=m4a]/"
            f"bestvideo[height<={h}]+bestaudio/"
            f"best[height<={h}]/best"
        )
    raise ValueError(f"Invalid quality: {quality}")


# ────────────────────────────── Core ──────────────────────────────

def download(url: str, output_path: str = "./downloads",
             quality: str = "best", audio_only: bool = False) -> bool:
    """Download a video or playlist from a URL."""
    os.makedirs(output_path, exist_ok=True)

    outtmpl = os.path.join(output_path, "%(title).200s.%(ext)s")

    ydl_opts = {
        "outtmpl": outtmpl,
        "format": build_format(quality, audio_only),
        "progress_hooks": [progress_hook],
        "noplaylist": False,          # allow playlists
        "ignoreerrors": True,         # keep going on per-item errors
        "retries": 3,
        "fragment_retries": 3,
        "concurrent_fragment_downloads": 4,
        "windowsfilenames": True,     # safe names on all OSes
        "no_warnings": True,
        "quiet": True,
        "no_color": True,
    }

    if audio_only:
        ydl_opts["postprocessors"] = [{
            "key": "FFmpegExtractAudio",
            "preferredcodec": "mp3",
            "preferredquality": "192",
        }]

    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(url, download=False)

            # Show summary
            if "entries" in info:  # playlist
                print(f"📃 Playlist: {info.get('title', 'Untitled')}")
                print(f"   Videos: {len(info['entries'])}")
            else:
                print(f"🎬 Title:    {info.get('title')}")
                print(f"👤 Author:   {info.get('uploader')}")
                dur = info.get("duration") or 0
                print(f"⏱️  Duration: {dur // 60}m {dur % 60}s")
                print(f"👁️  Views:    {info.get('view_count', 0):,}")
                print(f"📺 Quality:  {quality}{' (audio only)' if audio_only else ''}")

            print(f"💾 Saving to: {os.path.abspath(output_path)}\n")

            ydl.download([url])

        print(f"\n✅ Done! Files saved in: {os.path.abspath(output_path)}")
        return True

    except yt_dlp.utils.DownloadError as e:
        print(f"\n❌ Download error: {e}")
    except Exception as e:
        print(f"\n❌ Unexpected error: {type(e).__name__}: {e}")
    return False


# ────────────────────────────── CLI ──────────────────────────────

def main():
    parser = argparse.ArgumentParser(
        description="Download YouTube videos, playlists, or audio.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  python downloader.py "https://youtu.be/VIDEO_ID"
  python downloader.py "URL" -q 1080
  python downloader.py "URL" -q 720 -o ./my_videos
  python downloader.py "URL" --audio
  python downloader.py "PLAYLIST_URL" -q 480
        """,
    )
    parser.add_argument("url", help="YouTube video or playlist URL")
    parser.add_argument("-q", "--quality", default="best",
                        choices=["best", "2160", "1440", "1080", "720", "480", "360"],
                        help="Video quality (default: best)")
    parser.add_argument("-o", "--output", default="./downloads",
                        help="Output directory (default: ./downloads)")
    parser.add_argument("--audio", action="store_true",
                        help="Download audio only (MP3, 192kbps)")

    args = parser.parse_args()

    print("=" * 60)
    print("  🎬 YouTube Video Downloader")
    print("=" * 60)

    success = download(
        url=args.url,
        output_path=args.output,
        quality=args.quality,
        audio_only=args.audio,
    )
    sys.exit(0 if success else 1)


if __name__ == "__main__":
    main()
