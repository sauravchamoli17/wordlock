"""The edit file: cuts by word number, scenes and elements by spoken word. There is no place to type a time."""
import difflib
import re
from pathlib import Path

from .listen import norm, tokens
from .media import Problem

LEAD = 2 / 30            # an entrance starts this long before its word, so it has landed enough to read on the word
ELEMENTS = {"title", "card", "list", "counter", "typed", "media", "custom"}
SPEAKER = {"full", "card", "cutout", "hidden"}
INS = {"cut", "whip-left", "whip-right", "whip-up", "zoom", "morph"}
PLACES = {"behind", "above", "below", "left", "right", "center", "top", "bottom", "full"}
SIZES = {"wide": 1.0, "medium": 1.22, "close": 1.55}
MOVES = {"push", "pull", "hold", "drift-left", "drift-right"}

STYLE = {
    "ink": "#FFFFFF", "accent": "#D9482B", "plate": "#1F3FD6", "plate_ink": "#FFFFFF",
    "paper": "#F2F1EE", "paper_ink": "#141414",
    "fonts": {"display": "InterTight-Bold.ttf", "body": "InterTight-Medium.ttf",
              "serif": "InstrumentSerif-Italic.ttf", "condensed": "Archivo-CondensedExtraBold.ttf"},
    "title_role": "display", "title_case": "as-is", "title_max": 230, "enter": "letters", "radius": 36,
    "caption": {"show": True, "place": "below", "size": 64, "case": "lower", "plate": None, "shadow": True},
    "grade": {"exposure": 1.0, "contrast": 1.0, "saturation": 1.0},
    "depth": 0.45, "max_still": 2.6, "sound": False,
}


def merge(base, extra):
    out = dict(base)
    for k, v in (extra or {}).items():
        out[k] = merge(out[k], v) if isinstance(v, dict) and isinstance(out.get(k), dict) else v
    return out


class Timeline:
    """Kept words, in output time. Everything snaps to whole frames."""

    def __init__(self, words, take, fps, max_pause=0.34, length=None):
        self.fps, self.all = fps, words
        if take in (None, "auto"):
            idx = [w["i"] for w in words if "drop" not in w]
        else:
            idx = []
            for part in take:
                m = re.fullmatch(r"\s*(\d+)\s*(?:-\s*(\d+)\s*)?", str(part))
                if not m:
                    raise Problem(f'take: "{part}" is not a word range. Use word numbers such as "0-14".')
                a, b = int(m[1]), int(m[2] or m[1])
                if b < a or b >= len(words):
                    raise Problem(f'take: "{part}" is outside the transcript (0-{len(words) - 1}).')
                idx += range(a, b + 1)
        if not idx:
            raise Problem("take keeps no words.")
        runs = [[idx[0]]]
        for p, q in zip(idx, idx[1:]):
            gap = words[q]["start"] - words[p]["end"]
            if q == p + 1 and gap <= max_pause:
                runs[-1].append(q)
            else:
                runs.append([q])
        self.clips, self.words, out = [], [], 0
        for run in runs:
            a, b = run[0], run[-1]
            before = words[a - 1]["end"] if a else 0
            after = words[b + 1]["start"] if b + 1 < len(words) else (length or words[b]["end"] + 1)
            s = max(words[a]["start"] - 0.10, (before + words[a]["start"]) / 2, 0)
            e = min(words[b]["end"] + 0.16, max(words[b]["end"], (after + words[b]["end"]) / 2))
            if run is runs[-1]:
                e = max(e, min(words[b]["end"] + 0.6, after - 0.05))
            f0, f1 = round(s * fps), max(round(s * fps) + 2, round(e * fps))
            if self.clips and f0 < self.clips[-1][1] and f0 >= self.clips[-1][0]:
                f0 = self.clips[-1][1]
            self.clips.append((f0, f1, out))
            for i in run:
                w = words[i]
                self.words.append({"i": i, "text": w["text"], "t0": (out - f0) / fps + w["start"],
                                   "t1": (out - f0) / fps + w["end"]})
            out += f1 - f0
        self.total = out

    def source(self, n):
        for f0, f1, o in self.clips:
            if o <= n < o + f1 - f0:
                return f0 + n - o
        return self.clips[-1][1] - 1

    def clip_at(self, n):
        for k, (f0, f1, o) in enumerate(self.clips):
            if n < o + f1 - f0:
                return k
        return len(self.clips) - 1

    def find(self, ref, lo=0, hi=None, what="word"):
        """Position in self.words of a spoken word: "open", "open mind", "open#2" or "@41" (transcript number)."""
        hi = len(self.words) if hi is None else hi
        ref = str(ref).strip()
        if ref.startswith("@"):
            for k, w in enumerate(self.words):
                if str(w["i"]) == ref[1:]:
                    return k
            raise Problem(f"{what}: word {ref} was cut or does not exist.")
        m = re.fullmatch(r"(.+?)#(\d+)", ref)
        text, nth = (m[1], int(m[2])) if m else (ref, 1)
        want = [norm(t) for t in tokens(text)]
        if not want:
            raise Problem(f'{what}: "{ref}" has no word in it.')
        n = [norm(w["text"]) for w in self.words]
        for k in range(lo, hi - len(want) + 1):
            if n[k:k + len(want)] == want:
                nth -= 1
                if nth == 0:
                    return k
        near = difflib.get_close_matches(want[0], n[lo:hi], 3, 0.6)
        heard = " ".join(f'{w["text"]}' for w in self.words[lo:hi][:28])
        raise Problem(f'{what}: "{ref}" is not said here.' + (f' Close: {", ".join(near)}.' if near else "") +
                      f" Heard here: {heard}")


