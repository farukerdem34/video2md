# Live Transcription + On-Demand Notes Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add a macOS `video2md live` recorder that captures system audio via ScreenCaptureKit and appends a timestamped transcript, plus an agent skill that appends notes to a user-named file on demand.

**Architecture:** A Swift helper streams 16 kHz mono Float32 PCM on stdout; `live.py` turns it into rolling windows for faster-whisper and appends `[HH:MM:SS]` lines to an append-only markdown file. The agent reads only new lines and writes notes to a separate file, tracked by an HTML-comment marker.

**Tech Stack:** Python 3.10–3.12, numpy, faster-whisper, Swift 6 + ScreenCaptureKit, pytest, hatchling/uv.

**Spec:** `docs/superpowers/specs/2026-12-01-live-transcription-design.md`

## Global Constraints

- Python `>=3.10,<3.13`; live mode is macOS 13+ only. Linux CI must pass without Swift or model downloads.
- No new runtime dependency beyond explicitly declaring `numpy>=1.24` (already present transitively).
- Do not modify `transcribe.py`, `media.py`, `jobs.py`, `server.py`, or `cache.py` behavior. The no-arg `video2md` MCP stdio path must stay identical.
- Defaults: `--model small`, `--language tr`, `--device cpu`, `--compute-type int8`, `--window 10`, `--overlap 2`, `--out transcript.md`.
- Transcript timestamps are elapsed captured-audio time, always `HH:MM:SS`. Transcript files are append-only; never truncate or rewrite.
- Notes marker format: `<!-- video2md-live: session=<ISO> through=HH:MM:SS -->`.
- All whitespace inside a segment collapses to single spaces so one segment is one markdown line.

## Review Focus

- **Permission denied / no prompt:** must exit 2 with terminal-app guidance and leave no empty transcript file.
- **Helper dies mid-session:** already-flushed lines survive, footer records the reason, exit 1.
- **Overlap seams:** no duplicated lines; a word at a seam may be dropped and is documented as a shortcut.
- **Long session / machine sleep:** timestamps stay audio-relative; buffered audio is capped at 120 s; fall-behind warns once.
- **Unexpected SCK sample format:** the helper exits loudly; Python never writes garbage audio.

---

### Task 1: Transcript writer and timestamp formatting

**Files:**
- Create: `src/video2md/live.py`
- Create: `tests/test_live.py`

**Interfaces:**
- Consumes: nothing.
- Produces: `SAMPLE_RATE: int = 16000`; `format_timestamp(seconds: float) -> str`;
  `TranscriptWriter(path: Path)` with `ensure_session(started: datetime) -> None`,
  `segment(start: float, text: str) -> None`, `footer(captured_seconds: float, reason: str | None = None) -> None`,
  `close() -> None`, property `is_open -> bool`.

- [ ] **Step 1: Write the failing tests**

```python
# tests/test_live.py
from datetime import datetime, timezone

from video2md.live import TranscriptWriter, format_timestamp


def test_format_timestamp():
    assert format_timestamp(0) == "00:00:00"
    assert format_timestamp(7.9) == "00:00:07"
    assert format_timestamp(3661.2) == "01:01:01"
    assert format_timestamp(-3) == "00:00:00"


def test_writer_is_append_only_and_line_flushed(tmp_path):
    p = tmp_path / "t.md"
    w = TranscriptWriter(p)
    assert not p.exists()
    w.ensure_session(datetime(2026, 12, 1, 19, 5, 30, tzinfo=timezone.utc))
    assert p.read_text().startswith("# Live transcript\n")
    assert "## Session 2026-12-01T19:05:30+00:00" in p.read_text()
    w.segment(0, "Merhaba,   bugün\ntoplantı")
    assert p.read_text().endswith("- [00:00:00] Merhaba, bugün toplantı\n")
    w.footer(12.5, "helper exited 1")
    assert "captured 00:00:12" in p.read_text()
    assert "capture stopped: helper exited 1" in p.read_text()
    w.close()

    w2 = TranscriptWriter(p)
    w2.ensure_session(datetime(2026, 12, 1, 20, 0, 0, tzinfo=timezone.utc))
    w2.segment(0, "ikinci")
    w2.close()
    text = p.read_text()
    assert text.count("## Session") == 2
    assert "Merhaba" in text and "ikinci" in text


def test_writer_footer_without_session_creates_nothing(tmp_path):
    p = tmp_path / "t.md"
    w = TranscriptWriter(p)
    w.footer(1.0)
    w.close()
    assert not p.exists()
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `uv run pytest tests/test_live.py -v`
Expected: FAIL with `ModuleNotFoundError` or missing `TranscriptWriter`.

- [ ] **Step 3: Implement in `src/video2md/live.py`**

`format_timestamp` floors non-negative seconds to `HH:MM:SS` (hours may exceed 99). `TranscriptWriter`
opens lazily in `ensure_session` with `open(path, "a", encoding="utf-8", buffering=1)`, creates
parent dirs, writes `# Live transcript\n\n` only when the file is new, then
`## Session {started.isoformat()}\n\n`. `segment` collapses whitespace, skips empty text, writes
`- [{format_timestamp(start)}] {text}\n`, and flushes. `footer` writes only if a session is open:
`\n_(session ended {now.isoformat()}, captured {format_timestamp(captured)}{", capture stopped: " + reason if reason else ""})_\n`.
`is_open` is `self._fh is not None`.

