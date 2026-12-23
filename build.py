#!/usr/bin/env python3
"""Build entry point: ``python3 build.py [all|database|android|web]``."""

import sys

if sys.version_info < (3, 11):
    sys.exit("Python 3.11 or newer is required to run the build.")

from buildsystem.cli import main

if __name__ == "__main__":
    raise SystemExit(main())