def build(edit, words, root, length=None):
    """Resolve an edit into scenes with exact times. Raises one Problem listing everything that is wrong."""
    known = {"size", "fps", "style", "take", "max_pause", "scenes", "music", "note"}
    bad = [f'Unknown setting "{k}". Known: {", ".join(sorted(known))}' for k in edit if k not in known]
    fps = int(edit.get("fps", 30))
    size = edit.get("size", [1080, 1920])
    if len(size) != 2 or any(int(s) % 2 for s in size):
        bad.append("size must be two even numbers, such as [1080, 1920].")
    tl = Timeline(words, edit.get("take", "auto"), fps, float(edit.get("max_pause", 0.34)), length)
    style = merge(STYLE, edit.get("style"))
    raw = edit.get("scenes") or [{"id": "whole", "at": "@%d" % tl.words[0]["i"]}]
    scenes, seen, lo = [], set(), 0
    for n, s in enumerate(raw):
        sid = str(s.get("id") or f"s{n + 1}")
        if sid in seen or not re.fullmatch(r"[\w-]+", sid):
            bad.append(f'Scene id "{sid}" must be unique and use letters, digits, - or _.')
        seen.add(sid)
        try:
            k = 0 if n == 0 else tl.find(s.get("at", ""), lo, what=f"scene {sid}, at")
            scenes.append({"id": sid, "k0": k, "raw": s})
            lo = k + 1
        except Problem as e:
            bad.append(str(e))
    if bad:
        raise Problem("\n".join(bad))
    for n, s in enumerate(scenes):
        s["k1"] = scenes[n + 1]["k0"] if n + 1 < len(scenes) else len(tl.words)
        s["f0"] = 0 if n == 0 else max(0, round((tl.words[s["k0"]]["t0"] - LEAD) * fps))
    for n, s in enumerate(scenes):
        s["f1"] = scenes[n + 1]["f0"] if n + 1 < len(scenes) else tl.total
        try:
            resolve(s, tl, style, root, fps, bad, last=n + 1 == len(scenes))
        except Problem as e:
            bad.append(str(e))
    if bad:
        raise Problem("\n".join(bad))
    return {"tl": tl, "style": style, "scenes": scenes, "fps": fps, "W": int(size[0]), "H": int(size[1])}


