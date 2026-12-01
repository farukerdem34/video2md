"""Live system-audio transcription (macOS)."""

from __future__ import annotations

import os
import sys
import threading
from datetime import datetime
from pathlib import Path

import numpy as np

SAMPLE_RATE = 16000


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

