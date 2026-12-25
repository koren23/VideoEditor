"""ffmpeg helpers: locate binary, probe files, make proxies and thumbnails."""
import hashlib
import os
import re
import subprocess
import sys

NOWIN = getattr(subprocess, "CREATE_NO_WINDOW", 0)
APPDATA = os.path.join(os.environ.get("LOCALAPPDATA", os.path.expanduser("~")), "VideoEditor")
CACHE = os.path.join(APPDATA, "cache")
os.makedirs(CACHE, exist_ok=True)

VIDEO_EXT = {".mp4", ".mov", ".mkv", ".avi", ".webm", ".m4v", ".mts", ".m2ts", ".wmv", ".flv", ".mpg", ".mpeg"}
from model import IMAGE_EXT  # noqa: E402  (re-exported)
AUDIO_EXT = {".mp3", ".wav", ".m4a", ".aac", ".flac", ".ogg", ".opus", ".wma"}


def ffmpeg_path():
    here = os.path.dirname(os.path.abspath(sys.executable if getattr(sys, "frozen", False) else __file__))
    for base in (here, os.path.join(here, "_internal"), getattr(sys, "_MEIPASS", here)):
        p = os.path.join(base, "ffmpeg.exe")
        if os.path.exists(p):
            return p
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        return "ffmpeg"


FFMPEG = ffmpeg_path()


def run(args, **kw):
    return subprocess.run([FFMPEG, "-hide_banner", *args], capture_output=True, text=True,
                          encoding="utf-8", errors="replace", creationflags=NOWIN, **kw)


def probe(path):
    """Return dict(kind, duration, has_audio, w, h, fps)."""
    ext = os.path.splitext(path)[1].lower()
    info = dict(kind="video", duration=0.0, has_audio=False, w=0, h=0, fps=30.0)
    s = run(["-i", path]).stderr
    m = re.search(r"Duration: (\d+):(\d+):([\d.]+)", s)
    if m:
        info["duration"] = int(m[1]) * 3600 + int(m[2]) * 60 + float(m[3])
    info["has_audio"] = bool(re.search(r"Stream #\S+.*?: Audio:", s))
    v = re.search(r"Stream #\S+.*?: Video: (.*)", s)
    if v and "attached pic" not in v[0] and ext not in AUDIO_EXT:
        line = v[1]
        d = re.search(r"\b(\d{3,5})x(\d{3,5})\b", line)
        if d:
            info["w"], info["h"] = int(d[1]), int(d[2])
        f = re.search(r"([\d.]+) fps", line)
        if f:
            info["fps"] = float(f[1])
    else:
        info["kind"] = "audio" if info["has_audio"] else "unknown"
    return info


def _key(path):
    st = os.stat(path)
    return hashlib.md5(f"{path}|{st.st_size}|{st.st_mtime}".encode()).hexdigest()[:16]


def thumb_path(path):
    return os.path.join(CACHE, _key(path) + ".jpg")


def proxy_path(path):
    return os.path.join(CACHE, _key(path) + "_proxy.mp4")


def prepare_image(path, max_side=4096):
    """Decode any picture (jpg/png/webp/tiff/HEIC/AVIF...) with Pillow, apply its EXIF rotation and save a
    plain PNG in the cache. Returns (png_path, width, height)."""
    from PIL import Image, ImageOps
    try:
        import pillow_heif
        pillow_heif.register_heif_opener()
    except Exception:
        pass
    out = os.path.join(CACHE, _key(path) + "_img.png")
    with Image.open(path) as im:
        im = ImageOps.exif_transpose(im)
        if im.mode in ("RGBA", "LA", "P"):
            im = im.convert("RGBA")
            bg = Image.new("RGB", im.size, (0, 0, 0))
            bg.paste(im, mask=im.split()[-1])
            im = bg
        else:
            im = im.convert("RGB")
        if max(im.size) > max_side:
            im.thumbnail((max_side, max_side), Image.LANCZOS)
        if not os.path.exists(out):
            im.save(out, "PNG", compress_level=1)
        return out, im.size[0], im.size[1]


def make_thumb(path, dur):
    out = thumb_path(path)
    if not os.path.exists(out):
        t = min(1.0, max(0.0, dur / 3))
        run(["-y", "-ss", f"{t:.2f}", "-i", path, "-frames:v", "1", "-vf", "scale=160:-2", out])
    return out if os.path.exists(out) else ""


def make_proxy(path, h):
    """Low-res H.264 copy for smooth preview. Skipped for small files."""
    out = proxy_path(path)
    if os.path.exists(out):
        return out
    if h and h <= 720:
        return ""
    tmp = out + ".part.mp4"
    r = run(["-y", "-i", path, "-vf", "scale=-2:540", "-c:v", "libx264", "-preset", "veryfast",
             "-crf", "27", "-g", "15", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "128k", tmp])
    if r.returncode == 0 and os.path.exists(tmp):
        os.replace(tmp, out)
        return out
    return ""


PEAK_RATE = 20  # waveform samples per second


def compute_peaks(path):
    """Loudness peaks (linear 0..1) every 1/PEAK_RATE seconds, cached on disk. [] if no audio."""
    import json
    cache = os.path.join(CACHE, _key(path) + ".peaks.json")
    if os.path.exists(cache):
        try:
            return json.load(open(cache))
        except Exception:
            pass
    n = 8000 // PEAK_RATE
    r = run(["-v", "error", "-i", path, "-vn", "-map", "0:a:0", "-af",
             f"aformat=channel_layouts=mono,aresample=8000,asetnsamples=n={n}:p=0,astats=metadata=1:reset=1,"
             "ametadata=print:key=lavfi.astats.Overall.Peak_level:file=-", "-f", "null", "-"])
    peaks = []
    for m in re.finditer(r"Peak_level=(-?[\d.]+|-?inf|nan)", r.stdout):
        try:
            db = float(m[1])
            peaks.append(round(min(1.0, 10 ** (db / 20.0)), 4) if db > -90 else 0.0)
        except ValueError:
            peaks.append(0.0)
    if peaks:
        json.dump(peaks, open(cache, "w"))
    return peaks