def pick(v, options, label, bad):
    if v not in options:
        bad.append(f'{label}: "{v}" is not one of {", ".join(sorted(options))}.')
    return v


def resolve(s, tl, style, root, fps, bad, last):
    raw, sid = s["raw"], s["id"]
    allowed = {"id", "at", "speaker", "camera", "background", "in", "elements", "captions", "window", "shade", "note"}
    bad += [f'Scene {sid}: unknown setting "{k}". Known: {", ".join(sorted(allowed))}' for k in raw if k not in allowed]
    s["in"] = pick(raw.get("in", "cut"), INS, f"Scene {sid}, in", bad)
    s["speaker"] = pick(raw.get("speaker", "full"), SPEAKER, f"Scene {sid}, speaker", bad)
    cam = merge({"size": "wide", "move": "push", "amount": 0.07, "x": 0, "y": 0}, raw.get("camera"))
    pick(cam["size"], SIZES, f"Scene {sid}, camera size", bad)
    pick(cam["move"], MOVES, f"Scene {sid}, camera move", bad)
    s["camera"], s["shade"] = cam, raw.get("shade")
    s["window"] = raw.get("window", "bottom")
    s["background"] = media_paths(raw.get("background"), root, sid)
    cap = raw.get("captions", True)
    s["captions"] = merge(style["caption"], {"show": cap} if isinstance(cap, bool) else
                          {"place": cap} if isinstance(cap, str) else cap)
    if s["speaker"] in ("cutout", "card", "hidden") and not s["background"]:
        s["background"] = {"color": style["paper"]}
    t0 = s["f0"] / fps
    end = (s["f1"] - s["f0"]) / fps
    s["elements"], s["said"], s["unsaid"] = [], [], []

    def when(ref, label):
        k = tl.find(ref, s["k0"], s["k1"], f"Scene {sid}, {label}")
        return tl.words[k]["t0"] - t0, k

    for n, e in enumerate(raw.get("elements") or []):
        kind = pick(e.get("type"), ELEMENTS, f"Scene {sid}, element {n + 1} type", bad)
        if kind not in ELEMENTS:
            continue
        label = f"{kind} {n + 1}"
        r = dict(e, type=kind, end=end)
        for k in ("start", "time", "delay", "t"):
            if k in e:
                bad.append(f'Scene {sid}, {label}: "{k}" is a time. Attach it to a spoken word with "on".')
        if "place" in e:
            pick(e["place"], PLACES, f"Scene {sid}, {label} place", bad)
        if e.get("until"):
            r["end"] = when(e["until"], f"{label}, until")[0] - LEAD
        if kind == "title":
            r["lines"] = lines(e, tl, s, t0, when, label, bad)
            r["on"] = min(w["on"] for ln in r["lines"] for w in ln["words"]) if r["lines"] else 0
        else:
            if "on" not in e and kind != "list":
                bad.append(f'Scene {sid}, {label}: needs "on", the spoken word it lands on.')
                continue
            if "on" in e:
                r["on"], r["k"] = when(e["on"], f"{label}, on")
        if kind == "list":
            items = []
            for it in e.get("items") or []:
                it = {"text": it} if isinstance(it, str) else dict(it)
                it["on"], k = when(it.get("on", it["text"]), f"{label}, item")
                items.append(it)
                spoken(it["text"], tl, s, it.get("unsaid_ok") or e.get("unsaid_ok"))
            if not items:
                bad.append(f"Scene {sid}, {label}: needs items.")
                continue
            r["items"], r["on"] = items, items[0]["on"]
            if any(b["on"] < a["on"] for a, b in zip(items, items[1:])):
                bad.append(f"Scene {sid}, {label}: items must be in the order they are said.")
        if kind == "counter" and not ("from" in e and "to" in e):
            bad.append(f"Scene {sid}, {label}: needs from and to.")
        if kind == "counter" and e.get("begin"):
            r["begin"] = when(e["begin"], f"{label}, begin")[0]
        if kind == "typed":
            spoken(e.get("text", ""), tl, s, e.get("unsaid_ok"))
            if e.get("send"):
                r["send"] = when(e["send"], f"{label}, send")[0]
        if kind in ("card", "media"):
            r["src"] = str(path(e.get("src"), root, f"Scene {sid}, {label}"))
            if e.get("shrink"):
                r["shrink"] = when(e["shrink"], f"{label}, shrink")[0]
            if e.get("caption"):
                spoken(e["caption"], tl, s, e.get("unsaid_ok"))
        if kind == "custom":
            r["file"] = str(path(e.get("file"), root, f"Scene {sid}, {label}"))
        if r.get("on", 0) >= r["end"] - 0.1:
            bad.append(f"Scene {sid}, {label}: ends before or as it arrives. Check until.")
        s["elements"].append(r)
    if last:
        for r in s["elements"]:
            r["hold"] = r["end"] >= end - 1e-6      # nothing leaves in the last scene