- [ ] **Step 4: Run tests to verify they pass**

Run: `uv run pytest tests/test_live.py -v`
Expected: PASS (3 tests).

- [ ] **Step 5: Commit**

```bash
git add src/video2md/live.py tests/test_live.py
git commit -m "feat(live): add transcript writer and timestamp formatting"
```

---

### Task 2: PCM reader

**Files:**
- Modify: `src/video2md/live.py`
- Modify: `tests/test_live.py`

**Interfaces:**
- Consumes: `SAMPLE_RATE`.
- Produces: `PcmReader(fd: int, *, sample_rate: int = SAMPLE_RATE, max_seconds: float = 120.0)` with
  `start()`, `available() -> int` (samples), `peek(n: int) -> np.ndarray`, `peek_all() -> np.ndarray`,
  `consume(n: int) -> None`, `total_seconds() -> float`, properties `start_seconds -> float` and
  `eof -> bool`.

- [ ] **Step 1: Write the failing tests**

```python
import os
import struct
import time

import numpy as np

from video2md.live import PcmReader


def _open_reader(tmp_path, data: bytes, **kwargs):
    path = tmp_path / "pcm.bin"
    path.write_bytes(data)
    fd = os.open(path, os.O_RDONLY)
    reader = PcmReader(fd, **kwargs)
    reader.start()
    return reader


def _wait_eof(reader):
    for _ in range(200):
        if reader.eof:
            return
        time.sleep(0.01)
    raise AssertionError("reader did not reach EOF")


def test_pcm_reader_handles_partial_frame_and_timestamps(tmp_path):
    reader = _open_reader(tmp_path, struct.pack("<ff", 0.5, -0.5) + b"\x00")
    _wait_eof(reader)
    assert reader.available() == 2
    np.testing.assert_allclose(reader.peek_all(), [0.5, -0.5], atol=1e-6)
    assert reader.start_seconds == 0.0
    reader.consume(1)
    assert reader.available() == 1
    assert reader.start_seconds == pytest.approx(1 / 16000)
    assert reader.total_seconds() == pytest.approx(2 / 16000)


def test_pcm_reader_drops_oldest_when_buffer_exceeds_max(tmp_path):
    data = np.zeros(16000 * 2, dtype="<f4").tobytes()
    reader = _open_reader(tmp_path, data, max_seconds=1.0)
    _wait_eof(reader)
    assert reader.available() <= 16000
    assert reader.start_seconds > 0
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `uv run pytest tests/test_live.py -v -k pcm`
Expected: FAIL with `ImportError` for `PcmReader`.

- [ ] **Step 3: Implement `PcmReader` in `src/video2md/live.py`**

Daemon thread reads `os.read(fd, 65536)`; carry a partial 4-byte tail between reads and ignore it at
EOF; decode `<f4`; append under a `threading.Lock`. When the buffer exceeds `max_seconds * sample_rate`,
drop from the front, advance a `_start_samples` counter, and warn once on stderr
(`transcription is falling behind; dropped N seconds`). `peek` returns a copy; `consume` slices and
advances `_start_samples`. `total_seconds = (_start_samples + len(buffer)) / sample_rate`.

- [ ] **Step 4: Run tests to verify they pass**

Run: `uv run pytest tests/test_live.py -v -k pcm`
Expected: PASS (2 tests).

- [ ] **Step 5: Commit**

```bash
git add src/video2md/live.py tests/test_live.py
git commit -m "feat(live): add bounded PCM reader with audio-relative timestamps"
```

---

### Task 3: Window emission, transcription call, and run loop

**Files:**
- Modify: `src/video2md/live.py`
- Modify: `tests/test_live.py`

**Interfaces:**
- Consumes: `TranscriptWriter`, `PcmReader`, `SAMPLE_RATE`.
- Produces: `_transcribe_window(model, audio: np.ndarray, language: str | None)` returning
  `(list[segment], detected_language | None, language_probability | None)`;
  `_emit_segments(writer, segments, *, offset: float, committed: float) -> float`;
  `_run_loop(model, reader, writer, *, started, language, window_seconds, overlap_seconds, stop) -> None`.

- [ ] **Step 1: Write the failing tests**

```python
from datetime import datetime, timezone
from types import SimpleNamespace

