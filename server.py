import os
import re
import uuid
import time
import shutil
from functools import wraps
from urllib.parse import unquote

from flask import Flask, request, jsonify, send_file, send_from_directory
from flask_cors import CORS
import yt_dlp
from dotenv import load_dotenv

load_dotenv()

# ---------------- CONFIG ----------------
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DOWNLOAD_DIR = os.path.join(BASE_DIR, "downloads")
os.makedirs(DOWNLOAD_DIR, exist_ok=True)

API_KEY = os.getenv("API_KEY", "changeme-super-secret-key-123")
FILE_TTL = 600  # seconds

# IMPORTANT: static_folder=None prevents serving server.py / .env
app = Flask(__name__, static_folder=None)
CORS(app)

# Common headers yt-dlp needs to avoid 403s on YouTube/TikTok/etc.
COMMON_OPTS = {
    "quiet": True,
    "no_warnings": True,
    "noplaylist": True,
    "restrictfilenames": False,
    "http_headers": {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/120.0.0.0 Safari/537.36"
        ),
    },
}

# ---------------- AUTH DECORATOR ----------------
def require_api_key(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        key = request.headers.get("X-API-Key") or request.args.get("api_key")
        if not key or key != API_KEY:
            return jsonify({"error": "Unauthorized. Invalid or missing API key."}), 401
        return f(*args, **kwargs)
    return decorated

# ---------------- HELPERS ----------------
def cleanup_old_files():
    now = time.time()
    for fname in os.listdir(DOWNLOAD_DIR):
        path = os.path.join(DOWNLOAD_DIR, fname)
        try:
            if os.path.isfile(path) and now - os.path.getmtime(path) > FILE_TTL:
                os.remove(path)
        except Exception:
            pass

def find_token_file(token):
    """Return newest file in DOWNLOAD_DIR starting with token, or None."""
    candidates = [
        os.path.join(DOWNLOAD_DIR, f)
        for f in os.listdir(DOWNLOAD_DIR)
        if f.startswith(token)
    ]
    if not candidates:
        return None
    return max(candidates, key=os.path.getmtime)

# ---------------- ROUTES ----------------
@app.route("/")
def home():
    return send_from_directory(BASE_DIR, "index.html")

@app.route("/api/health", methods=["GET"])
def health():
    return jsonify({
        "status": "ok",
        "ffmpeg": bool(shutil.which("ffmpeg")),
        "yt_dlp": yt_dlp.version.__version__,
    })

@app.route("/api/info", methods=["POST"])
@require_api_key
def get_info():
    data = request.get_json(silent=True) or {}
    url = data.get("url", "").strip()
    if not url:
        return jsonify({"error": "URL is required"}), 400

    opts = {**COMMON_OPTS, "skip_download": True}
    try:
        with yt_dlp.YoutubeDL(opts) as ydl:
            info = ydl.extract_info(url, download=False)

        formats = []
        for f in info.get("formats", []):
            vcodec = f.get("vcodec")
            acodec = f.get("acodec")
            if acodec and acodec != "none" and (not vcodec or vcodec == "none"):
                kind = "audio"
            elif vcodec and vcodec != "none" and (not acodec or acodec == "none"):
                kind = "video"
            elif vcodec and vcodec != "none" and acodec and acodec != "none":
                kind = "muxed"
            else:
                continue

            formats.append({
                "format_id": f.get("format_id"),
                "ext": f.get("ext"),
                "resolution": f.get("resolution") or f.get("format_note") or "audio",
                "filesize": f.get("filesize") or f.get("filesize_approx"),
                "type": kind,
                "quality": f.get("format_note"),
                "abr": f.get("abr"),
                "vcodec": vcodec,
                "acodec": acodec,
            })

        return jsonify({
            "title": info.get("title"),
            "thumbnail": info.get("thumbnail"),
            "duration": info.get("duration"),
            "uploader": info.get("uploader"),
            "formats": formats,
        })
    except Exception as e:
        return jsonify({"error": str(e)}), 500

@app.route("/api/download", methods=["POST"])
@require_api_key
def download():
    cleanup_old_files()

    data = request.get_json(silent=True) or {}
    url = data.get("url", "").strip()
    format_id = data.get("format_id")
    mode = data.get("mode", "video")  # "video" | "audio"

    if not url:
        return jsonify({"error": "URL is required"}), 400

    token = uuid.uuid4().hex
    outtmpl = os.path.join(DOWNLOAD_DIR, f"{token}_%(title).100s.%(ext)s")

    opts = {**COMMON_OPTS, "outtmpl": outtmpl, "merge_output_format": "mp4"}

    if mode == "audio":
        opts["format"] = format_id or "bestaudio/best"
    else:
        if format_id:
            # If the user picked a video-only format, merge with best audio.
            # If it's already muxed, yt-dlp ignores the +bestaudio part.
            opts["format"] = f"{format_id}+bestaudio/{format_id}/bv*+ba/b"
        else:
            opts["format"] = "bv*+ba/b"

    try:
        with yt_dlp.YoutubeDL(opts) as ydl:
            info = ydl.extract_info(url, download=True)

        # Find the actual output file by token prefix (handles merges/renames).
        filename = find_token_file(token)
        if not filename:
            return jsonify({"error": "Download produced no file"}), 500

        return jsonify({
            "success": True,
            "download_url": f"/api/file/{os.path.basename(filename)}",
            "filename": os.path.basename(filename),
            "title": info.get("title"),
        })
    except Exception as e:
        return jsonify({"error": str(e)}), 500

@app.route("/api/file/<path:filename>", methods=["GET"])
def serve_file(filename):
    safe = unquote(os.path.basename(filename))
    path = os.path.join(DOWNLOAD_DIR, safe)
    if not os.path.isfile(path):
        return jsonify({"error": "File not found or expired"}), 404
    return send_file(path, as_attachment=True, download_name=safe)

if __name__ == "__main__":
    print(f"🔑 API Key in use: {API_KEY}")
    print(f"📁 Downloads dir:   {DOWNLOAD_DIR}")
    print(f"🎬 ffmpeg found:    {shutil.which('ffmpeg') or 'NOT FOUND (video+audio merge will fail)'}")
    print(f"📦 yt-dlp version:  {yt_dlp.version.__version__}")
    app.run(host="0.0.0.0", port=5000, debug=False)
