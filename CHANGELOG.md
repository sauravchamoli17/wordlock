# Changelog

## 1.1.0

A quality pass: every example was inspected frame by frame, and what looked wrong was fixed in the tool.

- **Cleaner cut-outs.** On a new background the edge takes its colour from the speaker, so the old room no longer shows as a dark rim around the hair. A logo or lamp that the model mistook for the speaker is recognised as wall and no longer flickers in.
- **Titles wait for their own words.** "the ionosphere" no longer starts on an earlier "the". Plates open word by word instead of standing there empty.
- **No more lost captions.** A caption with little room moves, or splits in two; if it still does not fit, you are told. Captions are larger, their rows are balanced, they read on busy pictures, and they do not repeat a counter's number.
- **Titles behind the head stay readable** when the speaker sways: the check uses the moments the title is on screen.
- **Cleaner transitions.** A zoom no longer shows two titles at once, and a window uncovers the list instead of sliding under it.
- **Better use of 4:5** and of the space under a window.
- **Two new checks:** a title left hanging unfinished, and more than 3 seconds of speech with nothing to read.

## 1.0.0

First release: word-exact timing from Whisper and a forced aligner, cutting by word, titles behind the head, captions, lists, counters, cards, typed boxes, custom drawings, locked scenes and a check that measures the finished file.