from video2md.live import _emit_segments, _run_loop


def _seg(start, end, text, no_speech=0.0):
    return SimpleNamespace(start=start, end=end, text=text, no_speech_prob=no_speech)


def test_emit_segments_dedupes_overlap_and_filters_silence(tmp_path):
    w = TranscriptWriter(tmp_path / "t.md")
    w.ensure_session(datetime(2026, 12, 1, tzinfo=timezone.utc))
    committed = _emit_segments(
        w, [_seg(0, 3, "a"), _seg(3, 6, "b")], offset=0.0, committed=0.0
    )
    assert committed == 6.0
    committed = _emit_segments(
        w,
        [_seg(0, 4, "a"), _seg(4, 8, "c"), _seg(8, 9, "hmm", no_speech=0.9)],
        offset=2.0,
        committed=committed,
    )
    text = (tmp_path / "t.md").read_text()
    assert text.count(" a") == 1
    assert "c" in text and "hmm" not in text
    assert committed == 10.0


class _FakeReader:
    def __init__(self):
        self._buf = np.zeros(16000 * 18, dtype=np.float32)
        self._start = 0.0

    @property
    def eof(self):
        return self._start >= 16.0

    def available(self):
        return len(self._buf)

    @property
    def start_seconds(self):
        return self._start

    def peek(self, n):
        return self._buf[:n].copy()

    def peek_all(self):
        return self._buf.copy()

    def consume(self, n):
        self._start += n / 16000
        self._buf = self._buf[n:].copy()


class _FakeModel:
    def __init__(self):
        self.calls = []

    def transcribe(self, audio, **kwargs):
        self.calls.append(kwargs)
        info = SimpleNamespace(language="tr", language_probability=0.95)
        return iter([_seg(0.0, 2.0, " merhaba ")]), info


def test_run_loop_emits_and_pins_detected_language(tmp_path):
    writer = TranscriptWriter(tmp_path / "t.md")
    model = _FakeModel()
    reader = _FakeReader()
    _run_loop(
        model, reader, writer,
        started=datetime(2026, 12, 1, tzinfo=timezone.utc),
        language=None, window_seconds=10.0, overlap_seconds=2.0,
        stop=threading.Event(),
    )
    assert "- [00:00:00] merhaba" in (tmp_path / "t.md").read_text()
    assert model.calls[0]["language"] is None
    assert model.calls[1]["language"] == "tr"   # pinned after >0.7 detection
    assert model.calls[0]["vad_filter"] is True
    assert model.calls[0]["condition_on_previous_text"] is False
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `uv run pytest tests/test_live.py -v -k "emit or run_loop"`
Expected: FAIL with `ImportError`.

- [ ] **Step 3: Implement**

