#!/usr/bin/env python3
"""Wordlock: edit a talking video so every graphic lands on the spoken word.

  wl.py setup                              check and install what is needed
  wl.py listen clip.mp4 [--script s.txt]   words with exact times, suggested cuts, a starter edit.json
  wl.py look ref1.mp4 ref2.jpg ...         measure style references
  wl.py stills                             a picture of every scene, before rendering
  wl.py render [--draft]                   make the film; unchanged scenes are reused
  wl.py check [--draft]                    measure the finished file
  wl.py keep hook steps                    lock scenes you like (--release to unlock, no names to list)
"""
import argparse
import importlib.util
import json
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
NEED = {"numpy": "numpy", "cv2": "opencv-python-headless", "skia": "skia-python"}
WANT = {"mediapipe": "mediapipe", "faster_whisper": "faster-whisper", "pocketsphinx": "pocketsphinx"}


def missing(which):
    return [pip for mod, pip in which.items() if importlib.util.find_spec(mod) is None]


def graphics_libraries():
    """Linux without a desktop: make the missing graphics-driver libraries, empty, for this user only. See wordlock/__init__.py."""
    import ctypes
    import shutil

    from wordlock import DRIVERS, STANDINS
    absent = []
    for name in DRIVERS:
        try:
            ctypes.CDLL(name)
        except OSError:
            absent.append(name)
    cc = shutil.which("cc") or shutil.which("gcc") or shutil.which("clang")
    if absent and cc:
        import re
        STANDINS.mkdir(parents=True, exist_ok=True)
        wants = set()
        for mod in ("skia", "mediapipe"):
            spec = importlib.util.find_spec(mod)
            for f in ([] if not spec else [spec.origin] if spec.origin.endswith(".so") else Path(spec.origin).parent.rglob("*.so")):
                nm = subprocess.run([shutil.which("nm") or "nm", "-D", "--undefined-only", str(f)], capture_output=True, text=True)
                wants |= set(re.findall(r"\bU ((?:gl|egl)[A-Z]\w*)", nm.stdout))
        code = "".join(f"void *{w}(void) {{ return 0; }}\n" for w in sorted(wants))
        for name in absent:
            subprocess.run([cc, "-shared", "-fPIC", "-w", f"-Wl,-soname,{name}", "-x", "c", "-", "-o", str(STANDINS / name)],
                           input=code, text=True, check=True)
    r = subprocess.run([sys.executable, "-c", "import wordlock, skia"], capture_output=True, text=True, cwd=HERE)
    if r.returncode:
        print(r.stderr.strip().splitlines()[-1])
        print("\nThe drawing engine needs system libraries. Install them, then run setup again:\n"
              "  sudo apt-get install -y libegl1 libgl1 libgles2 libfontconfig1")
    return r.returncode == 0


def setup(args):
    mac = {"Vision": "pyobjc-framework-Vision", "Quartz": "pyobjc-framework-Quartz"} if sys.platform == "darwin" else {}
    import shutil
    ff = {} if shutil.which("ffmpeg") else {"imageio_ffmpeg": "imageio-ffmpeg"}
    for group, must in ((NEED | ff, True), (WANT | mac, False)):
        for pip in missing(group):
            print("Installing", pip, flush=True)
            cmd = [sys.executable, "-m", "pip", "install", "-q", "--disable-pip-version-check", pip]
            r = subprocess.run(cmd, capture_output=True, text=True)
            if r.returncode and "externally-managed" in r.stderr:
                print("\nThis Python is managed by the system. Make a private one, then run setup again with it:\n"
                      f"  python3 -m venv ~/.wordlock && ~/.wordlock/bin/python {Path(__file__).resolve()} setup")
                return 1
            if r.returncode and must:
                print(r.stderr[-600:])
                return 1
            if r.returncode:
                print(f"  not available here: {pip}")
    importlib.invalidate_caches()
    if sys.platform.startswith("linux") and not graphics_libraries():
        return 1
    for m in [m for m in sys.modules if m.split(".")[0] == "wordlock"]:      # load again, now with the stand-ins
        del sys.modules[m]
    from wordlock import media, person
    print("\nffmpeg:      ", media.ffmpeg())
    tool = person.backend()
    print("Cut-out:     ", tool.name if tool else "none. Titles go above the head instead of behind it")
    for why in person.backend.why:
        print("              not used:", why)
    fw, ps = not missing({"faster_whisper": 1}), not missing({"pocketsphinx": 1})
    print("Word timing: ", "Whisper (downloads its model once)" if fw else "no Whisper",
          "| offline from your exact script, English" if ps else "| no offline aligner")
    return 0


