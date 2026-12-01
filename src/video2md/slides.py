from pathlib import Path
from markitdown import MarkItDown
from .frames import extract_frames, detect_slide_changes

_md = MarkItDown()


def process_slide(frame_path: Path) -> str:
    """Convert slide image to markdown using markitdown.

    Args:
        frame_path: Path to slide image (JPEG/PNG)

    Returns:
        Markdown string with extracted text and descriptions
    """
    frame_path = Path(frame_path)
    if not frame_path.exists():
        raise FileNotFoundError(f"Frame not found: {frame_path}")

    result = _md.convert(str(frame_path))
    return result.text_content


def process_slides(
    video_path: str | Path,
    output_dir: Path | None = None,
    interval: float = 2.0,
    threshold: float = 0.10,
) -> list[tuple[float, str]]:
    """Full slide processing pipeline.

    Args:
        video_path: Path to video file
        output_dir: Directory for intermediate frames
        interval: Seconds between frame extraction
        threshold: Slide change detection threshold

    Returns:
        List of (timestamp, markdown_content) tuples
    """
    frames = extract_frames(video_path, output_dir, interval)
    changed_frames = detect_slide_changes(frames, threshold)

    slides = []
    for frame_path, timestamp in changed_frames:
        markdown = process_slide(frame_path)
        slides.append((timestamp, markdown))

    return slides
