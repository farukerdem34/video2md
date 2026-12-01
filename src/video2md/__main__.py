"""CLI dispatch: no arguments starts the MCP stdio server; `live` starts the recorder."""

from __future__ import annotations

import sys


def main() -> None:
    if len(sys.argv) > 1 and sys.argv[1] == "live":
        from .live import live_main

        raise SystemExit(live_main(sys.argv[2:]))

    from .server import main as server_main

    server_main()


if __name__ == "__main__":
    main()
