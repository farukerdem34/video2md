# Live transcription + on-demand notes design

**Date:** 2026-12-01
**Status:** Approved (implementation pending)

## Intent

Attend a remote lecture/meeting, capture its system audio on macOS, and grow a timestamped
transcript in a file while it runs. The agent reads only the new transcript on demand and appends
notes to a user-named markdown file in the requested format (e.g. Obsidian callouts). The recorder
never writes notes.

## Goals

- New `video2md live` CLI mode, independent of the MCP server, macOS only.
- ScreenCaptureKit Swift helper compiled once with the Xcode CLT; streams 16 kHz mono Float32 PCM
  on stdout. No BlackHole, no audio rerouting; the user keeps hearing the call.
- Rolling 10 s windows with 2 s overlap; faster-whisper CPU int8, `small`, Turkish by default.
- Append-only `transcript.md` with `[HH:MM:SS]` elapsed timestamps, flushed per segment.
- `live-notes` skill and `/video2md:live` command: start/stop the recorder, incremental notes,
  a marker that records the last covered timestamp.

## Non-goals

- Microphone/room capture, saving the audio, MCP live tools, web/TUI.
- Automatic periodic note generation (notes are on demand).
- Word-level seam dedupe; segment-level dedupe is documented as a shortcut.

## Approaches considered

1. **Native Swift ScreenCaptureKit helper (chosen).** Zero install, no rerouting, keeps headphones
   working. Costs a compiled helper and a runtime Swift build.
2. **BlackHole + ffmpeg.** Smallest code, but requires a cask install and a Multi-Output Device so
   the user still hears the call.
3. **Mic only.** Zero setup, but cannot hear a remote call unless played through speakers.
4. **PyObjC + ScreenCaptureKit.** Avoids Swift, but PyObjC is not installed and async audio
   plumbing in Python is riskier than the small Swift helper.

## Architecture

```
sck_audio.swift (ScreenCaptureKit, audio-only)
        │ 16 kHz mono Float32 LE on stdout
        ▼
video2md live ── rolling windows (10 s / 2 s overlap)
        │        faster-whisper WhisperModel (CPU int8), VAD, greedy
        ▼
./transcript.md  (append one line per segment, flush)
        │
        ▼ on "update notes"
./notes.md       (agent appends callouts; marker tracks progress)
```

- `src/video2md/live.py` — CLI, PCM reader, window loop, transcript writer, helper compile/spawn.
- `src/video2md/helpers/sck_audio.swift` — capture helper.
- `src/video2md/__main__.py` — dispatch `live` vs MCP stdio (unchanged with no args).
- `skills/live-notes/SKILL.md`, `commands/live.md` — agent workflow.

## Key decisions

- **Capture clarity over cleverness:** validate the AudioStreamBasicDescription (Float32, LE,
  16 kHz, mono) and fail loudly rather than converting or emitting garbage.
- **CPU int8 default:** measured ~10× realtime for `small` on this Mac. MPS float16 works but is
  experimental; available via `--device mps`.
- **Two files, one writer each:** transcript and notes never share a file.
- **Elapsed audio time, not wall clock:** timestamps stay correct across silence and sleep gaps;
  the session header carries the wall-clock start.
- **No new Python audio dependency:** faster-whisper accepts a 16 kHz float32 numpy array directly.
- **No MCP changes:** the recorder is a separate process that can outlive an agent turn; the agent
  reads the file.

## Open items

- First real run must confirm the SCK runtime format and that TCC attributes to the parent terminal
  app.
- Swift helper is uncompiled until implementation; minor Swift 6 diagnostics may need adjustment.
- CI is Linux; the compile test is macOS-only and skipped there.
