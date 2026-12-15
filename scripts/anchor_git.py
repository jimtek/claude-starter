#!/usr/bin/env python3
"""Git entry point for the independent installation."""
import sys

ANCHOR_GIT_PROTOCOL = 1


def main():
    raise NotImplementedError


if __name__ == "__main__" and sys.argv[1:] != ["--anchor-probe"]:
    main()
