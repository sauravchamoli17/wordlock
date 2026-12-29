"""Draw one frame of one scene. Pure: the same scene and frame always give the same pixels."""
import importlib.util
import math
import re
from pathlib import Path

import cv2
import numpy as np
import skia

from .listen import norm
from .media import Problem
from .spec import LEAD, SIZES

FONTS = Path(__file__).resolve().parents[2] / "assets" / "fonts"
ENTER = 0.30


# ---------- movement: every curve starts sharp and settles, or eases at both ends. There is no linear option. ----------

def bezier(x1, y1, x2, y2):
    def f(x):
        x = min(1.0, max(0.0, x))
        lo, hi = 0.0, 1.0
        for _ in range(18):
            t = (lo + hi) / 2
            if 3 * (1 - t) ** 2 * t * x1 + 3 * (1 - t) * t * t * x2 + t ** 3 < x:
                lo = t
            else:
                hi = t
        t = (lo + hi) / 2
        return 3 * (1 - t) ** 2 * t * y1 + 3 * (1 - t) * t * t * y2 + t ** 3
    return f


land = bezier(0.16, 1, 0.3, 1)          # arrives fast, settles softly
glide = bezier(0.65, 0, 0.35, 1)        # camera moves
leave = bezier(0.7, 0, 0.84, 0)         # goes away
settle = bezier(0.25, 0.1, 0.25, 1)     # long slow pushes


def snap(x):                            # a 4 % overshoot, for objects with weight
    x = min(1.0, max(0.0, x))
    return 1 - math.exp(-7 * x) * math.cos(9 * x) * (1 - x)


def span(t, a, d, curve=land):
    return curve((t - a) / d) if d > 0 else float(t >= a)


def color(c, a=1.0):
    c = c.lstrip("#")
    if len(c) == 3:
        c = "".join(x * 2 for x in c)
    return skia.Color4f(int(c[0:2], 16) / 255, int(c[2:4], 16) / 255, int(c[4:6], 16) / 255, a)


def rgb(c):
    k = color(c)
    return np.array([k.fR, k.fG, k.fB]) * 255


def paint(c, a=1.0, **kw):
    p = skia.Paint(AntiAlias=True, **kw)
    p.setColor4f(color(c, a))
    return p


def rect(x, y, w, h):
    return skia.Rect.MakeXYWH(x, y, w, h)


_faces, _fonts = {}, {}


def typeface(name, root="."):
    if name not in _faces:
        for p in (Path(root) / name, FONTS / name, Path(name)):
            if p.is_file():
                _faces[name] = skia.Typeface.MakeFromFile(str(p))
                break
        else:
            _faces[name] = skia.Typeface(name)
        if _faces[name] is None:
            raise Problem(f"Font not found: {name}")
    return _faces[name]


def font(name, size, root="."):
    key = (name, round(size, 2))
    if key not in _fonts:
        f = skia.Font(typeface(name, root), size)
        f.setSubpixel(True)
        f.setEdging(skia.Font.Edging.kAntiAlias)
        _fonts[key] = f
    return _fonts[key]


def letters(text, f, track=0.0):
    """Glyph positions with tracking. Returns [(char, x, advance)], width."""
    out, x = [], 0.0
    for i, ch in enumerate(text):
        whole = f.measureText(text[:i + 1])
        lead = f.measureText(text[:i])
        out.append((ch, lead + i * track, whole - lead))
        x = whole + i * track
    return out, x


def cased(text, case):
    return {"lower": text.lower(), "upper": text.upper()}.get(case, text)


class Picture:
    """An image or a video, by local time."""

    def __init__(self, src):
        self.src, self.cap, self.idx, self.last = src, None, -1, None
        img = cv2.imread(src, cv2.IMREAD_UNCHANGED)
        if img is not None:
            self.last = self.wrap(img)
        else:
            self.cap = cv2.VideoCapture(src)
            if not self.cap.isOpened():
                raise Problem(f"Cannot read {src}. Use JPG, PNG, WebP or MP4.")
            self.fps = self.cap.get(cv2.CAP_PROP_FPS) or 30

    @staticmethod
    def wrap(img):
        if img.dtype != np.uint8:
            img = (img / 257).astype(np.uint8)
        code = {2: cv2.COLOR_GRAY2RGBA, 3: cv2.COLOR_BGR2RGBA}.get(img.ndim if img.ndim == 2 else img.shape[2],
                                                                   cv2.COLOR_BGRA2RGBA)
        return skia.Image.fromarray(cv2.cvtColor(img, code), copy=True)

    def at(self, t):
        if self.cap is None:
            return self.last
        want = max(0, int(t * self.fps))
        if want < self.idx or want > self.idx + 60:
            self.cap.set(cv2.CAP_PROP_POS_FRAMES, want)
            self.idx = want - 1
        while self.idx < want:
            ok, img = self.cap.read()
            self.idx += 1
            if not ok:
                break
            self.last = self.wrap(img)
        return self.last


SAMPLE = skia.SamplingOptions(skia.CubicResampler.Mitchell())
SMOOTH = skia.SamplingOptions(skia.FilterMode.kLinear, skia.MipmapMode.kLinear)


def cover(c, img, box, zoom=1.0, x=0.5, y=0.4, p=None):
    """Fill a box with a picture, cropping what does not fit."""
    s = max(box.width() / img.width(), box.height() / img.height()) * zoom
    w, h = box.width() / s, box.height() / s
    src = rect((img.width() - w) * x, (img.height() - h) * y, w, h)
    c.drawImageRect(img, src, box, SMOOTH, p or skia.Paint(AntiAlias=True))


def clean_edge(rgba, matte):
    """For a speaker on a new background: the soft edge still holds the old room, seen as a dark or light rim.
    Take the edge colour from the solid part next to it, and draw the edge in a little."""
    m = matte.astype(np.float32) / 255
    a = np.clip((m - 0.22) / 0.66, 0, 1)
    a = a * a * (3 - 2 * a)
    out = rgba.copy()
    ys, xs = np.where((m > 0.02) & (m < 0.95))
    if len(ys):
        r = max(4, int(0.012 * rgba.shape[0])) * 2 + 1
        y0, y1, x0, x1 = max(0, ys.min() - r), ys.max() + r + 1, max(0, xs.min() - r), xs.max() + r + 1
        part, pm = rgba[y0:y1, x0:x1, :3].astype(np.float32), m[y0:y1, x0:x1]
        solid = (pm > 0.95).astype(np.float32)
        near = cv2.blur(cv2.blur(solid, (r, r)), (r, r))
        fill = cv2.blur(cv2.blur(part * solid[..., None], (r, r)), (r, r)) / np.maximum(near, 1e-3)[..., None]
        w = np.clip((0.95 - pm) / 0.6, 0, 1) * np.clip(near / 0.02, 0, 1)
        out[y0:y1, x0:x1, :3] = np.clip(part + (fill - part) * w[..., None], 0, 255)
    out[..., 3] = a * 255
    return out


def balanced(words, measure, limit, most):
    """Caption rows of about the same width: no row that is one lost word."""
    rows, cur = [], []
    for w in words:
        if cur and (measure(cur + [w]) > limit or len(cur) >= most):
            rows.append(cur)
            cur = []
        cur.append(w)
    rows.append(cur)
    if len(rows) != 2:
        return rows
    k = min(range(1, len(words)), key=lambda k: max(measure(words[:k]), measure(words[k:])))
    return [words[:k], words[k:]]


def even(phrase, most):
    """Split a long phrase into parts of about the same length, so no part is one lost word."""
    n = math.ceil(len(phrase) / most)
    cuts = [round(k * len(phrase) / n) for k in range(n + 1)]
    return [phrase[a:b] for a, b in zip(cuts, cuts[1:])]


