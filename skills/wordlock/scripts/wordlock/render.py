"""Render scene by scene, in parallel, and reuse every scene that did not change."""
import json
import math
import multiprocessing
import os
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import cv2
import numpy as np
import skia

from . import person, spec
from .engine import Scene, glide
from .media import SR, Problem, Writer, digest, file_id, frames, probe, read_audio, run, save_json

# Scene files are reused only while the code that drew them is the same.
ENGINE = digest([(Path(__file__).with_name(f"{m}.py")).read_text() for m in ("engine", "media", "person", "render", "spec")])
BLOCK = 150              # frames per cut-out block
CHUNK = 90               # frames per render job
HALF = 5                 # frames of a transition on each side of the change

FRESH = multiprocessing.get_context("spawn")      # Linux copies the running process otherwise, and that can hang


def workers():
    return max(1, min(6, (os.cpu_count() or 2) // 2))


class Project:
    def __init__(self, edit_path):
        self.path = Path(edit_path).resolve()
        if not self.path.exists():
            raise Problem(f"No edit file at {edit_path}. Run wl.py listen first; it writes a starter.")
        self.root = self.path.parent
        self.work = self.root / "work"
        try:
            self.edit = json.loads(self.path.read_text())
        except json.JSONDecodeError as e:
            raise Problem(f"{self.path.name} is not valid JSON: {e}")
        f = self.work / "words.json"
        if not f.exists():
            raise Problem("No transcript yet. Run: wl.py listen <clip>")
        self.heard = json.loads(f.read_text())
        self.proxy = self.work / "footage.mp4"
        self.fps = int(self.edit.get("fps", 30))
        if self.heard.get("fps") != self.fps:
            raise Problem(f"The transcript was made at {self.heard.get('fps')} fps. Run listen again with --fps {self.fps}.")
        self.info = probe(self.proxy)

    def plan(self, scale=1.0):
        p = spec.build(self.edit, [dict(w) for w in self.heard["words"]], self.root, self.info["duration"])
        if scale != 1:
            p["W"], p["H"] = (int(p["W"] * scale) // 2 * 2, int(p["H"] * scale) // 2 * 2)
        return p

    def people(self, plan, want="auto"):
        """Cut-out and face data for the footage this edit uses. Cached in blocks of frames."""
        w, h = self.info["width"], self.info["height"]
        k = min(1.0, 960 / max(w, h))
        mw, mh = int(w * k) // 2 * 2, int(h * k) // 2 * 2
        total = int(self.info["duration"] * self.fps)
        need = sorted({f // BLOCK for a, b, _ in plan["tl"].clips for f in range(a, b)})
        d = self.work / "people"
        d.mkdir(exist_ok=True)
        meta = d / "blocks.json"
        known = json.loads(meta.read_text()) if meta.exists() else {}
        src = file_id(self.proxy)
        if known.get("source") != src or known.get("want") != want or known.get("v") != 2:
            known = {"v": 2, "source": src, "want": want, "blocks": {}, "tool": None}
        todo = [b for b in need if str(b) not in known["blocks"] or not (d / f"{b}.mkv").exists()]
        if todo:
            print(f"Cutting out the speaker: {len(todo) * BLOCK / self.fps:.0f} s of footage", flush=True)
            jobs = [(str(self.proxy), w, h, mw, mh, b * BLOCK, max(1, min(BLOCK, total - b * BLOCK)), self.fps, str(d / f"{b}.mkv"), want)
                    for b in todo]
            with ProcessPoolExecutor(min(len(jobs), workers()), mp_context=FRESH) as ex:
                for first, rows, tool in ex.map(person.scan, jobs):
                    known["blocks"][str(first // BLOCK)] = rows
                    known["tool"] = tool
            save_json(meta, known)
        rows = {}
        for b in need:
            for i, r in enumerate(known["blocks"][str(b)]):
                if r:
                    rows[str(b * BLOCK + i)] = r
        return {"w": w, "h": h, "mw": mw, "mh": mh, "rows": rows, "tool": known["tool"], "dir": str(d)}

    def scenes(self, plan, people):
        """Lay every scene out once here, so problems show before any rendering."""
        have = people["tool"] not in (None, "none")
        kept = {}

        def cover(f):
            if f not in kept:
                b = f // BLOCK
                kept[f] = next(frames(Path(people["dir"]) / f"{b}.mkv", people["mw"], people["mh"], f - b * BLOCK, 1, self.fps, True)).copy()
            return kept[f]
        out = []
        for s in plan["scenes"]:
            out.append(Scene(plan, s, {**people, "cover": cover if have else None}, self.root))
        people["samples"] = kept
        return out


def segments(plan):
    """Split the film into independent jobs. A transition is its own piece, so neither scene around it is touched."""
    out, sc = [], plan["scenes"]
    for n, s in enumerate(sc):
        a = s["f0"] + (HALF if n and moving_in(s) else 0)
        b = s["f1"] - (HALF if n + 1 < len(sc) and moving_in(sc[n + 1]) else 0)
        if n and moving_in(s):
            out.append({"kind": "join", "a": n - 1, "b": n, "f0": s["f0"] - HALF, "f1": s["f0"] + HALF})
        if b <= a:
            raise Problem(f'Scene {s["id"]} is too short for its transitions ({(s["f1"] - s["f0"]) / plan["fps"]:.1f} s).')
        # The inside of a scene is always cut at the same frames, whatever happens at its edges: that keeps it identical.
        inner = range(s["f0"] + HALF, s["f1"] - HALF, CHUNK)
        cuts = sorted({a, b, *(x for x in (*inner, s["f1"] - HALF) if a < x < b)})
        out += [{"kind": "scene", "a": n, "f0": x, "f1": y} for x, y in zip(cuts, cuts[1:])]
    return out


def moving_in(s):
    return s["in"] in ("whip-left", "whip-right", "whip-up", "zoom")


def scene_print(plan, n, media):
    """Everything that decides how a scene looks, relative to its own start."""
    s, tl, fps = plan["scenes"][n], plan["tl"], plan["fps"]
    t0 = s["f0"] / fps
    return {"scene": {k: v for k, v in s["raw"].items() if k not in ("in", "note")},
            "morph": s["in"] == "morph" and n > 0 and plan["scenes"][n - 1]["speaker"] == "full",
            "words": [[w["text"], round(w["t0"] - t0, 3), round(w["t1"] - t0, 3)] for w in tl.words[s["k0"]:s["k1"]]],
            "footage": [tl.source(f) for f in range(s["f0"], s["f1"])],
            "last": n + 1 == len(plan["scenes"]),
            "files": {f: media(f) for e in s["elements"] for f in (e.get("src"), e.get("file")) if f} |
                     {f: media(f) for f in ((s["background"] or {}).get("image"), (s["background"] or {}).get("video")) if f}}


def key_segments(plan, segs, base):
    ids = {}

    def media(f):
        return ids.setdefault(f, file_id(f))
    prints = [scene_print(plan, n, media) for n in range(len(plan["scenes"]))]
    look = {k: v for k, v in plan["style"].items() if k not in ("sound", "max_still")}
    common = [ENGINE, plan["W"], plan["H"], plan["fps"], look, base]
    for g in segs:
        s = plan["scenes"][g["a"]]
        if g["kind"] == "scene":
            g["key"] = digest(common, prints[g["a"]], g["f0"] - s["f0"], g["f1"] - s["f0"])
        else:
            g["key"] = digest(common, prints[g["a"]], prints[g["b"]], plan["scenes"][g["b"]]["in"], "join")
    return prints, look


# ---------- jobs, each in its own process ----------

_ctx = {}


def open_job(edit_path, scale, people):
    cv2.setNumThreads(1)
    p = Project(edit_path)
    plan = p.plan(scale)
    samples = people["samples"]
    have = people["tool"] not in (None, "none")
    _ctx.update(p=p, plan=plan, people={**people, "cover": (lambda f: samples.get(f)) if have else None}, scenes={}, have=have)


def scene_at(n):
    if n not in _ctx["scenes"]:
        _ctx["scenes"][n] = Scene(_ctx["plan"], _ctx["plan"]["scenes"][n], _ctx["people"], _ctx["p"].root)
    return _ctx["scenes"][n]


def footage(fr):
    """Yield (picture, matte) for a list of source frames, reading consecutive runs in one go."""
    p, pe, fps = _ctx["p"], _ctx["people"], _ctx["plan"]["fps"]
    i = 0
    while i < len(fr):
        j = i + 1
        while j < len(fr) and fr[j] == fr[j - 1] + 1 and fr[j] // BLOCK == fr[i] // BLOCK:
            j += 1
        pics = frames(p.proxy, pe["w"], pe["h"], fr[i], j - i, fps)
        b = fr[i] // BLOCK
        mats = frames(Path(pe["dir"]) / f"{b}.mkv", pe["mw"], pe["mh"], fr[i] - b * BLOCK, j - i, fps, True) if _ctx["have"] else iter(lambda: None, 0)
        for pic, m in zip(pics, mats):
            yield pic, m
        i = j


def came_from(n):
    return _ctx["plan"]["scenes"][n - 1]["speaker"] if n else None


def pixels(surf):
    return surf.toarray(colorType=skia.kRGBA_8888_ColorType)


def join_frame(kind, p, a, b, W, H, step):
    """Move from one picture to the next in one gesture, blurred along its path."""
    out = skia.Surface(W, H)
    c = out.getCanvas()
    if kind != "zoom":
        q = glide(p)
        dx, dy = {"whip-left": (-1, 0), "whip-right": (1, 0), "whip-up": (0, -1)}[kind]
        c.drawImage(a, dx * W * q, dy * H * q)
        c.drawImage(b, dx * W * (q - 1), dy * H * (q - 1))
        run = abs(glide(p + step / 2) - glide(p - step / 2)) * (W if dx else H) * 0.55     # shutter: just over half the travel
        n = max(1, int(run / 2) * 2 + 1)
        px = pixels(out)
        return cv2.blur(cv2.blur(px, (n, 1) if dx else (1, n)), (max(1, n // 3), 1) if dx else (1, max(1, n // 3)))
    k = 14
    for i in range(k):
        q = glide(p + (i / (k - 1) - 0.5) * step * 0.6)
        paint = skia.Paint(AntiAlias=True)
        paint.setAlphaf(1 / (i + 1))                 # running average, so brightness never dips
        c.saveLayer(None, paint)
        for img, z, al in ((b, 1 + (1 - q) * 0.35, 1.0), (a, 1 + 1.6 * q, max(0.0, 1 - max(0.0, q - 0.44) / 0.12))):
            m = skia.Paint(AntiAlias=True)
            m.setAlphaf(al)
            c.save()
            c.translate(W / 2, H * 0.42)
            c.scale(z, z)
            c.translate(-W / 2, -H * 0.42)
            c.drawImage(img, 0, 0, skia.SamplingOptions(skia.FilterMode.kLinear), m)
            c.restore()
        c.restore()
    return pixels(out)


def job(g, out):
    """Render one piece. Returns the worst face cover seen, by scene."""
    plan = _ctx["plan"]
    tl, W, H, fps = plan["tl"], plan["W"], plan["H"], plan["fps"]
    fr = [tl.source(n) for n in range(g["f0"], g["f1"])]
    wr = Writer(out, W, H, fps)
    over, gone = [], 0
    for n, (pic, m) in zip(range(g["f0"], g["f1"]), footage(fr)):
        if g["kind"] == "scene":
            sc = scene_at(g["a"])
            surf, o = sc.frame(n - sc.s["f0"], pic, m, came_from(g["a"]))
            gone += m is not None and sc.s["speaker"] != "hidden" and float(np.mean(m)) < 2      # the matte is 0 to 255
            if o > 0.03:
                over.append([n, round(o, 3)])
        else:
            A, B = scene_at(g["a"]), scene_at(g["b"])
            a = A.frame(min(n, A.s["f1"] - 1) - A.s["f0"], pic, m, came_from(g["a"]))[0].makeImageSnapshot()
            b = B.frame(max(0, n - B.s["f0"]), pic, m, came_from(g["b"]))[0].makeImageSnapshot()
            span = g["f1"] - g["f0"]
            wr.write(join_frame(B.s["in"], (n - g["f0"] + 0.5) / span, a, b, W, H, 1 / span))
            continue
        wr.write(pixels(surf))
    wr.close()
    save_json(str(out) + ".json", {"over": [[n - g["f0"], o] for n, o in over], "gone": int(gone)})
    return over


def still(n):
    plan = _ctx["plan"]
    k = next(i for i, s in enumerate(plan["scenes"]) if n < s["f1"])
    pic, m = next(footage([plan["tl"].source(n)]))
    sc = scene_at(k)
    return cv2.cvtColor(pixels(sc.frame(n - sc.s["f0"], pic, m, came_from(k))[0]), cv2.COLOR_RGBA2BGR)


# ---------- the film ----------

def keeps(project):
    f = project.work / "keep.json"
    return json.loads(f.read_text()) if f.exists() else {}


def check_keeps(project, plan, prints, look):
    """A kept scene may not change. Say exactly what would change it."""
    for sid, k in keeps(project).items():
        n = next((i for i, s in enumerate(plan["scenes"]) if s["id"] == sid), None)
        if n is None:
            raise Problem(f'Scene "{sid}" is kept but is no longer in the edit. Release it first: wl.py keep --release {sid}')
        now = json.loads(json.dumps(prints[n]))
        why = [f"scene.{x}" for x in sorted(set(now["scene"]) | set(k["print"]["scene"]))
               if now["scene"].get(x) != k["print"]["scene"].get(x)]
        why += [{"words": "the words in it", "footage": "the cuts in it", "files": "a picture or script it uses",
                 "last": "it became, or stopped being, the last scene", "morph": "how it opens"}[x]
                for x in ("words", "footage", "files", "last", "morph") if now[x] != k["print"][x]]
        seen = json.loads(json.dumps(look))
        why += [f"style.{x}" for x in seen if seen[x] != k["look"].get(x)]
        if why:
            raise Problem(f'Scene "{sid}" is kept, but this edit changes it: {", ".join(why)}.\n'
                          f"Undo that, or release the scene: wl.py keep --release {sid}")


def reuse_kept(project, plan, segs):
    """A kept scene plays its own old files, even after Wordlock itself was updated."""
    old = keeps(project)
    for g in segs:
        s = plan["scenes"][g["a"]]
        if g["kind"] == "scene" and s["id"] in old:
            key = old[s["id"]]["files"].get(f'{g["f0"] - s["f0"]}-{g["f1"] - s["f0"]}')
            if key and (project.work / "scenes" / f"{key}.mp4").exists():
                g["key"] = key


def render(project, draft=False, want="auto"):
    scale = 0.5 if draft else 1.0
    plan = project.plan(scale)
    people = project.people(plan, want)
    laid = project.scenes(plan, people)
    segs = segments(plan)
    prints, look = key_segments(plan, segs, [file_id(project.proxy), people["tool"]])
    if not draft:
        check_keeps(project, plan, prints, look)
        reuse_kept(project, plan, segs)
    d = project.work / ("draft" if draft else "scenes")
    d.mkdir(exist_ok=True)
    todo = [g for g in segs if not ((d / f'{g["key"]}.mp4').exists() and (d / f'{g["key"]}.mp4.json').exists())]
    new = sum(g["f1"] - g["f0"] for g in todo)
    print(f'Rendering {new / plan["fps"]:.1f} s of {plan["tl"].total / plan["fps"]:.1f} s; the rest is unchanged.', flush=True)
    if todo:
        todo.sort(key=lambda g: g["f0"] - g["f1"])
        with ProcessPoolExecutor(min(workers(), len(todo)), mp_context=FRESH, initializer=open_job,
                                 initargs=(str(project.path), scale, people)) as ex:
            for _ in ex.map(job, todo, [d / f'{g["key"]}.mp4' for g in todo]):
                pass
    over, gone = {}, {}
    for g in segs:
        seen, sid = json.loads((d / f'{g["key"]}.mp4.json').read_text()), plan["scenes"][g["a"]]["id"]
        gone[sid] = gone.get(sid, 0) + seen.get("gone", 0)
        for n, o in seen["over"]:
            over[sid] = max(over.get(sid, 0), o)
    listing = d / "list.txt"
    listing.write_text("".join(f"file '{g['key']}.mp4'\n" for g in segs))
    sound = project.work / "sound.wav"
    levels = mix(project, plan, sound)
    out = project.root / ("draft.mp4" if draft else "final.mp4")
    run(["-f", "concat", "-safe", 0, "-i", listing, "-i", sound, "-map", "0:v", "-map", "1:a", "-c:v", "copy",
         "-c:a", "aac", "-b:a", "224k", "-movflags", "+faststart", "-shortest", str(out) + ".part.mp4"])
    os.replace(str(out) + ".part.mp4", out)
    marks = [m for s in laid for m in s.marks]
    save_json(project.work / ("draft.json" if draft else "final.json"), {
        "size": [plan["W"], plan["H"]], "fps": plan["fps"], "frames": plan["tl"].total, "tool": people["tool"],
        "timing": project.heard["timing"], "levels": levels, "over": over, "gone": gone, "marks": marks,
        "spoken": [[round(w["t0"], 3), round(w["t1"], 3)] for w in plan["tl"].words],
        "notes": [f'{s.s["id"]}: {n}' for s in laid for n in s.notes],
        "scenes": [{"id": s["id"], "f0": s["f0"], "f1": s["f1"], "in": s["in"], "speaker": s["speaker"],
                    "body": [s["f0"] + (HALF if i and moving_in(s) else 0),
                             s["f1"] - (HALF if i + 1 < len(plan["scenes"]) and moving_in(plan["scenes"][i + 1]) else 0)],
                    "shape": [s["speaker"], s["camera"]["size"], *sorted(e["type"] + str(e.get("place")) for e in s["elements"])],
                    "unsaid": s["unsaid"], "print": prints[i],
                    "files": {f'{g["f0"] - s["f0"]}-{g["f1"] - s["f0"]}': g["key"] for g in segs if g["kind"] == "scene" and g["a"] == i}} for i, s in enumerate(plan["scenes"])],
        "cuts": [o for _, _, o in plan["tl"].clips][1:], "look": look, "max_still": plan["style"]["max_still"]})
    if not draft:
        (project.root / "final.srt").write_text(srt(plan["tl"].words))
    return out, new


def stills(project, per=3, want="auto"):
    """A contact sheet of every scene without rendering the film."""
    plan = project.plan(0.5)
    people = project.people(plan, want)
    laid = project.scenes(plan, people)
    pts, tags = [], []
    for s in plan["scenes"]:
        n = s["f1"] - s["f0"]
        for k in ([0.18, 0.55, 0.92] if per == 3 else np.linspace(0.08, 0.95, per)):
            pts.append(s["f0"] + min(n - 1, int(n * k)))
            tags.append(f'{s["id"]}  {pts[-1] / plan["fps"]:.1f}s')
    with ProcessPoolExecutor(workers(), mp_context=FRESH, initializer=open_job, initargs=(str(project.path), 0.5, people)) as ex:
        imgs = list(ex.map(still, pts, chunksize=per))
    out = project.work / "stills.jpg"
    sheet(imgs, tags, out)
    return out, [f'{s.s["id"]}: {n}' for s in laid for n in s.notes]


def sheet(imgs, tags, out, cell=None, cols=None):
    h, w = imgs[0].shape[:2]
    cell = cell or (300 if h > w else 520)
    cols = cols or (6 if h > w else 3)
    ch = int(cell * h / w)
    rows = math.ceil(len(imgs) / cols)
    page = np.full((rows * (ch + 30), cols * (cell + 8), 3), 24, np.uint8)
    for i, (im, tag) in enumerate(zip(imgs, tags)):
        y, x = (i // cols) * (ch + 30), (i % cols) * (cell + 8)
        page[y + 26:y + 26 + ch, x:x + cell] = cv2.resize(im, (cell, ch), interpolation=cv2.INTER_AREA)
        cv2.putText(page, tag, (x + 4, y + 18), cv2.FONT_HERSHEY_SIMPLEX, 0.46, (235, 235, 235), 1, cv2.LINE_AA)
    cv2.imwrite(str(out), page, [cv2.IMWRITE_JPEG_QUALITY, 88])


def srt(words):
    def stamp(t):
        ms = max(0, round(t * 1000))
        return f"{ms // 3600000:02}:{ms // 60000 % 60:02}:{ms // 1000 % 60:02},{ms % 1000:03}"
    out, row = [], []
    for i, w in enumerate(words):
        row.append(w)
        last = i + 1 == len(words)
        if last or len(row) >= 8 or w["text"][-1] in ".!?" or words[i + 1]["t0"] - w["t1"] > 0.5:
            out.append(f'{len(out) + 1}\n{stamp(row[0]["t0"])} --> {stamp(row[-1]["t1"])}\n{" ".join(x["text"] for x in row)}\n')
            row = []
    return "\n".join(out)


# ---------- sound ----------

def loudness(path):
    import re
    r = run(["-i", path, "-af", "ebur128=peak=true", "-f", "null", "-"]).stderr.decode("utf8", "replace")
    tail = r[r.rfind("Summary:"):]
    i, p = re.search(r"I:\s+(-?[\d.]+|-inf) LUFS", tail), re.search(r"Peak:\s+(-?[\d.]+|-inf) dBFS", tail)
    return float(i[1]) if i else -99.0, float(p[1]) if p else -99.0


def whoosh(dur=0.42, seed=1):
    """Air, not a synth: filtered noise that swells and passes."""
    n = int(SR * dur)
    x = np.random.default_rng(seed).standard_normal(n + 2048).astype(np.float32)
    out = np.zeros(n + 2048, np.float32)
    win = np.hanning(2048)
    for a in range(0, n, 512):
        p = a / n
        centre = 300 + 2200 * math.sin(math.pi * p)
        f = np.fft.rfft(x[a:a + 2048] * win)
        hz = np.fft.rfftfreq(2048, 1 / SR)
        f *= np.exp(-((np.log2(np.maximum(hz, 20) / centre)) / 0.9) ** 2)
        out[a:a + 2048] += np.fft.irfft(f) * win
    env = np.sin(np.pi * np.linspace(0, 1, n)) ** 2
    out = out[:n] * env
    return out / (np.abs(out).max() + 1e-6)


def mix(project, plan, out):
    """The speaker's own voice, cut on frame boundaries, at a steady -14 LUFS."""
    src, fps = project.work / "voice.wav", plan["fps"]
    voice = read_audio(src, SR, 2)
    total = plan["tl"].total * SR // fps
    track = np.zeros((total, 2), np.float32)
    fade = int(0.006 * SR)
    ramp = np.linspace(0, 1, fade, dtype=np.float32)[:, None]
    for f0, f1, o in plan["tl"].clips:
        part = voice[f0 * SR // fps: f1 * SR // fps].copy()
        if len(part) > 2 * fade:
            part[:fade] *= ramp
            part[-fade:] *= ramp[::-1]
        a = o * SR // fps
        part = part[: max(0, total - a)]
        track[a:a + len(part)] += part
    raw = project.work / "mix.wav"
    write_wav(raw, track)
    i, _ = loudness(raw)
    if i < -70:
        raise Problem("The voice track is silent.")
    track *= 10 ** ((-14 - i) / 20)
    music = project.edit.get("music")
    if music:
        music = {"file": music} if isinstance(music, str) else music
        bed = read_audio(spec.path(music.get("file"), project.root, "music"), SR, 2)
        bed = np.tile(bed, (total // max(1, len(bed)) + 1, 1))[:total].copy()
        level = 20 * np.log10(np.sqrt((bed ** 2).mean()) + 1e-6)
        env = np.sqrt(np.convolve((track ** 2).mean(1), np.ones(SR // 5) / (SR // 5), "same") + 1e-9)
        duck = 1 - 0.55 * np.clip(env / (np.percentile(env, 80) + 1e-6), 0, 1)
        bed *= (10 ** ((float(music.get("level", -32)) - level) / 20) * duck)[:, None]
        tail = min(total, SR)
        bed[-tail:] *= np.linspace(1, 0, tail)[:, None]
        track += bed.astype(np.float32)
    if plan["style"]["sound"]:
        for n, s in enumerate(plan["scenes"]):
            if n and (moving_in(s) or s["in"] == "morph"):
                w = whoosh(seed=n) * 0.10
                a = max(0, int((s["f0"] / fps - 0.20) * SR))
                w = w[: total - a]
                track[a:a + len(w)] += w[:, None]
    write_wav(raw, track)
    run(["-i", raw, "-af", "aresample=192000,alimiter=limit=0.82:attack=2:release=60:level=disabled,aresample=48000", "-c:a", "pcm_s24le", out])
    i, _ = loudness(out)                             # limiting costs a little level: put it back once
    if abs(i + 14) > 0.4:
        run(["-i", raw, "-af", f"volume={-14 - i:.2f}dB,aresample=192000,alimiter=limit=0.82:attack=2:release=60:level=disabled,aresample=48000",
             "-c:a", "pcm_s24le", out])
        i, _ = loudness(out)
    return {"lufs": i}


def write_wav(path, track):
    import subprocess
    from .media import ffmpeg
    subprocess.run([ffmpeg(), "-v", "error", "-y", "-f", "f32le", "-ac", "2", "-ar", str(SR), "-i", "-", "-c:a", "pcm_f32le", str(path)],
                   input=track.astype(np.float32).tobytes(), check=True)
