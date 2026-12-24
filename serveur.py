#!/usr/bin/env python3
"""Earlier entry of the page, kept for units that run it. Same as `routines serve`."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from routines_core import cli  # noqa: E402

sys.exit(cli.main(["serve"]))