class Scene:
    """Everything that can be worked out once: layout, camera, where text is readable behind the head."""

    def __init__(self, plan, scene, people, root):
        self.plan, self.s, self.root = plan, scene, str(root)
        self.W, self.H, self.fps, self.st = plan["W"], plan["H"], plan["fps"], plan["style"]
        self.u = min(self.W, self.H) / 1080
        self.tall = self.H > self.W
        self.dur = (scene["f1"] - scene["f0"]) / self.fps
        self.people, self.notes, self.marks = people, [], []
        self.pics, self.mods = {}, {}
        self.safe = self.safe_area()
        self.drop, self.shrink = 0.0, 1.0
        self.frame_camera()
        for n, e in enumerate(scene["elements"]):
            e["n"] = n
            getattr(self, "plan_" + e["type"], lambda e: None)(e)
        self.plan_captions()

    # ---------- geometry ----------

    def safe_area(self):
        """Clear of the buttons and captions Reels, Shorts and TikTok draw on top."""
        W, H = self.W, self.H
        full_screen = H / W > 1.6                       # 4:5 and square posts have nothing on top of them
        return (0.065 * W, 0.115 * H, 0.90 * W, 0.80 * H) if full_screen else (0.05 * W, 0.06 * H, 0.95 * W, 0.94 * H)

    def frame_camera(self):
        """Size the shot from the measured face, once per clip so the picture never wobbles."""
        p, tl, s = self.people, self.plan["tl"], self.s
        self.sw, self.sh = p["w"], p["h"]
        base = max(self.W / self.sw, self.H / self.sh)
        zoom = SIZES[s["camera"]["size"]]
        self.shots = {}
        for n in range(s["f0"], s["f1"]):
            self.shots.setdefault(tl.clip_at(n), []).append(tl.source(n))
        for order, (k, fr) in enumerate(self.shots.items()):
            faces = [p["rows"][str(f)] for f in fr if p["rows"].get(str(f))]
            f = np.append(np.median(np.array(faces), 0)[:5], np.percentile([r[5] for r in faces], 90)) if faces else np.array([0.42, 0.2, 0.16, 0.22, 0.15, 99])
            jump = 1.0 if order % 2 == 0 else 1.075      # a punch-in hides the jump where words were cut
            z = base * zoom * jump * self.shrink
            cx, cy = (f[0] + f[2] / 2) * self.sw, (f[1] + f[3] / 2) * self.sh
            ax = 0.5 + (0 if self.tall else 0) + s["camera"]["x"]
            ay = (0.40 if self.tall else 0.42) + s["camera"]["y"]
            tx = min(0, max(self.W - self.sw * z, ax * self.W - cx * z))
            ty = min(0, max(self.H - self.sh * z, ay * self.H - cy * z)) + self.drop * self.H
            if self.shrink < 1:                          # cut out and smaller: stand on the bottom edge, face where it was across
                tx, ty = ax * self.W - cx * z, max(ty, self.H - self.sh * z)
            self.shots[k] = {"z": z, "tx": tx, "ty": ty, "px": cx * z + tx, "py": cy * z + ty,
                             "face": (f[0] * self.sw * z + tx, f[1] * self.sh * z + ty, f[2] * self.sw * z, f[3] * self.sh * z),
                             "top": f[4] * self.sh * z + ty, "seen": bool(faces), "wall": f[5]}
        if s["speaker"] != "hidden" and not all(q["seen"] for q in self.shots.values()):
            self.notes = [q for q in self.notes if "NO FACE" not in q]
            self.notes.append("NO FACE FOUND in part of this scene, so the framing is a guess. Look at the stills; set camera x and y")
        first = next(iter(self.shots.values()))
        self.face, self.top, self.pivot = first["face"], first["top"], (first["px"], first["py"])
        self.box = self.window_box()
        if s["speaker"] == "card":
            fx, fy, fw, fh = first["face"]
            z = min(self.box.width() / fw * 0.42, self.box.height() / fh * 0.52)
            z = max(z, self.box.width() / (self.sw * first["z"]), self.box.height() / (self.sh * first["z"]))
            self.face = (self.box.centerX() - fw * z / 2, self.box.top() + self.box.height() * 0.46 - fh * z / 2, fw * z, fh * z)
            self.top = self.box.top()

    def window_box(self):
        W, H, side = self.W, self.H, self.s["window"]
        if self.tall:
            y = {"top": 0.125 * H, "bottom": 0.455 * H}.get(side, 0.455 * H)
            x, w, h = 0.075 * W, 0.79 * W, 0.335 * H
            if H / W <= 1.6:                             # a feed post: no buttons on top, so use the whole height
                x, y, w, h = 0.05 * W, 0.06 * H if side == "top" else 0.40 * H, 0.90 * W, 0.42 * H
            cap = self.s["captions"]
            if cap["show"] and side != "top":            # leave two lines for captions under the window
                h = min(h, self.safe[3] - y - 2.75 * 1.16 * cap["size"] * self.u)
            return rect(x, y, w, h)
        x = {"left": 0.05 * W, "right": 0.56 * W}.get(side, 0.56 * W)
        return rect(x, 0.12 * H, 0.39 * W, 0.76 * H)

    def camera(self, t):
        """How far the push has gone. The background moves less than the speaker, which is what reads as depth."""
        cam = self.s["camera"]
        e = settle(t / max(self.dur, 1.2))
        a = cam["amount"]
        g = {"push": a * e, "pull": a * (1 - e)}.get(cam["move"], 0.0 if cam["move"] == "hold" else a)
        dx = {"drift-left": -1, "drift-right": 1}.get(cam["move"], 0) * (e - 0.5) * a * self.W * 0.6
        return g, dx

    def behind(self, t):
        """How a title behind the head moves: between the room and the speaker."""
        g, dx = self.camera(t)
        z = 1 + g * (1 + self.st["depth"] * 0.5)
        m = skia.Matrix()
        m.setTranslate(self.pivot[0] + dx, self.pivot[1])
        m.preScale(z, z)
        m.preTranslate(-self.pivot[0], -self.pivot[1])
        return m

    def matrix(self, n, layer):
        """layer 0 = the room, 1 = the speaker."""
        t = n / self.fps
        shot = self.shots[self.plan["tl"].clip_at(min(self.s["f0"] + max(0, n), self.s["f1"] - 1))]
        g, dx = self.camera(t)
        depth = 1 + self.st["depth"] * layer
        z = 1 + g * depth
        m = skia.Matrix()
        m.setTranslate(dx * depth, 0)
        m.preTranslate(shot["px"], shot["py"])
        m.preScale(z, z)
        m.preTranslate(-shot["px"], -shot["py"])
        m.preTranslate(shot["tx"], shot["ty"])
        m.preScale(shot["z"], shot["z"])
        return m

    # ---------- layout ----------

    def chin(self):
        return self.face[1] + self.face[3] * 1.08

    def rooms(self):
        """Framings to try for something behind the head: as shot, then lower with the plain wall above extended."""
        yield
        cutout, steps = self.s["speaker"] == "cutout", [(d, 1.0) for d in (0.04, 0.08, 0.12, 0.16, 0.20, 0.24)]
        if cutout:                                       # nothing behind to line up with, so the speaker can also stand further back
            steps = [(0, 0.93), (0, 0.86), (0.04, 0.86), (0, 0.79), (0.04, 0.79), (0.08, 0.79), (0.12, 0.79), (0.12, 1.0), (0.20, 1.0)]
        if self.drop == 0 and self.shrink == 1 and (cutout or all(q["wall"] < 9 for q in self.shots.values())):
            for self.drop, self.shrink in steps:
                self.__dict__.pop("_cover", None)
                self.frame_camera()
                cap = self.s["captions"]
                if cap["show"] and self.chin() + 1.25 * cap["size"] * self.u > self.safe[3]:
                    continue                             # no room left for the captions under the chin
                yield
            self.drop, self.shrink = 0.0, 1.0
            self.__dict__.pop("_cover", None)
            self.frame_camera()

    def hidden(self, box):
        """Share of a box behind the head that the speaker covers while the element is up. People sway, and the camera
        moves them more than the title, so this takes the worse moments, not the average."""
        if self.people["cover"] is None:
            return 0.0
        if not hasattr(self, "_cover"):
            seen = []
            f0 = self.s["f0"]
            a = min(self.s["f1"] - 1, f0 + max(0, round(self.during[0] * self.fps)))
            b = max(a + 1, min(self.s["f1"], f0 + round(self.during[1] * self.fps)))
            for n in sorted({a + round(k * (b - 1 - a) / 9) for k in range(10)}):
                m = self.people["cover"](self.plan["tl"].source(n))
                if m is None:
                    continue
                back = skia.Matrix()
                if not self.behind(n / self.fps - f0 / self.fps).invert(back):
                    continue
                q = skia.Matrix.Concat(back, self.matrix(n - f0, 1))
                k0 = self.sw / m.shape[1]
                M = np.array([[q.getScaleX() * k0, 0, q.getTranslateX()], [0, q.getScaleY() * k0, q.getTranslateY()]], np.float64) / 4
                seen.append(cv2.warpAffine(m, M, (self.W // 4, self.H // 4), flags=cv2.INTER_AREA))
            self._cover = np.percentile(np.array(seen), 80, axis=0).astype(np.float32) / 255 if seen else None
        if self._cover is None:
            return 0.0
        x0, y0, x1, y1 = [int(v / 4) for v in box]
        part = self._cover[max(0, y0):max(y0 + 1, y1), max(0, x0):max(x0 + 1, x1)]
        return float(part.mean()) if part.size else 0.0

    def plan_title(self, e):
        self.during = (e["on"], e["end"])
        self.__dict__.pop("_cover", None)
        W, H, u = self.W, self.H, self.u
        x0, y0, x1, y1 = self.safe
        place = e.get("place", "behind" if self.s["speaker"] in ("full", "cutout") else "top")
        side = place in ("left", "right")
        maxw = (0.40 * W if side else (x1 - x0)) * e.get("width", 1)
        rows = []
        limit = e.get("size", self.st["title_max"]) * u
        for ln in e["lines"]:
            role = ln.get("role") or e.get("role") or self.st["title_role"]
            if role not in self.st["fonts"]:
                raise Problem(f'Scene {self.s["id"]}: font role "{role}" is not in style.fonts.')
            name = self.st["fonts"][role]
            for w in ln["words"]:
                w["show"] = cased(w["text"], ln.get("case") or e.get("case") or self.st["title_case"])
            text = " ".join(w["show"] for w in ln["words"])
            track = ln.get("tracking", {"display": -0.035, "condensed": -0.005}.get(role, -0.015))
            f = font(name, 100, self.root)
            width = letters(text, f, track * 100)[1] + (28 if ln.get("plate") else 0)
            rows.append([ln, name, track, maxw / width * 100, text])
        fit = min(min(r[3] for r in rows), limit)
        for r in rows:
            want = r[3] if (r[0].get("fill") or e.get("fill")) else min(r[3], fit * r[0].get("scale", 1))
            r[3] = min(want, limit * 1.3)
        full = [r[3] for r in rows]

        def fitted(k):
            """Sizes, heights and gaps with all type scaled by k."""
            heights, lead = [], []
            for r, size in zip(rows, full):
                r[3] = size * k
                cap = font(r[1], r[3], self.root).getMetrics().fCapHeight or r[3] * 0.7
                heights.append((cap, cap * (1.42 if r[0].get("plate") else 1.0)))
                drop = 0.10 if re.search(r"[gjpqy,]", r[4]) and not r[0].get("plate") else 0
                lead.append(r[3] * (0.10 + drop))
            return heights, lead, sum(h for _, h in heights) + sum(lead[:-1])
        heights, lead, total = fitted(1)

        def lay(top):
            out, y = [], top
            for (ln, name, track, size, text), (cap, h), gp in zip(rows, heights, lead):
                f = font(name, size, self.root)
                pos, width = letters(text, f, track * size)
                x = {"left": x0, "right": x1 - width}.get(e.get("align") or (place if side else None), (W - width) / 2)
                i = 0
                base = y + (h + cap) / 2
                for w in ln["words"]:
                    n = len(w["show"])
                    part = pos[i:i + n]
                    a, b = x + part[0][1], x + part[-1][1] + part[-1][2]
                    out.append({"w": w, "ln": ln, "f": f, "size": size, "cap": cap, "x": x, "base": base,
                                "glyphs": part, "box": (a, base - cap, b, base), "row": (x, y, width, h)})
                    i += n + 1
                y += h + gp
            return out

        def worst(units):
            """The most-covered word; 1.0 when any single letter would be lost."""
            top = 0.0
            for q in units:
                for _, gx, adv in q["glyphs"]:
                    if self.hidden((q["x"] + gx, q["box"][1], q["x"] + gx + max(adv, 8), q["box"][3])) > 0.58:
                        return 1.0
                top = max(top, self.hidden(q["box"]))
            return top

        fx, fy, fw, fh = self.face
        chin = fy + fh
        if place == "behind" and (self.s["speaker"] not in ("full", "cutout") or self.people["cover"] is None):
            self.notes.append(f"title goes above instead of behind: "
                              + ("no cut-out here" if self.people["cover"] is None else "the speaker is not full frame"))
            place = "above"
        spots = {"behind": None, "above": max(y0, self.top - total - 0.03 * H), "top": y0 + 0.02 * H,
                 "below": min(max(chin + 0.05 * H, 0.60 * H), y1 - total), "bottom": y1 - total,
                 "center": (H - total) / 2, "left": max(y0, fy + fh / 2 - total / 2), "right": max(y0, fy + fh / 2 - total / 2)}
        if place not in spots:
            raise Problem(f'Scene {self.s["id"]}: a title cannot use place "{place}".')
        if place == "behind":
            # As low as it can go (so the head really overlaps it) while every word stays readable.
            best = None
            for k in (1, 0.88, 0.76):                         # smaller type before giving the effect up
                heights, lead, total = fitted(k)
                for _ in self.rooms():
                    chin = self.face[1] + self.face[3]
                    for top in np.linspace(y0, max(y0 + 1, min(chin, y1 - total)), 28):
                        h = worst(lay(float(top)))
                        if h <= 0.30 and (best is None or h > best[0] + 0.01):
                            best = (h, float(top))
                    if best:
                        break
                if best:
                    break
            else:
                heights, lead, total = fitted(1)
            if best is None:
                self.notes.append("title moved below the face: behind the head a word would be unreadable "
                                  "(use a wider shot, camera y, or shorter words)")
                place = "below"
            else:
                spots["behind"] = best[1]
        e["place"], e["units"] = place, lay(spots[place])
        e["bottom"] = e["units"][-1]["row"][1] + e["units"][-1]["row"][3]
        e["cover"] = round(worst(e["units"]), 3) if place == "behind" else 0
        for q in e["units"]:
            ink = q["ln"].get("color") or (self.st["plate_ink"] if q["ln"].get("plate") else
                                           self.st["ink"] if self.s["speaker"] == "full" and not self.s["background"] else
                                           self.back_ink())
            q["ink"] = self.st.get(ink, ink) if isinstance(ink, str) else ink
            self.mark(q["w"]["show"], q["w"]["on"], q["box"], q["ink"], "title" if place != "behind" else "behind",
                      e["end"], q["w"]["said"], q["cap"])

    def back_ink(self):
        """Dark on light paper, light on anything dark."""
        bg = self.s["background"] or {}
        c = bg.get("color") or (bg.get("gradient") or [None])[0]
        if not c:
            return self.st["ink"]
        return self.st["paper_ink"] if rgb(self.st.get(c, c)) @ [0.299, 0.587, 0.114] > 140 else self.st["ink"]

    def mark(self, text, on, box, ink, kind, end, said=True, height=0):
        self.marks.append({"scene": self.s["id"], "text": text, "at": round(self.s["f0"] / self.fps + on, 4),
                           "until": round(self.s["f0"] / self.fps + min(end, self.dur), 4),
                           "box": [round(float(v), 1) for v in box], "ink": ink, "kind": kind, "said": said,
                           "height": round(float(height), 1)})

    def plan_list(self, e):
        W, H, u = self.W, self.H, self.u
        x0, y0, x1, y1 = self.safe
        place = e.get("place") or ({"bottom": "top", "top": "bottom", "left": "right", "right": "left"}[self.s["window"]]
                                   if self.s["speaker"] == "card" else "center")
        n = len(e["items"])
        if self.tall:
            box = {"top": (x0, y0 + 0.01 * H, x1, self.box.top() - 0.02 * H if self.s["speaker"] == "card" and self.s["window"] == "bottom" else 0.435 * H), "bottom": (x0, 0.49 * H, x1, y1)}.get(place, (x0, 0.2 * H, x1, 0.8 * H))
        else:
            box = {"left": (x0, 0.14 * H, 0.49 * W, 0.86 * H), "right": (0.51 * W, 0.14 * H, x1, 0.86 * H)}.get(place, (0.18 * W, 0.12 * H, 0.82 * W, 0.88 * H))
        used = max((q["bottom"] for q in self.s["elements"] if q.get("units")), default=0)
        if used and box[1] < used + 24 * u < box[3]:
            box = (box[0], used + 40 * u, box[2], box[3])
        name = self.st["fonts"]["display"]
        size = min((box[3] - box[1]) / n * 0.62, e.get("size", 104) * u)
        wide = max(letters(cased(i["text"], e.get("case")), font(name, 100, self.root), -2.5)[1] for i in e["items"])
        size = min(size, (box[2] - box[0] - 1.35 * size) / wide * 100)
        step = min((box[3] - box[1]) / n, size * 1.6)
        e.update(place=place, size_px=size, step=step, x=box[0], y=box[1] + (box[3] - box[1] - step * n) / 2, font=name)
        for k, it in enumerate(e["items"]):
            f = font(name, size, self.root)
            it["show"] = cased(it["text"], e.get("case"))
            it["pos"], w = letters(it["show"], f, -0.025 * size)
            base = e["y"] + step * (k + 0.5) + f.getMetrics().fCapHeight / 2
            it["base"], it["tx"] = base, e["x"] + 1.35 * size
            it["w"] = w
            self.mark(it["show"], it["on"], (it["tx"], base - f.getMetrics().fCapHeight, it["tx"] + w, base),
                      self.back_ink(), "list", e["end"], True, f.getMetrics().fCapHeight)

    def plan_counter(self, e):
        self.during = (e["on"], e["end"])
        self.__dict__.pop("_cover", None)
        role = e.get("role") or self.st["title_role"]
        text = f'{e.get("prefix", "")}{self.number(e, e["to"])}{e.get("suffix", "")}'
        x0, y0, x1, y1 = self.safe
        name = self.st["fonts"][role]
        f = font(name, 100, self.root)
        side = e.get("place") in ("left", "right")
        room = 0.40 * self.W if side else x1 - x0
        size = min(e.get("size", 420) * self.u, room / letters(text, f, -3)[1] * 100)
        cap = font(name, size, self.root).getMetrics().fCapHeight
        place = e.get("place", "behind")
        if place == "behind" and (self.people["cover"] is None or self.s["speaker"] not in ("full", "cutout")):
            place = "above"
        w = letters(text, font(name, size, self.root), -0.03 * size)[1]
        x = {"left": x0, "right": x1 - w}.get(e.get("place"), (self.W - w) / 2)
        tops = {"above": max(y0, self.top - cap - 0.03 * self.H), "top": y0, "below": min(0.62 * self.H, y1 - cap),
                "bottom": y1 - cap, "center": (self.H - cap) / 2}
        if place == "behind":
            good = []
            for _ in self.rooms():
                cand = [(self.hidden((x, t, x + w, t + cap)), t) for t in np.linspace(y0, self.face[1] + self.face[3], 24)]
                good = [c for c in cand if c[0] <= 0.30]
                if good:
                    break
            place, top = ("behind", max(good)[1]) if good else ("below", tops["below"])
        else:
            top = tops.get(place, tops["center"])
        e.update(place=place, size_px=size, fname=name, x=x, base=top + cap, cap=cap, w=w)
        if place != "behind":
            e["box"] = rect(x, top, w, cap * 1.12)
        self.mark(text, e["on"], (x, top, x + w, top + cap), self.st["ink"], "number", e["end"], True, cap)

    @staticmethod
    def number(e, v):
        return f"{v:,.0f}" if e.get("group") else f"{v:.{e.get('decimals', 0)}f}"

    def plan_card(self, e):
        W, H = self.W, self.H
        x0, y0, x1, y1 = self.safe
        place = e.get("place", "bottom" if self.tall else "right")
        img = self.pic(e["src"]).at(0)
        ar = e.get("ratio") or min(1.9, max(0.66, img.width() / img.height()))
        k = e.get("scale", 1)
        if self.tall:
            w = (0.46 if place in ("left", "right") else 0.74) * W * k
            room = 0.36 * H * k
            if place == "bottom" and self.s["speaker"] in ("full", "cutout"):      # under the chin, not on it
                room = min(room, max(0.20 * H, y1 - (self.face[1] + self.face[3] * 1.10)))
            if w / ar > room:
                w = room * ar
        else:
            w = 0.36 * W * k
            if w / ar > 0.74 * H:
                w = 0.74 * H * ar
        h = w / ar
        fx, fy, fw, fh = self.face
        cy = min(max(fy + fh / 2, y0 + h / 2), y1 - h / 2)
        pos = {"left": (x0, cy - h / 2), "right": (x1 - w, cy - h / 2), "bottom": ((x0 + x1 - w) / 2, y1 - h),
               "top": ((x0 + x1 - w) / 2, y0), "center": ((W - w) / 2, (H - h) / 2)}
        if place not in pos:
            raise Problem(f'Scene {self.s["id"]}: a card cannot use place "{place}".')
        e.update(place=place, box=rect(*pos[place], w, h))
        self.mark("[" + Path(e["src"]).name + "]", e["on"], (*pos[place], pos[place][0] + w, pos[place][1] + h), None,
                  "picture", e["end"])

    def plan_media(self, e):
        self.pic(e["src"])
        self.mark("[" + Path(e["src"]).name + "]", e["on"], (0, 0, self.W, self.H), None, "picture", e["end"])

    def plan_typed(self, e):
        x0, y0, x1, y1 = self.safe
        place = e.get("place", "center")
        w = min(0.40 * self.W if place in ("left", "right") else x1 - x0, 900 * self.u)
        h = 250 * self.u
        x = {"left": x0, "right": x1 - w}.get(place, (self.W - w) / 2)
        y = {"top": y0 + 40 * self.u, "bottom": y1 - h, "center": (self.H - h) / 2}.get(place, (self.H - h) / 2)
        e["box"] = rect(x, y, w, h)
        self.mark(e["text"], e["on"], (x, y, x + w, y + h), None, "typed", e["end"])

    def plan_captions(self):
        """Phrases of a few words that build as they are said, beside or under the face."""
        cap, s, u = self.s["captions"], self.s, self.u
        self.phrases = []
        if not cap["show"]:
            return
        t0 = s["f0"] / self.fps
        shown = {w["k"] for e in s["elements"] if e.get("lines") for ln in e["lines"] for w in ln["words"] if w["k"] is not None}
        words = self.plan["tl"].words[s["k0"]:s["k1"]]
        for e in s["elements"]:                            # the counter shows its number, so the caption need not
            if e["type"] == "counter" and e.get("k") is not None:
                on = [norm(x) for x in f'{e.get("prefix", "")}{self.number(e, e["to"])}{e.get("suffix", "")}'.split()]
                near = range(max(s["k0"], e["k"] - 4), min(s["k1"], e["k"] + 5))
                shown |= {k for k in near if norm(words[k - s["k0"]]["text"]) in on}
        phrase, prev = [], None
        for k, w in enumerate(words, s["k0"]):
            brk = prev and (re.search(r"[.!?,;:]$", prev["text"]) or w["t0"] - prev["t1"] > 0.35)
            if brk and phrase:
                self.phrases.append(phrase)
                phrase = []
            if k not in shown:
                phrase.append({"text": cased(w["text"], cap["case"]), "on": w["t0"] - t0, "off": w["t1"] - t0})
            elif phrase:                                   # the title says this word: the caption steps aside
                self.phrases.append(phrase)
                phrase = []
            prev = w
        if phrase:
            self.phrases.append(phrase)
        self.phrases = [part for ph in self.phrases for part in even(ph, cap.get("words", 6))]
        out, todo = [], list(self.phrases)
        f = font(self.st["fonts"]["body"], cap["size"] * u, self.root)
        x0, y0, x1, y1 = self.safe
        fx, fy, fw, fh = self.face
        place = cap["place"]
        lh = cap["size"] * u * 1.16
        left, right = 0.13 * self.W, 0.87 * self.W          # captions are centred between these
        beside = self.s["speaker"] == "card" and not self.tall
        if beside:
            left, right = (x0, self.box.left() - 0.03 * self.W) if self.s["window"] == "right" else (self.box.right() + 0.03 * self.W, x1)
        while todo:
            ph = todo.pop(0)
            end = todo[0][0]["on"] - LEAD if todo else self.dur
            later = [w["t0"] - t0 for w in words if w["t0"] - t0 > ph[-1]["on"] + 0.01]
            end = min([end, ph[-1]["off"] + 0.7] + [x - LEAD for x in later[:1]])
            if len(ph) <= 2 and len(self.phrases) + len(shown) > 1 and all(len(norm(w["text"])) <= 3 for w in ph):
                continue                                    # scraps such as "is a" around a title
            side = place in ("left", "right")
            limit = 0.30 * self.W if side else right - left
            rows = balanced(ph, lambda ws: f.measureText(" ".join(q["text"] for q in ws)), limit, 2 if side else 4)
            if side:
                y = fy + fh * 0.45
            elif place == "bottom":
                y = y1 - lh * len(rows)
            else:
                y = min(max(fy + fh * 1.22, 0.60 * self.H), y1 - lh * 3)
            if self.s["speaker"] == "card":
                y = y1 - lh * max(2, len(rows)) if beside else min(self.box.bottom() + 0.55 * lh, y1 - lh * len(rows))
            if not side:
                wide = max(f.measureText(" ".join(q["text"] for q in r)) for r in rows)
                y = self.clear_of(y, lh * len(rows), ph[0]["on"], end, ((left + right - wide) / 2, (left + right + wide) / 2))
                if y is None and len(rows) > 1:             # two lines do not fit: say it in two shorter ones
                    half = math.ceil(len(ph) / 2)
                    todo[:0] = [ph[:half], ph[half:]]
                    continue
                if y is None:
                    self.notes.append("no room for the caption \"" + " ".join(w["text"] for w in ph) + "\": move or shorten what is under the face")
                    continue
            for r in rows:
                width = f.measureText(" ".join(q["text"] for q in r))
                x = {"left": x0, "right": x1 - width}.get(place, (left + right - width) / 2)
                cap_h = f.getMetrics().fCapHeight
                for w in r:
                    ww = f.measureText(w["text"])
                    w.update(x=x, y=y + lh * 0.78, w=ww)
                    self.mark(w["text"], w["on"], (x, w["y"] - cap_h, x + ww, w["y"]), self.caption_ink(), "caption", end, True, cap_h)
                    x += ww + f.measureText(" ")
                y += lh
            out.append({"words": ph, "end": end, "rows": rows, "lh": lh})
        self.phrases, self.cap_font = out, f

    def clear_of(self, y, h, a, b, across):
        """A free height for a caption: as planned, else under or over what is in the way, never on the face."""
        x0, y0, x1, y1 = self.safe
        gap, busy = 0.018 * self.H, []

        def block(left, top, right, bottom):
            if left < across[1] and right > across[0]:
                busy.append((top, bottom))
        for e in self.s["elements"]:
            if min(b, e["end"]) - max(a, e["on"] - (0.9 if e["type"] == "counter" else LEAD)) <= 0 or e.get("place") == "behind":
                continue
            if e.get("units"):
                block(min(q["row"][0] for q in e["units"]), e["units"][0]["row"][1],
                      max(q["row"][0] + q["row"][2] for q in e["units"]), e["bottom"])
            elif e["type"] == "media" or "shrink" in e and a < e["shrink"]:
                continue
            elif e.get("box"):
                block(e["box"].left(), e["box"].top(), e["box"].right(), e["box"].bottom())
            elif e["type"] == "list":
                block(x0, e["y"], x1, e["y"] + e["step"] * len(e["items"]))
        if self.s["speaker"] == "card":
            block(self.box.left(), self.box.top(), self.box.right(), self.box.bottom())
        chin = self.chin() if self.s["speaker"] in ("full", "cutout") else y0
        for top in [y] + [q + gap for _, q in busy] + [chin] + [p - gap - h for p, _ in busy] + [y1 - h]:      # after a title, so it reads on
            if top >= chin and top + h <= y1 + 1 and all(top + h <= p - gap * 0.6 or top >= q + gap * 0.6 for p, q in busy):
                return top
        return None

    def caption_ink(self):
        cap = self.s["captions"]
        if cap.get("plate"):
            return self.st["plate_ink"]
        on_person = self.s["speaker"] == "cutout" or self.s["speaker"] == "full" and not self.s["background"]
        return self.st["ink"] if on_person else self.back_ink()

    def pic(self, src):
        if src not in self.pics:
            self.pics[src] = Picture(src)
        return self.pics[src]

    # ---------- drawing ----------

    def gone(self, e, t):
        """0 while here, 1 when it has left."""
        if e.get("hold") or t < e["end"] - 0.16:
            return 0.0
        return leave((t - e["end"] + 0.16) / 0.16)

    def draw_title(self, c, e, t):
        out = self.gone(e, t)
        if out >= 1:
            return
        size0 = e["units"][0]["size"]
        c.save()
        if e["place"] == "behind":                        # sits between the room and the speaker, and moves like it
            c.concat(self.behind(t))
        if out:
            c.translate(0, -out * size0 * 0.3)
        done = set()
        for q in e["units"]:
            ln, w = q["ln"], q["w"]
            t0 = w["on"] - LEAD
            if ln.get("plate") and id(ln) not in done:
                done.add(id(ln))
                x, y, width, h = q["row"]
                pad = q["size"] * 0.14
                far = [v["box"][2] - x for v in e["units"] if v["ln"] is ln]       # the plate opens word by word
                p = sum((b - a) / far[-1] * span(t, v["on"] - LEAD - 0.03, 0.22) for a, b, v in zip([0] + far, far, ln["words"]))
                if p > 1e-3:
                    col = self.st["plate"] if ln["plate"] is True else self.st.get(ln["plate"], ln["plate"])
                    c.drawRect(rect(x - pad, y, (width + 2 * pad) * p, h), paint(col, 1 - out))
            if t < t0 - 0.025:
                continue
            c.save()
            enter = ln.get("enter") or e.get("enter") or self.st["enter"]
            if enter == "letters":
                a, b = q["box"][0], q["box"][2]
                c.clipRect(rect(a - q["size"] * 0.2, q["base"] - q["size"] * 1.02, b - a + q["size"] * 0.4, q["size"] * 1.32),
                           skia.ClipOp.kIntersect, True)
            n = len(q["glyphs"])
            for i, (ch, gx, adv) in enumerate(q["glyphs"]):
                stagger = min(0.014, 0.07 / max(n, 1)) * i if enter == "letters" else 0
                p = span(t, t0 - 0.025 + stagger, ENTER)
                if p <= 0:
                    continue
                x, y, k = q["x"] + gx, q["base"], 1.0
                alpha = min(1.0, p * 2.2) * (1 - out)
                if enter == "letters":
                    y += (1 - p) * q["size"] * 0.95
                elif enter == "slam":
                    k = 1 + (1 - p) * 0.55
                elif enter == "slide":
                    x -= (1 - p) * q["size"] * 1.4
                pt = paint(q["ink"], alpha)
                if k != 1.0:
                    mx, my = (q["box"][0] + q["box"][2]) / 2, q["base"] - q["cap"] / 2
                    c.save()
                    c.translate(mx, my)
                    c.scale(k, k)
                    c.translate(-mx, -my)
                    c.drawString(ch, x, y, q["f"], pt)
                    c.restore()
                else:
                    c.drawString(ch, x, y, q["f"], pt)
            c.restore()
            if ln.get("mark") == "underline" and w is ln["words"][-1]:
                self.underline(c, q, span(t, w["on"] + 0.10, 0.34, glide), 1 - out)
        c.restore()

    def underline(self, c, q, p, a):
        if p <= 0:
            return
        x, _, w, _ = q["row"]
        y, s = q["base"] + q["size"] * 0.13, q["size"]
        path = skia.Path()
        path.moveTo(x, y + s * 0.02)
        path.cubicTo(x + w * 0.3, y - s * 0.035, x + w * 0.65, y - s * 0.03, x + w, y + s * 0.01)
        cut = skia.PathMeasure(path, False)
        seg = skia.Path()
        cut.getSegment(0, cut.getLength() * p, seg, True)
        c.drawPath(seg, paint(self.st["accent"], a, Style=skia.Paint.kStroke_Style, StrokeWidth=s * 0.055,
                              StrokeCap=skia.Paint.kRound_Cap))

    def draw_list(self, c, e, t):
        out = self.gone(e, t)
        f = font(e["font"], e["size_px"], self.root)
        num = font(self.st["fonts"]["serif"], e["size_px"] * 1.02, self.root)
        now = max([k for k, it in enumerate(e["items"]) if t >= it["on"] - LEAD], default=-1)
        for k, it in enumerate(e["items"]):
            p = span(t, it["on"] - LEAD, ENTER)
            if p <= 0:
                continue
            nxt = e["items"][k + 1]["on"] if k + 1 < len(e["items"]) else None
            dim = 1 - 0.62 * (span(t, nxt - LEAD, 0.25) if nxt is not None else 0)
            a = min(1, p * 2.4) * dim * (1 - out)
            y = it["base"] + (1 - p) * e["size_px"] * 0.8 - out * e["size_px"] * 0.3
            c.drawString(str(k + 1), e["x"], y, num, paint(self.st["accent"] if k == now else self.back_ink(), a))
            for ch, gx, _ in it["pos"]:
                c.drawString(ch, it["tx"] + gx, y, f, paint(self.back_ink(), a))
            c.drawRect(rect(e["x"], it["base"] + e["step"] * 0.31, (it["tx"] + it["w"] - e["x"]) * p, max(1.5, 2 * self.u)),
                       paint(self.back_ink(), 0.22 * (1 - out)))

    def draw_counter(self, c, e, t):
        """Digits roll like an odometer and stop on the word."""
        a0 = e.get("begin", max(0.0, e["on"] - 0.9)) - LEAD
        if t < a0:
            return
        out = self.gone(e, t)
        p = glide((t - a0) / max(0.2, e["on"] - a0))
        v = e["from"] + (e["to"] - e["from"]) * p
        f = font(e["fname"], e["size_px"], self.root)
        target = f'{e.get("prefix", "")}{self.number(e, e["to"])}{e.get("suffix", "")}'
        text = target if p >= 1 else f'{e.get("prefix", "")}{self.number(e, v)}{e.get("suffix", "")}'
        pos, w = letters(text, f, -0.03 * e["size_px"])
        x = e["x"] + e["w"] - w                     # grows to the left, so what follows the number stands still
        a = min(1, (t - a0) / 0.12) * (1 - out)
        c.save()
        if e["place"] == "behind":
            c.concat(self.behind(t))
        exact = v * 10 ** e.get("decimals", 0)
        off = exact - round(exact)                  # how far the last digit is from resting, so it always stops level
        for i, (ch, gx, _) in enumerate(pos):
            dy = 0
            if i == len(pos) - 1 - len(e.get("suffix", "")) and ch.isdigit() and p < 1:
                dy = -off * e["cap"] * 0.35
            c.drawString(ch, x + gx, e["base"] + dy, f, paint(self.st["ink"], a))
        c.restore()

    def draw_card(self, c, e, t):
        t0 = e["on"] - LEAD
        if t < t0:
            return
        out, b, r = self.gone(e, t), e["box"], self.st["radius"] * self.u
        img = self.pic(e["src"]).at(t - t0)
        push = 1.0 + 0.07 * settle((t - t0) / max(1.5, e["end"] - t0))
        if "shrink" in e:                                 # opens full screen, then steps aside for the speaker
            q = span(t, e["shrink"] - LEAD, 0.55, glide)
            p = span(t, t0, 0.34)
            full = rect(0, 0, self.W, self.H)
            box = rect(*(full_v + (v - full_v) * q for full_v, v in
                         ((full.left(), b.left()), (full.top(), b.top()), (full.width(), b.width()), (full.height(), b.height()))))
            c.save()
            if p < 1:
                c.clipRect(rect(0, self.H * (1 - p), self.W, self.H * p), skia.ClipOp.kIntersect, True)
            self.framed(c, img, box, r * q, push, 1 - out, q)
            c.restore()
            return
        p = snap((t - t0) / 0.5) if e.get("enter", "fly") == "fly" else span(t, t0, ENTER)
        alpha = min(1, (t - t0) / 0.10) * (1 - out)
        tilt = e.get("tilt", 7 if e["place"] != "right" else -7)
        drift = settle((t - t0) / max(1.5, e["end"] - t0))
        ang = tilt * (1 - 0.45 * drift) + (1 - p) * 28 * (1 if tilt >= 0 else -1)
        c.save()
        c.translate(b.centerX() + (1 - p) * self.W * 0.10 * (1 if tilt < 0 else -1), b.centerY() + (1 - p) * self.H * 0.05)
        c.concat(self.turn(ang, self.W * 1.6))
        k = 0.72 + 0.28 * p
        c.scale(k, k)
        c.translate(-b.centerX(), -b.centerY())
        self.framed(c, img, b, r, push, alpha, 1)
        c.restore()

    @staticmethod
    def turn(deg, dist):
        """Rotate around the vertical axis, seen from `dist` pixels away."""
        a = math.radians(deg)
        return skia.Matrix.MakeAll(math.cos(a), 0, 0, 0, 1, 0, math.sin(a) / dist, 0, 1)

    def framed(self, c, img, box, r, zoom, alpha, shadow):
        if shadow > 0.02:
            p = paint("#000000", 0.30 * alpha * shadow)
            p.setMaskFilter(skia.MaskFilter.MakeBlur(skia.kNormal_BlurStyle, 26 * self.u))
            c.drawRoundRect(box.makeOffset(0, 16 * self.u), r, r, p)
        c.save()
        c.clipRRect(skia.RRect.MakeRectXY(box, r, r), skia.ClipOp.kIntersect, True)
        p = skia.Paint(AntiAlias=True)
        p.setAlphaf(alpha)
        cover(c, img, box, zoom, 0.5, 0.35, p)
        c.restore()

    def draw_media(self, c, e, t):
        t0 = e["on"] - LEAD
        if t < t0 or t >= e["end"]:
            return
        push = 1.02 + 0.09 * settle((t - t0) / max(1.5, e["end"] - t0))
        cover(c, self.pic(e["src"]).at(t - t0), rect(0, 0, self.W, self.H), push, e.get("x", 0.5), e.get("y", 0.4))

    def draw_typed(self, c, e, t):
        t0, u, b = e["on"] - LEAD, self.u, e["box"]
        if t < t0 - 0.25:
            return
        out, p = self.gone(e, t), span(t, t0 - 0.25, 0.35)
        stop = e.get("send", min(e["on"] + 0.045 * len(e["text"]), e["end"] - 0.4))
        n = int(round(len(e["text"]) * min(1, max(0, (t - t0) / max(0.15, stop - t0 - 0.1)))))
        c.save()
        c.translate(0, (1 - p) * 60 * u - out * 40 * u)
        a = min(1, p * 2) * (1 - out)
        sh = paint("#000000", 0.22 * a)
        sh.setMaskFilter(skia.MaskFilter.MakeBlur(skia.kNormal_BlurStyle, 30 * u))
        c.drawRoundRect(b.makeOffset(0, 18 * u), 34 * u, 34 * u, sh)
        c.drawRoundRect(b, 34 * u, 34 * u, paint("#FFFFFF", a))
        f = font(self.st["fonts"]["body"], min(58 * u, (b.width() - 100 * u) / max(1, font(self.st["fonts"]["body"], 100, self.root).measureText(e["text"])) * 100), self.root)
        x, y = b.left() + 46 * u, b.top() + 92 * u
        c.drawString(e["text"][:n], x, y, f, paint("#141414", a))
        if int(t * 2.4) % 2 == 0 or n < len(e["text"]):
            c.drawRect(rect(x + f.measureText(e["text"][:n]) + 5 * u, y - 46 * u, 4 * u, 58 * u), paint(self.st["accent"], a))
        k = 1 - 0.14 * math.sin(math.pi * min(1, max(0, (t - stop + 0.05) / 0.22)))
        bx, by, r = b.right() - 66 * u, b.bottom() - 62 * u, 36 * u * k
        c.drawCircle(bx, by, r, paint(self.st["accent"], a))
        arrow = paint("#FFFFFF", a, Style=skia.Paint.kStroke_Style, StrokeWidth=6 * u, StrokeCap=skia.Paint.kRound_Cap,
                      StrokeJoin=skia.Paint.kRound_Join)
        q = skia.Path()
        q.moveTo(bx, by + 15 * u)
        q.lineTo(bx, by - 15 * u)
        q.moveTo(bx - 13 * u, by - 3 * u)
        q.lineTo(bx, by - 16 * u)
        q.lineTo(bx + 13 * u, by - 3 * u)
        c.drawPath(q, arrow)
        c.restore()

    def draw_custom(self, c, e, t):
        """Your own drawing code: draw(canvas, t, ctx). t is seconds since the word."""
        if t < e["on"] - LEAD or t >= e["end"]:
            return
        if e["file"] not in self.mods:
            sp = importlib.util.spec_from_file_location("wl_" + Path(e["file"]).stem, e["file"])
            mod = importlib.util.module_from_spec(sp)
            sp.loader.exec_module(mod)
            self.mods[e["file"]] = mod
        t0 = self.s["f0"] / self.fps
        tl = self.plan["tl"]
        ctx = {"W": self.W, "H": self.H, "u": self.u, "style": self.st, "face": self.face, "safe": self.safe,
               "options": e.get("options", {}), "life": e["end"] - e["on"], "land": land, "glide": glide, "snap": snap,
               "leave": leave, "paint": paint, "rect": rect, "cover": cover,
               "font": lambda role, size: font(self.st["fonts"].get(role, role), size, self.root),
               "picture": lambda src: self.pic(str(Path(self.root) / src)),
               "word": lambda ref: tl.words[tl.find(ref, self.s["k0"], self.s["k1"])]["t0"] - t0 - e["on"]}
        c.save()
        getattr(self.mods[e["file"]], e.get("function", "draw"))(c, t - e["on"], ctx)
        c.restore()

    def draw_captions(self, c, t):
        cap = self.s["captions"]
        for ph in self.phrases:
            if not ph["words"][0]["on"] - LEAD <= t < ph["end"]:
                continue
            ink = self.caption_ink()
            if cap.get("shadow") and not cap.get("plate") and rgb(ink).mean() > 140:
                busy = "image" in (self.s["background"] or {}) or "video" in (self.s["background"] or {}) or any(
                    e["type"] == "media" and e["on"] - LEAD <= t < e["end"] or "shrink" in e and e["on"] - LEAD <= t < e["shrink"] + 0.3
                    for e in self.s["elements"])
                for size, dark in ((22, 0.75), (7, 0.8)) if busy else ((9, 0.62),):      # a picture needs more under the words
                    blur = skia.MaskFilter.MakeBlur(skia.kNormal_BlurStyle, size * self.u)
                    for w in ph["words"]:
                        p = span(t, w["on"] - LEAD, 0.14)
                        if p > 0:
                            sh = paint("#000000", dark * p)
                            sh.setMaskFilter(blur)
                            c.drawString(w["text"], w["x"], w["y"] + 2 * self.u, self.cap_font, sh)
            if cap.get("plate"):
                for r in ph["rows"]:
                    if t >= r[0]["on"] - LEAD:                # no plate for a line nobody has started to say
                        right = max(w["x"] + w["w"] for w in r if t >= w["on"] - LEAD)
                        pad = 0.28 * ph["lh"]
                        c.drawRoundRect(rect(r[0]["x"] - pad, r[0]["y"] - 0.80 * ph["lh"], right - r[0]["x"] + 2 * pad, ph["lh"] * 1.02),
                                        10 * self.u, 10 * self.u, paint(self.st.get(cap["plate"], cap["plate"])))
            for w in ph["words"]:
                p = span(t, w["on"] - LEAD, 0.14)
                if p > 0:
                    c.drawString(w["text"], w["x"], w["y"] + (1 - p) * 10 * self.u, self.cap_font, paint(ink, p))

    def moving(self, e, t):
        """Is anything in this element in the fast part of its move? Only then is blur worth drawing."""
        ons = [w["on"] for ln in e.get("lines", []) for w in ln["words"]] + [i["on"] for i in e.get("items", [])] + [e["on"]]
        if any(-LEAD - 0.03 <= t - o < 0.20 for o in ons) or t > e["end"] - 0.16:
            return True
        return "shrink" in e and 0 <= t - e["shrink"] + LEAD < 0.55

    def layer(self, els, t, captions=False):
        """Elements on a transparent sheet, with real sub-frame motion blur while they move fast."""
        sheet = skia.Surface.MakeRaster(skia.ImageInfo.Make(self.W, self.H, skia.kRGBA_F16Norm_ColorType, skia.kPremul_AlphaType))
        c = sheet.getCanvas()
        c.clear(skia.Color4f(0, 0, 0, 0))
        calm = [e for e in els if not self.moving(e, t)]
        fast = [e for e in els if self.moving(e, t)]
        for e in calm:
            getattr(self, "draw_" + e["type"])(c, e, t)
        if fast:
            k = 6
            for i in range(k):
                p = skia.Paint(BlendMode=skia.BlendMode.kPlus)
                p.setAlphaf(1 / k)
                c.saveLayer(None, p)
                for e in fast:
                    getattr(self, "draw_" + e["type"])(c, e, t + (i / k - 0.25) * 0.6 / self.fps)
                c.restore()
        if captions:
            self.draw_captions(c, t)
        return sheet.makeImageSnapshot()

    def grade(self):
        g = self.st["grade"]
        ex, ct, sa = g["exposure"], g["contrast"], g["saturation"]
        if ex == ct == sa == 1:
            return None
        lr, lg, lb = 0.2126, 0.7152, 0.0722
        off, m = 0.5 * (1 - ct), []
        for r in range(3):
            m += [ct * ex * ((1 - sa) * w + (sa if r == k else 0)) for k, w in enumerate((lr, lg, lb))] + [0, off]
        return skia.ColorFilters.Matrix(m + [0, 0, 0, 1, 0])

    def draw_back(self, c, t):
        bg = self.s["background"]
        full = rect(0, 0, self.W, self.H)
        if "image" in bg or "video" in bg:
            g, dx = self.camera(t)
            c.save()
            c.translate(dx, 0)
            cover(c, self.pic(bg.get("image") or bg["video"]).at(t), full, 1.12 + g * 0.5, bg.get("x", 0.5), bg.get("y", 0.4))
            c.restore()
        elif "gradient" in bg:
            cols = [color(self.st.get(k, k)).toColor() for k in bg["gradient"]]
            c.drawRect(full, skia.Paint(Shader=skia.GradientShader.MakeLinear([skia.Point(0, 0), skia.Point(0, self.H)], cols)))
        else:
            c.drawRect(full, paint(self.st.get(bg["color"], bg["color"])))

    def frame(self, n, rgb_frame, matte, came_from=None):
        """The finished picture for local frame n."""
        t = n / self.fps
        s = self.s
        surf = skia.Surface(self.W, self.H)
        c = surf.getCanvas()
        back = [e for e in s["elements"] if e.get("place") == "behind"]
        front = [e for e in s["elements"] if e.get("place") != "behind"]
        look = skia.Paint(AntiAlias=True)
        cf = self.grade()
        if cf:
            look.setColorFilter(cf)
        rgba = cv2.cvtColor(rgb_frame, cv2.COLOR_RGB2RGBA)
        photo = skia.Image.fromarray(rgba, copy=False)
        if s["background"]:
            self.draw_back(c, t)
        if s["speaker"] == "full" and not s["background"]:
            c.save()
            c.concat(self.matrix(n, 0))
            if self.drop:
                k = max(2, int(0.012 * self.sh))
                strip = cv2.blur(rgba[:k].astype(np.float32).mean(0, keepdims=True), (61, 1)).astype(np.uint8)
                c.drawImageRect(skia.Image.fromarray(np.ascontiguousarray(strip), copy=True), rect(0, 0, self.sw, 1),
                                rect(0, -0.5 * self.sh, self.sw, 0.5 * self.sh + 1), SMOOTH, look)
            c.drawImage(photo, 0, 0, SAMPLE, look)
            c.restore()
        shade = s["shade"]
        if shade and s["speaker"] == "full":
            k = 0.5 if shade is True else float(shade)
            sh = skia.GradientShader.MakeLinear([skia.Point(0, 0), skia.Point(0, self.H)],
                                                [color("#000000", a).toColor() for a in (k, k * 0.15, k * 0.15, k)], [0, 0.34, 0.55, 0.85])
            c.drawRect(rect(0, 0, self.W, self.H), skia.Paint(Shader=sh))
        if back:
            c.drawImage(self.layer(back, t), 0, 0)
        cut = s["speaker"] == "cutout" or (s["speaker"] == "full" and (back or s["background"] or s["camera"]["move"] != "hold"))
        if cut and matte is not None:
            if matte.shape != rgba.shape[:2]:
                matte = cv2.resize(matte, (rgba.shape[1], rgba.shape[0]), interpolation=cv2.INTER_LINEAR)
            cutout = clean_edge(rgba, matte) if s["background"] else rgba.copy()
            if not s["background"]:
                cutout[..., 3] = matte
            c.save()
            c.concat(self.matrix(n, 1))
            c.drawImage(skia.Image.fromarray(cutout, copy=False), 0, 0, SAMPLE, look)
            c.restore()
        elif cut and s["background"]:
            raise Problem(f'Scene {s["id"]}: placing the speaker on a background needs a cut-out tool. Run: wl.py setup')
        sheet = self.layer(front, t, captions=True) if front or self.phrases else None
        if s["speaker"] == "card":
            opening = self.shrunk(t, came_from) < 0.985
            if opening and sheet is not None:              # the window is still leaving: it uncovers the words, never sits under them
                c.drawImage(sheet, 0, 0)
                sheet = None
            self.draw_window(c, t, n, photo, look, came_from)
        over = 0.0
        if sheet is not None:
            c.drawImage(sheet, 0, 0)
            if s["speaker"] != "hidden" and n % 3 == 0:
                over = self.on_face(sheet, t)
        return surf, over

    def shrunk(self, t, came_from):
        """How far the full picture has shrunk into its window."""
        return land((t + 0.02) / 0.5) if self.s["in"] == "morph" and came_from == "full" else 1.0

    def draw_window(self, c, t, n, photo, look, came_from):
        """The speaker in a rounded window. With "in": "morph" the full picture shrinks into it."""
        q = self.shrunk(t, came_from)
        b = self.box
        box = rect(b.left() * q, b.top() * q, self.W + (b.width() - self.W) * q, self.H + (b.height() - self.H) * q)
        r = self.st["radius"] * self.u * q
        if q > 0.05:
            sh = paint("#000000", 0.16 * q)
            sh.setMaskFilter(skia.MaskFilter.MakeBlur(skia.kNormal_BlurStyle, 26 * self.u))
            c.drawRoundRect(box.makeOffset(0, 14 * self.u), r, r, sh)
        c.save()
        c.clipRRect(skia.RRect.MakeRectXY(box, r, r), skia.ClipOp.kIntersect, True)
        fx, fy, fw, fh = next(iter(self.shots.values()))["face"]
        shot = next(iter(self.shots.values()))
        k = self.face[2] / fw
        k = 1 + (k - 1) * q
        cx, cy = fx + fw / 2, fy + fh / 2
        px = cx + (box.centerX() - cx) * q
        py = cy + (box.top() + box.height() * 0.46 - cy) * q
        x0, y0 = px - (cx - shot["tx"]) * k, py - (cy - shot["ty"]) * k          # keep the picture covering the window
        w, h = self.sw * shot["z"] * k, self.sh * shot["z"] * k
        x0 = min(box.left(), max(box.right() - w, x0))
        y0 = min(box.top(), max(box.bottom() - h, y0))
        c.drawImageRect(photo, rect(0, 0, self.sw, self.sh), rect(x0, y0, w, h), SAMPLE, look)
        c.restore()

    def on_face(self, sheet, t):
        """Share of the eyes-to-mouth area that graphics cover. Pictures that own the frame do not count."""
        for e in self.s["elements"]:
            if e["type"] == "media" and e["on"] - LEAD <= t < e["end"]:
                return 0.0
            if "shrink" in e and e["on"] - LEAD <= t < e["shrink"] + 0.5:
                return 0.0
            if e.get("over_face"):
                return 0.0
        g, dx = self.camera(t) if self.s["speaker"] == "full" else (0, 0)
        z = 1 + g * (1 + self.st["depth"])
        fx, fy, fw, fh = self.face
        cx, cy = self.pivot if self.s["speaker"] == "full" else (fx + fw / 2, fy + fh / 2)
        x0, x1 = cx + (fx + fw * 0.14 - cx) * z + dx, cx + (fx + fw * 0.86 - cx) * z + dx
        y0, y1 = cy + (fy + fh * 0.12 - cy) * z, cy + (fy + fh * 0.92 - cy) * z
        box = skia.IRect.MakeLTRB(max(0, int(x0)), max(0, int(y0)), min(self.W, int(x1)), min(self.H, int(y1)))
        if box.width() < 4 or box.height() < 4:
            return 0.0
        a = np.zeros((box.height(), box.width(), 4), np.uint8)
        sheet.readPixels(skia.ImageInfo.Make(box.width(), box.height(), skia.kRGBA_8888_ColorType, skia.kPremul_AlphaType),
                         a, box.width() * 4, box.left(), box.top())
        return float((a[..., 3] > 40).mean())
