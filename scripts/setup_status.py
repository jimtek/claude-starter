#!/usr/bin/env python3
"""Show which parts of the setup work. Changes no project file."""
from pathlib import Path
import sys

PROJECT = Path(__file__).resolve().parents[1]
LIMIT = 15  # Seconds for a tool to answer.


def main(argv=None):
    raise NotImplementedError("check the prerequisites")


if __name__ == "__main__":
    sys.exit(main())
