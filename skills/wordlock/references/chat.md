# Inside a normal chat, or any sandbox

Wordlock runs in the chat's own computer. Everything it needs comes from pip: ffmpeg, the drawing engine, the cut-out models and the English word aligner. The speech recogniser is the one part that downloads a model, and many sandboxes block that.

1. The user uploads the clip and, as text, **the exact script**. If the script is missing and Whisper cannot load, ask for it: without either there are no word times.
2. Copy the clip to a working folder you can write to, and run `WL setup` there. If one optional package fails, carry on; `setup` says what is lost. It also replaces the graphics-driver libraries a bare Linux machine lacks.
3. `WL listen clip.mp4 --script script.txt`. The timing line should say "aligned to your script". If it says "estimated", the script does not match the recording, or it is not English. Compare the two first.
4. If the user improvised, the script will not match. Ask them to paste what they really said (their phone or YouTube captions are fine).

## Keep commands short

A sandbox stops long commands and has few cores.
- Use `WL stills` for almost everything. It takes seconds.
- Start the render in the background and look in on it: `nohup python3 <skill>/scripts/wl.py render > render.log 2>&1 &`
- If it is stopped, run it again. Finished scenes are saved, so it carries on.
- Long clip? Edit the opening 30 to 60 seconds first, and show that.

Hand over `final.mp4` as a file the user can download. Large uploads are the usual limit: a 1080p phone clip of about a minute is a comfortable size.
