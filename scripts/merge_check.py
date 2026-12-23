"""Check whether the feature branch merges cleanly with its base branch, and
merge it when only Current work conflicts.
check changes nothing in the checkout or the branch: merge_check.py check --base BRANCH
merge merges the tested commit: merge_check.py merge --base-sha HASH [--next LINE]
"""
import argparse
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys

CURRENT_WORK = re.compile(r"- (Spec|Task|Next):")
MARKER = re.compile(r"(<{7}|={7}|\|{7}|>{7})( |$)")
HEADING = re.compile(r"#{1,2} ")


class Stop(Exception):
    """A reason to stop. The message goes to the user."""


GIT = "git"


def git(*args):
    run = subprocess.run([GIT, *args], capture_output=True)
    return run.returncode, run.stdout, run.stderr.decode().strip()


def claude_text(data):
    """CLAUDE.md as text. Line endings stay as stored."""
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError as error:
        raise Stop(f"CLAUDE.md isn't valid UTF-8: {error}.") from None


def read(path):
    with open(path, encoding="utf-8", newline="") as file:
        return file.read()


def write(path, text):
    with open(path, "w", encoding="utf-8", newline="") as file:
        file.write(text)


def require_git_2_38():
    version = os.environ.get("MERGE_CHECK_GIT_VERSION")
    if version is None:
        version = git("--version")[1].decode().split()[2]
    found = re.match(r"(\d+)\.(\d+)", version)
    if not found or (int(found[1]), int(found[2])) < (2, 38):
        raise Stop(f"The merge check needs Git 2.38 or later. Installed: {version}.")


def sections(lines):
    """Each line, and whether it is under the "## Current work" heading."""
    section = None
    for line in lines:
        if HEADING.match(line):
            section = line.strip()
        yield line, section == "## Current work"


def current_work_only(text):
    """True if there is a conflict region and every line in it is a Current work line."""
    inside = found = False
    for line, current in sections(text.splitlines()):
        if line.startswith("<<<<<<<"):
            inside = found = True
        elif line.startswith(">>>>>>>"):
            inside = False
        elif MARKER.match(line):
            continue
        elif inside and not (current and CURRENT_WORK.match(line)):
            return False
    return found


def require_no_merge_in_progress():
    code, _, error = git("rev-parse", "-q", "--verify", "MERGE_HEAD")
    if code not in (0, 1):
        raise Stop(f"Cannot inspect merge state: {error}")
    if code == 0:
        raise Stop("A merge is in progress in this checkout. Finish or abort it first.")


def names(*args):
    """The NUL-separated paths that a git command prints."""
    code, out, error = git(*args)
    if code:
        raise Stop(f"git {args[0]} failed: {error}")
    return [os.fsdecode(name) for name in out.split(b"\0") if name]


def check(base, remote, current_work):
    require_git_2_38()
    require_no_merge_in_progress()
    ref = "refs/heads/" + base
    if not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_-]*", remote):
        raise Stop("Choose a configured remote for the fetch.")

    def tip():
        status, output, _ = git("ls-remote", "--exit-code", "--refs", remote, ref)
        fields = output.decode().split()
        if (status or len(fields) != 2 or fields[1] != ref
                or not re.fullmatch("[0-9a-f]{40}|[0-9a-f]{64}", fields[0])):
            raise Stop(f"Cannot fetch {ref} from {remote}. Check the branch and retry.")
        return fields[0]

    # FETCH_HEAD is shared with unrelated fetches. Use only the exact
    # advertised branch and reject movement while the objects arrive.
    base_sha = tip()
    code, _, error = git("fetch", "--quiet", "--no-tags", "--no-write-fetch-head", remote, ref)
    if code:
        raise Stop(f"The fetch of {base} from {remote} failed: {error}")
    if tip() != base_sha or git("cat-file", "-t", base_sha)[:2] != (0, b"commit\n"):
        raise Stop(f"Cannot verify the fetched tip of {ref}. Repeat the merge check.")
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
        if current_work_only(claude_text(git("show", f"{tree}:CLAUDE.md")[1])):
            status = "current-work"
    return {"status": status, "base_sha": base_sha, "paths": paths}


