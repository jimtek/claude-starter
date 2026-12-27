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
    r"|user\.(name|email)|remote\.[^.]+\.(url|fetch)|branch\..+\.(remote|merge|vscode-merge-base)|remote\.starter\.pushurl"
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
    if "remote.starter.pushurl" in keys.splitlines():
        require(read(repo, "config", "--local", "--get-all", "remote.starter.pushurl") == "DISABLED",
                "preserve disabled starter pushes")
    if "core.hookspath" in keys.splitlines():
        require(read(repo, "config", "--local", "--get-all", "core.hooksPath") == ".githooks",
                "unsupported hook directory")


def protected_branch(name, default):
    # Some file systems store Main and main as one ref.
    return name.casefold() in {x.casefold() for x in ("main", "master", default)}


def live_inputs(repo, roots, request, argv, *, private_review=False):
    for root in set(roots):
        check_config(root)
    ref = read(repo, "symbolic-ref", "HEAD")
    require(ref.startswith("refs/heads/"), "expected a local branch")
    branch = ref[len("refs/heads/"):]
    if argv[0] in ("commit", "merge"):
        state = Path(read(repo, "rev-parse", "--absolute-git-dir")) / "MERGE_HEAD"
        require(not os.path.lexists(state), "unexpected merge in progress")
    if not (private_review and repo == roots[0] != roots[1] and branch == "main"):
        require(not protected_branch(branch, request["default"]), "protected default branch")
    if private_review:
        read(repo, "diff-index", "--cached", "--quiet", "HEAD", "--")
    actual = dict(repository=str(repo), argv=argv, branch=branch,
                  heads=[read(root, "rev-parse", "HEAD") for root in roots],
                  tree=read(repo, "rev-parse", "HEAD^{tree}") if private_review else read(repo, "write-tree"))
    if argv[0] == "push":
        require(len(argv) == 3 and not argv[1].startswith("-"))
        revision = read(repo, "rev-parse", "HEAD")
        require(argv[2] == revision + ":refs/heads/" + branch)
        destinations = read(repo, "remote", "get-url", "--push", "--all", argv[1]).splitlines()
        require(len(destinations) == 1)
        actual["destination"] = destinations[0]
        require(actual["destination"].startswith("https://") or Path(actual["destination"]).is_absolute())
        if "remote_head" in (request.get("approval") or {}):
            actual["remote_head"] = remote_head(repo, actual["destination"], branch, request)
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


def check_publication(session, request):
    scope = request.get("publication")
    if not scope:
        return
    home = session.parent
    def digest(value):
        return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()
    policy = home / "policy.json"
    require(not policy.is_symlink() and digest(policy.read_text()) == scope["policy"], "policy changed")
    for key, expected in scope["sources"].items():
        require(re.fullmatch("[a-f0-9]{64}", key))
        path = home / "reports" / key
        require(path.resolve(strict=True) == path)
        saved = json.loads(path.read_bytes())
        require(digest(saved["record"]) == saved["digest"] == expected, "original evidence changed")
    for root, branch in zip(request["roots"], scope["branches"]):
        require(read(root, "symbolic-ref", "HEAD") == "refs/heads/" + branch, "publication branch changed")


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


def destination(repo):
    urls = read(repo, "remote", "get-url", "--push", "--all", "origin").splitlines()
    require(len(urls) == 1 and (re.fullmatch(r"https://[A-Za-z0-9.-]+/[A-Za-z0-9_./-]+", urls[0])
                                or Path(urls[0]).is_absolute()), "require one explicit origin destination")
    return urls[0]


