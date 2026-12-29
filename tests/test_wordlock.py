"""Fast tests, no video needed: python -m unittest discover tests"""
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "skills/wordlock/scripts"))

from wordlock import check, engine, listen, render, spec  # noqa: E402
from wordlock.media import Problem  # noqa: E402

SAID = "so um the first rule is keep an open mind and the second rule is keep going".split()


def words(texts=SAID, gap_after=()):
    out, t = [], 0.5
    for i, w in enumerate(texts):
        out.append({"i": i, "text": w, "start": round(t, 3), "end": round(t + 0.25, 3)})
        t += 0.30 + (1.0 if i in gap_after else 0)
    return out


def edit(scenes, **more):
    return {"size": [1080, 1920], "fps": 30, "take": ["0-15"], "scenes": scenes, **more}


class Words(unittest.TestCase):
    def test_a_word_is_found_by_phrase_number_and_count(self):
        tl = spec.Timeline(words(), ["0-15"], 30)
        self.assertEqual(tl.find("rule"), 4)
        self.assertEqual(tl.find("rule#2"), 13)
        self.assertEqual(tl.find("open mind"), 8)
        self.assertEqual(tl.find("@12"), 12)

    def test_a_word_nobody_said_is_refused_with_what_was_heard(self):
        with self.assertRaises(Problem) as e:
            spec.Timeline(words(), ["0-15"], 30).find("opens")
        self.assertIn("not said", str(e.exception))
        self.assertIn("open", str(e.exception))

    def test_a_pause_is_cut_and_later_words_move_up(self):
        plain = spec.Timeline(words(), ["0-15"], 30)
        paused = spec.Timeline(words(gap_after=[5]), ["0-15"], 30)
        self.assertEqual(len(plain.clips), 1)
        self.assertEqual(len(paused.clips), 2)
        self.assertLess(paused.words[-1]["t0"] - plain.words[-1]["t0"], 0.35)

    def test_every_word_keeps_its_sound_after_a_cut(self):
        w = words(gap_after=[5])
        tl = spec.Timeline(w, ["0-15"], 30)
        for k in tl.words:
            frame = tl.source(round(k["t0"] * 30))
            self.assertAlmostEqual(frame / 30, w[k["i"]]["start"], delta=0.04)

    def test_takes_can_be_reordered(self):
        tl = spec.Timeline(words(), ["9-15", "2-8"], 30)
        self.assertEqual([w["i"] for w in tl.words][:2], [9, 10])

    def test_fillers_and_repeats_are_suggested(self):
        w = words("um we we should go".split())
        self.assertEqual(listen.suggest(w), {0: "filler", 1: "repeated word"})

    def test_one_word_that_will_not_align_does_not_lose_the_others(self):
        said = [{"text": t, "start": k * 0.5, "end": k * 0.5 + 0.4} for k, t in enumerate("a b c d e f g h i j k bad".split())]

        def aligner(audio, script):
            if "bad" in script:
                raise ValueError("no path")
            return [{"text": t, "start": 0.01 * k, "end": 0.01 * k + 0.01} for k, t in enumerate(script.split())], []
        real, listen.align = listen.align, aligner
        try:
            self.assertGreaterEqual(listen.refine(said, listen.np.zeros(16000 * 7, "float32")), 1)
        finally:
            listen.align = real

    def test_a_phrase_people_repeat_on_purpose_is_not_a_retake(self):
        said = "disruptions in the ionosphere and variability in the ionosphere can matter".split()
        self.assertEqual(listen.suggest(words(said)), {})
        retake = words("so in the old days in the old days we walked".split(), gap_after=[4])
        self.assertEqual(sorted(listen.suggest(retake)), [1, 2, 3, 4])


class Captions(unittest.TestCase):
    def test_a_long_phrase_is_split_evenly(self):
        self.assertEqual([len(p) for p in engine.even(list(range(7)), 6)], [4, 3])
        self.assertEqual([len(p) for p in engine.even(list(range(6)), 6)], [6])