def keep_ours(text):
    """Resolve each conflict region to this branch's side."""
    kept, side = [], None
    for line in text.splitlines(keepends=True):
        if line.startswith("<<<<<<<"):
            side = "ours"
        elif side and line.startswith(("|||||||", "=======")):
            side = "theirs"
        elif side and line.startswith(">>>>>>>"):
            side = None
        elif side != "theirs":
            kept.append(line)
    return "".join(kept)


def current_work_lines(text):
    return [line for line, current in sections(text.splitlines())
            if current and CURRENT_WORK.match(line)]


def keep_head_lines(text):
    """Set each Current work line to its value in HEAD:CLAUDE.md. Line endings stay.
    Git merges a base change outside a conflict region without asking."""
    code, data, _ = git("show", "HEAD:CLAUDE.md")
    if code:
        return text
    head = {}
    for line, current in sections(claude_text(data).splitlines()):
        found = CURRENT_WORK.match(line)
        if current and found:
            head.setdefault(found[1], line)
    lines = text.splitlines(keepends=True)
    for number, (line, current) in enumerate(sections(lines)):
        found = CURRENT_WORK.match(line)
        if current and found and found[1] in head:
            lines[number] = head[found[1]] + line[len(line.rstrip("\r\n")):]
    return "".join(lines)


def set_next(text, next_line):
    """Replace the Next line under Current work. Its line ending stays."""
    lines = text.splitlines(keepends=True)
    for number, (line, current) in enumerate(sections(lines)):
        if current and line.startswith("- Next:"):
            lines[number] = f"- Next: {next_line}" + line[len(line.rstrip("\r\n")):]
            return "".join(lines)
    raise Stop("CLAUDE.md has no Next line under ## Current work.")


def changed_paths(*revisions):
    return set(names("diff", "--no-renames", "--name-only", "-z", *revisions, "--"))


def local_obstruction(path, tracked):
    """Find the first existing entry in the way of a new file."""
    entry = Path()
    for part in Path(path).parts:
        entry /= part
        try:
            mode = entry.lstat().st_mode
        except FileNotFoundError:
            return None
        except OSError as error:
            raise Stop(f"Could not check {entry}: {error}. Nothing was merged.") from None
        if str(entry) == path:
            return path
        if not stat.S_ISDIR(mode):
            # A clean tracked file can become a directory in the merge.
            return None if str(entry) in tracked else str(entry)
    return None


def blocked_paths(base_sha):
    """Uncommitted paths that the feature changed or that the merge would change."""
    code, out, error = git("merge-base", "HEAD", base_sha)
    if code:
        raise Stop(f"{base_sha} and HEAD have no common commit: {error or 'git merge-base failed'}. "
                   "Nothing was merged.")
    point = out.decode().strip()
    code, out, error = git("merge-tree", "--write-tree", base_sha, "HEAD")
    if code not in (0, 1) or not out.split():
        raise Stop(f"git merge-tree failed: {error}. Nothing was merged.")
    tree = out.split(maxsplit=1)[0].decode("ascii")
    candidates = changed_paths(point, "HEAD") | changed_paths("HEAD", tree)
    staged = changed_paths("--cached", "HEAD")
    tracked = set(names("ls-tree", "-r", "-z", "--name-only", "HEAD"))
    unstaged = changed_paths()

    blocked = staged | (candidates & unstaged)
    for path in candidates - tracked:
        obstruction = local_obstruction(path, tracked)
        if obstruction is not None:
            blocked.add(obstruction)
    return sorted(blocked)


