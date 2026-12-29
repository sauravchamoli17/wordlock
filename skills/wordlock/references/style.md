# Style: from references to numbers

"Add motion graphics" with no style gives the average of everything. Decide the look first, write it down once, and let every scene obey it.

## Read the references

Run `WL look` on them. It gives the colours with their share, brightness, contrast and seconds per shot. Then open the sheets. For each reference, write one line: **what I take from it, and what I leave**. Ask the user only if two references contradict each other.

Look for:
- **Type**: how many typefaces, how heavy, tight or loose, upper or lower case, how big against the frame. Is the second line different from the first?
- **Colour**: one accent or several? On what: a plate, a word, a line? Is the footage graded?
- **Placement**: behind the head, under the chin, edge to edge? What never gets covered?
- **Pace**: seconds per shot, and what changes on a cut.
- **Entrances**: do words rise, slide, or simply appear?

Mixing everything makes a mess. One reference leads; the others lend one thing each.

## Write it into `style`

```json
"style": {
  "ink": "#FFFFFF", "accent": "#D9482B", "plate": "#1F3FD6", "plate_ink": "#FFFFFF",
  "paper": "#F2F1EE", "paper_ink": "#141414",
  "fonts": {"display": "InterTight-Bold.ttf", "body": "InterTight-Medium.ttf",
            "serif": "InstrumentSerif-Italic.ttf", "condensed": "Archivo-CondensedExtraBold.ttf"},
  "title_role": "display", "title_case": "as-is", "title_max": 230, "enter": "letters", "radius": 36,
  "caption": {"show": true, "place": "below", "size": 56, "case": "lower", "plate": null, "shadow": true},
  "grade": {"exposure": 1.0, "contrast": 1.0, "saturation": 1.0},
  "depth": 0.45, "max_still": 2.6, "sound": false
}
```

Those are the defaults; write only what differs. `fonts` accepts a font file in the project folder or an installed family name. `depth` is how much more the person moves than the room. `sound` adds a soft whoosh on moving transitions. `max_still` is the longest stretch with nothing new before `check` complains: about 2.6 for a reel, 5 for long form.

Starting points when the user has no references:

| Look | Suits | Set |
|---|---|---|
| Clean editorial | Ideas, books, education | display + serif on a plate, one accent, lower-case captions |
| Hard poster | Opinions, fitness, news | `title_role: condensed`, `title_case: upper`, `enter: slam`, caption on a plate |
| Quiet premium | Founders, health, finance | small titles (`title_max` 150), `enter: fade`, no plate, `camera.amount` 0.04, longer scenes |

Choose colours from the footage: an accent that already exists in the shot (a jacket, a lamp) looks designed. One that fights the skin tone looks cheap. Avoid neon, glow and gradients unless a reference has them.

## The three movement rules

They are built in, so do not fight them.
1. **Fast in, soft landing, blur on the fast part.** No element moves at one flat speed.
2. **Depth.** On a push the room moves less than the person, and a title behind the head sits between them.
3. **On the word.** Entrances begin about two frames early, so the word can be read when it is heard.

## A paper storyboard

A phone photo of a pencil sketch beats a page of description. When you get one:
1. List the panels in reading order. For each: what is in front, what is behind, where the person stands, what the arrows say about movement.
2. Match every panel to the spoken line it belongs to. Handwritten words on a panel are usually spoken words or notes; if they are not in the transcript, they are notes and do not go on screen.
3. Choose the closest scene and element for each. Use `custom` for a panel that needs its own drawing. Do not swap an unusual idea for a standard one without saying so.
4. Run `WL stills` and compare panel by panel with the photo.
