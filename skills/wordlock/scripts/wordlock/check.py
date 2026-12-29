"""Measure the finished file. Nothing here trusts the plan: words are looked for in the pixels of the MP4."""
import hashlib
import json

import cv2
import numpy as np

from .engine import rgb
from .media import Problem, frames, probe, save_json
from .render import HALF, keeps, loudness, sheet


def hanging(text, longest=1.5):
    """Title words that stand there unfinished, waiting for the next word of their row."""
    rows = [m for m in text if m["kind"] in ("title", "behind")]
    return [(a, b) for a, b in zip(rows, rows[1:])
            if a["scene"] == b["scene"] and abs(a["box"][3] - b["box"][3]) < 1 and b["at"] - a["at"] > longest]


def unread(spoken, text, longest=3.0):
    """The longest stretch of speech that puts no word on screen: most people watch with the sound off."""
    shown, start, worst = sorted(m["at"] for m in text), None, None
    for t0, t1 in spoken:
        if any(abs(t0 - at) < 0.15 for at in shown):
            start = None
            continue
        start = t0 if start is None else start
        if t1 - start > longest and (worst is None or t1 - start > worst[1] - worst[0]):
            worst = (start, t1)
    return worst


def near(img, ink):
    """Pixels that have the ink colour."""
    return (np.abs(img.astype(np.int16) - ink).max(2) < 62)


def contrast(a, b):
    def lum(c):
        c = np.asarray(c, np.float64) / 255
        c = np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)
        return float(c @ [0.2126, 0.7152, 0.0722])
    x, y = sorted((lum(a), lum(b)), reverse=True)
    return (x + 0.05) / (y + 0.05)


