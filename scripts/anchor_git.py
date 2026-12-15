#!/usr/bin/env -S python3 -IS
"""Git adapter for calls made by the independently installed controller."""
import hashlib
import tempfile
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


HOOKS = ("pre-commit", "prepare-commit-msg", "commit-msg", "pre-merge-commit", "pre-push")


def hook_manifest(directory):
    require(not directory.is_symlink(), "unsupported hook directory")
    result = {}
    for name in (*HOOKS, "reference-transaction"):
        path = directory / name
        require(not path.is_symlink(), "unsupported hook link")
        if path.exists() and os.access(path, os.X_OK):
            require(name in HOOKS and path.is_file(), "unsupported required hook")
            result[name] = hashlib.sha256(path.read_bytes()).hexdigest()
    return result


def required_hooks(repo):
    keys = read(repo, "config", "--local", "--no-includes", "--name-only", "--list")
    if "core.hookspath" in keys.splitlines():
        require(read(repo, "config", "--local", "--get-all", "core.hooksPath") == ".githooks")
        return hook_manifest(repo / ".githooks")
    common = Path(read(repo, "rev-parse", "--path-format=absolute", "--git-common-dir"))
    require(not hook_manifest(common / "hooks"), "private hooks require isolated configuration")
    return None


def check_hook(worker, roots, proposed, required):
    repo = Path(proposed["repository"])
    require(required_hooks(repo) == required, "required hooks changed")
    source = Path(proposed.get("prepared", repo))
    tree = "HEAD" if proposed["argv"][0] == "push" else proposed["tree"]
    for name, digest in (required or {}).items():
        path = ".githooks/" + name
        entry = read(source, "ls-tree", tree, "--", path)
        require(entry.startswith("100755 blob "), "missing required hook: " + name)
        blob = subprocess.check_output(command(source, "cat-file", "blob", tree + ":" + path), env=ENV)
        require(hashlib.sha256(blob).hexdigest() == digest, "different required hook: " + name)
    check = dict(proposed, run_id=secrets.token_hex(24), roots=list(map(str, roots)), required=required)
    answer = subprocess.check_output([worker, "--anchor-hook"], input=json.dumps(check).encode())
    observed = json.loads(answer)
    require(observed == dict(check, status="passed", isolated=True) and observed["isolated"] is True,
            "isolated hook refused")
    require(required_hooks(repo) == required, "required hooks changed")


def git_directories(roots):
    observed = []
    for root in dict.fromkeys(roots):
        paths = read(root, "rev-parse", "--path-format=absolute", "--git-dir",
                     "--git-common-dir", "--git-path", "objects", "--git-path", "refs").splitlines()
        require(len(paths) == 4, "cannot identify Git storage")
        for value in paths:
            path = Path(value)
            require(path.is_absolute() and path.is_dir(), "missing Git directory")
            info = path.stat()
            observed.append([info.st_dev, info.st_ino])
    return observed


def check_activation(session, scripts, request):
    require(json.loads((session.parent / "current").read_text()) == [scripts.parent.name, request["pin"]],
            "installation changed")
    observed = []
    for root in request["roots"]:
        for path in (Path(root), Path(root) / ".git"):
            info = path.lstat()
            observed.append([info.st_dev, info.st_ino])
    require(observed == request["directories"], "registered directory changed, retry discovery")
    if "storage" in request:
        require(git_directories(request["roots"]) == request["storage"],
                "Git storage changed, retry discovery")


def commit_identity(repo):
    identity = {}
    for key in ("user.name", "user.email"):
        value = subprocess.run(command(repo, "config", "--no-includes", "--get", key),
                               env=ENV, capture_output=True)
        if value.returncode == 0:
            identity[key] = value.stdout.decode().rstrip("\n")
    return identity


def bind_identity(repo, request):
    identity = request.get("identity", {})
    require(all(identity.get(key, "").strip() for key in ("user.name", "user.email")),
            "configure Git user.name and user.email locally or globally and retry")
    require(commit_identity(repo) == identity, "Git identity changed, retry in a fresh session")
    for role in ("AUTHOR", "COMMITTER"):
        ENV[f"GIT_{role}_NAME"] = identity["user.name"]
        ENV[f"GIT_{role}_EMAIL"] = identity["user.email"]


def prepare_merge(repo, private, head, base, next_line, scripts):
    """Use the existing resolver on committed objects only, with callbacks disabled."""
    subprocess.run(command(private.parent, "clone", "-q", "--no-local", "--no-checkout", "--",
                           repo, private), env=ENV, check=True)
    for revision in (head, base):
        read(private, "fetch", "-q", "--no-tags", "origin", revision)
    read(private, "checkout", "-q", "--detach", head)
    read(private, "remote", "remove", "origin")
    for key in ("user.name", "user.email"):
        read(private, "config", key, read(repo, "config", "--no-includes", "--get", key))
    env = dict(ENV, GIT_CONFIG_COUNT="2", GIT_CONFIG_KEY_0="core.hooksPath",
               GIT_CONFIG_VALUE_0="/dev/null", GIT_CONFIG_KEY_1="core.fsmonitor",
               GIT_CONFIG_VALUE_1="false")
    cmd = [sys.executable, "-IS", scripts / "merge_check.py", "merge", "--base-sha", base]
    if next_line is not None:
        cmd.extend(["--next", next_line])
    result = subprocess.run(cmd, cwd=private, env=env, capture_output=True, text=True)
    require(result.returncode == 0, result.stderr)
    report = json.loads(result.stdout)
    require(report["merged"] and report["merge_sha"] == read(private, "rev-parse", "HEAD"))
    require(read(private, "show", "-s", "--format=%P", "HEAD") == head + " " + base)
    return report


