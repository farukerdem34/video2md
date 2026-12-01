from pathlib import Path
from markitdown import MarkItDown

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