`_transcribe_window` calls `model.transcribe(audio, language=language, beam_size=1, best_of=1,
temperature=0.0, vad_filter=True, condition_on_previous_text=False,
no_speech_threshold=0.6, without_timestamps=False, word_timestamps=False)` and returns
`(list(segments), info.language, info.language_probability)`.

`_emit_segments` skips empty text and `no_speech_prob > 0.6`, computes absolute `start`/`end`,
skips a segment when `start < committed - 1e-3`, writes the rest, and returns the max end. Add:
`# shortcut: segment-level overlap dedupe can drop a word at a seam; word timestamps would fix it.`

`_run_loop`: compute `window = int(window_seconds * 16000)` and
`advance = int((window_seconds - overlap_seconds) * 16000)`. While `not stop.is_set()`: if
`reader.available() < window`, break on `reader.eof` else `stop.wait(0.05)` and continue. When
transcribing, capture `offset = reader.start_seconds`; if the first non-empty result arrives and
`language is None`, pin `info.language` only when `language_probability >= 0.7`. Ensure the session
before emitting the first segment (`if segments and not writer.is_open: writer.ensure_session(started)`),
emit, then `reader.consume(advance)`. After the loop, transcribe the remaining tail when it is at
least 0.5 s.

- [ ] **Step 4: Run tests to verify they pass**

Run: `uv run pytest tests/test_live.py -v -k "emit or run_loop"`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add src/video2md/live.py tests/test_live.py
git commit -m "feat(live): add rolling-window transcription loop with overlap dedupe"
```

---

### Task 4: CLI parser and `live` dispatch

**Files:**
- Modify: `src/video2md/live.py`
- Modify: `src/video2md/__main__.py`
- Modify: `tests/test_live.py`

**Interfaces:**
- Consumes: nothing from later tasks.
- Produces: `build_parser() -> argparse.ArgumentParser`; `live_main(argv: list[str] | None = None) -> int`;
  `video2md.__main__.main()` dispatches `live`.

- [ ] **Step 1: Write the failing tests**

```python
import sys

import pytest

from video2md.live import build_parser


def test_parser_defaults():
    a = build_parser().parse_args([])
    assert a.out == Path("transcript.md")
    assert a.model == "small"
    assert a.language == "tr"
    assert a.window == 10.0 and a.overlap == 2.0
    assert a.device == "cpu" and a.compute_type == "int8"


def test_parser_rejects_overlap_not_smaller_than_window():
    with pytest.raises(SystemExit):
        build_parser().parse_args(["--window", "10", "--overlap", "10"])


def test_dispatch_runs_live(monkeypatch):
    import video2md.__main__ as entry
    import video2md.live as live

    seen = {}
    monkeypatch.setattr(live, "live_main", lambda argv: seen.setdefault("argv", argv) or 7)
    monkeypatch.setattr(sys, "argv", ["video2md", "live", "--out", "x.md"])
    with pytest.raises(SystemExit) as exc:
        entry.main()
    assert exc.value.code == 7
    assert seen["argv"] == ["--out", "x.md"]
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `uv run pytest tests/test_live.py -v -k "parser or dispatch"`
Expected: FAIL.

- [ ] **Step 3: Implement**

`build_parser`: `--out` type `Path`, default `Path("transcript.md")`; `--model` default
`os.environ.get("VIDEO2MD_MODEL", "small")`; `--language` default `"tr"`; `--window` float 10.0;
`--overlap` float 2.0; `--device` default `"cpu"`; `--compute-type` default `"int8"`. Reject
`window < 1` and `not (0 <= overlap < window)` with `parser.error`.

`__main__.py`: keep `server.main()` unchanged for no args, and dispatch
`sys.argv[1] == "live"` to `live_main(sys.argv[2:])` via `raise SystemExit(...)`. Import both lazily.
For now `live_main` may parse args, reject non-macOS, and return 0; Task 5 fills in the lifecycle.

- [ ] **Step 4: Run tests to verify they pass**

