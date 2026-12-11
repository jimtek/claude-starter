"""Check whether the feature branch merges cleanly with its base branch.
Changes nothing in the checkout or the branch. Run: merge_check.py check --base BRANCH
"""
import argparse
import json
import os
import re
import subprocess
import sys

CURRENT_WORK = re.compile(r"- (Spec|Task|Next):")
MARKER = re.compile(r"(<{7}|={7}|\|{7}|>{7})( |$)")


class Stop(Exception):
    """A reason to stop. The message goes to the user."""


def git(*args):
    run = subprocess.run(["git", *args], capture_output=True)
    return run.returncode, run.stdout, run.stderr.decode().strip()


def require_git_2_38():
    version = os.environ.get("MERGE_CHECK_GIT_VERSION")
    if version is None:
        version = git("--version")[1].decode().split()[2]
    found = re.match(r"(\d+)\.(\d+)", version)
    if not found or (int(found[1]), int(found[2])) < (2, 38):
        raise Stop(f"The merge check needs Git 2.38 or later. Installed: {version}.")


def current_work_only(text):
    """True if there is a conflict region and every line in it is a Current work line."""
    inside = found = False
    for line in text.splitlines():
        marker = MARKER.match(line)
        if line.startswith("<<<<<<<"):
            inside = found = True
        elif line.startswith(">>>>>>>"):
            inside = False
        elif marker:
            continue
        elif inside and not CURRENT_WORK.match(line):
            return False
    return found


def check(base, remote, current_work):
    require_git_2_38()
    if git("rev-parse", "-q", "--verify", "MERGE_HEAD")[0] == 0:
        raise Stop("A merge is in progress in this checkout. Finish or abort it first.")
    code, _, error = git("fetch", "--quiet", remote, base)
    if code:
        raise Stop(f"The fetch of {base} from {remote} failed: {error}")
    base_sha = git("rev-parse", "FETCH_HEAD")[1].decode().strip()
    code, out, error = git("merge-tree", "--write-tree", "--name-only", "-z", base_sha, "HEAD")
    if code not in (0, 1):
        raise Stop(f"git merge-tree failed: {error}")
    fields = out.decode().split("\0")
    tree, paths = fields[0], []
    for name in fields[1:]:
        if not name:
            break
        paths.append(name)
    paths = sorted(set(paths))
    status = "clean" if code == 0 else "other"
    if code == 1 and current_work and paths == ["CLAUDE.md"]:
        text = git("show", f"{tree}:CLAUDE.md")[1].decode()
        if current_work_only(text):
            status = "current-work"
    return {"status": status, "base_sha": base_sha, "paths": paths}


def merge(base_sha, next_line):
    raise NotImplementedError("merge is not implemented")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    one = commands.add_parser("check")
    one.add_argument("--base", required=True)
    one.add_argument("--remote", default="origin")
    one.add_argument("--current-work", action="store_true")
    two = commands.add_parser("merge")
    two.add_argument("--base-sha", required=True)
    two.add_argument("--next")
    args = parser.parse_args(argv)
    try:
        if args.command == "merge":
            print(json.dumps(merge(args.base_sha, args.next)))
            return 0
        print(json.dumps(check(args.base, args.remote, args.current_work)))
    except Stop as stop:
        print(f"merge_check: {stop}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
