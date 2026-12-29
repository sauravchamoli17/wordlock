"""ffmpeg access, probing, frame pipes and the constant-frame-rate working copy."""
import hashlib
import json
import os
import re
import shutil
import subprocess
from pathlib import Path

import numpy as np

SR = 48000


class Problem(Exception):
    """An error the person or the agent can act on. Printed without a traceback."""


def ffmpeg():
    exe = shutil.which("ffmpeg")
    if exe:
        return exe
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except ImportError:
        raise Problem("ffmpeg is missing. Run: python3 wl.py setup")


def run(args, **kw):
    r = subprocess.run([ffmpeg(), "-hide_banner", "-nostdin", "-y", *map(str, args)],
                       capture_output=True, **kw)
    if r.returncode:
        raise Problem("ffmpeg failed: " + r.stderr.decode("utf8", "replace").strip()[-800:])
    return r


def probe(path):
    """Size, frame rate, duration and colour of a file, read from ffmpeg itself (no ffprobe needed)."""
    path = Path(path)
    if not path.exists():
        raise Problem(f"File not found: {path}")
    r = subprocess.run([ffmpeg(), "-hide_banner", "-nostdin", "-i", str(path)], capture_output=True)
    text = r.stderr.decode("utf8", "replace")
    out = {"path": str(path), "duration": 0.0, "video": False, "audio": " Audio: " in text}
    m = re.search(r"Duration: (\d+):(\d+):([\d.]+)", text)
    if m:
        out["duration"] = int(m[1]) * 3600 + int(m[2]) * 60 + float(m[3])
    for line in text.splitlines():
        if " Video: " in line and "attached pic" not in line:
            size = re.search(r"[ ,](\d{2,5})x(\d{2,5})[ ,\[]", line + " ")
            fps = re.search(r"([\d.]+) fps", line)
            if size:
                out.update(video=True, width=int(size[1]), height=int(size[2]),
                           fps=float(fps[1]) if fps else 30.0,
                           hdr=bool(re.search(r"arib-std-b67|smpte2084", line)))
            break
    rot = re.search(r"rotation of (-?[\d.]+) degrees", text)
    if rot and out["video"] and round(abs(float(rot[1]))) % 180 == 90:
        out["width"], out["height"] = out["height"], out["width"]
    return out


def has_filter(name):
    r = subprocess.run([ffmpeg(), "-hide_banner", "-filters"], capture_output=True)
    return re.search(rf"^ \S+ +{name} ", r.stdout.decode("utf8", "replace"), re.M) is not None


def make_proxy(src, dst, fps):
    """Constant frame rate, SDR, 8-bit copy. Phone footage is often variable rate or HDR,
    and both silently break word sync or colour later."""
    info = probe(src)
    if not info["video"]:
        raise Problem(f"{src} has no video track.")
    if not info["audio"]:
        raise Problem(f"{src} has no sound. Wordlock times everything to speech.")
    vf, notes = [], []
    if info["hdr"]:
        if has_filter("zscale"):
            vf.append("zscale=t=linear:npl=203,format=gbrpf32le,zscale=p=bt709,"
                      "tonemap=mobius:desat=0,zscale=t=bt709:m=bt709:r=tv")
        else:
            notes.append("HDR footage, and this ffmpeg cannot tone-map it (no zscale). Colours may look flat.")
    longest = max(info["width"], info["height"])
    if longest > 2560:
        vf.append("scale=2560:-2" if info["width"] >= info["height"] else "scale=-2:2560")
    vf += [f"fps={fps}", "scale=trunc(iw/2)*2:trunc(ih/2)*2", "format=yuv420p"]
    run(["-i", src, "-map", "0:v:0", "-vf", ",".join(vf), "-c:v", "libx264", "-crf", 12,
         "-preset", "veryfast", "-g", fps, "-an", dst])
    return notes


def read_audio(path, sr=SR, channels=1):
    r = run(["-i", path, "-map", "0:a:0", "-ac", channels, "-ar", sr, "-f", "f32le", "-"])
    a = np.frombuffer(r.stdout, np.float32)
    return a.reshape(-1, channels) if channels > 1 else a


def frames(path, width, height, start_frame, count, fps, gray=False):
    """Yield `count` frames from `start_frame`. The working copy is constant rate, so time equals index."""
    ch = 1 if gray else 3
    cmd = [ffmpeg(), "-v", "error", "-nostdin", "-ss", f"{max(0, (start_frame - 0.5) / fps):.6f}",
           "-i", str(path), "-frames:v", str(count), "-f", "rawvideo",
           "-pix_fmt", "gray" if gray else "rgb24", "-"]
    p = subprocess.Popen(cmd, stdout=subprocess.PIPE)
    size = width * height * ch
    last, got = None, 0
    try:
        while got < count:
            buf = p.stdout.read(size)
            if len(buf) < size:
                if last is None:
                    raise Problem(f"No frames at {start_frame} in {path}")
                yield last            # past the end: hold the final frame
            else:
                last = np.frombuffer(buf, np.uint8).reshape((height, width) if gray else (height, width, 3))
                yield last
            got += 1
    finally:
        p.stdout.close()
        p.kill()
        p.wait()


class Writer:
    def __init__(self, path, width, height, fps, crf=15, preset="fast", gray=False, scale=None):
        self.tmp = str(path) + ".part.mkv" if gray else str(path) + ".part.mp4"
        self.path = str(path)
        codec = (["-c:v", "ffv1", "-pix_fmt", "gray"] if gray else
                 ["-c:v", "libx264", "-crf", str(crf), "-preset", preset, "-pix_fmt", "yuv420p",
                  "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709",
                  "-threads", "2", "-video_track_timescale", str(fps * 512)])
        vf = [] if gray else ["-vf", (f"scale={scale[0]}:{scale[1]}," if scale else "") +
                              "scale=out_color_matrix=bt709:out_range=tv"]
        self.p = subprocess.Popen(
            [ffmpeg(), "-v", "error", "-nostdin", "-y", "-f", "rawvideo", "-pix_fmt", "gray" if gray else "rgba",
             "-s", f"{width}x{height}", "-r", str(fps), "-i", "-", *vf, *codec, self.tmp], stdin=subprocess.PIPE)

    def write(self, arr):
        self.p.stdin.write(np.ascontiguousarray(arr).data)

    def close(self):
        self.p.stdin.close()
        if self.p.wait():
            raise Problem(f"Writing {self.path} failed.")
        os.replace(self.tmp, self.path)


def digest(*parts):
    h = hashlib.sha256()
    for p in parts:
        h.update(json.dumps(p, sort_keys=True, default=str).encode())
    return h.hexdigest()[:20]


def file_id(path):
    """Content fingerprint: size plus the first and last megabyte."""
    path = Path(path)
    if not path.exists():
        raise Problem(f"File not found: {path}")
    n = path.stat().st_size
    h = hashlib.sha256(str(n).encode())
    with open(path, "rb") as f:
        h.update(f.read(1 << 20))
        if n > 1 << 20:
            f.seek(-(1 << 20), 2)
            h.update(f.read())
    return h.hexdigest()[:20]


def save_json(path, data):
    tmp = str(path) + ".part"
    Path(tmp).write_text(json.dumps(data, indent=1, ensure_ascii=False))
    os.replace(tmp, path)
