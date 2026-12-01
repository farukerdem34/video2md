import io
import os
import shutil
import struct
import sys
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

import video2md.live as live
from video2md.live import (
    PcmReader,
    TranscriptWriter,
    _emit_segments,
    _run_loop,
    build_parser,
    format_timestamp,
)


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
    assert model.calls[1]["language"] == "tr"  # pinned after >0.7 detection
    assert model.calls[0]["vad_filter"] is True
    assert model.calls[0]["condition_on_previous_text"] is False


def test_parser_defaults():
    a = build_parser().parse_args([])
    assert a.out == Path("transcript.md")
    assert a.model == "small"
    assert a.language == "tr"
    assert a.window == 10.0 and a.overlap == 2.0
    assert a.device == "cpu" and a.compute_type == "int8"
    assert a.app == [] and a.window_title is None


def test_parser_rejects_overlap_not_smaller_than_window():
    with pytest.raises(SystemExit):
        build_parser().parse_args(["--window", "10", "--overlap", "10"])


def test_parser_selectors_accumulate_and_strip():
    a = build_parser().parse_args(["--app", " Zoom ", "--app", "us.zoom.xos"])
    assert a.app == ["Zoom", "us.zoom.xos"]
    a = build_parser().parse_args(["--window-title", " Standup "])
    assert a.window_title == "Standup"


def test_parser_rejects_app_with_window_title():
    with pytest.raises(SystemExit):
        build_parser().parse_args(["--app", "Zoom", "--window-title", "Standup"])


@pytest.mark.parametrize("argv", [["--app", "   "], ["--window-title", "  "]])
def test_parser_rejects_empty_selector_values(argv):
    with pytest.raises(SystemExit):
        build_parser().parse_args(argv)


def test_dispatch_runs_live(monkeypatch):
    import video2md.__main__ as entry
    import video2md.live as live

    seen = {}

    def fake_live_main(argv):
        seen["argv"] = argv
        return 7

    monkeypatch.setattr(live, "live_main", fake_live_main)
    monkeypatch.setattr(sys, "argv", ["video2md", "live", "--out", "x.md"])
    with pytest.raises(SystemExit) as exc:
        entry.main()
    assert exc.value.code == 7
    assert seen["argv"] == ["--out", "x.md"]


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


@pytest.mark.skipif(
    sys.platform != "darwin" or shutil.which("swiftc") is None,
    reason="needs macOS + Xcode CLT",
)
def test_helper_actually_compiles(tmp_path, monkeypatch):
    monkeypatch.setattr(live, "CACHE_DIR", tmp_path)
    binary = live.ensure_helper()
    assert binary.exists() and os.access(binary, os.X_OK)


class _FakeProc:
    def __init__(self, tmp_path, returncode):
        empty = tmp_path / "pcm-empty.bin"
        empty.write_bytes(b"")
        self.stdout = open(empty, "rb")
        self.stderr = io.BytesIO(b"")
        self.returncode = returncode
        self.terminated = False

    def terminate(self):
        self.terminated = True

    def wait(self, timeout=None):
        return self.returncode

    def kill(self):
        pass


def _prep_live(monkeypatch, tmp_path, returncode, loop=None):
    proc = _FakeProc(tmp_path, returncode)
    monkeypatch.setattr(live.sys, "platform", "darwin")
    monkeypatch.setattr(live, "ensure_helper", lambda: Path("/bin/true"))
    monkeypatch.setattr(live, "_load_model", lambda *args: object())
    monkeypatch.setattr(live, "spawn_helper", lambda binary, **kwargs: proc)
    if loop is not None:
        monkeypatch.setattr(live, "_run_loop", loop)
    return proc


def test_live_main_permission_denied_exits_2_without_file(monkeypatch, tmp_path):
    proc = _prep_live(monkeypatch, tmp_path, returncode=2)
    rc = live.live_main(["--out", str(tmp_path / "t.md")])
    assert rc == 2
    assert proc.terminated
    assert not (tmp_path / "t.md").exists()


def test_live_main_helper_failure_writes_footer_and_exits_1(monkeypatch, tmp_path):
    def fake_loop(model, reader, writer, *, started, **kwargs):
        writer.ensure_session(started)
        writer.segment(0, "merhaba")

    _prep_live(monkeypatch, tmp_path, returncode=1, loop=fake_loop)
    rc = live.live_main(["--out", str(tmp_path / "t.md")])
    assert rc == 1
    text = (tmp_path / "t.md").read_text()
    assert "merhaba" in text
    assert "capture stopped: helper exited 1" in text


def test_live_main_stop_writes_clean_footer_and_exits_0(monkeypatch, tmp_path):
    def fake_loop(model, reader, writer, *, started, stop, **kwargs):
        writer.ensure_session(started)
        writer.segment(0, "merhaba")
        stop.set()

    _prep_live(monkeypatch, tmp_path, returncode=0, loop=fake_loop)
    rc = live.live_main(["--out", str(tmp_path / "t.md")])
    assert rc == 0
    text = (tmp_path / "t.md").read_text()
    assert "session ended" in text
    assert "capture stopped" not in text


def test_helper_uses_a_serial_queue_for_audio():
    source = Path(live._HELPER_SOURCE).read_text()
    assert "DispatchQueue(label:" in source
    assert "sampleHandlerQueue: audioQueue" in source


def test_spawn_helper_builds_selector_argv(monkeypatch):
    seen = []

    class Dummy:
        pass

    def fake_popen(argv, **kwargs):
        seen.append(argv)
        return Dummy()

    monkeypatch.setattr(live.subprocess, "Popen", fake_popen)
    live.spawn_helper(Path("/bin/helper"))
    live.spawn_helper(Path("/bin/helper"), apps=["Zoom", "Brave Browser"])
    live.spawn_helper(Path("/bin/helper"), window_title="Standup")
    assert seen == [
        ["/bin/helper"],
        ["/bin/helper", "--app=Zoom", "--app=Brave Browser"],
        ["/bin/helper", "--window-title=Standup"],
    ]


def test_live_main_forwards_selectors(monkeypatch, tmp_path):
    proc = _prep_live(monkeypatch, tmp_path, returncode=1, loop=lambda *a, **k: None)
    seen = {}

    def fake_spawn(binary, **kwargs):
        seen.update(kwargs)
        return proc

    monkeypatch.setattr(live, "spawn_helper", fake_spawn)
    live.live_main(["--out", str(tmp_path / "t.md"), "--app", "Zoom", "--app", "Brave Browser"])
    assert seen == {"apps": ["Zoom", "Brave Browser"], "window_title": None}
    live.live_main(["--out", str(tmp_path / "t.md"), "--window-title", "Standup"])
    assert seen == {"apps": [], "window_title": "Standup"}


def test_helper_parses_app_and_window_selectors():
    source = Path(live._HELPER_SOURCE).read_text()
    assert "func parseArguments() -> CaptureSelector" in source
    assert '"--app="' in source
    assert '"--window-title="' in source
    assert "desktopIndependentWindow:" in source
    assert "including: applications" in source
    assert "isOnScreen" in source
    assert "mutually exclusive" in source
