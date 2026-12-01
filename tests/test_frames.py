import pytest
from pathlib import Path
from video2md.frames import extract_frames

def test_extract_frames_returns_correct_count(tmp_path):
    """Extract frames from a 10-second video at 2s intervals should return 5 frames."""
    # Create a test video using ffmpeg
    video_path = tmp_path / "test.mp4"

    # Create a simple 10-second test video with ffmpeg
    import subprocess
    cmd = [
        "ffmpeg", "-y",
        "-f", "lavfi",
        "-i", "color=c=blue:s=320x240:d=10:r=1",
        "-c:v", "libx264",
        "-pix_fmt", "yuv420p",
        str(video_path)
    ]
    subprocess.run(cmd, check=True, capture_output=True)

    frames = extract_frames(video_path, tmp_path / "frames", interval=2.0)

    assert len(frames) == 5  # 10s / 2s = 5 frames
    assert all(isinstance(f, tuple) and len(f) == 2 for f in frames)
    assert all(isinstance(path, Path) and isinstance(ts, float) for path, ts in frames)
