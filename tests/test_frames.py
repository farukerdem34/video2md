import pytest
from pathlib import Path
from video2md.frames import extract_frames, detect_slide_changes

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


def test_detect_slide_changes_identifies_changes(tmp_path):
    """Detect changes between frames with different content."""
    from PIL import Image, ImageDraw

    # Create test frames: frame1 (blue with circle), frame2 (blue with circle), frame3 (red with square)
    frame1 = tmp_path / "frame1.jpg"
    frame2 = tmp_path / "frame2.jpg"
    frame3 = tmp_path / "frame3.jpg"

    # frame1 and frame2 are the same, frame3 is different
    img1 = Image.new("RGB", (320, 240), color="white")
    draw1 = ImageDraw.Draw(img1)
    draw1.ellipse([50, 50, 150, 150], fill="blue")
    img1.save(frame1)

    img2 = Image.new("RGB", (320, 240), color="white")
    draw2 = ImageDraw.Draw(img2)
    draw2.ellipse([50, 50, 150, 150], fill="blue")
    img2.save(frame2)

    img3 = Image.new("RGB", (320, 240), color="white")
    draw3 = ImageDraw.Draw(img3)
    draw3.rectangle([100, 50, 250, 200], fill="red")
    img3.save(frame3)

    frames = [(frame1, 0.0), (frame2, 2.0), (frame3, 4.0)]
    changed = detect_slide_changes(frames, threshold=0.10)

    assert len(changed) == 2  # frame1 and frame3 (slide changes)
    assert changed[0][0] == frame1
    assert changed[1][0] == frame3
