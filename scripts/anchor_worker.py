#!/usr/bin/env -S python3 -IS
"""Run installed checks in a disposable worker."""
import sys

ANCHOR_WORKER_PROTOCOL = 1


def select_runtime(runtimes):
    raise NotImplementedError


def run_container(runtime, tree, directory, checks):
    raise NotImplementedError


if __name__ == "__main__" and sys.argv[1:] != ["--anchor-probe"]:
    raise NotImplementedError
