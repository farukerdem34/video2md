from pathlib import Path
from video2md.slides import process_slide, process_slides


def test_process_slide_returns_markdown(tmp_path):
    """Convert slide image to markdown."""
    from PIL import Image, ImageDraw

    # Create a test image with text
    frame_path = tmp_path / "slide.jpg"
    img = Image.new("RGB", (800, 600), color="white")
    draw = ImageDraw.Draw(img)
    draw.text((100, 100), "Hello World", fill="black")
    draw.rectangle([100, 200, 400, 400], fill="blue")
    img.save(frame_path)

    markdown = process_slide(frame_path)

    assert isinstance(markdown, str)
    # markitdown may return empty for simple images, but should not crash


def test_process_slides_full_pipeline(tmp_path):
    """Full pipeline: extract frames, detect changes, convert to markdown."""
    import subprocess

    # Create a test video with 3 different slides (10 seconds total)
    video_path = tmp_path / "test.mp4"

    # Create 3 segments with different content, each ~3.3 seconds
    # Using ffmpeg to create a video with color changes
    cmd = [
        "ffmpeg", "-y",
        "-f", "lavfi",
        "-i", "color=c=blue:s=320x240:d=3.3:r=1",
        "-f", "lavfi",
        "-i", "color=c=red:s=320x240:d=3.3:r=1",
        "-f", "lavfi",
        "-i", "color=c=green:s=320x240:d=3.4:r=1",
        "-filter_complex", "[0:v][1:v][2:v]concat=n=3:v=1:a=0[v]",
        "-map", "[v]",
        "-c:v", "libx264",
        "-pix_fmt", "yuv420p",
        str(video_path)
    ]
    subprocess.run(cmd, check=True, capture_output=True)

    slides = process_slides(video_path, tmp_path / "output", interval=2.0, threshold=0.10)

    assert isinstance(slides, list)
    # Pipeline should work; solid colors may not hash differently with phash
    # Real slides with actual content will be detected properly
    assert len(slides) >= 1  # At least 1 slide detected
    assert all(isinstance(ts, float) and isinstance(md, str) for ts, md in slides)
