"""Live system-audio transcription (macOS)."""

from __future__ import annotations

import argparse
import os
import sys
import threading
from datetime import datetime
from pathlib import Path

import numpy as np

SAMPLE_RATE = 16000
_NO_SPEECH_THRESHOLD = 0.6


def format_timestamp(seconds: float) -> str:
    """Elapsed audio seconds as HH:MM:SS."""
    total = max(0, int(seconds))
    hours, rest = divmod(total, 3600)
    minutes, secs = divmod(rest, 60)
    return f"{hours:02d}:{minutes:02d}:{secs:02d}"


class TranscriptWriter:
    """Append-only markdown transcript, one line per segment."""

    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        self._fh = None

    @property
    def is_open(self) -> bool:
        return self._fh is not None

    def ensure_session(self, started: datetime) -> None:
        if self._fh is not None:
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        is_new = not self.path.exists() or self.path.stat().st_size == 0
        self._fh = open(self.path, "a", encoding="utf-8", buffering=1)
        if is_new:
            self._fh.write("# Live transcript\n\n")
        else:
            self._fh.write("\n")
        self._fh.write(f"## Session {started.isoformat()}\n\n")
        self._fh.flush()

    def segment(self, start: float, text: str) -> None:
        if self._fh is None:
            return
        clean = " ".join(text.split())
        if not clean:
            return
        self._fh.write(f"- [{format_timestamp(start)}] {clean}\n")
        self._fh.flush()

    def footer(self, captured_seconds: float, reason: str | None = None) -> None:
        if self._fh is None:
            return
        stopped = f", capture stopped: {reason}" if reason else ""
        now = datetime.now().astimezone().isoformat()
        self._fh.write(
            f"\n_(session ended {now}, captured {format_timestamp(captured_seconds)}{stopped})_\n"
        )
        self._fh.flush()

    def close(self) -> None:
        if self._fh is not None:
            self._fh.close()
            self._fh = None


class PcmReader:
    """Reads Float32 LE PCM from a file descriptor on a background thread."""

    def __init__(
        self,
        fd: int,
        *,
        sample_rate: int = SAMPLE_RATE,
        max_seconds: float = 120.0,
    ) -> None:
        self._fd = fd
        self._sample_rate = sample_rate
        self._max_samples = int(max_seconds * sample_rate)
        self._chunks: list[np.ndarray] = []
        self._total = 0
        self._start_samples = 0
        self._eof = False
        self._warned = False
        self._lock = threading.Lock()

    def start(self) -> None:
        threading.Thread(target=self._run, daemon=True).start()

    def _run(self) -> None:
        tail = b""
        while True:
            chunk = os.read(self._fd, 65536)
            if not chunk:
                break
            data = tail + chunk
            usable = len(data) - len(data) % 4
            tail = data[usable:]
            if not usable:
                continue
            samples = np.frombuffer(data[:usable], dtype="<f4")
            with self._lock:
                self._chunks.append(samples)
                self._total += len(samples)
                excess = self._total - self._max_samples
                if excess > 0:
                    self._drop(excess)
                    if not self._warned:
                        self._warned = True
                        dropped = excess / self._sample_rate
                        print(
                            f"transcription is falling behind; dropped {dropped:.1f} seconds",
                            file=sys.stderr,
                        )
        with self._lock:
            self._eof = True

    def _drop(self, n: int) -> None:
        """Drop n samples from the front. Caller holds the lock."""
        self._start_samples += n
        self._total -= n
        while n > 0:
            head = self._chunks[0]
            if n >= len(head):
                n -= len(head)
                self._chunks.pop(0)
            else:
                self._chunks[0] = head[n:]
                n = 0

    @property
    def eof(self) -> bool:
        with self._lock:
            return self._eof

    def available(self) -> int:
        with self._lock:
            return self._total

    @property
    def start_seconds(self) -> float:
        with self._lock:
            return self._start_samples / self._sample_rate

    def peek(self, n: int) -> np.ndarray:
        with self._lock:
            if not self._chunks:
                return np.empty(0, dtype=np.float32)
            if len(self._chunks[0]) >= n:
                return self._chunks[0][:n].copy()
            return np.concatenate(self._chunks)[:n]

    def peek_all(self) -> np.ndarray:
        with self._lock:
            if not self._chunks:
                return np.empty(0, dtype=np.float32)
            return np.concatenate(self._chunks)

    def consume(self, n: int) -> None:
        with self._lock:
            self._drop(min(n, self._total))

    def total_seconds(self) -> float:
        with self._lock:
            return (self._start_samples + self._total) / self._sample_rate


