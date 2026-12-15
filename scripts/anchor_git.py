#!/usr/bin/env -S python3 -IS
"""Git adapter for calls made by the independently installed controller."""
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import subprocess
import sys

ANCHOR_GIT_PROTOCOL = 1

READ = {"rev-parse", "show", "status", "ls-tree", "ls-files", "merge-base", "merge-tree",
        "rev-list", "diff", "cat-file", "write-tree", "log"}
CONFIG = re.compile(
    r"core\.(repositoryformatversion|filemode|bare|logallrefupdates|ignorecase|precomposeunicode|hookspath)"
    r"|user\.(name|email)|remote\.[^.]+\.(url|fetch)|branch\..+\.(remote|merge)"
    r"|extensions\.objectformat")
HASH = r"(?:[a-f0-9]{40}|[a-f0-9]{64})"


def require(ok, reason="unapproved Git operation"):
    if not ok:
        raise ValueError(reason)


def command(repo, *args):
    return ["git", "-C", str(repo), "-c", "core.hooksPath=/dev/null", "-c", "core.fsmonitor=false",
            "-c", "fetch.fsckObjects=true", "-c", "protocol.ext.allow=never", *args]


def read(repo, *args):
    return subprocess.check_output(command(repo, *args), env=ENV).decode().strip()


def check_config(repo):
    keys = read(repo, "config", "--local", "--no-includes", "--name-only", "--list")
    require(all(CONFIG.fullmatch(k) for k in keys.splitlines()), "unsupported local Git configuration")
    require(Path(read(repo, "rev-parse", "--show-toplevel")).samefile(repo))
    if "core.hookspath" in keys.splitlines():
        require(read(repo, "config", "--local", "--get-all", "core.hooksPath") == ".githooks",
                "unsupported hook directory")


def live_inputs(repo, roots, request, argv):
    for root in set(roots):
        check_config(root)
    ref = read(repo, "symbolic-ref", "HEAD")
    require(ref.startswith("refs/heads/"), "expected a local branch")
    branch = ref[len("refs/heads/"):]
    if argv[0] in ("commit", "merge"):
        state = Path(read(repo, "rev-parse", "--absolute-git-dir")) / "MERGE_HEAD"
        if argv == ["commit", "--no-edit"]:
            expected = request["approval"]["argv"][-1]
            require(state.read_bytes() == (expected + "\n").encode(), "unexpected merge parents")
        else:
            require(not os.path.lexists(state), "unexpected merge in progress")
    require(branch not in ("main", "master", request["default"]), "protected default branch")
    actual = dict(repository=str(repo), argv=argv, branch=branch,
                  heads=[read(root, "rev-parse", "HEAD") for root in roots],
                  tree=read(repo, "write-tree"))
    if argv[0] == "push":
        require(len(argv) == 3 and not argv[1].startswith("-"))
        revision = read(repo, "rev-parse", "HEAD")
        require(argv[2] == revision + ":refs/heads/" + branch)
        destinations = read(repo, "remote", "get-url", "--push", "--all", argv[1]).splitlines()
        require(len(destinations) == 1)
        actual["destination"] = destinations[0]
        require(actual["destination"].startswith("https://") or Path(actual["destination"]).is_absolute())
    return actual


def merge_state(repo):
    """Keep the merge instance and index private to the initiating session."""
    head = Path(read(repo, "rev-parse", "--absolute-git-dir")) / "MERGE_HEAD"
    info = head.stat()
    index = subprocess.check_output(command(repo, "ls-files", "--stage", "-z"), env=ENV)
    return [info.st_dev, info.st_ino, info.st_ctime_ns, head.read_text(),
            read(repo, "symbolic-ref", "HEAD"), read(repo, "rev-parse", "HEAD"),
            hashlib.sha256(index).hexdigest()]


def require_owned(repo, owner):
    require(owner.is_file() and json.loads(owner.read_text()) == merge_state(repo),
            "merge ownership or staged work changed, inspect the checkout")


