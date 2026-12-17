# video2md

Turn video/audio files into transcripts and reports (Markdown or LaTeX) via an MCP server.

## Quick start

```bash
uvx --from git+https://github.com/farukerdem34/video2md video2md
```

Add to your MCP client config (`~/.claude.json`, `.mcp.json`, or `opencode.jsonc`):

```json
{
  "mcpServers": {
    "video2md": {
      "command": "uvx",
      "args": ["--from", "git+https://github.com/farukerdem34/video2md", "video2md"]
    }
  }
}
```

Then ask your agent: *"Write a Markdown report from /path/to/video.mp4"* — it calls `get_media_info` and `transcribe`, then writes the report.

## Claude Code plugin

```bash
claude --plugin-dir /path/to/video2md
# or
claude plugin marketplace add farukerdem34/video2md
claude plugin install video2md@video2md-marketplace
```
Commands: `/video2md:latex input.mp4`, `/video2md:markdown input.webm`.

## OpenCode

Install the plugin via CLI:

```bash
opencode plugin add farukerdem34/video2md
```

This registers the `video2md` MCP server plus skills, commands, and agents. Or open the repo in OpenCode and the `.opencode/` bundle loads automatically.

## Live transcription (macOS)

`video2md live` captures system audio (a Zoom/Meet/Teams call) and appends a timestamped transcript
to `transcript.md` while the meeting runs. This is a CLI mode, not an MCP tool.

Requirements: macOS 13+, Xcode Command Line Tools (`xcode-select --install`), and Screen Recording
permission for your terminal/agent app.

```bash
uv run video2md live --out transcript.md --language tr --model small
```

The first run compiles a small ScreenCaptureKit helper (~10–30 s) and may download the model
(~500 MB). Press Ctrl-C to stop; the transcript ends with a session footer.

To capture only one app or window, add a selector:

```bash
uv run video2md live --app Zoom --out transcript.md
uv run video2md live --app "Brave Browser" --app Slack --out transcript.md
uv run video2md live --window-title "Standup" --out transcript.md
```

`--app` is repeatable and matches an app's name, bundle id, or a case-insensitive substring;
`--window-title` matches exactly one on-screen window by substring. They are mutually exclusive;
with neither, all system audio is captured. No match or an ambiguous window lists candidates and
exits 1. Filtered capture is app-level audio, not a per-window isolation guarantee.

On-demand notes: run the recorder in the background, then ask your agent to "update notes to
`notes.md` using Obsidian callouts". The `live-notes` skill reads only new transcript lines and
appends to the notes file without clobbering existing content. In Claude Code,
`/video2md:live [transcript.md] [notes.md]` starts a session.

## CLI (without MCP / harness)

All core operations are also available directly from the terminal:

```bash
video2md info video.mp4
video2md transcribe video.mp4 --model small --language tr -o transcript.md
video2md extract-audio video.mp4 -o audio.wav
video2md frames video.mp4 --interval 2
video2md detect-slides video.mp4 --threshold 0.10
video2md slides video.mp4 -o slides.md
video2md backends
video2md cache-clear
video2md template latex -o report.tex
```

Run `video2md --help` and `video2md <command> --help` for options. With no subcommand,
`video2md` starts the MCP stdio server (as before).

## Contributing

Issues and PRs welcome at [github.com/farukerdem34/video2md](https://github.com/farukerdem34/video2md).

```bash
git clone https://github.com/farukerdem34/video2md.git
cd video2md
uv sync --all-extras
uv run pytest
```

## Documentation

- English detailed guide: [docs/guide.md](docs/guide.md)
- Turkish detailed guide: [docs/guide.tr.md](docs/guide.tr.md)
- Turkish quick start: [README.tr.md](README.tr.md)
