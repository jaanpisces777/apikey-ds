import os
import re
import uuid
import time
from functools import wraps
from flask import Flask, request, jsonify, send_file, send_from_directory
from flask_cors import CORS
import yt_dlp
from dotenv import load_dotenv

load_dotenv()

app = Flask(__name__, static_folder=".")
CORS(app)

# ---------------- CONFIG ----------------
API_KEY = os.getenv("API_KEY", "changeme-super-secret-key-123")
DOWNLOAD_DIR = os.path.abspath("downloads")
os.makedirs(DOWNLOAD_DIR, exist_ok=True)

# File cleanup time (seconds) — 10 minutes
FILE_TTL = 600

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

def sanitize_filename(name):
    name = re.sub(r'[\\/*?:"<>|]', "_", name)
    return name[:150] or "video"

# ---------------- ROUTES ----------------
@app.route("/")
def home():
    return send_from_directory(".", "index.html")

@app.route("/api/health", methods=["GET"])
def health():
    return jsonify({"status": "ok"})

@app.route("/api/info", methods=["POST"])
@require_api_key
def get_info():
    data = request.get_json(silent=True) or {}
    url = data.get("url", "").strip()
    if not url:
        return jsonify({"error": "URL is required"}), 400

    ydl_opts = {"quiet": True, "no_warnings": True, "skip_download": True}
    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(url, download=False)

        formats = []
        for f in info.get("formats", []):
            if f.get("vcodec") == "none" and f.get("acodec") != "none":
                kind = "audio"
            elif f.get("vcodec") != "none" and f.get("acodec") == "none":
                kind = "video"
            elif f.get("vcodec") != "none" and f.get("acodec") != "none":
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
    mode = data.get("mode", "video")   # "video" | "audio"

    if not url:
        return jsonify({"error": "URL is required"}), 400

    token = uuid.uuid4().hex
    outtmpl = os.path.join(DOWNLOAD_DIR, f"{token}_%(title)s.%(ext)s")

    if mode == "audio":
        ydl_opts = {
            "format": format_id or "bestaudio/best",
            "outtmpl": outtmpl,
            "quiet": True,
            "no_warnings": True,
            "noplaylist": True,
        }
    else:
        ydl_opts = {
            "format": format_id or "best",
            "outtmpl": outtmpl,
            "quiet": True,
            "no_warnings": True,
            "noplaylist": True,
        }

    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(url, download=True)
            filename = ydl.prepare_filename(info)

        # Find actually created file (extension may differ)
        if not os.path.exists(filename):
            base = os.path.splitext(os.path.basename(filename))[0]
            for f in os.listdir(DOWNLOAD_DIR):
                if f.startswith(base) or f.startswith(token):
                    filename = os.path.join(DOWNLOAD_DIR, f)
                    break

        if not os.path.exists(filename):
            return jsonify({"error": "Download failed — file not found"}), 500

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
    safe = os.path.basename(filename)
    path = os.path.join(DOWNLOAD_DIR, safe)
    if not os.path.exists(path):
        return jsonify({"error": "File not found or expired"}), 404
    return send_file(path, as_attachment=True, download_name=safe)

if __name__ == "__main__":
    print(f"🔑 API Key in use: {API_KEY}")
    app.run(host="0.0.0.0", port=5000, debug=False)