def write(repo, roots, request, args, worker, owner):
    grant = request["approval"]
    require(grant and str(repo) == grant["repository"])
    merge = grant["argv"][0] == "merge"
    if merge:
        require(grant["argv"][:-1] == ["merge", "--no-commit", "--no-ff", "--no-overwrite-ignore"]
                and re.fullmatch(HASH, grant["argv"][-1]))
    if merge and args != grant["argv"]:
        require_owned(repo, owner)
    if merge and args == ["merge", "--abort"]:
        require(read(repo, "rev-parse", "MERGE_HEAD") == grant["argv"][-1])
        return
    if merge and args in (["add", "CLAUDE.md"], ["commit", "--no-edit"]):
        require(read(repo, "rev-parse", "MERGE_HEAD") == grant["argv"][-1])
        if args[0] == "add":
            return
    else:
        require(args == grant["argv"])
        require((args[:2] == ["commit", "-m"] and len(args) == 3)
                or args[0] == "push" or
                (args[:-1] == ["merge", "--no-commit", "--no-ff", "--no-overwrite-ignore"]
                 and re.fullmatch(HASH, args[-1])))
    proposed = live_inputs(repo, roots, request, args)
    if merge and args[0] == "commit":
        require(proposed["heads"] == grant["heads"] and proposed["branch"] == grant["branch"])
        proposed["merge_head"] = grant["argv"][-1]
    else:
        require(proposed == grant)
    check = dict(proposed, run_id=secrets.token_hex(24), roots=list(map(str, roots)))
    answer = subprocess.check_output([worker, "--anchor-hook"], input=json.dumps(check).encode())
    observed = json.loads(answer)
    require(observed == dict(check, status="passed", isolated=True) and observed["isolated"] is True,
            "isolated hook refused")
    latest = live_inputs(repo, roots, request, args)
    if "merge_head" in proposed:
        latest["merge_head"] = read(repo, "rev-parse", "MERGE_HEAD")
    require(latest == proposed, "proposed Git inputs changed")
    if merge and args[0] == "commit":
        require_owned(repo, owner)


def main(args):
    scripts = Path(__file__).resolve().parent
    session = Path(os.environ["ANCHOR_SESSION"]).resolve(strict=True)
    require(session.parent == scripts.parent.parent and session.name.startswith("session-"))
    request = json.loads((session / "request").read_text())
    require(json.loads((session.parent / "current").read_text()) == [scripts.parent.name, request["pin"]],
            "installation changed")
    roots = list(map(Path, request["roots"]))
    copies = session / "copies"
    source = scripts.parent / "source"
    if args == ["--version"]:
        os.execvpe("git", ["git", "--version"], ENV)
    if args[:5] == ["clone", "-q", "--no-checkout", "--no-local", "--"] and len(args) == 7:
        src, dest = [Path(a).resolve() for a in args[-2:]]
        require((src in roots or copies in src.parents) and copies in dest.parents and not dest.exists())
        check_config(src)
        cmd = command(copies, *args)
    else:
        repo = Path.cwd()
        if args[0] == "-C":
            repo, args = Path(args[1]).resolve(strict=True), args[2:]
        op = args[0]
        disposable = copies in repo.parents
        if repo == source:
            require(op in ("rev-parse", "ls-tree", "cat-file"))
        else:
            require(repo in roots or disposable)
            check_config(repo)
        require(not any(a.startswith(("--exec", "--ext-diff", "--textconv", "--filters",
                                      "--output=", "--upload-pack", "--receive-pack")) for a in args))
        if op in READ or args in (["config", "--local", "core.hooksPath"], ["symbolic-ref", "HEAD"]):
            pass
        elif disposable:
            require((args[:-1] == ["fetch", "-q", "--no-tags", "origin"] and re.fullmatch(HASH, args[-1]))
                    or (args[:-1] == ["checkout", "-q", "--detach"] and re.fullmatch(HASH, args[-1]))
                    or args == ["remote", "remove", "origin"] or args == ["config", "core.hooksPath", ".githooks"])
        elif op == "fetch":
            require(len(args) == 4 and args[1] == "--quiet" and args[3] == request["default"]
                    and re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_-]*", args[2]))
            require(read(repo, "remote", "get-url", args[2]).startswith("https://"))
        else:
            owner = session / "merge"
            write(repo, roots, request, args, scripts / "anchor_worker.py", owner)
            if args[0] == "add" or args[:2] == ["merge", "--no-commit"]:
                result = subprocess.run(command(repo, *args), env=ENV)
                if result.returncode == 0 or (op == "merge" and result.returncode == 1
                                             and read(repo, "ls-files", "--unmerged")):
                    state = merge_state(repo)
                    require(state[3] == request["approval"]["argv"][-1] + "\n")
                    owner.write_text(json.dumps(state))
                    sys.exit(result.returncode)
                raise ValueError("merge or staging failed, inspect the checkout")
        cmd = command(repo, *args)
    require(json.loads((session.parent / "current").read_text()) == [scripts.parent.name, request["pin"]],
            "installation changed")
    os.execvpe("git", cmd, ENV)


if __name__ == "__main__" and sys.argv[1:] != ["--anchor-probe"]:
    ENV = dict(PATH=os.environ["PATH"], TMPDIR=os.environ.get("TMPDIR", "/tmp"), GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull,
               GIT_NO_REPLACE_OBJECTS="1", GIT_ALLOW_PROTOCOL="file:https", GIT_TERMINAL_PROMPT="0",
               GIT_NO_LAZY_FETCH="1", GIT_OPTIONAL_LOCKS="0")
    try:
        main(sys.argv[1:])
    except (OSError, subprocess.CalledProcessError, ValueError, KeyError, IndexError) as error:
        print(f"Git policy stopped: {error}", file=sys.stderr)
        sys.exit(125)
