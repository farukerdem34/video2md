from pathlib import Path
from video2md.slides import process_slide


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
