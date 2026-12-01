import pytest
from pathlib import Path
from video2md.server import extract_frames as extract_frames_tool


def test_extract_frames_tool_returns_dict(tmp_path):
    """MCP tool returns frame list with timestamps."""
    import subprocess

    # Create a test video
    video_path = tmp_path / "test.mp4"
    cmd = [
        "ffmpeg", "-y",
        "-f", "lavfi",
        "-i", "color=c=blue:s=320x240:d=10:r=1",
        "-c:v", "libx264",
        "-pix_fmt", "yuv420p",
        str(video_path)
    ]
    subprocess.run(cmd, check=True, capture_output=True)

    result = extract_frames_tool(str(video_path), interval=2.0)

    assert isinstance(result, dict)
    assert "frames" in result
    assert "count" in result
    assert result["count"] > 0
