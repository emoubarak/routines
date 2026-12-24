#!/usr/bin/env python3
"""Command line of routines_core/usage_limit.py: recognise a subscription usage limit in the output of a CLI."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from routines_core.usage_limit import main  # noqa: E402

sys.exit(main(sys.argv[1:]))
