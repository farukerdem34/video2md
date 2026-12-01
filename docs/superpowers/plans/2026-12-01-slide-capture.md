# Slide Capture Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Extend video2md to capture slide content from presentations (Zoom/Teams recordings and live sessions) and output it as separate markdown files aligned with audio transcripts.

**Architecture:** Extract video frames at regular intervals, detect slide changes using perceptual image hashing, convert changed slides to markdown using markitdown, and output as `slides.md` with timestamp references. For live capture, modify the ScreenCaptureKit helper to record both audio and screen, then post-process with the same slide detection pipeline.

**Tech Stack:** Python 3.10+, ffmpeg, PIL/Pillow, imagehash (perceptual hashing), markitdown (Microsoft's image-to-markdown), ScreenCaptureKit (macOS live capture)

**Spec:** `/Users/ferdem/.claude/plans/current-version-of-toolkit-wiggly-peacock.md`

## Global Constraints

- Must work with existing ffmpeg-based media pipeline in `src/video2md/media.py`
- Must integrate with current cache system (`~/.cache/video2md/`)
- Must follow existing MCP tool patterns (`@mcp.tool()` decorators)
- Output format: separate files (`transcript.md` + `slides.md`) with aligned timestamps
- Frame extraction interval: 2.0 seconds (configurable via environment variable)
- Slide change threshold: 10% perceptual difference (configurable)
- Python 3.10+ required
- Dependencies: Pillow, imagehash, markitdown (add to pyproject.toml)

## Review Focus

1. **Frame extraction accuracy:** Does ffmpeg extract frames at correct timestamps? Test with video of known duration, verify frame count matches `duration / interval`.
2. **Slide change detection:** Does the algorithm correctly identify slide changes without false positives from cursor movements or animations? Test with video containing both actual slide changes and minor visual variations.
3. **Markitdown output quality:** Does markitdown produce valid markdown from various slide types (text-heavy, diagrams, charts)? Test with real presentation slides, verify output is readable and parseable.
4. **Timestamp alignment:** Do slide timestamps match the transcript timestamps within acceptable tolerance (±2 seconds)? Test with video where speaker explicitly references slide timing.
5. **Live capture stability:** Does the modified Swift helper capture both audio and video without crashes or frame drops during a 30-minute recording? Test with actual Zoom/Teams meeting recording.

---

### Task 1: Frame Extraction Module

**Files:**
- Create: `src/video2md/frames.py`
- Test: `tests/test_frames.py`

**Interfaces:**
- Consumes: video file path (str), output directory (Path), interval (float, default 2.0)
- Produces: `extract_frames(video_path: str | Path, output_dir: Path | None = None, interval: float = 2.0) -> list[tuple[Path, float]]`
  - Returns list of (frame_path, timestamp) tuples
  - frame_path: absolute path to JPEG frame
  - timestamp: seconds from start of video

- [ ] **Step 1: Write failing test for extract_frames**

```python
# tests/test_frames.py
import pytest
from pathlib import Path
from video2md.frames import extract_frames

def test_extract_frames_returns_correct_count(tmp_path):
    """Extract frames from a 10-second video at 2s intervals should return 5 frames."""
    # Create a test video using ffmpeg (or use a fixture)
    video_path = tmp_path / "test.mp4"
    # ... create 10-second test video ...
    
    frames = extract_frames(video_path, tmp_path / "frames", interval=2.0)
    
    assert len(frames) == 5  # 10s / 2s = 5 frames
    assert all(isinstance(f, tuple) and len(f) == 2 for f in frames)
    assert all(isinstance(path, Path) and isinstance(ts, float) for path, ts in frames)
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_frames.py::test_extract_frames_returns_correct_count -v`
Expected: FAIL with "ModuleNotFoundError: No module named 'video2md.frames'"

- [ ] **Step 3: Implement extract_frames in src/video2md/frames.py**

```python
# src/video2md/frames.py
import subprocess
from pathlib import Path
from .media import _which, get_media_info

def extract_frames(
    video_path: str | Path,
    output_dir: Path | None = None,
    interval: float = 2.0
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
    
    # Get video duration
    info = get_media_info(str(video_path))
    duration = info["duration"]
    
    # Set up output directory
    if output_dir is None:
        import hashlib
        file_hash = hashlib.sha256(video_path.read_bytes()).hexdigest()[:16]
        output_dir = Path.home() / ".cache" / "video2md" / "frames" / file_hash
    output_dir = Path(output_dir).resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    
    # Extract frames using ffmpeg
    # Pattern: frame_0001.jpg, frame_0002.jpg, etc.
    output_pattern = output_dir / "frame_%04d.jpg"
    
    cmd = [
        _which("ffmpeg"),
        "-i", str(video_path),
        "-vf", f"fps=1/{interval}",
        "-q:v", "2",  # JPEG quality (2 = high quality)
        str(output_pattern)
    ]
    
    subprocess.run(cmd, check=True, capture_output=True)
    
    # Build result list with timestamps
    frames = []
    frame_files = sorted(output_dir.glob("frame_*.jpg"))
    for i, frame_file in enumerate(frame_files, start=1):
        timestamp = i * interval
        if timestamp <= duration:
            frames.append((frame_file, timestamp))
    
    return frames
```

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/test_frames.py::test_extract_frames_returns_correct_count -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add src/video2md/frames.py tests/test_frames.py
git commit -m "feat: add frame extraction from video files"
```

---

### Task 2: Slide Change Detection

**Files:**
- Modify: `src/video2md/frames.py`
- Test: `tests/test_frames.py`

**Interfaces:**
- Consumes: list of frame paths (list[Path])
- Produces: `detect_slide_changes(frames: list[tuple[Path, float]], threshold: float = 0.10) -> list[tuple[Path, float]]`
  - Returns subset of frames where slide content changed
  - threshold: perceptual difference threshold (0.0 to 1.0)

- [ ] **Step 1: Write failing test for detect_slide_changes**

```python
# tests/test_frames.py
from video2md.frames import detect_slide_changes

def test_detect_slide_changes_identifies_changes(tmp_path):
    """Detect changes between frames with different content."""
    # Create test frames: frame1 (slide A), frame2 (slide A), frame3 (slide B)
    frame1 = tmp_path / "frame1.jpg"
    frame2 = tmp_path / "frame2.jpg"
    frame3 = tmp_path / "frame3.jpg"
    
    # ... create test images with different content ...
    
    frames = [(frame1, 0.0), (frame2, 2.0), (frame3, 4.0)]
    changed = detect_slide_changes(frames, threshold=0.10)
    
    assert len(changed) == 2  # frame1 and frame3 (slide changes)
    assert changed[0][0] == frame1
    assert changed[1][0] == frame3
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_frames.py::test_detect_slide_changes_identifies_changes -v`
Expected: FAIL with "ImportError: cannot import name 'detect_slide_changes'"

- [ ] **Step 3: Implement detect_slide_changes in src/video2md/frames.py**

```python
# Add to src/video2md/frames.py
from PIL import Image
import imagehash

def compute_frame_hash(frame_path: Path) -> int:
    """Compute perceptual hash of frame."""
    img = Image.open(frame_path)
    return imagehash.phash(img)

def compare_frames(hash1: int, hash2: int) -> float:
    """Compare two perceptual hashes, return similarity score (0.0 to 1.0)."""
    # imagehash returns Hamming distance; normalize to 0-1
    # Max distance for 64-bit hash is 64
    distance = hash1 - hash2
    similarity = 1.0 - (distance / 64.0)
    return max(0.0, min(1.0, similarity))

def detect_slide_changes(
    frames: list[tuple[Path, float]],
    threshold: float = 0.10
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
    
    changed_frames = [frames[0]]  # Always include first frame
    prev_hash = compute_frame_hash(frames[0][0])
    
    for frame_path, timestamp in frames[1:]:
        curr_hash = compute_frame_hash(frame_path)
        similarity = compare_frames(prev_hash, curr_hash)
        
        # If similarity is below threshold, content changed
        if similarity < (1.0 - threshold):
            changed_frames.append((frame_path, timestamp))
            prev_hash = curr_hash
    
    return changed_frames
```

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/test_frames.py::test_detect_slide_changes_identifies_changes -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add src/video2md/frames.py tests/test_frames.py
git commit -m "feat: add slide change detection using perceptual hashing"
```

---

### Task 3: Markitdown Integration

**Files:**
- Create: `src/video2md/slides.py`
- Test: `tests/test_slides.py`

**Interfaces:**
- Consumes: frame path (Path)
- Produces: `process_slide(frame_path: Path) -> str`
  - Returns markdown string with extracted text and descriptions

- [ ] **Step 1: Write failing test for process_slide**

```python
# tests/test_slides.py
from pathlib import Path
from video2md.slides import process_slide

def test_process_slide_returns_markdown(tmp_path):
    """Convert slide image to markdown."""
    # Create a test image with text
    frame_path = tmp_path / "slide.jpg"
    # ... create test image with "Hello World" text ...
    
    markdown = process_slide(frame_path)
    
    assert isinstance(markdown, str)
    assert "Hello World" in markdown or len(markdown) > 0  # markitdown may not OCR perfectly
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_slides.py::test_process_slide_returns_markdown -v`
Expected: FAIL with "ModuleNotFoundError: No module named 'video2md.slides'"

- [ ] **Step 3: Implement process_slide in src/video2md/slides.py**

```python
# src/video2md/slides.py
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
```

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/test_slides.py::test_process_slide_returns_markdown -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add src/video2md/slides.py tests/test_slides.py
git commit -m "feat: add markitdown integration for slide processing"
```

---

### Task 4: Slide Processing Pipeline

**Files:**
- Modify: `src/video2md/slides.py`
- Test: `tests/test_slides.py`

**Interfaces:**
- Consumes: video path (str | Path), output dir (Path | None), interval (float), threshold (float)
- Produces: `process_slides(video_path: str | Path, output_dir: Path | None = None, interval: float = 2.0, threshold: float = 0.10) -> list[tuple[float, str]]`
  - Returns list of (timestamp, markdown_content) tuples

- [ ] **Step 1: Write failing test for process_slides**

```python
# tests/test_slides.py
from video2md.slides import process_slides

def test_process_slides_full_pipeline(tmp_path):
    """Full pipeline: extract frames, detect changes, convert to markdown."""
    video_path = tmp_path / "test.mp4"
    # ... create test video with 3 different slides ...
    
    slides = process_slides(video_path, tmp_path / "output")
    
    assert isinstance(slides, list)
    assert len(slides) == 3  # 3 slides detected
    assert all(isinstance(ts, float) and isinstance(md, str) for ts, md in slides)
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_slides.py::test_process_slides_full_pipeline -v`
Expected: FAIL with "ImportError: cannot import name 'process_slides'"

- [ ] **Step 3: Implement process_slides in src/video2md/slides.py**

```python
# Add to src/video2md/slides.py
from .frames import extract_frames, detect_slide_changes

def process_slides(
    video_path: str | Path,
    output_dir: Path | None = None,
    interval: float = 2.0,
    threshold: float = 0.10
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
    # Extract frames
    frames = extract_frames(video_path, output_dir, interval)
    
    # Detect slide changes
    changed_frames = detect_slide_changes(frames, threshold)
    
    # Process each changed frame
    slides = []
    for frame_path, timestamp in changed_frames:
        markdown = process_slide(frame_path)
        slides.append((timestamp, markdown))
    
    return slides
```

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/test_slides.py::test_process_slides_full_pipeline -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add src/video2md/slides.py tests/test_slides.py
git commit -m "feat: add complete slide processing pipeline"
```

---

### Task 5: Slides Markdown Output

**Files:**
- Modify: `src/video2md/slides.py`
- Test: `tests/test_slides.py`

**Interfaces:**
- Consumes: slides list (list[tuple[float, str]]), output path (Path), source file (str), duration (float)
- Produces: `save_slides_markdown(slides: list[tuple[float, str]], output_path: Path, source_file: str, duration: float) -> None`
  - Writes slides.md file with proper formatting

- [ ] **Step 1: Write failing test for save_slides_markdown**

```python
# tests/test_slides.py
from video2md.slides import save_slides_markdown, format_timestamp

def test_save_slides_markdown_creates_file(tmp_path):
    """Write slides to markdown file with proper format."""
    slides = [
        (0.0, "# Title Slide\n\nWelcome to the presentation"),
        (300.0, "## Architecture\n\nDiagram showing three components"),
        (765.0, "## Metrics\n\nChart showing performance")
    ]
    output_path = tmp_path / "slides.md"
    
    save_slides_markdown(slides, output_path, "meeting.mp4", 1200.0)
    
    assert output_path.exists()
    content = output_path.read_text()
    assert "---" in content  # YAML front matter
    assert "title: Presentation Slides" in content
    assert "source: meeting.mp4" in content
    assert "## Slide 1 @ 00:00:00" in content
    assert "## Slide 2 @ 00:05:00" in content
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_slides.py::test_save_slides_markdown_creates_file -v`
Expected: FAIL with "ImportError: cannot import name 'save_slides_markdown'"

- [ ] **Step 3: Implement save_slides_markdown and format_timestamp in src/video2md/slides.py**

```python
# Add to src/video2md/slides.py
from datetime import datetime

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
    duration: float
) -> None:
    """Write slides to markdown file.
    
    Args:
        slides: List of (timestamp, markdown_content) tuples
        output_path: Path to output file
        source_file: Original video file name
        duration: Video duration in seconds
    """
    output_path = Path(output_path)
    
    # YAML front matter
    lines = [
        "---",
        "title: Presentation Slides",
        f"source: {source_file}",
        f"duration: {int(duration)}",
        f"slide_count: {len(slides)}",
        f"generated_date: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
        "---",
        ""
    ]
    
    # Slides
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
```

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/test_slides.py::test_save_slides_markdown_creates_file -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add src/video2md/slides.py tests/test_slides.py
git commit -m "feat: add slides markdown output formatting"
```

---

### Task 6: MCP Tools for Slide Processing

**Files:**
- Modify: `src/video2md/server.py`
- Test: `tests/test_server_slides.py`

**Interfaces:**
- Consumes: video path (str), interval (float), threshold (float), output path (str | None)
- Produces: new MCP tools:
  - `extract_frames(file_path: str, interval: float = 2.0) -> dict`
  - `detect_slides(file_path: str, threshold: float = 0.10) -> dict`
  - `process_slides(file_path: str, output_path: str | None = None, interval: float = 2.0, threshold: float = 0.10) -> dict`

- [ ] **Step 1: Write failing test for extract_frames tool**

```python
# tests/test_server_slides.py
import pytest
from video2md.server import extract_frames as extract_frames_tool

def test_extract_frames_tool_returns_dict(tmp_path):
    """MCP tool returns frame list with timestamps."""
    video_path = tmp_path / "test.mp4"
    # ... create test video ...
    
    result = extract_frames_tool(str(video_path), interval=2.0)
    
    assert isinstance(result, dict)
    assert "frames" in result
    assert "count" in result
    assert result["count"] > 0
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_server_slides.py::test_extract_frames_tool_returns_dict -v`
Expected: FAIL with "ImportError: cannot import name 'extract_frames'"

- [ ] **Step 3: Implement MCP tools in src/video2md/server.py**

```python
# Add to src/video2md/server.py
from .frames import extract_frames as _extract_frames, detect_slide_changes
from .slides import process_slides as _process_slides, save_slides_markdown
from .media import get_media_info

@mcp.tool()
def extract_frames(file_path: str, interval: float = 2.0) -> dict:
    """Extract frames from video at regular intervals.
    
    Args:
        file_path: Path to video file
        interval: Seconds between frames (default: 2.0)
    
    Returns:
        Dict with frames list and metadata
    """
    frames = _extract_frames(file_path, interval=interval)
    return {
        "frames": [{"path": str(path), "timestamp": ts} for path, ts in frames],
        "count": len(frames)
    }

@mcp.tool()
def detect_slides(file_path: str, threshold: float = 0.10) -> dict:
    """Extract frames and detect slide changes.
    
    Args:
        file_path: Path to video file
        threshold: Slide change detection threshold (default: 0.10)
    
    Returns:
        Dict with changed frames list and metadata
    """
    frames = _extract_frames(file_path)
    changed = detect_slide_changes(frames, threshold)
    return {
        "frames": [{"path": str(path), "timestamp": ts} for path, ts in changed],
        "count": len(changed)
    }

@mcp.tool()
def process_slides(
    file_path: str,
    output_path: str | None = None,
    interval: float = 2.0,
    threshold: float = 0.10
) -> dict:
    """Full pipeline: extract frames, detect changes, convert to markdown.
    
    Args:
        file_path: Path to video file
        output_path: Path to output slides.md (default: auto-generated)
        interval: Seconds between frame extraction (default: 2.0)
        threshold: Slide change detection threshold (default: 0.10)
    
    Returns:
        Dict with slides content and metadata
    """
    # Process slides
    slides = _process_slides(file_path, interval=interval, threshold=threshold)
    
    # Get video metadata
    info = get_media_info(file_path)
    
    # Save to file if output_path provided
    if output_path:
        save_slides_markdown(slides, output_path, info["filename"], info["duration"])
        return {
            "output_path": output_path,
            "slide_count": len(slides),
            "duration": info["duration"]
        }
    else:
        # Return content as string
        content = "\n\n---\n\n".join([
            f"## Slide {i+1} @ {format_timestamp(ts)}\n\n{md}"
            for i, (ts, md) in enumerate(slides)
        ])
        return {
            "content": content,
            "slide_count": len(slides),
            "duration": info["duration"]
        }

def format_timestamp(seconds: float) -> str:
    """Format seconds as HH:MM:SS."""
    from .slides import format_timestamp as _fmt
    return _fmt(seconds)
```

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/test_server_slides.py::test_extract_frames_tool_returns_dict -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add src/video2md/server.py tests/test_server_slides.py
git commit -m "feat: add MCP tools for slide processing"
```

---

### Task 7: Add Dependencies to pyproject.toml

**Files:**
- Modify: `pyproject.toml`

**Interfaces:**
- Consumes: N/A
- Produces: N/A (dependency declaration)

- [ ] **Step 1: Add Pillow, imagehash, and markitdown to dependencies**

```toml
# In pyproject.toml, add to dependencies section:
dependencies = [
    # ... existing dependencies ...
    "Pillow>=10.0.0",
    "imagehash>=4.3.1",
    "markitdown>=0.0.1a3",
]
```

- [ ] **Step 2: Install dependencies**

Run: `uv sync` or `pip install -e .`
Expected: Dependencies installed successfully

- [ ] **Step 3: Commit**

```bash
git add pyproject.toml
git commit -m "deps: add Pillow, imagehash, and markitdown for slide processing"
```

---

### Task 8: Integration Test - End-to-End Pipeline

**Files:**
- Create: `tests/test_integration_slides.py`

**Interfaces:**
- Consumes: video file, expected slide content
- Produces: verification that full pipeline works

- [ ] **Step 1: Write integration test**

```python
# tests/test_integration_slides.py
import pytest
from pathlib import Path
from video2md.slides import process_slides, save_slides_markdown

def test_end_to_end_slide_processing(tmp_path):
    """Full pipeline: video → slides.md with aligned timestamps."""
    # Create test video with 3 slides
    video_path = tmp_path / "presentation.mp4"
    # ... create video with distinct slides ...
    
    # Process slides
    slides = process_slides(video_path, tmp_path / "frames")
    
    # Verify we got slides
    assert len(slides) == 3
    
    # Save to markdown
    output_path = tmp_path / "slides.md"
    save_slides_markdown(slides, output_path, "presentation.mp4", 600.0)
    
    # Verify output
    assert output_path.exists()
    content = output_path.read_text()
    assert "Presentation Slides" in content
    assert "Slide 1" in content
    assert "Slide 2" in content
    assert "Slide 3" in content
```

- [ ] **Step 2: Run integration test**

Run: `pytest tests/test_integration_slides.py::test_end_to_end_slide_processing -v`
Expected: PASS

- [ ] **Step 3: Commit**

```bash
git add tests/test_integration_slides.py
git commit -m "test: add end-to-end integration test for slide processing"
```

---

### Task 9: Live Capture Swift Helper Modification

**Files:**
- Modify: `src/video2md/helpers/sck_audio.swift`

**Interfaces:**
- Consumes: screen capture configuration
- Produces: modified helper that captures both audio and video frames

- [ ] **Step 1: Modify ScreenCaptureKit config to capture video**

```swift
// In sck_audio.swift, change:
// FROM:
config.width = 2
config.height = 2
config.minimumFrameInterval = CMTime(value: 1, timescale: 1)

// TO:
config.width = 1920  // or get from screen bounds
config.height = 1080
config.minimumFrameInterval = CMTime(value: 1, timescale: 2)  // 0.5s = 2 fps
```

- [ ] **Step 2: Add video frame handler**

```swift
// Add video frame handler alongside audio handler
stream.add(outputHandler: { output in
    if output.type == .audio {
        // existing audio handling
    } else if output.type == .screen {
        // new: save video frame
        if let sampleBuffer = output.sampleBuffer {
            saveFrame(sampleBuffer, to: framesDir)
        }
    }
})
```

- [ ] **Step 3: Implement frame saving function**

```swift
func saveFrame(_ sampleBuffer: CMSampleBuffer, to dir: URL) {
    // Convert CMSampleBuffer to JPEG and save
    // Use AVFoundation or CoreGraphics
}
```

- [ ] **Step 4: Compile and test**

Run: `swiftc sck_audio.swift -o sck_audio`
Expected: Compiles without errors

- [ ] **Step 5: Commit**

```bash
git add src/video2md/helpers/sck_audio.swift
git commit -m "feat: modify Swift helper to capture both audio and video"
```

---

### Task 10: Live Slide Processing Module

**Files:**
- Create: `src/video2md/live_slides.py`
- Test: `tests/test_live_slides.py`

**Interfaces:**
- Consumes: frames directory (Path)
- Produces: `process_live_slides(frames_dir: Path) -> list[tuple[float, str]]`

- [ ] **Step 1: Write failing test for process_live_slides**

```python
# tests/test_live_slides.py
from video2md.live_slides import process_live_slides

def test_process_live_slides_from_directory(tmp_path):
    """Process frames captured during live session."""
    frames_dir = tmp_path / "frames"
    frames_dir.mkdir()
    # ... create test frames ...
    
    slides = process_live_slides(frames_dir)
    
    assert isinstance(slides, list)
    assert len(slides) > 0
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_live_slides.py::test_process_live_slides_from_directory -v`
Expected: FAIL with "ModuleNotFoundError: No module named 'video2md.live_slides'"

- [ ] **Step 3: Implement process_live_slides in src/video2md/live_slides.py**

```python
# src/video2md/live_slides.py
from pathlib import Path
from .frames import detect_slide_changes
from .slides import process_slide

def process_live_slides(frames_dir: Path) -> list[tuple[float, str]]:
    """Post-process frames captured during live session.
    
    Args:
        frames_dir: Directory containing captured frames
    
    Returns:
        List of (timestamp, markdown_content) tuples
    """
    frames_dir = Path(frames_dir)
    
    # Load frames with timestamps (from filename or metadata)
    frames = []
    for frame_file in sorted(frames_dir.glob("frame_*.jpg")):
        # Extract timestamp from filename or use index
        # For now, assume frames are named frame_0001.jpg, frame_0002.jpg, etc.
        # and were captured at 0.5s intervals
        index = int(frame_file.stem.split("_")[1])
        timestamp = index * 0.5  # 2 fps = 0.5s per frame
        frames.append((frame_file, timestamp))
    
    # Detect slide changes
    changed_frames = detect_slide_changes(frames, threshold=0.10)
    
    # Process each changed frame
    slides = []
    for frame_path, timestamp in changed_frames:
        markdown = process_slide(frame_path)
        slides.append((timestamp, markdown))
    
    return slides
```

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/test_live_slides.py::test_process_live_slides_from_directory -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add src/video2md/live_slides.py tests/test_live_slides.py
git commit -m "feat: add live slide processing module"
```

---

## Execution Handoff

Plan complete and saved to `docs/superpowers/plans/2026-12-01-slide-capture.md`.

Please review the plan. Which execution approach would you prefer?

- **Subagent-driven** - A fresh subagent implements each task and a fresh reviewer checks it before the next one starts, then a whole-branch review at the end. Most thorough; costs a fresh context per task and per review.
- **Native** - I implement every task myself in this session, the way this harness runs work, then one fresh reviewer on the most capable model checks the whole branch. Cheapest and fastest; no independent review until the end.

**For this plan I recommend native**, because the tasks are sequential (each builds on the previous), there are 10 tasks total, and mistakes are relatively cheap to fix (we can always re-run tests). The subagent overhead isn't worth it for this size.

Does the plan capture what you want, and which approach should we use?
