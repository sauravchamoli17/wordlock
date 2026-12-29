# Examples

Four finished edits. Each folder has the edit file, the script and the pictures, so you can see exactly what makes a film.

| Folder | Format | Look |
|---|---|---|
| [`school-year`](school-year) | 9:16, 22 s | Clean, one accent, titles behind the head |
| [`much-faster`](much-faster) | 9:16, 12 s | Hard poster type, speaker cut out on flat colour |
| [`space-weather`](space-weather) | 16:9, 28 s | YouTube hook with a counter, a list and side windows |
| [`ionosphere`](ionosphere) | 4:5, 29 s | Quiet: small titles that fade, dark ground |

`much-faster` and `space-weather` are cut from the same raw interview.

Run one from its folder:

```bash
python3 ../../skills/wordlock/scripts/wl.py setup
python3 ../../skills/wordlock/scripts/wl.py listen clip.mp4 --script script.txt
python3 ../../skills/wordlock/scripts/wl.py render
```

The clip for `school-year` is here. The other three are in [`examples.zip`](https://github.com/sauravchamoli17/wordlock/releases/latest/download/examples.zip) with the latest release, to keep the repository small.

Then change one scene in `edit.json` and render again: only that scene is redrawn.

All footage and pictures: NASA. See [THIRD_PARTY.md](../THIRD_PARTY.md).
