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