def merge(base_sha, next_line):
    require_git_2_38()
    require_no_merge_in_progress()
    if git("cat-file", "-e", base_sha + "^{commit}")[0]:
        raise Stop(f"{base_sha} is not a commit in this repo. Run check first.")
    if git("merge-base", "--is-ancestor", base_sha, "HEAD")[0] == 0:
        text = claude_text(git("show", "HEAD:CLAUDE.md")[1])
        return {"merged": False, "merge_sha": git("rev-parse", "HEAD")[1].decode().strip(),
                "kept": current_work_lines(text)}
    blocked = blocked_paths(base_sha)
    if blocked:
        raise Stop("Local changes block the merge: " + ", ".join(blocked) + ". Nothing was merged.")
    if GIT != "git" and os.environ.get("ANCHOR_SESSION"):
        code, out, error = git("anchor-merge", base_sha, json.dumps(next_line))
        if code:
            raise Stop(f"{error} Inspect the checkout before retrying.")
        return json.loads(out)
    code, out, error = git("merge", "--no-commit", "--no-ff", "--no-overwrite-ignore", base_sha)
    if code == 125:
        raise Stop(f"Git policy refused the merge: {error}. Inspect the checkout before retrying.")
    try:
        kept = finish_merge(code, out, error, next_line)
    except Exception as failure:  # any error after the merge starts: leave the checkout as it was
        reason = str(failure) if isinstance(failure, Stop) else f"The merge failed: {failure}."
        state, _, detail = git("rev-parse", "-q", "--verify", "MERGE_HEAD")
        if state not in (0, 1):
            raise Stop(f"{reason} Cannot inspect merge state: {detail}") from None
        if state == 1:
            raise Stop(f"{reason}\nNothing was merged.") from None
        code, _, error = git("merge", "--abort")
        if code:
            raise Stop(f"{reason}\ngit merge --abort failed: {error}\n"
                       "Check the checkout: the merge may still be in progress.") from None
        raise Stop(f"{reason}\nThe merge was aborted.") from None
    return {"merged": True, "merge_sha": git("rev-parse", "HEAD")[1].decode().strip(),
            "kept": kept}


def finish_merge(code, out, error, next_line):
    """Resolve CLAUDE.md, commit the merge and return the kept Current work lines."""
    conflicts = sorted(names("diff", "--name-only", "--diff-filter=U", "-z"))
    if code and not conflicts:
        raise Stop(f"Git refused the merge: {error or out.decode().strip()}")
    claude = Path("CLAUDE.md")
    if claude.is_symlink():
        raise Stop("Cannot resolve a symbolic link as CLAUDE.md.")
    if conflicts:
        if conflicts != ["CLAUDE.md"] or not current_work_only(read(claude)):
            raise Stop("Another conflict: " + ", ".join(conflicts) + ".")
        write(claude, keep_ours(read(claude)))
    if claude.exists():
        write(claude, keep_head_lines(read(claude)))
    if next_line is not None and claude.exists():
        write(claude, set_next(read(claude), next_line))
    kept = current_work_lines(read(claude)) if claude.exists() else []
    if claude.exists():
        code, _, error = git("add", "CLAUDE.md")
        if code:
            raise Stop(f"Git refused staging: {error}")
    code, out, error = git("commit", "--no-edit")
    if code:
        raise Stop("Git refused the merge commit: " + "\n".join(
            part for part in (out.decode().strip(), error) if part))
    return kept


def unsafe_policy(policy, registered):
    if registered:
        if any(not root.is_absolute() or not root.is_dir() for root in registered):
            return True
        if not registered[1].samefile(Path.cwd()):
            return True
        return any(parent.samefile(root) for parent in policy.resolve(strict=True).parents
                   for root in registered)


    # Both helpers must run standalone. Git cannot discover the second
    # checkout safely until we know the policy is external.
    for parent in policy.resolve(strict=True).parents:
        if parent.samefile(Path.cwd()):
            return True
        try:
            (parent / ".git").lstat()  # Includes linked worktrees.
        except FileNotFoundError:
            continue
        return True
    return False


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
    for action in (one, two):
        action.add_argument("--registered-roots", nargs=2, type=Path)
        action.add_argument("--git-policy", type=Path)
        action.add_argument("--expected-head")
    args = parser.parse_args(argv)
    global GIT
    try:
        if args.git_policy or args.expected_head or args.registered_roots:
            policy = args.git_policy
            if (not policy or not policy.is_absolute() or not policy.is_file()
                    or unsafe_policy(policy, args.registered_roots) or not os.access(policy, os.X_OK)):
                raise Stop("Restore trusted Git policy outside the checkout and retry.")
            GIT = str(policy.resolve())
            code, revision, error = git("rev-parse", "HEAD")
            if code or revision.decode().strip() != args.expected_head:
                raise Stop("The head changed. Check the inputs again before retrying.")
        code, out, error = git("rev-parse", "--show-toplevel")
        if code:
            raise Stop(f"Not in a Git repo: {error}")
        os.chdir(out.decode().strip())  # paths and CLAUDE.md are relative to the repo root
        if args.command == "merge":
            print(json.dumps(merge(args.base_sha, args.next)))
            return 0
        print(json.dumps(check(args.base, args.remote, args.current_work)))
    except (Stop, OSError) as stop:
        print(f"merge_check: {stop}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
