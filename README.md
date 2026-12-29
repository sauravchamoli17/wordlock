# Wordlock: a Claude skill that edits talking-head videos

**Give Claude one raw clip of someone talking. Get back a finished reel, Short, TikTok or YouTube hook, with every title, caption and picture landing on the exact word.**

[![test](https://github.com/sauravchamoli17/wordlock/actions/workflows/test.yml/badge.svg)](https://github.com/sauravchamoli17/wordlock/actions/workflows/test.yml) [![MIT licence](https://img.shields.io/badge/licence-MIT-111111)](LICENSE)

![Left: the raw clip. Right: the finished edit, with titles behind the speaker's head, captions, a picture card and a list that build as each word is said](docs/demo.webp)

<sub>Left, the raw clip. Right, what came out, with no hand-placed keyframes. [Watch it with sound](docs/demo.mp4). Footage: NASA, which does not endorse this project ([credits](THIRD_PARTY.md)).</sub>

- **On the word.** You never type a timestamp. Things point at spoken words, so when a cut moves, everything follows.
- **Text behind the head.** The speaker is cut out on your own computer, and a title only goes behind them if it can still be read.
- **Say "keep that one".** Scenes you like are locked and stay identical, frame for frame, while the rest changes.
- **It checks its own work.** It measures the finished MP4: sync, contrast, covered faces, unsafe areas, words nobody said, loudness.
- **Local and free.** No API key, no subscription, no upload, no browser engine.

## More films it made

<table>
<tr>
<td colspan="2"><img src="docs/space-weather.webp" width="100%" alt="Widescreen YouTube hook: a title beside the speaker, a solar flare, a list that builds, a counter that stops on 22,000 miles, the Earth"></td>
</tr>
<tr>
<td colspan="2"><b>Widescreen hook.</b> Counter, list, side windows. <a href="docs/space-weather.mp4">Watch with sound</a> · <a href="examples/space-weather/edit.json">edit file</a></td>
</tr>
<tr>
<td width="42%"><img src="docs/much-faster.webp" width="100%" alt="Vertical short with huge condensed type behind the speaker, who is cut out on flat colour"></td>
<td><img src="docs/ionosphere.webp" width="100%" alt="4:5 feed post on a dark ground with small titles that fade in behind the speaker's head"></td>
</tr>
<tr>
<td><b>Poster type, 9:16.</b> Same raw interview as the one above. <a href="docs/much-faster.mp4">Watch</a> · <a href="examples/much-faster/edit.json">edit file</a></td>
<td><b>Quiet, 4:5.</b> <a href="docs/ionosphere.mp4">Watch</a> · <a href="examples/ionosphere/edit.json">edit file</a></td>
</tr>
</table>

<sub>All made from raw NASA interview clips with the files in <a href="examples">examples</a>.</sub>

## Install

**Claude Code**

```
/plugin marketplace add sauravchamoli17/wordlock
/plugin install wordlock@wordlock
```

**Claude app (claude.ai or desktop chat).** Download [`wordlock.zip`](https://github.com/sauravchamoli17/wordlock/releases/latest/download/wordlock.zip) and upload it under Settings, in the Skills section. Code execution has to be on.

**Codex, Cursor and other agents that read skills**

```bash
npx skills add sauravchamoli17/wordlock
```

You need Python 3.10 or newer. The first run installs the rest.

## Use it

Put your clip in a folder and say what you want:

> Edit clip.mp4 into a reel. The script is in script.txt. I like the big type in ref1.png and the pace of ref2.mp4.

Then talk to it like an editor:

> Keep the hook and the list. The third scene feels empty: put a picture of the book there.

The script is optional, but it gives the best timing and spelling. Style references are optional too. For a complex widescreen hook, a phone photo of a pencil storyboard works better than a page of description.

**Try it without your own clip:** [`examples`](examples) has all four films, ready to run and change.

## How it works

Claude directs. The scripts do the exact parts.

| Step | What happens |
|---|---|
| `listen` | Finds every word and its start time, and marks fillers, repeats and earlier takes |
| `look` | Measures your references: colours, contrast, pace |
| `stills` | A picture of every scene in seconds, before any rendering |
| `render` | Draws the scenes in parallel, and only the ones that changed |
| `check` | Measures the finished file and says FAIL, LOOK or ok |
| `keep` | Locks scenes. A change that would touch one is refused, with the reason |

A scene is a few lines, with a word where other tools want a time:

```json
{"id": "steps", "at": "Be curious", "in": "morph", "speaker": "card",
 "elements": [{"type": "list", "items": ["Be curious", "Open mind", "Ask questions"]}]}
```

There are titles, lists, picture cards that shrink out of the way, counters, typed message boxes, full-screen media, new backgrounds behind the real speaker, whips, zooms and morphs. Anything else can be drawn with a small Python function. All options: [edit-file.md](skills/wordlock/references/edit-file.md).

## How exact is "on the word"?

Speech recognisers are good at which words were said and less good at when. Wordlock uses Whisper for the first and a forced aligner for the second. We measured both against recordings where every start is known:

| Method | Half of the words within | 95 % within | Worst |
|---|---|---|---|
| Whisper small, alone | 163 to 172 ms | 305 to 418 ms | 592 ms |
| **Wordlock's default** | **20 to 28 ms** | **40 to 47 ms** | **101 ms** |

One video frame is 33 ms. This is two computer voices, 52 separate words each: easier than real speech, so read it as a comparison, not a promise. Run it yourself with [`tests/timing_benchmark.py`](tests/timing_benchmark.py).

And in the finished films, measured from the MP4's own pixels against those word times:

| Film | Words timed | Median | 95 % within |
|---|---|---|---|
| Demo | 33 of 52 | 17 ms early | 45 ms |
| Widescreen hook | 51 of 64 | 20 ms early | 37 ms |
| Poster type | 24 of 29 | 28 ms early | 73 ms |
| Quiet | 23 of 26 | 23 ms early | 50 ms |

The other words sat inside a transition or could not be read by the checker. It lists them, so you can look.

![Contact sheet of the demo's six scenes, written by the check step](docs/check-sheet.jpg)

## Good to know

- **Exact timing is English only for now.** Other languages use Whisper's own times, and the tool says so.
- **Tested on** macOS (Apple Silicon) and, on every push, Ubuntu and macOS runners. Windows and the claude.ai sandbox are not tested yet: [tell us](https://github.com/sauravchamoli17/wordlock/issues) how it goes.
- **One speaker at a time.** Anything shaped like a person counts as a person, even a spacesuit on a stand.
- **It cannot judge taste or hear.** It measures sound levels and sync. Watch the result before you post it.
- **B-roll is up to you:** your own files, free archives, or a generator you connected. Wordlock never spends credits by itself.

### When something else fits better

- You want many ready-made looks to choose from: [ghost-editor](https://github.com/kurbaitaev/ghost-editor) and [reels-edit](https://github.com/ryansimmpson/reels-edit) have far more styles.
- You want it to learn one creator's style into a library: [recut](https://github.com/Romeoonchain/recut).
- You want films made from scratch, with no speaker: [HyperFrames](https://github.com/heygen-com/hyperframes) or Remotion.

## Questions

**Can Claude really edit video?** Yes, through code. Claude plans the scenes, these scripts draw and join them, and FFmpeg writes the MP4.

**Do I need After Effects, Premiere or CapCut?** No. You can still take the MP4 and the `.srt` into any of them.

**Does my video leave my computer?** Not through Wordlock: it cuts, draws and renders locally, and only downloads its tools and the Whisper model. In a chat on claude.ai you upload the clip to Claude. In any app, Claude sees the stills and the words it works with.

**Which sizes?** 9:16, 16:9, 4:5, or any even width and height, at 24 to 60 frames a second.

## Contributing

Clips that break it are the most useful thing you can send. See [CONTRIBUTING.md](CONTRIBUTING.md).

The workflow was inspired by [a video by kaye.creatives](https://www.youtube.com/watch?v=exDMmwHpd7Q) about editing with Claude. The code here is written from scratch and is not connected with them.

MIT licence. Fonts, models and footage have their own terms: [THIRD_PARTY.md](THIRD_PARTY.md).