Run: `uv run pytest tests/test_live.py -v -k "parser or dispatch"`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add src/video2md/live.py src/video2md/__main__.py tests/test_live.py
git commit -m "feat(live): add live CLI parser and dispatch"
```

---

### Task 5: Model loading, helper compile/spawn, and recorder lifecycle

**Files:**
- Modify: `src/video2md/live.py`
- Create: `src/video2md/helpers/sck_audio.swift`
- Modify: `tests/test_live.py`

**Interfaces:**
- Consumes: `cache.CACHE_DIR`, `build_parser`, `PcmReader`, `_run_loop`, `TranscriptWriter`.
- Produces: `CACHE_DIR: Path`; `ensure_helper() -> Path`; `spawn_helper(binary: Path) -> subprocess.Popen[bytes]`;
  `_pump_stderr(proc) -> None`; `_load_model(model_size: str, device: str, compute_type: str)`;
  `_map_exit(helper_returncode: int, stopped: bool) -> int`; completed `live_main`.

- [ ] **Step 1: Write the failing tests (Linux-safe)**

```python
import os
from types import SimpleNamespace

import pytest

import video2md.live as live


def test_ensure_helper_requires_swiftc(monkeypatch, tmp_path):
    monkeypatch.setattr(live, "CACHE_DIR", tmp_path)
    monkeypatch.setattr(live.shutil, "which", lambda _: None)
    with pytest.raises(RuntimeError, match="xcode-select"):
        live.ensure_helper()


def test_ensure_helper_compiles_once_and_reuses(monkeypatch, tmp_path):
    monkeypatch.setattr(live, "CACHE_DIR", tmp_path)
    monkeypatch.setattr(live.shutil, "which", lambda _: "/usr/bin/swiftc")
    builds = []

    def fake_run(cmd, **kwargs):
        builds.append(cmd)
        out = cmd[cmd.index("-o") + 1]
        Path(out).write_bytes(b"#!/bin/sh\n")
        return SimpleNamespace(returncode=0, stderr="")

    monkeypatch.setattr(live.subprocess, "run", fake_run)
    first = live.ensure_helper()
    second = live.ensure_helper()
    assert first == second and first.exists() and os.access(first, os.X_OK)
    assert len(builds) == 1


def test_ensure_helper_surfaces_compile_error(monkeypatch, tmp_path):
    monkeypatch.setattr(live, "CACHE_DIR", tmp_path)
    monkeypatch.setattr(live.shutil, "which", lambda _: "/usr/bin/swiftc")

    def bad_run(cmd, **kwargs):
        raise live.subprocess.CalledProcessError(1, cmd, stderr="boom")

    monkeypatch.setattr(live.subprocess, "run", bad_run)
    with pytest.raises(RuntimeError, match="boom"):
        live.ensure_helper()


def test_map_exit_codes():
    assert live._map_exit(0, stopped=True) == 0
    assert live._map_exit(2, stopped=False) == 2
    assert live._map_exit(1, stopped=False) == 1


@pytest.mark.skipif(sys.platform != "darwin" or shutil.which("swiftc") is None,
                    reason="needs macOS + Xcode CLT")
def test_helper_actually_compiles(tmp_path, monkeypatch):
    monkeypatch.setattr(live, "CACHE_DIR", tmp_path)
    binary = live.ensure_helper()
    assert binary.exists() and os.access(binary, os.X_OK)
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `uv run pytest tests/test_live.py -v -k "helper or map_exit"`
Expected: FAIL (missing functions; on macOS the compile test also fails until the Swift file exists).

- [ ] **Step 3: Implement the Python lifecycle**

- `CACHE_DIR = cache.CACHE_DIR`.
- `ensure_helper`: read `helpers/sck_audio.swift`; hash its bytes (`sha256` first 12 hex); return
  `CACHE_DIR / f"sck-audio-{digest}"` if executable. Else find `swiftc` or raise
  `RuntimeError("swiftc not found. Install Xcode Command Line Tools: xcode-select --install")`.
  Compile to a unique temp name in `CACHE_DIR`:
  `[swiftc, "-O", "-target", f"{platform.machine()}-apple-macos13.0", "-o", tmp, source]`,
  `subprocess.run(..., capture_output=True, text=True, timeout=180, check=True)`. On
  `CalledProcessError`, raise `RuntimeError(stderr)`; otherwise `os.replace(tmp, binary)` and
  `chmod(0o755)`.
