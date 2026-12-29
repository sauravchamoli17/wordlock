"""How far are word times from the truth? Needs a Mac for its voices, and downloads Whisper once.

Speaks 52 words one by one, joins them so every start is known exactly, then asks each method for the times.
Isolated synthetic words are easier than real speech: use this to compare methods, not as a promise.
"""
import difflib
import subprocess
import sys
import tempfile
import wave
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/wordlock/scripts"))
from wordlock import listen as L  # noqa: E402

TEXT = ("Creativity is not random. It is just spotting connections between old things. The best editors plan every single "
        "move before they start. In nineteen forty a professor wrote a short book about ideas. Nobody remembers the title "
        "but everybody uses the method. Collect facts, chew on them, then walk away and wait.")
RATE = 16000


def say(job):
    path, word, voice = job
    subprocess.run(["say", "-v", voice, "-r", "165", "-o", path, f"--data-format=LEI16@{RATE}", word.strip(".,")], check=True)
    x = np.frombuffer(wave.open(path).readframes(10 ** 9), np.int16).astype(np.float32) / 32768
    loud = np.where(np.abs(x) > 0.012)[0]
    return x[loud[0]:loud[-1] + 1]


def main():
    words = TEXT.split()
    for voice in ("Samantha", "Daniel"):
        with tempfile.TemporaryDirectory() as d, ThreadPoolExecutor(6) as ex:
            parts = list(ex.map(say, [(f"{d}/{i}.wav", w, voice) for i, w in enumerate(words)]))
        out, t, truth = [np.zeros(RATE // 2, np.float32)], RATE // 2, []
        for w, p in zip(words, parts):
            truth.append(t / RATE)
            gap = int(RATE * (0.45 if w[-1] == "." else 0.2 if w[-1] == "," else 0.03))
            out += [p, np.zeros(gap, np.float32)]
            t += len(p) + gap
        audio = np.concatenate(out) + np.random.default_rng(3).normal(0, 0.0012, t).astype(np.float32)
        for how, script in (("whisper", None), ("auto", TEXT), ("align", TEXT)):
            got = L.listen(audio.copy(), script, "small", "en", how)["words"]
            m = difflib.SequenceMatcher(None, [L.norm(w["text"]) for w in got], [L.norm(w) for w in words], autojunk=False)
            e = 1000 * np.array([got[b.a + k]["start"] - truth[b.b + k] for b in m.get_matching_blocks() for k in range(b.size)])
            print(f"{voice:9} {how:8} {len(e)} words   median {np.median(e):+5.0f} ms   half within {np.median(abs(e)):4.0f}"
                  f"   95% within {np.percentile(abs(e), 95):4.0f}   worst {abs(e).max():4.0f}", flush=True)


if __name__ == "__main__":
    main()