class Edits(unittest.TestCase):
    def plan(self, scenes, **more):
        return spec.build(edit(scenes, **more), words(), Path("."), 8)

    def test_scenes_tile_the_film(self):
        p = self.plan([{"id": "a"}, {"id": "b", "at": "the second", "in": "whip-left"}])
        segs = render.segments(p)
        self.assertEqual(segs[0]["f0"], 0)
        self.assertEqual(segs[-1]["f1"], p["tl"].total)
        for x, y in zip(segs, segs[1:]):
            self.assertEqual(x["f1"], y["f0"])

    def test_the_inside_of_a_scene_is_cut_the_same_whatever_its_edges_do(self):
        def inner(way):
            p = self.plan([{"id": "a"}, {"id": "b", "at": "the second", "in": way}])
            f1 = p["scenes"][0]["f1"]
            return {(g["f0"], g["f1"]) for g in render.segments(p)
                    if g["kind"] == "scene" and g["a"] == 0 and g["f1"] <= f1 - render.HALF}
        self.assertEqual(inner("cut"), inner("whip-left"))
        self.assertTrue(inner("cut"))

    def test_unknown_settings_are_refused(self):
        with self.assertRaises(Problem) as e:
            self.plan([{"id": "a", "sparkle": True}])
        self.assertIn("sparkle", str(e.exception))
        with self.assertRaises(Problem):
            self.plan([{"id": "a"}], kep=["a"])

    def test_words_on_screen_that_were_not_said_are_reported(self):
        p = self.plan([{"id": "a", "elements": [{"type": "title", "on": "rule", "text": ["buy now"]}]}])
        self.assertTrue(p["scenes"][0]["unsaid"])

    def test_a_title_word_lands_on_its_own_word(self):
        p = self.plan([{"id": "a", "elements": [{"type": "title", "text": ["open mind"]}]}])
        got = p["scenes"][0]["elements"][0]["lines"][0]["words"]
        self.assertAlmostEqual(got[1]["on"] - got[0]["on"], 0.30, delta=0.04)


class Keep(unittest.TestCase):
    def test_a_kept_scene_refuses_a_change_and_names_it(self):
        with tempfile.TemporaryDirectory() as d:
            class P:
                work = Path(d)
            def prints(scenes):
                p = spec.build(edit(scenes), words(), Path(d), 8)
                return p, *render.key_segments(p, render.segments(p), [])
            p, pr, look = prints([{"id": "a"}, {"id": "b", "at": "the second"}])
            (P.work / "keep.json").write_text(json.dumps({"a": {"print": pr[0], "look": look, "pixels": {}, "files": {}}}))
            render.check_keeps(P, p, pr, look)
            p, pr, look = prints([{"id": "a"}, {"id": "b", "at": "the second", "camera": {"size": "close"}}])
            render.check_keeps(P, p, pr, look)
            p, pr, look = prints([{"id": "a", "camera": {"size": "close"}}, {"id": "b", "at": "the second"}])
            with self.assertRaises(Problem) as e:
                render.check_keeps(P, p, pr, look)
            self.assertIn("camera", str(e.exception))

    def test_one_different_frame_is_noticed(self):
        a = {str(n): f"h{n}" for n in range(60)}
        self.assertTrue(check.same_pixels(dict(a), a))
        self.assertFalse(check.same_pixels({**a, "30": "other"}, a))
        self.assertFalse(check.same_pixels({}, a))


class Motion(unittest.TestCase):
    def test_entrances_start_fast_and_land_softly(self):
        q = [engine.land(i / 100) for i in range(101)]
        self.assertAlmostEqual(q[0], 0, places=3)
        self.assertAlmostEqual(q[-1], 1, places=3)
        self.assertGreater(q[20], 0.45)
        self.assertLess(q[100] - q[90], 0.02)


if __name__ == "__main__":
    unittest.main()
