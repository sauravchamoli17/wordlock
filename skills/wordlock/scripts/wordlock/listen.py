"""Turn speech into words with exact start times, and suggest what to cut."""
import difflib
import re

import numpy as np

from .media import Problem

FILLERS = {"um", "uh", "uhm", "erm", "er", "hmm", "mm", "mhm", "äh", "ähm"}


def norm(w):
    return re.sub(r"[^\w']", "", str(w).lower().replace("’", "'"), flags=re.U).strip("'_")


def tokens(text):
    return [w for w in re.split(r"[\s—–]+", text) if norm(w)]


def spelled(token):
    """The dictionary form for alignment: digits become words a speaker would say."""
    w = norm(token)
    if not re.search(r"\d", w):
        return [w]
    ones = ("zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen "
            "sixteen seventeen eighteen nineteen").split()
    tens = "_ _ twenty thirty forty fifty sixty seventy eighty ninety".split()

    def say(n):
        if n < 20:
            return [ones[n]]
        if n < 100:
            return [tens[n // 10]] + ([ones[n % 10]] if n % 10 else [])
        if n < 1000:
            return [ones[n // 100], "hundred"] + (say(n % 100) if n % 100 else [])
        if n < 1_000_000:
            return say(n // 1000) + ["thousand"] + (say(n % 1000) if n % 1000 else [])
        return ["number"]
    out = []
    for part in re.findall(r"\d+|[^\W\d]+", w):
        if not part.isdigit():
            out.append(part)
        elif len(part) == 4 and 1100 <= int(part) < 2100 and int(part) % 1000 > 9:   # a year
            a, b = int(part[:2]), int(part[2:])
            out += say(a) + (say(b) if b > 9 else ["hundred"] if b == 0 else ["oh"] + say(b))
        else:
            out += say(int(part))
    return out


def whisper(audio16, model="small", lang=None):
    from faster_whisper import WhisperModel
    m = WhisperModel(model, device="cpu", compute_type="int8")
    segs, info = m.transcribe(audio16, word_timestamps=True, language=lang, condition_on_previous_text=False,
                              initial_prompt="Um, uh, so, like, I mean, okay." if lang in (None, "en") else None)
    words = []
    for s in segs:
        for w in s.words or []:
            if words and re.match(r"[.,]\d", w.word.strip()) and re.search(r"\d$", words[-1]["text"]):      # "22" ",000"
                words[-1].update(text=words[-1]["text"] + w.word.strip(), end=float(w.end))
            elif norm(w.word):
                words.append({"text": re.sub(r"^[-\u2013]+(?=[^\W\d])", "", w.word.strip()), "start": float(w.start), "end": float(w.end)})
    return words, info.language


def islands(audio16, sr=16000):
    """Stretches of speech, from loudness alone."""
    hop = sr // 100
    n = len(audio16) // hop
    if n == 0:
        return []
    db = 20 * np.log10(np.sqrt((audio16[: n * hop].reshape(n, hop) ** 2).mean(1)) + 1e-6)
    lo, hi = np.percentile(db, 10), np.percentile(db, 95)
    on = db > lo + 0.38 * (hi - lo)
    out, start, quiet = [], None, 0
    for i, v in enumerate(on):
        if v:
            start = i if start is None else start
            quiet = 0
        elif start is not None:
            quiet += 1
            if quiet > 25:
                out.append((start / 100, (i - quiet + 1) / 100))
                start = None
    if start is not None:
        out.append((start / 100, n / 100))
    return [(a, b) for a, b in out if b - a > 0.12]


def align(audio16, script):
    """Exact word starts from a known script. Offline: the acoustic model ships inside the pip package. English."""
    from pocketsphinx import Decoder
    d = Decoder(samprate=16000, loglevel="FATAL")
    toks, spoken, owner, unknown = tokens(script), [], [], []
    for i, t in enumerate(toks):
        for part in spelled(t):
            if d.lookup_word(part) is None:
                unknown.append(t)
                guess = letters_to_phones(part)
                if not guess:
                    continue
                d.add_word(part, guess, True)
            spoken.append(part)
            owner.append(i)
    if not spoken:
        raise Problem("The script has no words to align.")
    d.set_align_text(" ".join(spoken))
    d.start_utt()
    d.process_raw((np.clip(audio16, -1, 1) * 32767).astype(np.int16).tobytes(), full_utt=True)
    d.end_utt()
    segs = [s for s in (d.seg() or []) if s.word[0] not in "<[+"]
    if len(segs) != len(spoken):
        raise Problem("The script does not match the recording closely enough to align. "
                      "Check that it is the exact text that was said.")
    words = [None] * len(toks)
    for s, i in zip(segs, owner):
        a, b = s.start_frame / 100, (s.end_frame + 1) / 100
        if words[i] is None:
            words[i] = {"text": toks[i], "start": a, "end": b}
        else:
            words[i]["end"] = b
    return [w for w in words if w], sorted(set(unknown))


def refine(words, audio16):
    """Whisper knows what was said but places word starts early, often by more than 100 ms. Align its own words
    against the sound, a phrase at a time, and take those starts instead. English."""
    i, n = 0, len(words)
    audio16 = np.concatenate([audio16, np.zeros(8000, audio16.dtype)])      # a clip often ends on its last word
    dur = len(audio16) / 16000

    def place(i, j):
        a = max(0.0, words[i]["start"] - 0.35, words[i - 1]["end"] - 0.05 if i else 0.0)
        b = min(dur, words[j - 1]["end"] + 0.35)
        try:
            got, _ = align(audio16[int(a * 16000):int(b * 16000)], " ".join(w["text"] for w in words[i:j]))
        except ImportError:
            raise
        except Exception:
            got = []
        if len(got) != j - i:                                    # one word that does not fit fails the whole phrase
            if j - i < 6:
                return 0
            mid = max(range(i + (j - i) // 3, j - (j - i) // 3), key=lambda k: words[k]["start"] - words[k - 1]["end"])
            return place(i, mid) + place(mid, j)
        done = 0
        for w, g in zip(words[i:j], got):
            late = a + g["start"] - w["start"]
            # Further off than this and one of the two misheard. Whisper stretches a word over the silence before it,
            # so a start later within that same word is fine.
            if -0.65 < late < max(0.65, w["end"] - w["start"]):
                w["start"], w["end"] = a + g["start"], max(a + g["end"], a + g["start"] + 0.04)
                done += 1
        return done

    done = 0
    while i < n:
        j = i + 1
        while j < n and words[j]["end"] - words[i]["start"] < 24:
            if words[j]["start"] - words[j - 1]["end"] > 0.3 and words[j]["start"] - words[i]["start"] > 6:
                break
            j += 1
        done += place(i, j)
        i = j
    for p, q in zip(words, words[1:]):                           # keep the order whatever happened above
        q["start"] = max(q["start"], p["start"] + 0.02)
        p["end"] = min(p["end"], q["start"])
    return done


def letters_to_phones(word):
    """A rough pronunciation for names the dictionary lacks. Good enough to place, not to recognise."""
    table = {"a": "AE", "b": "B", "c": "K", "d": "D", "e": "EH", "f": "F", "g": "G", "h": "HH", "i": "IH", "j": "JH",
             "k": "K", "l": "L", "m": "M", "n": "N", "o": "OW", "p": "P", "q": "K", "r": "R", "s": "S", "t": "T",
             "u": "AH", "v": "V", "w": "W", "x": "K S", "y": "IY", "z": "Z"}
    pairs = {"ch": "CH", "sh": "SH", "th": "TH", "ph": "F", "ee": "IY", "oo": "UW", "ai": "EY", "ay": "EY", "ck": "K"}
    out, i = [], 0
    while i < len(word):
        if word[i:i + 2] in pairs:
            out.append(pairs[word[i:i + 2]])
            i += 2
        else:
            if word[i] in table:
                out.append(table[word[i]])
            i += 1
    return " ".join(out)


def estimate(audio16, script):
    """Last resort: spread the script over the speech by syllable count. Marked as estimated everywhere."""
    toks = tokens(script)
    isl = islands(audio16)
    if not isl or not toks:
        raise Problem("No speech found in the recording.")
    weight = np.array([max(1, len(re.findall(r"[aeiouyäöü]+", norm(t)))) + 0.35 for t in toks])
    total = sum(b - a for a, b in isl)
    edges = np.concatenate([[0], np.cumsum(weight)]) / weight.sum() * total

    def real(x):
        for a, b in isl:
            if x <= b - a + 1e-9:
                return a + x
            x -= b - a
        return isl[-1][1]
    return [{"text": t, "start": real(edges[i] + 1e-6), "end": real(edges[i + 1])} for i, t in enumerate(toks)]


def respell(words, script):
    """Keep the measured times, take the spelling from the script (names, numbers, punctuation)."""
    toks = tokens(script)
    a, b = [norm(w["text"]) for w in words], [norm(t) for t in toks]
    fixed = 0
    for op, i0, i1, j0, j1 in difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
        if op == "equal" or (op == "replace" and i1 - i0 == j1 - j0):
            for k in range(i1 - i0):
                fixed += words[i0 + k]["text"] != toks[j0 + k]
                words[i0 + k]["text"] = toks[j0 + k]
    return fixed


def snap(words, audio16, sr=16000):
    """A word after a pause starts where the sound starts. Recognisers often place it early, inside the pause."""
    hop = sr // 200
    n = len(audio16) // hop
    env = np.sqrt((audio16[: n * hop].reshape(n, hop) ** 2).mean(1)) + 1e-6
    db = 20 * np.log10(env)
    lo, hi = np.percentile(db, 10), np.percentile(db, 95)
    gate = lo + 0.35 * (hi - lo)
    for i, w in enumerate(words):
        prev = words[i - 1]["end"] if i else 0
        a, b = int(w["start"] * 200), int(min(w["end"], w["start"] + 0.45) * 200)
        if w["start"] - prev > 0.12 or i == 0:
            hot = np.where(db[a:b] > gate)[0]
            if len(hot) and hot[0] > 4:
                w["start"] = (a + int(hot[0])) / 200
        w["end"] = max(w["end"], w["start"] + 0.04)
    return words


def suggest(words):
    """Mark fillers and abandoned starts. Suggestions only: the edit file decides."""
    n = [norm(w["text"]) for w in words]
    drop = {}
    for i, w in enumerate(n):
        if w in FILLERS:
            drop[i] = "filler"
        elif i and w == n[i - 1] and w not in {"that", "had", "very", "really", "no", "so", "bye", "is"}:
            drop[i - 1] = "repeated word"
    i = 0
    while i < len(n):
        for gap in range(3, 26):                       # the same three words again soon after: a restart
            j = i + gap
            if j + 3 <= len(n) and n[i:i + 3] == n[j:j + 3]:
                same = 3
                while j + same < len(n) and same < gap and n[i + same] == n[j + same]:
                    same += 1
                ended = re.search(r"[.!?]$", words[j - 1]["text"])
                broke = words[j]["start"] - words[j - 1]["end"] > 0.2
                # Three repeated words are often just how people talk: "in the ionosphere and variability in the ionosphere".
                # A real restart breaks off first.
                if same >= 4 or broke and not ended:
                    for k in range(i, j):
                        drop.setdefault(k, "earlier take")
                    i = j - 1
                break
        i += 1
    return drop


def listen(audio16, script=None, model="small", lang=None, timing="auto"):
    """Best available timing. Returns words, how they were timed, and notes."""
    notes, words, how = [], None, None
    if timing in ("auto", "whisper"):
        try:
            words, lang = whisper(audio16, model, lang)
            how, why = "whisper", "Whisper-only timing was asked for." if lang == "en" else "The aligner covers English only: check sync by eye."
            if lang == "en" and timing == "auto":
                try:
                    if refine(words, audio16) > 0.8 * len(words):
                        how = "whisper, aligned"
                    else:
                        why = "The aligner could not follow the sound well enough: check sync by eye."
                except ImportError:
                    why = "Install pocketsphinx (wl.py setup) to fix that."
            if how == "whisper":
                notes.append("Word starts come from Whisper alone, which can place words 0.1 to 0.3 s early. "
                             + why)
            if script:
                k = respell(words, script)
                if k:
                    notes.append(f"{k} words respelled from the script.")
        except Exception as e:                          # no package, no network, no model
            if timing == "whisper":
                raise Problem(f"Whisper is not available here: {str(e)[:200]}")
            notes.append("Whisper is not available here" + (", so the script was used." if script else "."))
    if words is None:
        if not script:
            raise Problem("Whisper is not available here, so Wordlock needs the exact script: "
                          "wl.py listen clip.mp4 --script script.txt")
        if timing in ("auto", "align") and lang in (None, "en"):
            try:
                words, unknown = align(audio16, script)
                if unknown:
                    notes.append("Timing is rougher on words the dictionary lacks: " + ", ".join(unknown[:12]))
                how = "aligned to your script"
            except Exception as e:
                if timing == "align":
                    raise e if isinstance(e, Problem) else Problem(f"Alignment failed: {e}")
                notes.append(f"Alignment failed ({str(e)[:160]}).")
        if words is None:
            words, how = estimate(audio16, script), "estimated"
            notes.append("ESTIMATED timing: spread by syllables, so words can be off by a few tenths of a second. "
                         "Check the sync by eye.")
    if how == "whisper":
        snap(words, audio16)
    drop = suggest(words)
    for i, w in enumerate(words):
        w["i"] = i
        w["start"], w["end"] = round(w["start"], 3), round(w["end"], 3)
        if i in drop:
            w["drop"] = drop[i]
    return {"timing": how, "lang": lang, "notes": notes, "words": words}