def spoken(text, tl, s, ok=False):
    """Collect on-screen words the speaker never says in this edit."""
    have = {norm(w["text"]) for w in tl.words}
    for t in tokens(text):
        if norm(t) in have:
            s["said"].append(t)
        elif not ok:
            s["unsaid"].append(t)


def said_at(heard, want, lo, hi):
    """Where a line is said. "the ionosphere" is not the first "the" in the scene, but the one before "ionosphere":
    of all places its first word is said, take the one where the rest follows closest."""
    want, best = [t for t in want if t], None
    for k in range(lo, hi):
        if not want or heard[k] != want[0]:
            continue
        at, found = k, 1
        for t in want[1:]:
            nxt = next((j for j in range(at + 1, min(hi, at + 8)) if heard[j] == t), None)
            if nxt is not None:
                at, found = nxt, found + 1
        if best is None or (found, k - at) > best[0]:
            best = ((found, k - at), k)
    return best[1] if best else lo


def lines(e, tl, s, t0, when, label, bad):
    text = e.get("text")
    text = text if isinstance(text, list) else [text] if text else []
    if not text:
        bad.append(f"Scene {s['id']}, {label}: needs text.")
    out, at, last = [], s["k0"], None
    for ln in text:
        ln = {"text": ln} if isinstance(ln, str) else dict(ln)
        words, base = [], None
        if ln.get("on") or (e.get("on") and not out):
            base, at = when(ln.get("on") or e["on"], f"{label}, on")
            last = base
        else:
            at = said_at([norm(w["text"]) for w in tl.words], [norm(t) for t in ln["text"].split()], at, s["k1"])
        for j, tok in enumerate(ln["text"].split()):
            k = next((k for k in range(at, s["k1"]) if norm(tl.words[k]["text"]) == norm(tok)), None) if norm(tok) else None
            if k is not None and (base is None or k <= at + 6):
                last, at, said = tl.words[k]["t0"] - t0, k + 1, True
            else:
                said = False
                if last is None:
                    last = tl.words[s["k0"]]["t0"] - t0
                elif j or base is None:
                    last += 0.06
            words.append({"text": tok, "on": last, "said": said, "k": k if said else None})
        spoken(ln["text"], tl, s, ln.get("unsaid_ok") or e.get("unsaid_ok"))
        ln["words"] = words
        out.append(ln)
    return out


def path(p, root, label):
    if not p:
        raise Problem(f"{label}: needs a file.")
    q = Path(p) if Path(p).is_absolute() else Path(root) / p
    if not q.exists():
        raise Problem(f"{label}: file not found: {p}")
    return q


def media_paths(bg, root, sid):
    if not bg:
        return None
    bg = {"color": bg} if isinstance(bg, str) else dict(bg)
    for k in ("image", "video"):
        if k in bg:
            bg[k] = str(path(bg[k], root, f"Scene {sid}, background"))
    return bg