def apply_merge(repo, roots, request, args, session, scripts):
    grant = request["approval"]
    base, next_line = args[1], json.loads(args[2])
    require(grant and re.fullmatch(HASH, base) and next_line == request.get("next_line"))
    argv = ["merge", "--no-commit", "--no-ff", "--no-overwrite-ignore", base]
    head = grant["heads"][roots.index(repo)]
    affected = {"CLAUDE.md"}
    required = required_hooks(repo)

    def recheck():
        check_activation(session, scripts, request)
        bind_identity(repo, request)
        require(required_hooks(repo) == required, "required hooks changed")
        require(live_inputs(repo, roots, request, argv) == grant, "merge inputs changed")
        require(grant["tree"] == read(repo, "rev-parse", "HEAD^{tree}"), "index changed")
        # Never stage an editor's private file, including ignored files.
        require(not read(repo, "--literal-pathspecs", "status", "--porcelain", "--untracked-files=all",
                         "--ignored", "--", *affected), "affected working files changed")
        check_activation(session, scripts, request)

    recheck()
    with tempfile.TemporaryDirectory(dir=session / "copies") as directory:
        private = Path(directory) / "proposal"
        report = prepare_merge(repo, private, head, base, next_line, scripts)
        target = report["merge_sha"]
        changes = subprocess.check_output(command(private, "diff", "--no-renames", "--name-only",
                                                  "-z", head, target, "--"), env=ENV)
        affected.update(os.fsdecode(path) for path in changes.split(b"\0") if path)
        proposed = dict(grant, prepared=str(private), merge_head=base,
                        tree=read(private, "rev-parse", "HEAD^{tree}"), revision=target)
        for operation in (argv, ["commit", "--no-edit"]):
            recheck()
            try:
                check_hook(scripts / "anchor_worker.py", roots, dict(proposed, argv=operation), required)
            except (ValueError, OSError, subprocess.CalledProcessError) as error:
                raise ValueError("The private merge was aborted. Check the hook result.") from error
        recheck()
        # Import objects without changing live refs, the index or FETCH_HEAD.
        read(repo, "fetch", "--no-write-fetch-head", "--no-tags", "--no-recurse-submodules",
             str(private), target)
        recheck()
        read(repo, "merge", "--ff-only", "--no-overwrite-ignore", target)
        require(read(repo, "rev-parse", "HEAD") == target, "inspect the merge result")
        print(json.dumps(report))


def write(repo, roots, request, args, worker):
    grant = request["approval"]
    require(grant and args == grant["argv"])
    require((args[:2] == ["commit", "-m"] and len(args) == 3) or args[0] == "push")
    require(live_inputs(repo, roots, request, args) == grant)
    if args[0] == "commit":
        bind_identity(repo, request)
    required = required_hooks(repo)
    check_hook(worker, roots, grant, required)
    if args[0] == "commit":
        bind_identity(repo, request)
    require(live_inputs(repo, roots, request, args) == grant, "proposed Git inputs changed")
    require(required_hooks(repo) == required, "required hooks changed")


def main(args):
    scripts = Path(__file__).resolve().parent
    session = Path(os.environ["ANCHOR_SESSION"]).resolve(strict=True)
    require(session.parent == scripts.parent.parent and session.name.startswith("session-"))
    request = json.loads((session / "request").read_text())
    check_activation(session, scripts, request)
    roots = list(map(Path, request["roots"]))
    ENV["GIT_CONFIG_GLOBAL"] = str(session / "identity")

    def registered(path):
        return next((root for root in roots if root.samefile(path)), path)

    if args == ["anchor-storage"]:
        for root in set(roots):
            check_config(root)
        print(json.dumps(git_directories(roots)))
        return
    require("storage" in request, "incomplete registration")
    copies = session / "copies"
    source = scripts.parent / "source"
    if args == ["--version"]:
        os.execvpe("git", ["git", "--version"], ENV)
    if args[:5] == ["clone", "-q", "--no-checkout", "--no-local", "--"] and len(args) == 7:
        src, dest = [Path(a).resolve() for a in args[-2:]]
        require((registered(src) in roots or copies in src.parents) and copies in dest.parents and not dest.exists())
        check_config(src)
        cmd = command(copies, *args)
    else:
        repo = Path.cwd()
        if args[0] == "-C":
            repo, args = Path(args[1]).resolve(strict=True), args[2:]
        repo = registered(repo)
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
        elif op == "anchor-identity":
            require(repo in roots)
            print(json.dumps(commit_identity(repo)))
            return
        elif op == "anchor-merge":
            require(repo in roots and len(args) == 3)
            return apply_merge(repo, roots, request, args, session, scripts)
        else:
            write(repo, roots, request, args, scripts / "anchor_worker.py")
        cmd = command(repo, *args)
    check_activation(session, scripts, request)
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
