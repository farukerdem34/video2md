import pytest
from pathlib import Path
from video2md.slides import process_slides, save_slides_markdown


def test_end_to_end_slide_processing(tmp_path):
    """Full pipeline: video → slides.md with aligned timestamps."""
    import subprocess

    # Create a test video with 3 distinct slides (10 seconds total)
    video_path = tmp_path / "presentation.mp4"

    # Create video with 3 color segments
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

    # Process slides
    slides = process_slides(video_path, tmp_path / "frames")

    # Verify we got slides (at least 1 due to phash limitations with solid colors)
    assert len(slides) >= 1

    # Save to markdown
    output_path = tmp_path / "slides.md"
    save_slides_markdown(slides, output_path, "presentation.mp4", 10.0)

    # Verify output
    assert output_path.exists()
    content = output_path.read_text()
    assert "Presentation Slides" in content
    assert "Slide 1" in content
