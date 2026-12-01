"""Live system-audio transcription (macOS)."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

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
