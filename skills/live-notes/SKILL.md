---
name: live-notes
description: Use when starting or stopping a live lecture/meeting transcript or when the user asks to update notes from an in-progress transcript. Covers background recorder launch, Screen Recording permission, incremental reads, destination/format rules, and never clobbering existing notes.
---

# Live notes

You manage a live system-audio transcription session and turn the growing transcript into notes on
demand. The recorder writes only the transcript; you write only the notes file.

## Start

Run the recorder in the background so the session stays responsive:

```bash
uvx --from git+https://github.com/farukerdem34/video2md video2md live --out ./transcript.md --language tr --model small
```

- Use the harness background mode (or `nohup ... > /tmp/video2md-live.log 2>&1 & echo $!`). Record
  the PID; do not block waiting for it.
- Transcript path: the user's `--out` if given, else `./transcript.md`. Notes path: the user's file,
  else `./notes.md`. Confirm both paths before starting.
- To limit capture, add `--app <name>` (repeatable; name, bundle id, or substring) or
  `--window-title <text>` (one on-screen window). They are mutually exclusive; with neither, all
  system audio is captured. A non-matching selector exits 1 and lists candidates on stderr.
- The first run compiles the Swift helper (~10–30 s) and may download the `small` model (~500 MB)
  before capture begins. Tell the user.
- Requires macOS 13+, Xcode Command Line Tools, and Screen Recording permission.

## Permission

If the log contains `Screen Recording permission denied`, `-3801`, or the helper exits 2:

1. Open System Settings → Privacy & Security → Screen & System Audio Recording.
2. Enable the terminal app (or the app hosting the agent), not a helper binary.
3. Quit and reopen that terminal/app, then relaunch the recorder.

Do not retry in a loop; the user must grant permission.

## Update notes (only when asked)

1. Read the transcript file.
2. Find the last marker in the notes file:
   `<!-- video2md-live: session=<ISO> through=<HH:MM:SS> -->`.
   - Same session: process only lines whose `[HH:MM:SS]` is greater than `through`.
   - A newer `## Session` header in the transcript: start from that session's beginning.
   - No marker: process the whole transcript once.
3. Append a new dated section to the notes file in the exact format the user asked for (for example
   Obsidian callouts: `> [!note]`, `> [!warning]`, `> [!todo]`). Preserve their language and style.
4. Update only the agent-owned marker line. Never truncate, rewrite, reorder, or reformat existing
   notes, and never edit the transcript file.
5. Timestamps are elapsed captured-audio time, not wall clock. Use the session header if an absolute
   time is needed; never invent times across machine sleep.

If nothing new has been transcribed, say so and leave the notes untouched.

## Stop

Run `kill -INT <pid>` (or Ctrl-C if the recorder is in the foreground). Confirm the footer line
appears (`_(session ended …, captured …)_`) and the process exited. Then offer a final notes update.
Never run two recorders into the same transcript; there is no file lock.