- `_load_model`: import `faster_whisper` lazily; construct `WhisperModel(model_size, device=device,
  compute_type=compute_type)`. If `device in ("auto", "mps")` raises, warn on stderr and retry
  `WhisperModel(model_size, device="cpu", compute_type="int8")` once.
- `spawn_helper`: `subprocess.Popen([str(binary)], stdout=PIPE, stderr=PIPE, bufsize=0)`.
- `_pump_stderr`: daemon thread forwarding decoded stderr lines to `sys.stderr`.
- `_map_exit`: `0` if stopped, `2` if the helper returned 2, else `1`.
- `live_main`: parse (map `language="auto"` → `None`); reject non-Darwin; ensure helper; load model;
  set `started`; install SIGINT/SIGTERM handlers that only `stop.set()`; spawn helper; start
  `_pump_stderr` and `PcmReader(proc.stdout.fileno())`; run `_run_loop`; in `finally` terminate/wait
  (5 s) or kill, then write the footer with `reader.total_seconds()` and the reason and close.
  `reason = None if stop.is_set() else f"helper exited {proc.returncode}"`. Return `_map_exit(...)`.
  Return `130` if `KeyboardInterrupt` occurs before handlers are installed.

- [ ] **Step 4: Write `src/video2md/helpers/sck_audio.swift`**

Contract: stdout is raw Float32 LE mono 16 kHz, nothing else; stderr for messages; exit 0 clean,
1 failure, 2 permission denied. Use `SCShareableContent.current`, the main display (fallback first),
`SCContentFilter(display:excludingWindows: [])`, and `SCStreamConfiguration` with
`capturesAudio = true`, `excludesCurrentProcessAudio = true`, `sampleRate = 16000`,
`channelCount = 1`, `width = 2`, `height = 2`, `minimumFrameInterval = 1 fps`,
`showsCursor = false`. Register the handler for both `.audio` (used) and `.screen` (ignored) and
pass it as the stream delegate. In the audio callback, read the `AudioBufferList` via
`CMSampleBufferGetAudioBufferListWithRetainedBlockBuffer` and validate the ASBD is linear PCM,
Float32, little-endian, 32 bits, 16 kHz, mono — otherwise exit 1 with the observed values. Write
samples to fd 1; ignore `SIGPIPE` and exit 0 on `EPIPE`. Map `SCStreamErrorUserDeclined` (`-3801`)
to exit 2 with the System Settings path and "enable the terminal app" wording. SIGINT/SIGTERM flush
and exit 0.

- [ ] **Step 5: Run tests to verify they pass**

Run: `uv run pytest tests/test_live.py -v -k "helper or map_exit"`
Expected: PASS, including the real compile test on this Mac.

- [ ] **Step 6: Commit**

```bash
git add src/video2md/live.py src/video2md/helpers/sck_audio.swift tests/test_live.py
git commit -m "feat(live): compile ScreenCaptureKit helper and run the recorder lifecycle"
```

---

### Task 6: Agent skill and command

**Files:**
- Create: `skills/live-notes/SKILL.md`
- Create: `commands/live.md`
- Create: `.opencode/commands/live.md`

**Interfaces:**
- Consumes: the `video2md live` CLI and transcript/marker contract.
- Produces: agent workflow; no Python interfaces.

- [ ] **Step 1: Write `skills/live-notes/SKILL.md`**

Frontmatter:
```markdown
---
name: live-notes
description: Use when starting or stopping a live lecture/meeting transcript or when the user asks to update notes from an in-progress transcript. Covers background recorder launch, Screen Recording permission, incremental reads, destination/format rules, and never clobbering existing notes.
---
```
Body must state: launch the recorder in the background
(`uvx --from git+https://github.com/farukerdem34/video2md video2md live --out ./transcript.md
[--language tr] [--model small]`), record the PID, and never block the session; warn about the
first-run Swift compile and model download. On permission denial (`-3801`), direct the user to
System Settings → Privacy & Security → Screen & System Audio Recording for the terminal/agent host
and a terminal restart. On "update notes": read the transcript, read the last
`<!-- video2md-live: session=… through=… -->` marker in the notes file, process only lines newer
than `through` in the same session (a new `## Session` resets; no marker → whole file once), append
a dated section in the requested format (Obsidian callouts etc.), update only the marker line, and
never truncate/rewrite/reorder existing notes or edit `transcript.md`. Stop with `kill -INT <pid>`.

