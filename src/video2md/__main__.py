"""CLI dispatch."""

from __future__ import annotations

import sys


def main() -> None:
    from .cli import main as cli_main

    raise SystemExit(cli_main(sys.argv[1:]))


if __name__ == "__main__":
    raise SystemExit(main())
