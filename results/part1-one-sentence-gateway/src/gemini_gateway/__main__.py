"""Module entrypoint for `python -m gemini_gateway`."""

from __future__ import annotations

import sys

from gemini_gateway.cli import main

if __name__ == "__main__":
    sys.exit(main())
