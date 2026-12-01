import subprocess
import hashlib
from pathlib import Path
from .media import _which, get_media_info


def extract_frames(
    video_path: str | Path,
    output_dir: Path | None = None,
    interval: float = 2.0,
) -> list[tuple[Path, float]]:
    """Extract frames from video at regular intervals.

    Args:
        video_path: Path to video file
        output_dir: Directory to save frames (default: ~/.cache/video2md/frames/{hash}/)
        interval: Seconds between frames (default: 2.0)

    Returns:
        List of (frame_path, timestamp) tuples
    """
    video_path = Path(video_path).resolve()
    if not video_path.exists():
        raise FileNotFoundError(f"Video file not found: {video_path}")

    info = get_media_info(str(video_path))
    duration = info["duration_seconds"]

    if output_dir is None:
        file_hash = hashlib.sha256(video_path.read_bytes()).hexdigest()[:16]
        output_dir = Path.home() / ".cache" / "video2md" / "frames" / file_hash
    output_dir = Path(output_dir).resolve()
    output_dir.mkdir(parents=True, exist_ok=True)

    output_pattern = str(output_dir / "frame_%04d.jpg")

    cmd = [
        _which("ffmpeg"),
        "-y",
        "-i", str(video_path),
        "-vf", f"fps=1/{interval}",
        "-q:v", "2",
        output_pattern,
    ]

    subprocess.run(cmd, check=True, capture_output=True)

    frames: list[tuple[Path, float]] = []
    frame_files = sorted(output_dir.glob("frame_*.jpg"))
    for i, frame_file in enumerate(frame_files, start=1):
        timestamp = i * interval
        if timestamp <= duration:
            frames.append((frame_file, timestamp))

    return frames
