"""Measure style references, so the style file starts from numbers and not from taste words."""
import json
from pathlib import Path

import cv2
import numpy as np

from .media import Problem, frames, probe, save_json
from .render import sheet


def palette(imgs, k=6):
    px = np.concatenate([cv2.resize(i, (80, 80), interpolation=cv2.INTER_AREA).reshape(-1, 3) for i in imgs]).astype(np.float32)
    lab = cv2.cvtColor((px / 255).reshape(1, -1, 3), cv2.COLOR_RGB2LAB).reshape(-1, 3)
    cv2.setRNGSeed(1)
    _, lab_id, mid = cv2.kmeans(lab, k, None, (3, 30, 0.5), 3, cv2.KMEANS_PP_CENTERS)
    out = cv2.cvtColor(mid.reshape(1, -1, 3), cv2.COLOR_LAB2RGB).reshape(-1, 3)
    share = np.bincount(lab_id.ravel(), minlength=k) / len(px)
    chroma = np.hypot(mid[:, 1], mid[:, 2])
    order = np.argsort(-share)
    return [{"hex": "#%02X%02X%02X" % tuple(int(round(v * 255)) for v in np.clip(out[i], 0, 1)),
             "share": round(float(share[i]), 2), "chroma": round(float(chroma[i]))} for i in order]


def look(files, work):
    work.mkdir(parents=True, exist_ok=True)
    report = []
    for f in files:
        f = Path(f)
        img = cv2.imread(str(f))
        row = {"file": f.name}
        if img is not None:
            pics = [cv2.cvtColor(img, cv2.COLOR_BGR2RGB)]
            row["kind"] = "image"
        else:
            p = probe(f)
            if not p["video"]:
                raise Problem(f"{f} is not a picture or a video.")
            w, h = (p["width"], p["height"])
            fps, n = max(1, round(p["fps"])), int(min(p["duration"], 90) * p["fps"])
            prev, cuts, pics, tags, shot = None, [], [], [], 0
            for i, fr in enumerate(frames(f, w, h, 0, n, p["fps"])):
                g = cv2.resize(fr, (64, 64), interpolation=cv2.INTER_AREA).astype(np.float32)
                if prev is not None and np.abs(g - prev).mean() > 28 and i - shot > fps // 4:
                    cuts.append(round(i / p["fps"], 2))
                    shot = i
                prev = g
                if i % max(1, n // 24) == 0 and len(pics) < 24:
                    pics.append(fr.copy())
                    tags.append(f"{i / p['fps']:.1f}s")
            out = work / f"look-{f.stem}.jpg"
            sheet([cv2.cvtColor(x, cv2.COLOR_RGB2BGR) for x in pics], tags, out, cell=230 if h > w else 380, cols=8 if h > w else 4)
            secs = n / p["fps"]
            row.update(kind="video", size=[w, h], seconds=round(secs, 1), hard_cuts=len(cuts),
                       seconds_per_shot=round(secs / (len(cuts) + 1), 2), sheet=str(out))
        lum = np.concatenate([cv2.cvtColor(x, cv2.COLOR_RGB2GRAY).ravel()[::97] for x in pics])
        row.update(colours=palette(pics), brightness=round(float(lum.mean())), contrast=round(float(lum.std())))
        report.append(row)
        print(json.dumps(row, indent=1))
    save_json(work / "look.json", report)
    print("\nNow look at the pictures themselves and write what you take from each one into edit.json, style.")
