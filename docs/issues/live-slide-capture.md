# Issue: feat: live slide capture during meetings

## Summary

Implement live slide capture during Zoom/Teams meetings by modifying the ScreenCaptureKit helper to record video frames alongside audio, then post-process with the existing slide detection pipeline.

## Background

The slide capture feature currently works for recorded video files:
- Extract frames at regular intervals
- Detect slide changes using perceptual hashing
- Convert slides to markdown using markitdown
- Output as `slides.md` with aligned timestamps

This issue extends that functionality to **live capture** during meetings.

## Requirements

### 1. Modify Swift Helper

Update `src/video2md/helpers/sck_audio.swift` to:
- Capture video frames (not just audio) via ScreenCaptureKit
- Remove the 2x2 dimension hack (`config.width = 2; config.height = 2`)
- Set reasonable video dimensions (e.g., 1920x1080 or screen bounds)
- Set frame interval to 0.5s (2 fps) for slide capture
- Add video frame handler alongside audio handler
- Save frames to a temporary directory during recording

### 2. Live Slide Processing Module

Create `src/video2md/live_slides.py`:
- `start_live_capture(output_dir)` - start audio + screen recording
- `stop_live_capture()` - stop recording, return paths to audio and frames
- `process_live_slides(frames_dir)` - post-process captured frames using existing `detect_slide_changes` and `process_slide` functions

### 3. Integration with Live Transcription

Wire the live slide capture into the existing `/video2md:live` command:
- Start both audio transcription and screen capture
- After meeting ends, post-process frames with slide detection
- Align slide timestamps with transcript timestamps
- Output both `transcript.md` and `slides.md`

## Implementation Notes

- Use the existing slide detection pipeline (`detect_slide_changes`, `process_slide`) for post-processing
- Frame extraction happens during recording (2 fps), then slide change detection runs after
- Consider memory/disk usage for long meetings (30+ minutes at 2 fps = 3600+ frames)
- May need to clean up intermediate frames after processing

## Acceptance Criteria

- [ ] Swift helper captures both audio and video frames
- [ ] Frames are saved to temporary directory during recording
- [ ] Post-processing detects slide changes and converts to markdown
- [ ] Output includes both `transcript.md` and `slides.md` with aligned timestamps
- [ ] Works with actual Zoom/Teams meeting recordings
- [ ] No performance degradation for audio-only live transcription

## Labels

- enhancement
- live-capture
