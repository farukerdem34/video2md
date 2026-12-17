"""Command-line interface for human (non-MCP) usage.

Exposes the core video2md operations as subcommands so the tool can be used
directly from a terminal without an MCP harness.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any


def _format_timestamp(seconds: float) -> str:
    total = max(0, int(seconds))
    hours, rest = divmod(total, 3600)
    minutes, secs = divmod(rest, 60)
    return f"{hours:02d}:{minutes:02d}:{secs:02d}"


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="video2md",
        description="Turn video/audio files into transcripts and reports.",
    )
    sub = parser.add_subparsers(dest="command")

    # serve (default)
    sub.add_parser("serve", help="Run the MCP stdio server (default).")

    # live
    from .live import build_parser as build_live_parser

    live_parser = sub.add_parser("live", help="Live system-audio transcription (macOS).")
    # Reuse live parser's arguments by copying? Instead delegate: handle 'live' specially.
    # We'll keep a placeholder and dispatch raw argv for live.

    # info
    p = sub.add_parser("info", help="Show media file metadata.")
    p.add_argument("file", help="Path to a media file.")
    p.add_argument("--json", action="store_true", help="Print raw JSON.")

    # transcribe
    p = sub.add_parser("transcribe", help="Transcribe a media file.")
    p.add_argument("file")
    p.add_argument("--model", "-m", default=None, help="Model size (default: base).")
    p.add_argument("--language", "-l", default=None, help="ISO language code or 'auto'.")
    p.add_argument("--backend", default=None, help="Backend: faster-whisper/mlx-whisper/openai.")
    p.add_argument("--start", type=float, default=None, help="Start offset in seconds.")
    p.add_argument("--end", type=float, default=None, help="End offset in seconds.")
    p.add_argument("--out", "-o", default=None, help="Output file (default: stdout).")
    p.add_argument("--format", choices=["text", "json", "markdown"], default="text")
    p.add_argument("--force", action="store_true", help="Bypass cache.")
    p.add_argument("--word-timestamps", action="store_true")
    p.add_argument("--initial-prompt", default=None)

    # extract-audio
    p = sub.add_parser("extract-audio", help="Extract audio to 16kHz mono WAV.")
    p.add_argument("file")
    p.add_argument("--out", "-o", default=None)
    p.add_argument("--start", type=float, default=None)
    p.add_argument("--duration", type=float, default=None)

    # frames
    p = sub.add_parser("frames", help="Extract frames at regular intervals.")
    p.add_argument("file")
    p.add_argument("--interval", type=float, default=2.0)
    p.add_argument("--json", action="store_true")

    # detect-slides
    p = sub.add_parser("detect-slides", help="Extract frames and detect slide changes.")
    p.add_argument("file")
    p.add_argument("--threshold", type=float, default=0.10)
    p.add_argument("--json", action="store_true")

    # slides
    p = sub.add_parser("slides", help="Full slide pipeline -> markdown.")
    p.add_argument("file")
    p.add_argument("--out", "-o", default=None)
    p.add_argument("--interval", type=float, default=2.0)
    p.add_argument("--threshold", type=float, default=0.10)

    # backends
    sub.add_parser("backends", help="List available transcription backends.")

    # cache-clear
    sub.add_parser("cache-clear", help="Clear the transcript cache.")

    # template
    p = sub.add_parser("template", help="Print a report template.")
    p.add_argument("format", nargs="?", default="markdown", choices=["markdown", "latex", "md", "tex"])
    p.add_argument("--out", "-o", default=None)

    # keep live parser args by importing at dispatch time; attach dummy to allow help
    # Remove placeholder live_parser? We'll keep it but not parse its args here; instead handle raw.
    # Actually we need args for live. Let's attach live's arguments by merging.
    _attach_live_args(live_parser)

    return parser


def _attach_live_args(live_parser: argparse.ArgumentParser) -> None:
    # Import live build_parser and copy its arguments into our live_parser.
    from .live import build_parser as build_live_parser

    src = build_live_parser()
    for action in src._actions:
        if action.dest == "help":
            continue
        # Re-add argument by reconstructing from option strings
        if action.option_strings:
            kwargs = {}
            # copy common attributes
            for attr in ("default", "type", "choices", "help", "metavar", "nargs", "action", "const", "required"):
                val = getattr(action, attr, None)
                if val is not None and val is not argparse.SUPPRESS:
                    kwargs[attr] = val
            live_parser.add_argument(*action.option_strings, **kwargs)
        else:
            # positional
            pass


def cmd_info(args) -> int:
    from .media import get_media_info

    info = get_media_info(args.file)
    if args.json:
        print(json.dumps(info, indent=2, default=str))
    else:
        for k, v in info.items():
            print(f"{k}: {v}")
    return 0


def cmd_transcribe(args) -> int:
    from .transcribe import transcribe

    lang = None if args.language == "auto" else args.language
    result = transcribe(
        args.file,
        model_size=args.model,
        language=lang,
        backend=args.backend,
        start_seconds=args.start,
        end_seconds=args.end,
        force=args.force,
        word_timestamps=args.word_timestamps,
        initial_prompt=args.initial_prompt,
    )

    if args.format == "json":
        text = json.dumps(result, indent=2, default=str)
    elif args.format == "markdown":
        lines = [f"# Transcript\n"]
        lines.append(f"- File: {result['file_path']}")
        lines.append(f"- Language: {result.get('language')}")
        lines.append("")
        for seg in result["segments"]:
            lines.append(f"- [{_format_timestamp(seg['start'])}] {seg['text']}")
        text = "\n".join(lines) + "\n"
    else:
        lines = []
        for seg in result["segments"]:
            lines.append(f"[{_format_timestamp(seg['start'])}] {seg['text']}")
        text = "\n".join(lines) + "\n"

    if args.out:
        Path(args.out).write_text(text, encoding="utf-8")
        print(f"Wrote {args.out}")
    else:
        sys.stdout.write(text)
    return 0


def cmd_extract_audio(args) -> int:
    from .media import extract_audio

    out = extract_audio(args.file, output_path=args.out, start=args.start, duration=args.duration)
    print(out)
    return 0


def cmd_frames(args) -> int:
    from .frames import extract_frames

    frames = extract_frames(args.file, interval=args.interval)
    if args.json:
        print(json.dumps([{"path": str(p), "timestamp": ts} for p, ts in frames], indent=2))
    else:
        for path, ts in frames:
            print(f"{_format_timestamp(ts)}  {path}")
    return 0


def cmd_detect_slides(args) -> int:
    from .frames import extract_frames, detect_slide_changes

    frames = extract_frames(args.file)
    changed = detect_slide_changes(frames, args.threshold)
    if args.json:
        print(json.dumps([{"path": str(p), "timestamp": ts} for p, ts in changed], indent=2))
    else:
        for path, ts in changed:
            print(f"{_format_timestamp(ts)}  {path}")
    return 0


def cmd_slides(args) -> int:
    from .slides import process_slides, save_slides_markdown
    from .media import get_media_info

    slides = process_slides(args.file, interval=args.interval, threshold=args.threshold)
    info = get_media_info(args.file)
    if args.out:
        save_slides_markdown(slides, args.out, info["filename"], info["duration_seconds"])
        print(f"Wrote {args.out} ({len(slides)} slides)")
    else:
        content = "\n\n---\n\n".join(
            f"## Slide {i + 1} @ {_format_timestamp(ts)}\n\n{md}"
            for i, (ts, md) in enumerate(slides)
        )
        print(content)
    return 0


def cmd_backends(args) -> int:
    from .backends.registry import available_backends

    for b in available_backends():
        print(b)
    return 0


def cmd_cache_clear(args) -> int:
    from .cache import clear

    print(clear())
    return 0


def cmd_template(args) -> int:
    from .templates import get_template

    fmt = args.format.replace("md", "markdown").replace("tex", "latex")
    text = get_template(fmt)
    if args.out:
        Path(args.out).write_text(text, encoding="utf-8")
        print(f"Wrote {args.out}")
    else:
        sys.stdout.write(text)
    return 0


def main(argv: list[str] | None = None) -> int:
    # Preserve backward compat: `video2md live ...`
    raw = list(sys.argv[1:] if argv is None else argv)
    parser = build_parser()

    # If no args, run server.
    if not raw:
        from .server import main as server_main

        server_main()
        return 0

    # If first token is 'live', delegate to live_main with rest.
    if raw and raw[0] == "live":
        from .live import live_main

        return live_main(raw[1:])

    if raw and raw[0] in ("-h", "--help"):
        parser.print_help()
        return 0

    # If first token is unknown (not a subcommand), treat as server mode for compat.
    known = {a.dest for a in parser._subparsers._group_actions[0].choices.keys()} if False else set(parser._subparsers._group_actions[0].choices)
    # simpler:
    known = set(parser._subparsers._group_actions[0].choices.keys())
    if raw[0] not in known:
        # backward compat: maybe old usage `video2md` with no subcommand but args? run server
        from .server import main as server_main

        server_main()
        return 0

    args = parser.parse_args(raw)
    dispatch = {
        "serve": lambda a: (_run_server(), 0)[1],
        "info": cmd_info,
        "transcribe": cmd_transcribe,
        "extract-audio": cmd_extract_audio,
        "frames": cmd_frames,
        "detect-slides": cmd_detect_slides,
        "slides": cmd_slides,
        "backends": cmd_backends,
        "cache-clear": cmd_cache_clear,
        "template": cmd_template,
    }
    if args.command == "serve":
        from .server import main as server_main

        server_main()
        return 0
    return dispatch[args.command](args)


def _run_server() -> None:
    from .server import main as server_main

    server_main()


if __name__ == "__main__":
    raise SystemExit(main())
