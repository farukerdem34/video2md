from pathlib import Path
from datetime import datetime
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


def format_timestamp(seconds: float) -> str:
    """Format seconds as HH:MM:SS."""
    hours = int(seconds // 3600)
    minutes = int((seconds % 3600) // 60)
    secs = int(seconds % 60)
    return f"{hours:02d}:{minutes:02d}:{secs:02d}"


def save_slides_markdown(
    slides: list[tuple[float, str]],
    output_path: Path,
    source_file: str,
    duration: float,
) -> None:
    """Write slides to markdown file.

    Args:
        slides: List of (timestamp, markdown_content) tuples
        output_path: Path to output file
        source_file: Original video file name
        duration: Video duration in seconds
    """
    output_path = Path(output_path)

    lines = [
        "---",
        "title: Presentation Slides",
        f"source: {source_file}",
        f"duration: {int(duration)}",
        f"slide_count: {len(slides)}",
        f"generated_date: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
        "---",
        "",
    ]

    for i, (timestamp, content) in enumerate(slides, start=1):
        timestamp_str = format_timestamp(timestamp)
        lines.append(f"## Slide {i} @ {timestamp_str}")
        lines.append("")
        lines.append(content.strip())
        lines.append("")
        if i < len(slides):
            lines.append("---")
            lines.append("")

    output_path.write_text("\n".join(lines))