def listen(args):
    from wordlock import listen as L
    from wordlock import media
    clip = Path(args.clip).resolve()
    root = Path(args.project or ".").resolve()
    work = root / "work"
    work.mkdir(parents=True, exist_ok=True)
    script = Path(args.script).read_text() if args.script else None
    for n in media.make_proxy(clip, work / "footage.mp4", args.fps):
        print("Note:", n)
    media.run(["-i", clip, "-map", "0:a:0", "-ac", 2, "-ar", media.SR, "-c:a", "pcm_s16le", work / "voice.wav"])
    heard = L.listen(media.read_audio(work / "voice.wav", 16000), script, args.model, args.lang, args.timing)
    heard["fps"] = args.fps
    media.save_json(work / "words.json", heard)
    info = media.probe(work / "footage.mp4")
    n = 12
    media.run(["-i", work / "footage.mp4", "-vf", f"fps={n / max(info['duration'], 1):.5f},scale=320:-2,tile=6x2", "-frames:v", 1, work / "footage.jpg"])
    edit = root / "edit.json"
    if not edit.exists():
        media.save_json(edit, {"size": [1080, 1920], "fps": args.fps, "take": "auto", "style": {},
                               "scenes": [{"id": "hook", "camera": {"move": "push"}, "elements": []}]})
    words = heard["words"]
    print(f'\n{info["width"]}x{info["height"]}, {info["duration"]:.1f} s, {len(words)} words, timing: {heard["timing"]}')
    for note in heard["notes"]:
        print("Note:", note)
    print("\nWord numbers and start times. [brackets] = suggested cuts.\n")
    line = []
    for i, w in enumerate(words):
        if not line:
            line.append(f'{w["start"]:7.2f}  @{i:<4}')
        line.append(f'[{w["text"]}:{w["drop"]}]' if "drop" in w else w["text"])
        gap = words[i + 1]["start"] - w["end"] if i + 1 < len(words) else 9
        if len(line) > 11 or gap > 0.5 or w["text"][-1] in ".!?":
            print(" ".join(line) + (f"   ({gap:.1f} s pause)" if 0.5 < gap < 9 else ""))
            line = []
    print(f"\nFootage sheet: {work / 'footage.jpg'}\nEdit file:     {edit}")


def look(args):
    from wordlock import refs
    refs.look(args.files, Path(args.project or ".").resolve() / "work")


def project(args):
    from wordlock.render import Project
    return Project(args.edit)


def stills(args):
    from wordlock import render
    t = time.time()
    out, notes = render.stills(project(args), args.per, args.cutout)
    for n in notes:
        print("Note:", n)
    print(f"{out}  ({time.time() - t:.0f} s)")


def render_(args):
    from wordlock import render
    t = time.time()
    out, new = render.render(project(args), args.draft, args.cutout)
    print(f"{out}  ({time.time() - t:.0f} s)")
    if not args.no_check:
        return check(args)


def check(args):
    from wordlock import check as C
    p = project(args)
    fail, warn, good = C.check(p, args.draft)
    for label, rows in (("FAIL", fail), ("LOOK", warn), ("ok  ", good)):
        for r in rows:
            print(f"{label}  {r}")
    print(f"\nFrames from every scene: {p.work / 'sheet.jpg'}")
    return 1 if fail else 0


def keep(args):
    from wordlock import check as C
    from wordlock import media, render
    p = project(args)
    if args.release:
        k = {i: v for i, v in render.keeps(p).items() if i not in args.ids}
        media.save_json(p.work / "keep.json", k)
        print("Kept:", ", ".join(k) or "nothing")
    elif args.ids:
        print("Kept:", ", ".join(C.keep(p, args.ids)))
    else:
        print("Kept:", ", ".join(render.keeps(p)) or "nothing")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("setup")
    a = sub.add_parser("listen")
    a.add_argument("clip")
    a.add_argument("--script", help="the exact words said: fixes spelling, and times words offline")
    a.add_argument("--project", help="folder for the edit (default: here)")
    a.add_argument("--fps", type=int, default=30, choices=[24, 25, 30, 50, 60])
    a.add_argument("--lang")
    a.add_argument("--model", default="small", help="Whisper model")
    a.add_argument("--timing", default="auto", choices=["auto", "whisper", "align", "estimate"])
    a = sub.add_parser("look")
    a.add_argument("files", nargs="+")
    a.add_argument("--project")
    for name in ("stills", "render", "check", "keep"):
        a = sub.add_parser(name)
        a.add_argument("--edit", default="edit.json")
        a.add_argument("--cutout", default="auto", choices=["auto", "mediapipe"], help=argparse.SUPPRESS)
        if name in ("render", "check"):
            a.add_argument("--draft", action="store_true", help="half size, faster")
        if name == "render":
            a.add_argument("--no-check", action="store_true")
        if name == "stills":
            a.add_argument("--per", type=int, default=3, help="pictures per scene")
        if name == "keep":
            a.add_argument("ids", nargs="*")
            a.add_argument("--release", action="store_true")
    args = ap.parse_args()
    if args.cmd != "setup" and missing(NEED):
        print("Not set up yet. Run: python3", Path(__file__).resolve(), "setup")
        return 1
    if args.cmd == "setup":
        return setup(args)
    from wordlock.media import Problem
    try:
        return {"listen": listen, "look": look, "stills": stills, "render": render_, "check": check, "keep": keep}[args.cmd](args)
    except Problem as e:
        print(f"\nPROBLEM  {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
