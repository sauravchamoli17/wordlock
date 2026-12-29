# The edit file

`edit.json`, next to the clip. Unknown settings are refused with the list of known ones, so a typo never passes silently.

```json
{
  "size": [1080, 1920],
  "fps": 30,
  "take": ["12-40", "3-11", "44-90"],
  "style": {"accent": "#D9482B"},
  "music": {"file": "bed.mp3", "level": -32},
  "scenes": []
}
```

| Setting | Meaning |
|---|---|
| `size` | `[1080, 1920]` reel, `[1920, 1080]` YouTube, `[1080, 1350]` feed |
| `take` | Word numbers to keep, from `listen`, in the order you want them. `"auto"` keeps everything except the suggested cuts |
| `max_pause` | Silences longer than this many seconds are cut. Default 0.34. Raise to 0.6 for a calm speaker |
| `music` | Optional. `level` is in dB; it ducks under the voice by itself. Use only music the user has the rights to |

Jump cuts hide themselves: every second piece is punched in slightly.

## Pointing at a word

| Write | Means |
|---|---|
| `"open"` | The first time "open" is said in this scene |
| `"open mind"` | The word "open" where "open mind" is said |
| `"open#2"` | The second time |
| `"@41"` | Word 41 of the transcript |

## Scene

```json
{"id": "steps", "at": "First you", "speaker": "card", "window": "bottom", "in": "morph",
 "camera": {"size": "medium", "move": "push", "amount": 0.07},
 "captions": false, "elements": []}
```

| Setting | Options |
|---|---|
| `at` | Phrase the scene starts on. Not needed for the first scene. Scenes go in spoken order |
| `speaker` | `full` the shot itself, `card` a rounded window, `cutout` the person on a `background`, `hidden` graphics only |
| `window` | For `card`: `top` or `bottom` (tall), `left` or `right` (wide) |
| `background` | `"#EFECE4"`, `{"gradient": ["paper", "accent"]}`, `{"image": "street.jpg"}`, `{"video": "lab.mp4"}` |
| `camera.size` | `wide`, `medium`, `close`. Measured from the face, so it always frames the person |
| `camera.move` | `push`, `pull`, `hold`, `drift-left`, `drift-right`. The room moves less than the person: that is the depth |
| `camera.x`, `camera.y` | Shift the framing, as a fraction of the screen, such as `0.1` |
| `in` | How it arrives: `cut`, `whip-left`, `whip-right`, `whip-up`, `zoom`, or `morph` (the full shot shrinks into the window) |
| `captions` | `true`, `false`, or a place: `below`, `bottom`, `left`, `right`. They move out of the way of titles and cards, and leave out words that a title or counter already shows |
| `shade` | `true` or 0 to 1. Darkens top and bottom so text reads on a bright shot |

Use one kind of transition for most changes and keep `zoom` or a whip for turning points. Plain cuts are fine.

## Elements

Every element needs `on` (a title and a list find their own words). `until` is optional: a word it leaves on. `place` is optional.

**title**: big words, each arriving as it is said.
```json
{"type": "title", "place": "behind", "enter": "letters",
 "text": ["Creativity", {"text": "is not random", "role": "serif", "plate": true, "mark": "underline"}]}
```
- `place`: `behind`, `above`, `below`, `top`, `bottom`, `center`, `left`, `right`. Behind looks for a height where the head overlaps the words and every letter can still be read. On a plain wall, or with `"speaker": "cutout"`, it adds headroom if there is none.
- Per line: `role` (`display`, `serif`, `condensed`, `body`), `plate`, `scale`, `color`, `fill` (stretch to full width), `case`, `mark`, `on`. A line starts where the whole line is said, so "the ionosphere" does not land on an earlier "the". A plate opens word by word. A `mark` in the colour of the clothes behind it disappears: use a plate there.
- `enter`: `letters` rise, `slide`, `slam`, `fade`.
- Keep it to 1 to 5 words. Words that were not said fail the check; add `"unsaid_ok": true` only for a label the user wants.

**list**: `{"type": "list", "items": ["Collect", {"text": "Chew", "on": "chew on"}]}`. Each row lands on its word and older rows dim. Best with `"speaker": "card"`.

**card**: a picture or clip in a tilted frame. `{"type": "card", "src": "book.jpg", "on": "book", "place": "right"}`. Add `"shrink": "word"` and it opens full screen first, then steps aside on that word. Options: `scale`, `ratio`, `tilt`.

**media**: a picture or clip, full screen, with a slow push. `{"type": "media", "src": "archive.jpg", "on": "nineteen forty", "until": "professor"}`

**counter**: `{"type": "counter", "from": 2026, "to": 1940, "on": "nineteen forty"}`. Rolls and stops on the word. Options: `prefix`, `suffix`, `decimals`, `group`, `begin`, `place`.

**typed**: a message box that types itself. `{"type": "typed", "text": "Edit this video", "on": "edit", "send": "done"}`

**custom**: anything else. Draw it with [skia-python](https://kyamagu.github.io/skia-python/).
```json
{"type": "custom", "file": "timeline.py", "function": "draw", "on": "timeline", "options": {"tracks": 3}}
```
```python
def draw(c, t, ctx):                       # t = seconds since the word
    u, W, H = ctx["u"], ctx["W"], ctx["H"]  # u = 1 at 1080 px, so sizes scale
    p = ctx["land"](t / 0.4)                # land, glide, snap, leave: 0 to 1, eased
    x = -600 * u + 700 * u * p
    c.drawRoundRect(ctx["rect"](x, H * 0.6, 600 * u, 90 * u), 14 * u, 14 * u, ctx["paint"](ctx["style"]["accent"]))
    c.drawString("take 2", x + 24 * u, H * 0.6 + 60 * u, ctx["font"]("display", 48 * u), ctx["paint"]("#FFFFFF"))
```
`ctx` also has `face` (x, y, width, height), `safe` (left, top, right, bottom), `life` (seconds until it ends), `options`, `picture(path)`, `cover(canvas, picture, box)` and `word("said")`, the time of another word on the same clock. Motion blur is added for you on arrival. The drawing must depend only on `t`: no randomness without a fixed seed. Run `stills --per 6` while you build it.