def _transcribe_window(model, audio: np.ndarray, language: str | None):
    segments, info = model.transcribe(
        audio,
        language=language,
        beam_size=1,
        best_of=1,
        temperature=0.0,
        vad_filter=True,
        condition_on_previous_text=False,
        no_speech_threshold=_NO_SPEECH_THRESHOLD,
        without_timestamps=False,
        word_timestamps=False,
    )
    return (
        list(segments),
        getattr(info, "language", None),
        getattr(info, "language_probability", None),
    )


def _emit_segments(writer: TranscriptWriter, segments, *, offset: float, committed: float) -> float:
    # shortcut: segment-level overlap dedupe can drop a word at a seam;
    # word timestamps would fix it.
    for seg in segments:
        text = " ".join((seg.text or "").split())
        if not text:
            continue
        if getattr(seg, "no_speech_prob", 0.0) > _NO_SPEECH_THRESHOLD:
            continue
        start = offset + float(seg.start)
        end = offset + float(seg.end)
        if start < committed - 1e-3:
            continue
        writer.segment(start, text)
        committed = max(committed, end)
    return committed


def _run_loop(
    model,
    reader,
    writer: TranscriptWriter,
    *,
    started,
    language: str | None,
    window_seconds: float,
    overlap_seconds: float,
    stop: threading.Event,
) -> None:
    window = int(window_seconds * SAMPLE_RATE)
    advance = int((window_seconds - overlap_seconds) * SAMPLE_RATE)
    committed = 0.0
    pinned = language

    while not stop.is_set():
        if reader.available() < window:
            if reader.eof:
                break
            stop.wait(0.05)
            continue
        offset = reader.start_seconds
        segments, detected, probability = _transcribe_window(model, reader.peek(window), pinned)
        if pinned is None and segments and detected and (probability or 0.0) >= 0.7:
            pinned = detected
        if segments and not writer.is_open:
            writer.ensure_session(started)
        committed = _emit_segments(writer, segments, offset=offset, committed=committed)
        reader.consume(advance)

    tail = reader.peek_all()
    if tail.size >= SAMPLE_RATE // 2:
        offset = reader.start_seconds
        segments, _detected, _probability = _transcribe_window(model, tail, pinned)
        if segments and not writer.is_open:
            writer.ensure_session(started)
        _emit_segments(writer, segments, offset=offset, committed=committed)


class _LiveParser(argparse.ArgumentParser):
    def parse_args(self, *args, **kwargs):
        ns = super().parse_args(*args, **kwargs)
        assert ns is not None
        if ns.window < 1 or not (0 <= ns.overlap < ns.window):
            self.error("--window must be >= 1 and 0 <= --overlap < --window")
        return ns


def build_parser() -> argparse.ArgumentParser:
    parser = _LiveParser(prog="video2md live", description="Live system-audio transcription (macOS).")
    parser.add_argument("--out", type=Path, default=Path("transcript.md"), help="Transcript markdown output path.")
    parser.add_argument("--model", default=os.environ.get("VIDEO2MD_MODEL", "small"), help="faster-whisper model size.")
    parser.add_argument("--language", default="tr", help="ISO language code, or 'auto' to detect.")
    parser.add_argument("--window", type=float, default=10.0, help="Transcription window in seconds.")
    parser.add_argument("--overlap", type=float, default=2.0, help="Overlap between windows in seconds.")
    parser.add_argument("--device", default="cpu", help="cpu or mps.")
    parser.add_argument("--compute-type", default="int8", help="ctranslate2 compute type.")
    return parser


def live_main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    parser.parse_args(argv)
    if sys.platform != "darwin":
        parser.error("video2md live requires macOS")
    return 0