def transport(url, session, request):
    """Use only a registered GitHub CLI for this exact repository, never a project helper."""
    if not url.startswith("https://"):
        return []
    options = ["-c", "http.followRedirects=false"]
    config = session.parent / "github.json"
    if not os.path.lexists(config):
        return options
    require(config.is_file() and not config.is_symlink(), "restore the trusted GitHub registration")
    auth = json.loads(config.read_bytes())
    require(auth["destination"] == url and re.fullmatch(r"https://github[.]com/[\w.-]+/[\w.-]+", url)
            and not any(part in (".", "..") for part in url.split("/")), "unregistered GitHub destination")
    gh = Path(auth["gh"])
    require(gh.is_absolute() and gh.resolve(strict=True) == gh and gh.is_file() and os.access(gh, os.X_OK)
            and re.fullmatch(r"[/A-Za-z0-9._+-]+", str(gh))
            and not any(Path(root) in gh.parents for root in request["roots"]), "restore trusted GitHub CLI")
    # Only gh needs its standard configuration. Keep user Git settings disabled.
    ENV["GH_CONFIG_DIR"] = str(Path.home() / ".config" / "gh")
    ENV["GH_PROMPT_DISABLED"] = "1"
    # Without HOME, gh writes .local/state/gh/device-id in the checkout. The session is outside every root.
    ENV["XDG_STATE_HOME"] = str(session / "state")
    return options + ["-c", "credential.useHttpPath=true", "-c",
                      f"credential.{url}.helper={gh} auth git-credential"]


def remote_head(repo, url, branch, request):
    require(url == destination(repo), "push destination changed")
    ref = "refs/heads/" + branch
    read(repo, "check-ref-format", ref)
    line = read(repo, *transport(url, Path(os.environ["ANCHOR_SESSION"]), request), "ls-remote", "--refs", "--", url, ref)
    if not line:
        return "0" * len(read(repo, "rev-parse", "HEAD"))
    revision, name = line.split("\t")
    require(name == ref and re.fullmatch(HASH, revision), "ambiguous remote branch")
    return revision


def bookkeeping(repo, roots, request, session, scripts):
    """Build only the approved blob in a private index. Keep the live index locked at installation."""
    grant = request["approval"]
    path = grant["path"]
    require(repo == roots[0] and re.fullmatch(r"specs/\d{3}-[a-z0-9-]+/tasks.md", path))
    argv = ["commit", "-m", "Record local final review"]
    head = grant["heads"][0]
    required = required_hooks(repo)
    file = repo / path

    def recheck():
        check_activation(session, scripts, request)
        check_publication(session, request)
        bind_identity(repo, request)
        require(file.resolve(strict=True) == file and file.is_file())
        require(hashlib.sha256(file.read_bytes()).hexdigest() == grant["content"], "bookkeeping changed")
        require(dict(live_inputs(repo, roots, request, argv, private_review=True), path=path, content=grant["content"]) == grant)
        require(grant["tree"] == read(repo, "rev-parse", head + "^{tree}"))
        require(required_hooks(repo) == required, "hooks changed")

    recheck()
    data = file.read_bytes()
    require(hashlib.sha256(data).hexdigest() == grant["content"])
    blob = subprocess.check_output(command(repo, "hash-object", "-w", "--stdin"), input=data, env=ENV).decode().strip()
    private = session / "bookkeeping-index"
    env = dict(ENV, GIT_INDEX_FILE=str(private))
    def staged(*args):
        return subprocess.check_output(command(repo, *args), env=env).decode().strip()

    staged("read-tree", head)
    staged("update-index", "--cacheinfo", "100644", blob, path)
    tree = staged("write-tree")
    check_hook(scripts / "anchor_worker.py", roots, dict(grant, tree=tree), required)
    recheck()
    revision = read(repo, "commit-tree", tree, "-p", head, "-m", argv[-1])
    index = Path(read(repo, "rev-parse", "--absolute-git-dir")) / "index"
    lock = index.with_name("index.lock")
    with lock.open("xb") as stream:
        try:
            stream.write(private.read_bytes())
            stream.flush()
            recheck()
            read(repo, "update-ref", "refs/heads/" + grant["branch"], revision, head)
            os.replace(lock, index)
        except BaseException:
            lock.unlink(missing_ok=True)
            raise
    print(revision)


