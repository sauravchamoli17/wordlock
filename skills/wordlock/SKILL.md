---
name: wordlock
description: Edit a real talking-head video into a finished reel, Short, TikTok or YouTube hook with motion graphics that land on the exact spoken word. Cuts pauses and retakes, puts big titles behind the speaker's head, adds word-by-word captions, lists, counters, picture cards and camera moves, matches the user's style references or paper storyboard, and measures the finished file. Runs locally, or inside a normal Claude chat, with no API key. Use for "edit this video", "edit my reel", "add motion graphics", "add captions", "text behind my head", "cut the pauses", "make it look like this reference", "fix scene 3 but keep the rest". Not for videos without speech or fully AI-generated films.
license: MIT
---

# Wordlock

One talking video in, one finished edit out. You direct: what the viewer should see on which word. The scripts do the cutting, the cut-out, the layout, the easing, the blur, the sound level and the measuring.

`WL` below means `python3 <this skill's folder>/scripts/wl.py`. Work in the user's project folder. Never edit files in the skill folder for one job.

## What you need from the user

1. The raw clip.
2. The exact script, if they have it. It fixes names, and in a chat without network it is what times the words.
3. Style references: pictures, videos, a brand page. And, for each, what they like about it.
4. For a complex widescreen hook: a photo of a pencil storyboard.

Only the clip is required. If the rest is missing, say in one line what you will assume, and go on. Do not stop to ask for a style: pick one that suits the footage and the topic, and name it.

## The steps

### 1. Set up, once
`WL setup`. It installs what is missing and says which tools it found. If it asks for a private Python, make it and use that Python from then on. In claude.ai or another sandbox, read [references/chat.md](references/chat.md) first.

### 2. Listen
`WL listen clip.mp4 --script script.txt`

It prints every word with a number (`@41`) and marks fillers, repeated words and earlier takes in [brackets]. Then:
- Look at `work/footage.jpg`. Is it one person? How much empty space is above and beside them? Is the wall plain?
- Read the transcript as an editor. The best opening line is often not the first one said. Put the ranges to keep, in spoken order, in `take`.
- Fix a misheard name by running listen again with a corrected `--script`, not by typing different words on screen.

### 3. Lock the style before you plan any scene
`WL look ref1.mp4 ref2.png`, then open the sheets it makes and look at them yourself. Write the result into `style` in `edit.json`: two or three fonts, one accent colour, how titles enter, how captions sit. Read [references/style.md](references/style.md). It also covers reading a paper storyboard.

Take ideas from a reference, never its footage, music or logo.

### 4. Plan on the words
Go through the transcript line by line and ask what the viewer pictures at that moment. That picture is the scene. Write scenes in `edit.json`. All options: [references/edit-file.md](references/edit-file.md).

```json
{"id": "myth", "at": "Creativity is", "camera": {"size": "medium", "move": "push"},
 "elements": [{"type": "title", "place": "behind", "text": ["Creativity", {"text": "is not random", "role": "serif", "plate": true}]}]}
```

There is nowhere to type a time. A scene starts `at` a spoken phrase, an element lands `on` a spoken word, and title words find their own words. If a cut moves everything, everything follows.

What makes it good:
- **The first two seconds decide.** Movement plus the topic word on screen, straight away.
- **Something new every 1 to 2.5 seconds** in a reel, less often in long form. New means a new picture, size or idea, not a wobble.
- **Show, do not label.** For "a hundred and forty rockets", a counter. For three steps, a list. For a person or place, a real picture. A title that repeats the caption is a wasted scene.
- **Change the shot size** between scenes: wide, medium, close. Never the same layout twice in a row.
- **It must work with the sound off.** Keep captions on wherever a title or list does not already carry the sentence, list scenes included.
- **Leave one calm moment.** A bare close-up makes the next graphic hit.
- **Only what was said.** No invented numbers, quotes, logos or calls to action.

Missing a picture? [references/broll.md](references/broll.md) covers free archives, generated B-roll through a connected tool, and asking before spending credits.

### 5. Look before you render
`WL stills`, then open `work/stills.jpg`. It takes seconds. Read the notes it prints: they tell you when a title could not go behind the head, when no face was found, or when a caption had no room. Fix and repeat until each scene reads at a glance.

### 6. Render and measure
`WL render --draft` for a fast half-size pass, `WL render` for the real one. Both finish with `check`, which measures the MP4 itself:
- **FAIL**: fix it. Do not deliver with a FAIL.
- **LOOK**: open `work/sheet.jpg` and decide. Say so if you leave one.

Then look at `work/sheet.jpg` yourself. The numbers cannot see that something is dull, cramped or off topic. Look closest at: the hair edge on a new background, a title waiting half finished, a scene with a large empty area, the frames around a transition. Ask: would I keep watching? Improve the weakest scene once before you show anyone.

### 7. Deliver, then iterate without breaking anything
Send `final.mp4` (and `final.srt`). Say what you chose, what you left out and what you could not check: you can measure the sound but not hear it.

When notes come back:
1. Lock what they liked: `WL keep hook steps`.
2. Change only the scenes they named.
3. `WL render`. Only changed scenes render again. Kept scenes come out identical, frame for frame, and `check` proves it. If your change would touch a kept scene, the render refuses and says why. Then choose another way, or ask; release a scene only if the user agrees (`WL keep --release hook`).

## Rules

- The voice is always the real recording, in the order it was said. Do not cut words so that the meaning changes.
- Never generate or alter the speaker's face, body or voice.
- Nothing private on screen: check references and screenshots for names, emails and tokens.
- Real people and events only in real pictures, with the source noted.
- Say where each outside picture came from when you deliver.

## If something goes wrong

| You see | Do |
|---|---|
| "is not said here" | The message lists what was heard. Use those words, or `word#2` for the second time it is said, or `@41`. |
| Title moved below the face | No readable space behind the head. Fewer or shorter words, `"size": "wide"`, or accept it. |
| Timing: Whisper alone, or estimated | Not exact. Get the script, or check the sync by eye and tell the user. |
| The cut-out includes something else | Anything shaped like a person counts, such as a mannequin or a poster. Frame tighter, or put titles beside the head instead. |
| No face found | Look at the stills and set `camera.x` and `camera.y`. |
| A scene no element type can draw | Write it in Python: `custom` in the edit file guide. |
| The render was cut off | Run it again. Finished scenes are kept. |
