# Example: 22 seconds, 6 scenes

The edit in the project's demo. Run it from this folder:

```bash
python3 ../../skills/wordlock/scripts/wl.py setup
python3 ../../skills/wordlock/scripts/wl.py listen clip.mp4 --script script.txt
python3 ../../skills/wordlock/scripts/wl.py stills
python3 ../../skills/wordlock/scripts/wl.py render
```

Then change one scene in `edit.json` and render again: only that scene is redrawn.

Footage and picture: NASA. See [THIRD_PARTY.md](../../THIRD_PARTY.md).
