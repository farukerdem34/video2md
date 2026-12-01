---
description: Start live system-audio transcription and update notes. Usage: /video2md:live [transcript.md] [notes.md]
argument-hint: [transcript.md] [notes.md]
---

You are running the video2md live transcription workflow. Adopt the `live-notes` skill.

Arguments: $ARGUMENTS
- First token (optional): transcript `.md` path. Default `./transcript.md`.
- Second token (optional): notes `.md` path. Default `./notes.md`.

1. If a recorder is already running for this transcript, do not start another.
2. Start `video2md live --out <transcript>` in the background and record its PID. Default options:
   `--language tr --model small`. If the user asked to limit capture, append `--app <name>`
   (repeatable; name, bundle id, or substring) or `--window-title <text>` (one on-screen window);
   the two are mutually exclusive, and with neither all system audio is captured. A non-matching
   selector exits 1 and lists candidates on stderr.
3. Report the transcript path, the notes path, the first-run compile/model warning, the macOS Screen
   Recording permission requirement, and how to stop (`kill -INT <pid>`).
4. Do not write notes in this command. Notes are written only when the user asks to update them,
   following the `live-notes` skill.