def write(repo, roots, request, args, worker):
    grant = request["approval"]
    require(grant and args == grant["argv"])
    require((args[:2] == ["commit", "-m"] and len(args) == 3) or args[0] == "push")
    require(live_inputs(repo, roots, request, args) == grant)
    if args[0] == "commit":
        bind_identity(repo, request)
    required = required_hooks(repo)
    check_hook(worker, roots, grant, required)
    if args[0] == "push" and request.get("publication"):
        print("check-pr", flush=True)
        require(sys.stdin.buffer.readline() == b"push\n", "PR confirmation missing")
    if args[0] == "commit":
        bind_identity(repo, request)
    require(live_inputs(repo, roots, request, args) == grant, "proposed Git inputs changed")
    require(required_hooks(repo) == required, "required hooks changed")


def push_approved(repo, session, request, scripts, refspec):
    """An exact lease can allow rewrites, so prove ancestry independently first."""
    grant = request["approval"]
    url, old = grant["destination"], grant.get("remote_head")
    revision, ref = refspec.split(":", 1)
    require(old and re.fullmatch(HASH, old) and len(old) == len(revision),
            "require the approved remote revision or confirmed absence")
    creating = old == "0" * len(revision)
    if not creating:
        # Ignore local grafts when proving the actual parents of the verified commit.
        ancestry = subprocess.run(command(repo, "merge-base", "--is-ancestor", old, revision),
                                  env=dict(ENV, GIT_GRAFT_FILE=str(session / "no-grafts")))
        require(ancestry.returncode == 0, "cannot prove fast-forward from approved remote revision")
    expected = "" if creating else old
    args = [*transport(url, session, request), "push", "--porcelain",
            f"--force-with-lease={ref}:{expected}", url, refspec]
    check_activation(session, scripts, request)
    output = subprocess.check_output(command(repo, *args), env=ENV)
    # An already up-to-date reply can mean someone else won the race.
    updates = [line[:1] for line in output.splitlines() if line[1:2] == b"\t"]
    require(updates == ([b"*"] if creating else [b" "]), "remote update changed, request fresh approval")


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
        require("--output" not in args)
        require(not any(a.startswith(("--exec", "--ext-diff", "--textconv", "--filters",
                                      "--output=", "--upload-pack", "--receive-pack")) for a in args))
        if op in READ or args in (["config", "--local", "core.hooksPath"], ["symbolic-ref", "HEAD"]):
            pass
        elif disposable:
            require((args[:-1] == ["fetch", "-q", "--no-tags", "origin"] and re.fullmatch(HASH, args[-1]))
                    or (args[:-1] == ["checkout", "-q", "--detach"] and re.fullmatch(HASH, args[-1]))
                    or (args[:-1] == ["update-ref", "refs/anchor/base"] and re.fullmatch(HASH, args[-1]))
                    or args == ["remote", "remove", "origin"] or args == ["config", "core.hooksPath", ".githooks"])
        elif op in ("fetch", "ls-remote"):
            prefix = (["fetch", "--quiet", "--no-tags", "--no-write-fetch-head"]
                      if op == "fetch" else ["ls-remote", "--exit-code", "--refs"])
            require(args[:-2] == prefix and args[-1] == "refs/heads/" + request["default"]
                    and re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_-]*", args[-2]))
            read(repo, "check-ref-format", args[-1])
            url = read(repo, "remote", "get-url", args[-2])
            require(url.startswith("https://"))
            args = [*transport(url, session, request), *args]
        elif args == ["anchor-destination"]:
            require(repo == roots[1])
            print(destination(repo))
            return
        elif op == "anchor-remote" and len(args) == 3:
            require(repo == roots[1])
            print(remote_head(repo, *args[1:], request))
            return
        elif args == ["anchor-bookkeeping"]:
            return bookkeeping(repo, roots, request, session, scripts)
        elif op == "anchor-identity":
            require(repo in roots)
            print(json.dumps(commit_identity(repo)))
            return
        elif op == "anchor-merge":
            require(repo in roots and len(args) == 3)
            return apply_merge(repo, roots, request, args, session, scripts)
        else:
            if op == "anchor-push":
                require(request.get("publication"))
                op = args[0] = "push"
            elif op == "push":
                require(not request.get("publication"))
            write(repo, roots, request, args, scripts / "anchor_worker.py")
            check_publication(session, request)
            if op == "push":
                return push_approved(repo, session, request, scripts, args[2])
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
