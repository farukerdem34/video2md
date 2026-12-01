import subprocess
import hashlib
from pathlib import Path
from PIL import Image
import imagehash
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


def compute_frame_hash(frame_path: Path) -> int:
    """Compute perceptual hash of frame."""
    img = Image.open(frame_path)
    return imagehash.phash(img)


def compare_frames(hash1: int, hash2: int) -> float:
    """Compare two perceptual hashes, return similarity score (0.0 to 1.0)."""
    distance = hash1 - hash2
    similarity = 1.0 - (distance / 64.0)
    return max(0.0, min(1.0, similarity))


def detect_slide_changes(
    frames: list[tuple[Path, float]],
    threshold: float = 0.10,
) -> list[tuple[Path, float]]:
    """Detect frames where slide content changed.

    Args:
        frames: List of (frame_path, timestamp) tuples
        threshold: Perceptual difference threshold (0.0 to 1.0)

    Returns:
        Subset of frames where content changed significantly
    """
    if not frames:
        return []

    changed_frames = [frames[0]]
    prev_hash = compute_frame_hash(frames[0][0])

    for frame_path, timestamp in frames[1:]:
        curr_hash = compute_frame_hash(frame_path)
        similarity = compare_frames(prev_hash, curr_hash)

        if similarity < (1.0 - threshold):
            changed_frames.append((frame_path, timestamp))
            prev_hash = curr_hash

    return changed_frames
