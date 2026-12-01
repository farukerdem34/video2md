"""Live system-audio transcription (macOS)."""

from __future__ import annotations

import argparse
import hashlib
import os
import platform
import shutil
import signal
import subprocess
import sys
import threading
from datetime import datetime
from pathlib import Path

import numpy as np

from .cache import CACHE_DIR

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
            try:
                chunk = os.read(self._fd, 65536)
            except OSError:
                break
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
        ns.app = [value.strip() for value in ns.app]
        if any(not value for value in ns.app):
            self.error("--app values must not be empty")
        if ns.window_title is not None:
            ns.window_title = ns.window_title.strip()
            if not ns.window_title:
                self.error("--window-title must not be empty")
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
    selectors = parser.add_mutually_exclusive_group()
    selectors.add_argument(
        "--app",
        action="append",
        default=[],
        metavar="NAME",
        help="Capture only this running app (repeatable; name, bundle id, or substring).",
    )
    selectors.add_argument(
        "--window-title",
        metavar="TITLE",
        help="Capture one on-screen window whose title contains TITLE (case-insensitive).",
    )
    return parser


_HELPER_SOURCE = Path(__file__).parent / "helpers" / "sck_audio.swift"


def ensure_helper() -> Path:
    source = _HELPER_SOURCE
    digest = hashlib.sha256(source.read_bytes()).hexdigest()[:12]
    binary = CACHE_DIR / f"sck-audio-{digest}"
    if binary.is_file() and os.access(binary, os.X_OK):
        return binary

    swiftc = shutil.which("swiftc")
    if not swiftc:
        raise RuntimeError(
            "swiftc not found. Install Xcode Command Line Tools: xcode-select --install"
        )

    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    tmp = binary.with_name(f"{binary.name}.tmp.{os.getpid()}")
    cmd = [
        swiftc,
        "-O",
        "-target",
        f"{platform.machine()}-apple-macos13.0",
        "-o",
        str(tmp),
        str(source),
    ]
    try:
        subprocess.run(cmd, capture_output=True, text=True, timeout=180, check=True)
    except subprocess.CalledProcessError as exc:
        tmp.unlink(missing_ok=True)
        raise RuntimeError((exc.stderr or str(exc)).strip()) from exc
    os.replace(tmp, binary)
    binary.chmod(0o755)
    return binary


def _load_model(model_size: str, device: str, compute_type: str):
    from faster_whisper import WhisperModel

    try:
        return WhisperModel(model_size, device=device, compute_type=compute_type)
    except Exception:
        if device not in ("auto", "mps"):
            raise
        print(f"device {device!r} unavailable; falling back to cpu/int8", file=sys.stderr)
        return WhisperModel(model_size, device="cpu", compute_type="int8")


def spawn_helper(
    binary: Path,
    *,
    apps: list[str] | None = None,
    window_title: str | None = None,
) -> subprocess.Popen:
    argv = [str(binary)]
    for app in apps or ():
        argv.append(f"--app={app}")
    if window_title is not None:
        argv.append(f"--window-title={window_title}")
    return subprocess.Popen(
        argv, stdout=subprocess.PIPE, stderr=subprocess.PIPE, bufsize=0
    )


def _pump_stderr(proc) -> None:
    def forward() -> None:
        if proc.stderr is None:
            return
        for line in iter(proc.stderr.readline, b""):
            sys.stderr.write(line.decode("utf-8", "replace"))
            sys.stderr.flush()

    threading.Thread(target=forward, daemon=True).start()


def _map_exit(helper_returncode: int, stopped: bool) -> int:
    if stopped:
        return 0
    if helper_returncode == 2:
        return 2
    return 1


def live_main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if sys.platform != "darwin":
        parser.error("video2md live requires macOS")

    language = None if args.language == "auto" else args.language

    try:
        binary = ensure_helper()
    except KeyboardInterrupt:
        return 130
    except Exception as exc:
        print(str(exc), file=sys.stderr)
        return 1

    try:
        model = _load_model(args.model, args.device, args.compute_type)
    except KeyboardInterrupt:
        return 130
    except Exception as exc:
        print(f"failed to load model {args.model!r}: {exc}", file=sys.stderr)
        return 1

    started = datetime.now().astimezone()
    stop = threading.Event()

    def on_signal(_signum, _frame) -> None:
        stop.set()

    previous = {sig: signal.signal(sig, on_signal) for sig in (signal.SIGINT, signal.SIGTERM)}

    try:
        proc = spawn_helper(binary, apps=args.app, window_title=args.window_title)
    except OSError as exc:
        print(f"failed to start capture helper: {exc}", file=sys.stderr)
        return 1

    writer = TranscriptWriter(args.out.expanduser())
    reader = None
    reason = None
    try:
        _pump_stderr(proc)
        assert proc.stdout is not None
        reader = PcmReader(proc.stdout.fileno())
        reader.start()
        _run_loop(
            model,
            reader,
            writer,
            started=started,
            language=language,
            window_seconds=args.window,
            overlap_seconds=args.overlap,
            stop=stop,
        )
    finally:
        for sig, handler in previous.items():
            signal.signal(sig, handler)
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()
        if reader is not None and not stop.is_set():
            reason = f"helper exited {proc.returncode}"
        writer.footer(reader.total_seconds() if reader else 0.0, reason)
        writer.close()

    return _map_exit(proc.returncode, stop.is_set())