def scan(video, info, want):
    """One pass over the film. Keeps the small crops the checks need, plus brightness and motion."""
    W, H, fps = info["size"][0], info["size"][1], info["fps"]
    crops = {k: {} for k in range(len(want))}
    by = {}
    for k, (box, a, b) in enumerate(want):
        for n in range(a, b):
            by.setdefault(n, []).append(k)
    keep_hash, light, move, small, grabs = [], [], [], None, {}
    marks = {s["f0"] + int((s["f1"] - s["f0"]) * q): s["id"] for s in info["scenes"] for q in (0.15, 0.55, 0.93)}
    n = -1
    for n, img in enumerate(frames(video, W, H, 0, info["frames"], fps)):
        keep_hash.append(hashlib.md5(img.tobytes()).hexdigest())
        g = cv2.cvtColor(cv2.resize(img, (90, 90 * H // W), interpolation=cv2.INTER_AREA), cv2.COLOR_RGB2GRAY).astype(np.float32)
        light.append(float(g.mean()))
        move.append(float(np.abs(g - small).mean()) if small is not None else 9.0)
        small = g
        for k in by.get(n, ()):
            x0, y0, x1, y1 = want[k][0]
            crops[k][n] = img[y0:y1, x0:x1].copy()
        if n in marks:
            grabs[n] = cv2.resize(cv2.cvtColor(img, cv2.COLOR_RGB2BGR), (W // 2, H // 2), interpolation=cv2.INTER_AREA)
    return crops, keep_hash, np.array(light), np.array(move), grabs, marks


def check(project, draft=False):
    name = "draft" if draft else "final"
    f, video = project.work / f"{name}.json", project.root / f"{name}.mp4"
    if not f.exists() or not video.exists():
        raise Problem("Nothing rendered yet. Run: wl.py render")
    info = json.loads(f.read_text())
    W, H, fps = info["size"][0], info["size"][1], info["fps"]
    fail, warn, good = [], [], []
    text = [m for m in info["marks"] if m["ink"]]
    want = []
    for m in text:
        x0, y0, x1, y1 = m["box"]
        px = py = 0.10 * (y1 - y0)
        box = (max(0, int(x0 - px)), max(0, int(y0 - py)), min(W, int(x1 + px) + 1), min(H, int(y1 + py) + 1))
        c = round(m["at"] * fps)
        gone = int(m["until"] * fps) - (1 if m["kind"] == "caption" else 5)      # just before it leaves
        want.append((box, max(0, c - 9), min(info["frames"], c + 15, max(c + 3, gone))))
    crops, hashes, light, move, grabs, marks = scan(video, info, want)

    # 1. Does each word appear when it is said? Its settled letter shapes are the template: when are they first there?
    joins = [(s["f0"] - HALF, s["f0"] + HALF) for s in info["scenes"][1:] if s["in"] in ("whip-left", "whip-right", "whip-up", "zoom")]
    offs, blind, late, dim, during = [], [], [], [], 0
    for m, (box, a, b), got in zip(text, want, crops.values()):
        c = round(m["at"] * fps)
        if any(p - 3 <= c < q + 1 for p, q in joins):       # smeared by the transition: judged by eye on the sheet
            during += 1
            continue
        use = [n for n in sorted(got) if not any(p <= n < q for p, q in joins)]
        ink = rgb(m["ink"])
        if len(use) < 6:
            blind.append(m["text"])
            continue
        end = got[use[-1]]
        on = near(end, ink)
        area = (m["box"][2] - m["box"][0]) * (m["box"][3] - m["box"][1])
        wide = np.ones((7, 7), np.uint8) if m["kind"] in ("behind", "number") else np.ones((3, 3), np.uint8)   # these drift with the camera
        there = np.array([cv2.dilate(near(got[n], ink).astype(np.uint8), wide)[on].mean() if on.any() else 0 for n in use])
        if on.sum() < 0.08 * area or (c > 2 and there[0] > 0.4):
            blind.append(m["text"])
        else:
            hit = next((i for i in range(len(there)) if there[i:i + 3].min() > 0.5), None)
            off = (use[hit] / fps - m["at"]) * 1000 if c > 2 else 0.0
            offs.append(off)
            if abs(off) > 134:
                late.append(f'{m["scene"]}: "{m["text"]}" is {abs(off):.0f} ms {"late" if off > 0 else "early"}')
        ring = cv2.dilate(on.astype(np.uint8), np.ones((11, 11))).astype(bool) & ~cv2.dilate(on.astype(np.uint8), np.ones((5, 5))).astype(bool)
        if ring.sum() > 40:                                  # what the eye compares the letters with: the pixels right beside them
            r = contrast(ink, np.median(end[ring], 0))
            if r < 3.0:
                dim.append(f'{m["scene"]}: "{m["text"]}" {r:.1f}:1')
    if offs:
        v = np.array(offs)
        good.append(f"Sync: {len(v)} of {len(text)} on-screen words found in the file; median {np.median(v):+.0f} ms, "
                    f"95 % within {np.percentile(np.abs(v), 95):.0f} ms of the spoken word"
                    + (f"; {during} arrive inside a transition and were not timed" if during else ""))
    if info["timing"] == "estimated":
        warn.append("Word times were estimated, not measured. Sync above is only as good as that estimate: check it by eye.")
    (fail if late else good).append("Off the word: " + "; ".join(late[:8]) if late else "No word more than 4 frames off")
    if blind:
        warn.append(f"Could not be measured in the picture, look at these: {', '.join(blind[:14])}")
    if dim:
        warn.append("Low contrast (use a plate, shade, or another place): " + "; ".join(dim[:8]))

    for a, b in hanging(text):
        warn.append(f'{a["scene"]}: "{a["text"]}" waits {b["at"] - a["at"]:.1f} s for "{b["text"]}". Give the line "on", or shorten it')
    quiet = unread(info.get("spoken", []), text)
    if quiet:
        warn.append(f"Without sound there is nothing to read for {quiet[1] - quiet[0]:.1f} s, from {quiet[0]:.1f} s. Turn captions on there")

    # 2. The face, the edges, the words
    over = {k: v for k, v in info["over"].items() if v > 0.06}
    (fail if over else good).append("Graphics on the face: " + ", ".join(f"{k} ({v:.0%})" for k, v in over.items()) if over else "Nothing covers the face")
    away = {k: v / fps for k, v in info.get("gone", {}).items() if v > 0.15 * fps}
    if away:
        fail.append("The speaker is not in the picture: " + ", ".join(f"{k} ({v:.1f} s)" for k, v in away.items()) + ". Trim the clip or use \"speaker\": \"hidden\"")
    x0, y0, x1, y1 = (0.05 * W, 0.10 * H, 0.92 * W, 0.82 * H) if H / W > 1.6 else (0.035 * W, 0.045 * H, 0.965 * W, 0.955 * H)
    out = sorted({f'{m["scene"]}: "{m["text"]}"' for m in text
                  if m["box"][0] < x0 or m["box"][1] < y0 or m["box"][2] > x1 or m["box"][3] > y1})
    (fail if out else good).append("Outside the safe area: " + "; ".join(out[:8]) if out else "All text is inside the safe area")
    small = sorted({m["text"] for m in text if m["height"] < 0.024 * min(W, H)})
    if small:
        warn.append("Too small for a phone: " + ", ".join(small[:8]))
    un = [f'{s["id"]}: {", ".join(dict.fromkeys(s["unsaid"]))}' for s in info["scenes"] if s["unsaid"]]
    if un:
        fail.append('On screen but never said (fix, or mark "unsaid_ok": true): ' + "; ".join(un))
    else:
        good.append("Every word on screen is one the speaker says")
    clash = overlaps(info)
    if clash:
        fail.append("Text on text: " + "; ".join(clash[:6]))
    brief = [f'{m["scene"]}: "{m["text"]}"' for m in text if m["kind"] in ("title", "behind", "list") and m["until"] - m["at"] < 0.45]
    if brief:
        warn.append("Gone before it can be read: " + "; ".join(brief[:8]))

    # 3. Pace
    ev = sorted({0.0, *(m["at"] for m in info["marks"] if m["kind"] != "caption"), *(s["f0"] / fps for s in info["scenes"]),
                 *(c / fps for c in info["cuts"]), info["frames"] / fps})
    gaps = [(b - a, a) for a, b in zip(ev, ev[1:])]
    g, at = max(gaps)
    (warn if g > info["max_still"] else good).append(f"Longest stretch with nothing new: {g:.1f} s, from {at:.1f} s"
                                                     + (". Add a visual or a cut there" if g > info["max_still"] else ""))
    same = [f'{a["id"]} and {b["id"]}' for a, b in zip(info["scenes"], info["scenes"][1:]) if a["shape"] == b["shape"]]
    if same:
        warn.append("Look the same back to back: " + "; ".join(same))

    # 4. The file
    p = probe(video)
    if (p["width"], p["height"]) != (W, H) or abs(p["duration"] - info["frames"] / fps) > 0.12:
        fail.append(f'File is {p["width"]}x{p["height"]}, {p["duration"]:.2f} s; expected {W}x{H}, {info["frames"] / fps:.2f} s')
    else:
        good.append(f'{W}x{H}, {fps} fps, {p["duration"]:.1f} s')
    lufs, peak = loudness(video)
    (good if abs(lufs + 14) <= 1 and peak <= -0.5 else warn).append(f"Loudness {lufs:.1f} LUFS, peak {peak:.1f} dB")
    dark = np.where(light < 3)[0]
    if len(dark):
        fail.append(f"{len(dark)} black frames, first at {dark[0] / fps:.2f} s")
    froze = longest(move < 0.02)
    if froze[0] > 0.4 * fps:
        warn.append(f"Picture frozen for {froze[0] / fps:.1f} s at {froze[1] / fps:.1f} s")
    d = np.diff(light)
    flips = [i for i in range(1, len(d)) if abs(d[i]) > 25 and abs(d[i - 1]) > 25 and d[i] * d[i - 1] < 0]
    if any(sum(1 for q in flips if i <= q < i + fps) > 3 for i in flips):
        fail.append("Flashes more than three times a second. That can trigger seizures")

    # 5. Kept scenes, pixel for pixel
    for sid, k in ({} if draft else keeps(project)).items():
        s = next((s for s in info["scenes"] if s["id"] == sid), None)
        if s and same_pixels(scene_pixels(hashes, s), k["pixels"]):
            good.append(f'Kept scene "{sid}" is identical, frame for frame')
        else:
            fail.append(f'Kept scene "{sid}" changed')

    tags = sorted(grabs)
    sheet([grabs[n] for n in tags], [f"{marks[n]}  {n / fps:.1f}s" for n in tags], project.work / "sheet.jpg")
    save_json(project.work / f"{name}-check.json", {"fail": fail, "warn": warn, "ok": good, "sync_ms": [round(o) for o in offs]})
    return fail, warn + info["notes"], good


def overlaps(info):
    out = set()
    text = [m for m in info["marks"] if m["ink"]]
    for i, a in enumerate(text):
        for b in text[i + 1:]:
            if a["scene"] != b["scene"] or "behind" in (a["kind"], b["kind"]) and "caption" not in (a["kind"], b["kind"]):
                continue
            if min(a["until"], b["until"]) - max(a["at"], b["at"]) < 0.1:
                continue
            w = min(a["box"][2], b["box"][2]) - max(a["box"][0], b["box"][0])
            h = min(a["box"][3], b["box"][3]) - max(a["box"][1], b["box"][1])
            if w > 4 and h > 4:
                out.add(f'{a["scene"]}: "{a["text"]}" and "{b["text"]}"')
    return sorted(out)


def longest(flags):
    best, run, at = (0, 0), 0, 0
    for i, v in enumerate(flags):
        run = run + 1 if v else 0
        if run > best[0]:
            best = (run, i - run + 1)
    return best


def scene_pixels(hashes, s):
    """A fingerprint of every frame, numbered from the start of the scene. Frames inside a transition belong to neither scene."""
    return {str(n - s["f0"]): hashes[n][:16] for n in range(*s["body"])}


def same_pixels(now, then):
    both = now.keys() & then.keys()
    return len(both) >= max(1, len(then) - 2 * HALF) and all(now[n] == then[n] for n in both)


def keep(project, ids):
    """Lock scenes the person likes: same pixels in every later version, or the render refuses."""
    info = json.loads((project.work / "final.json").read_text()) if (project.work / "final.json").exists() else None
    if not info:
        raise Problem("Render the final first, then keep the scenes you like.")
    known = {s["id"]: s for s in info["scenes"]}
    bad = [i for i in ids if i not in known]
    if bad:
        raise Problem(f'No scene called {", ".join(bad)}. Scenes: {", ".join(known)}')
    hashes = [hashlib.md5(img.tobytes()).hexdigest() for img in
              frames(project.root / "final.mp4", info["size"][0], info["size"][1], 0, info["frames"], info["fps"])]
    k = keeps(project)
    for i in ids:
        k[i] = {"pixels": scene_pixels(hashes, known[i]), "files": known[i]["files"], "print": known[i]["print"], "look": info["look"]}
    save_json(project.work / "keep.json", k)
    return list(k)