- [ ] **Step 2: Write `commands/live.md`**

Frontmatter `description: Start live system-audio transcription and update notes. Usage: /video2md:live [transcript.md] [notes.md]`
and `argument-hint: [transcript.md] [notes.md]`. Body adopts `live-notes`, parses `$ARGUMENTS`
(transcript default `./transcript.md`, notes default `./notes.md`), starts the recorder if not
running, and reports paths, permission needs, and how to stop. Do not write notes in this command.

- [ ] **Step 3: Mirror to `.opencode/commands/live.md`**

Near-copy with `Usage: /live …` and no `${CLAUDE_PLUGIN_ROOT}` references. Do not copy the skill;
`.opencode/skills` already symlinks `../skills`.

- [ ] **Step 4: Verify frontmatter parses**

Run: `node -e "const fs=require('fs'); for (const f of ['skills/live-notes/SKILL.md','commands/live.md','.opencode/commands/live.md']) { const t=fs.readFileSync(f,'utf8'); if(!/^---\n[\s\S]*?\n---\n/.test(t)) throw new Error(f); } console.log('ok')"`
Expected: `ok`.

- [ ] **Step 5: Commit**

```bash
git add skills/live-notes/SKILL.md commands/live.md .opencode/commands/live.md
git commit -m "feat(live): add live-notes skill and /live command"
```

---

### Task 7: Packaging, CI guard, and docs

**Files:**
- Modify: `pyproject.toml`
- Modify: `.github/workflows/workflow.yml`
- Modify: `README.md`, `README.tr.md`, `docs/guide.md`, `docs/guide.tr.md`

**Interfaces:**
- Consumes: `src/video2md/helpers/sck_audio.swift`.
- Produces: shipped package data and documentation.

- [ ] **Step 1: Update `pyproject.toml`**

Add `"numpy>=1.24"` to `dependencies` (keep alphabetical or existing order) and
`artifacts = ["src/video2md/templates/*", "src/video2md/helpers/*"]`. Do not add a console script;
the existing `video2md` entry now dispatches.

- [ ] **Step 2: Refresh the lock and run the suite**

Run: `uv lock && uv sync --dev && uv run pytest -q`
Expected: lock succeeds and all tests pass.

- [ ] **Step 3: Add the CI wheel assertion**

In the existing "templates ship in wheel" check in `.github/workflows/workflow.yml`, add:
```python
assert any("video2md/helpers/sck_audio.swift" in n for n in names), "helpers/sck_audio.swift missing from wheel"
```

- [ ] **Step 4: Build and verify the wheel**

Run:
```bash
uv build
python - <<'PY'
import zipfile, glob
w = sorted(glob.glob("dist/*.whl"))[-1]
names = zipfile.ZipFile(w).namelist()
assert any(n.endswith("helpers/sck_audio.swift") for n in names), names
print("wheel ok", w)
PY
```
Expected: `wheel ok …`.

- [ ] **Step 5: Write docs**

README (EN + TR): add a "Live transcription (macOS)" section with requirements (macOS 13+, Xcode CLT,
Screen Recording permission), `uv run video2md live --out transcript.md`, first-run compile/model
note, Ctrl-C, `/video2md:live`, and the on-demand notes workflow. State that live is a CLI mode, not
an MCP tool. `docs/guide.md` + `docs/guide.tr.md`: options table (`--out`, `--model`, `--language`,
`--window`, `--overlap`, `--device`, `--compute-type`), exact transcript format, session append
behavior, permission troubleshooting, CPU/MPS trade-offs, and the notes marker contract. Keep format
examples and marker syntax identical in both languages.

- [ ] **Step 6: Final verification and commit**

Run: `uv run pytest -q && uv build`
Expected: all tests pass; wheel builds.

```bash
git add pyproject.toml uv.lock .github/workflows/workflow.yml README.md README.tr.md docs/guide.md docs/guide.tr.md
git commit -m "docs(live): document live transcription and ship the Swift helper"
```
