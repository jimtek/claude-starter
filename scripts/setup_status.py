#!/usr/bin/env python3
"""Show which parts of the setup work. Changes no project file.

    python3 scripts/setup_status.py            readiness, with full checks when smoke is absent
    python3 scripts/setup_status.py --full     full project checks in both applicable environments
    python3 scripts/setup_status.py --early    Docker, the GitHub login and the worker image
"""
import argparse
import contextlib
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import anchor_local as local
from pr_candidate import HASH, code_repo_path, declared_repository, snapshot_roots

PROJECT = Path(__file__).resolve().parents[1]
LIMIT = 15  # Seconds for a tool to answer.
STARTER = "https://github.com/jimtek/claude-starter.git"
MARKS = {"green": "🟢", "red": "🔴", "not used": "⚪"}


def ask(*command, cwd=None):
    """Return the output of a tool, or None when it is missing, fails or does not answer in time."""
    env = dict(os.environ, GIT_TERMINAL_PROMPT="0", GIT_OPTIONAL_LOCKS="0", GH_PROMPT_DISABLED="1")
    try:
        return subprocess.run(command, cwd=cwd, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                              stderr=subprocess.DEVNULL, timeout=LIMIT, check=True, text=True).stdout.strip()
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


def declared_team(text):
    return (PROJECT / code_repo_path(text)).resolve()


def team_repo():
    """Discovery only. Dispatch checks the record again before either run."""
    record = PROJECT / "docs/adopted-repo.md"
    with contextlib.suppress(OSError, ValueError, RuntimeError):
        if record.resolve() == record and record.is_file():
            return declared_team(record.read_text())
    return PROJECT


def private_home(team, chosen=None):
    """Return the private installation of this project, or None."""
    homes = [chosen] if chosen else sorted(Path.home().joinpath(".local/share/anchor/projects").glob("*"))
    for home in homes:
        try:
            local.policy(home, PROJECT, team)
            return home
        except (OSError, ValueError):
            continue
    return None


def companion_registration(chosen):
    """Recover the registered identity for refusal when discovery no longer matches."""
    homes = [chosen] if chosen else Path.home().joinpath(".local/share/anchor/projects").glob("*")
    for home in homes:
        try:
            if home.is_symlink():
                continue
            roots = json.loads(local.read_reference(home / "policy.json"))["roots"]
            if roots[0] == str(PROJECT) and roots[1] != roots[0]:
                team = Path(roots[1])
                local.policy(home, PROJECT, team)
                return home, team
        except (OSError, ValueError, KeyError, TypeError, IndexError):
            continue
    return None


def saved(home, name):
    try:
        return json.loads((home / name).read_bytes())
    except (OSError, ValueError, TypeError):
        return None


class LocalDetail(str):
    """Keep the full diagnostic for local callers and a separate public repair."""

    def __new__(cls, detail, repair):
        result = super().__new__(cls, detail)
        result.repair = repair
        return result


def shareable(message):
    if not isinstance(message, LocalDetail):
        return message
    # Identify the owner-only diagnostic by its random ID, without a path.
    try:
        log = log_file("detail")
        log.write_text(message + "\n")
    except OSError:
        return message.repair
    return f"{message.repair} Local diagnostic ID: {log.parent.name}."


def check_docker(runtime, context):
    """Return the result and the command that reaches the engine."""
    # An upgrade can remove the saved tool. The controller line reports that. Any Docker can ask the saved engine.
    docker = shutil.which(runtime["docker"] if runtime else "docker") or shutil.which("docker")
    if not docker:
        return ("red", "Docker is not installed. Install it, start it and retry."), None

    def answers(*options):
        return ask(docker, *options, "version", "--format", "{{.Server.Version}}")

    if runtime:
        command = [docker, "-H", "unix://" + runtime["socket"]]
        if answers(*command[1:]):
            return ("green", "Docker answers."), command
        return ("red", LocalDetail(f"Docker does not answer at {runtime['socket']}. Start it and retry.",
                                   "Docker does not answer. Start it and retry.")), None
    command = [docker, *(["--context", context] if context else [])]
    if answers(*command[1:]):
        return ("green", "Docker answers."), command
    for name in (ask(docker, "context", "ls", "--format", "{{.Name}}") or "").splitlines():
        if name != context and re.fullmatch(r"[a-zA-Z0-9_.-]+", name) and answers("--context", name):
            return ("red", f"The selected context has no engine, but the context {name} answers. "
                           f"Approve its use, then retry with --context {name}."), None
    return ("red", "Docker does not answer. Start it and retry."), None


def check_image(command, image):
    if not image:
        return "red", "No worker image is approved. Follow “Build a worker image” in docs/workflow.md."
    if not command:
        return "red", "Docker must answer before the image can be checked."
    if re.fullmatch("sha256:[0-9a-f]{64}", image) and ask(*command, "image", "inspect", "--format", "{{.Id}}",
                                                          image) == image:
        return "green", "The approved image is available."
    return "red", "Docker lacks the approved worker image. Follow “Build a worker image” in docs/workflow.md."


def check_login(origin):
    if origin and not local.github_name(origin):
        return "not used", "The project is on another Git host."
    if ask("gh", "auth", "status", "--hostname", "github.com") is None:
        return "red", "There is no working GitHub login. Install gh, run gh auth login and retry."
    return "green", "The login works."


def clean_copy(repo, target):
    """Copy the history and the files that a commit of everything would hold. Ignored files stay out."""
    env = dict(os.environ, GIT_OPTIONAL_LOCKS="0")

    def git(where, *args):
        return subprocess.run(["git", "-C", where, *args], env=env, check=True, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE).stdout

    target.parent.mkdir(parents=True, exist_ok=True)
    git(repo, "clone", "-q", "--no-checkout", "--no-local", "--", repo, target)
    git(target, "checkout", "-q", "--detach", git(repo, "rev-parse", "HEAD").decode().strip())
    # The checks compare with the default branch, so keep the project's own view of the remote.
    git(target, "remote", "remove", "origin")
    git(target, "fetch", "-q", "--no-tags", repo, "+refs/remotes/origin/*:refs/remotes/origin/*")
    default = ask("git", "symbolic-ref", "-q", "refs/remotes/origin/HEAD", cwd=repo)
    if default:
        git(target, "symbolic-ref", "refs/remotes/origin/HEAD", default)
    hooks = ask("git", "config", "--local", "core.hooksPath", cwd=repo)
    if hooks:
        git(target, "config", "core.hooksPath", hooks)
    for entry in target.iterdir():
        if entry.name != ".git":
            shutil.rmtree(entry) if entry.is_dir() and not entry.is_symlink() else entry.unlink()
    for name in git(repo, "ls-files", "-z", "--cached", "--others", "--exclude-standard").split(b"\0"):
        path = repo / os.fsdecode(name)
        if name and (path.is_symlink() or path.is_file()):
            copy = target / os.fsdecode(name)
            copy.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, copy, follow_symlinks=False)


def log_file(name):
    return Path(tempfile.mkdtemp(prefix="anchor-setup-")) / (name + ".log")


def review_worker(home, team):
    """Load the installed worker, so the limits are those of a review. Without one, load the project's copy."""
    path = Path(__file__).with_name("anchor_worker.py")
    if home:
        # The controller line reports a damaged installation.
        with contextlib.suppress(OSError, ValueError):
            path = local.installation(home, PROJECT, team).worker
    spec = importlib.util.spec_from_file_location("review_worker", path)
    worker = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(worker)
    return worker


def host_record(home, name):
    record = home / "host-inputs" / name
    if record.resolve() != record:
        raise ValueError("invalid path approval location")
    return local.read_reference(record)


def default_branch(adopted):
    line, = re.findall(rb"(?m)^- Default branch:(.*)$", adopted)
    words = line.split()
    if not words:
        raise ValueError("missing default branch")
    return words[0].rstrip(b".").strip(b"`").decode()


def protected_paths(guide, settings, team):
    """Read one declaration and require the corresponding literal Edit rules."""
    line, = re.findall(r"(?m)^- Test paths:(.*)$", guide.decode())
    rules = json.loads(settings)["permissions"]
    prefix = f"/{team}/"
    paths = []
    for item in line.replace("`", "").split(","):
        path = item.strip()
        if not path.startswith(prefix):
            raise ValueError("expected a full test path under the registered team directory")
        if not any(isinstance(rules.get(kind), list) and f"Edit({path})" in rules[kind]
                   for kind in ("ask", "deny")):
            raise ValueError("missing edit protection")
        relative = path[len(prefix):]
        if (not relative.isprintable() or "\\" in relative or relative in paths
                or any(part in ("", ".", "..") for part in relative.split("/"))):
            raise ValueError("invalid companion test path")
        paths.append(relative)
    return paths


def pending_inputs(project, team, operation):
    """Describe only the files and revisions covered by the host's pending decision."""
    def read(path):
        file = project / path
        if file.resolve() != file or not file.is_file():
            raise ValueError("missing or linked adoption input")
        return file.read_bytes()

    files = {name: read(name) for name in ("CLAUDE.md", ".claude/settings.json",
                                          "docs/adopted-repo.md", "scripts/run-checks.sh")}
    adopted = files["docs/adopted-repo.md"]
    if declared_repository(PROJECT, adopted.decode(), local.distribution_git) != team:
        raise ValueError("wrong adopted repository")
    return dict(operation=operation, roots=[str(PROJECT), str(team)],
                heads=[local.distribution_git(root, "rev-parse", "HEAD").decode().strip()
                       for root in (PROJECT, team)],
                branch=default_branch(adopted),
                paths=protected_paths(files["CLAUDE.md"], files[".claude/settings.json"], team),
                files={name: hashlib.sha256(data).hexdigest() for name, data in files.items()})


def pending_companion(team, home, operation, full):
    if operation not in ("adopt", "relocate") or (operation == "adopt" and not full):
        raise ValueError("wrong pending operation")
    if not home:
        raise ValueError("missing companion registration")
    active = local.installation(home, PROJECT, team)
    raw = host_record(home, "pending-status.json")
    if not raw:
        raise ValueError("missing pending approval")
    approved = json.loads(raw)
    if approved != pending_inputs(PROJECT, team, operation):
        raise ValueError("pending approval changed")
    has_record = local.distribution_git(PROJECT, "ls-tree", "HEAD", "--", "docs/adopted-repo.md")
    if bool(has_record) != (operation == "relocate"):
        raise ValueError("operation does not match the starting revision")
    history = status_history(home, team)
    return active, approved["paths"], approved["branch"], (raw, history), operation


def status_base(args, branch, team_copy):
    """Run the installed base check against disposable storage, including its fetch."""
    if team_copy.resolve() != team_copy or team_copy.samefile(args[2]):
        raise ValueError("expected a separate status snapshot")
    # Use the installed Git policy's transport only on the host. Supply the
    # remote and credentials as process settings. Neither belongs in the copy.
    lookup = """
import json, os, subprocess, sys
from pathlib import Path
scripts = Path(sys.argv[1])
sys.path.insert(0, str(scripts))
import anchor_git as policy
session = Path(os.environ["ANCHOR_SESSION"])
request = json.loads((session / "request").read_bytes())
team = Path(request["roots"][1])
policy.ENV = dict(PATH=os.environ["PATH"], TMPDIR=str(session), GIT_CONFIG_NOSYSTEM="1",
                  GIT_CONFIG_GLOBAL=os.devnull, GIT_NO_REPLACE_OBJECTS="1", GIT_OPTIONAL_LOCKS="0",
                  GIT_ALLOW_PROTOCOL="file:https", GIT_TERMINAL_PROMPT="0", GIT_NO_LAZY_FETCH="1")
policy.check_activation(session, scripts, request)
policy.check_config(team)
branch = request["default"]
policy.read(team, "check-ref-format", "refs/heads/" + branch)
url, = policy.read(team, "remote", "get-url", "--all", "origin").splitlines()
policy.require(url.startswith("https://"))
options = policy.transport(url, session, request)
settings = ["remote.origin.url=" + url, "core.hooksPath=/dev/null", "core.fsmonitor=false",
            "fetch.fsckObjects=true", "fetch.recurseSubmodules=false", *options[1::2]]
env = dict(policy.ENV, GIT_CONFIG_COUNT=str(len(settings)))
for i, option in enumerate(settings):
    env[f"GIT_CONFIG_KEY_{i}"], env[f"GIT_CONFIG_VALUE_{i}"] = option.split("=", 1)
result = subprocess.check_output([sys.executable, "-ISB", scripts / "merge_check.py",
                                  "check", "--base", branch], env=env)
policy.check_activation(session, scripts, request)
policy.require(policy.read(team, "remote", "get-url", "--all", "origin") == url)
sys.stdout.buffer.write(result)
"""
    with local.git_session(*args, default_branch=branch) as (active, env):
        result = subprocess.run([sys.executable, "-ISB", "-c", lookup, active.git_policy.parent],
                                cwd=team_copy, env=env, check=True, capture_output=True,
                                stdin=subprocess.DEVNULL, timeout=LIMIT)
        return local.trusted_base(json.loads(result.stdout))


def committed_document(revision, path):
    entry = local.distribution_git(PROJECT, "ls-tree", revision, "--", path)
    if not entry.startswith(b"100644 blob "):
        raise ValueError("missing regular approval document")
    return local.distribution_git(PROJECT, "show", revision + ":" + path)


def committed_paths(revision, team):
    return protected_paths(committed_document(revision, "CLAUDE.md"),
                           committed_document(revision, ".claude/settings.json"), team)


def working_branch(root):
    record = root / "docs/adopted-repo.md"
    if record.resolve() != record:
        raise ValueError("linked team declaration")
    return default_branch(local.read_reference(record))


def tested_paths(root, team):
    def document(path):
        file = root / path
        if file.resolve() != file:
            raise ValueError("linked path protection document")
        return local.read_reference(file)

    return protected_paths(document("CLAUDE.md"), document(".claude/settings.json"), team)


def established_approval(home):
    raw = host_record(home, "approved.json") if home else None
    if raw is not None:
        return raw, json.loads(raw)["ANCHOR_TEST_APPROVAL"]
    return None, os.environ.get("ANCHOR_TEST_APPROVAL")


def companion_inputs(team, home, *, full):
    """Bind the mapping before moving a companion. Keep host records off the worker."""
    if PROJECT == team:
        return None
    operation = os.environ.get("ANCHOR_PENDING_STATUS")
    if operation:
        return pending_companion(team, home, operation, full)
    guide = PROJECT / "CLAUDE.md"
    declared = local.read_reference(guide) or b""
    revision = local.distribution_git(PROJECT, "rev-parse", "HEAD").decode().strip()
    recorded = local.distribution_git(PROJECT, "show", revision + ":CLAUDE.md")
    pattern = rb"(?m)^- Test paths:.*$"
    lines = re.findall(pattern, declared)
    if lines != re.findall(pattern, recorded):
        raise ValueError("test paths changed")
    raw, approval = established_approval(home)
    if not lines and raw is None and not approval:
        return None  # A legacy companion with no declaration or approval.
    if not lines or not approval:
        raise ValueError("incomplete path approval")
    if not home:
        raise ValueError("missing companion registration")
    active = local.installation(home, PROJECT, team)
    versions = validated_history(active, team, revision, approval)
    approved = versions[-1]
    branch = default_branch(committed_document(approved["workflow"], "docs/adopted-repo.md"))
    if (default_branch(committed_document(revision, "docs/adopted-repo.md")) != branch
            or working_branch(PROJECT) != branch):
        raise ValueError("default branch differs from approval")
    return active, approved["paths"], branch, (raw, approval), None


def validated_history(active, team, revision, approval):
    # Use the installed verifier with the actual registered roots. Its private
    # environment cannot inherit root overrides or change the caller's environment.
    validate = """
import json, os, sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
import pr_candidate as verifier
project, team = map(Path, sys.argv[2:4])
revision = sys.argv[4]
os.environ["ANCHOR_TEST_APPROVAL"] = sys.stdin.read()
if verifier.team_repo(project) != team:
    raise ValueError("wrong team")
versions = verifier.path_approvals(project, team)
approved = versions[-1]
paths = verifier.mapped_test_paths(project, team, revision)
if not paths or verifier.mapped_test_paths(project, team, approved["workflow"]) != paths:
    raise ValueError("stale mapping")
for repo, key in ((project, "workflow"), (team, "code")):
    verifier.git(repo, "merge-base", "--is-ancestor", approved[key], "HEAD")
print(json.dumps(versions))
"""
    checked = subprocess.run([sys.executable, "-ISB", "-c", validate, active.launcher.parent,
                              PROJECT, team, revision], check=True, capture_output=True, text=True,
                             input=approval if isinstance(approval, str) else json.dumps(approval),
                             env=dict(PATH=os.environ["PATH"], GIT_NO_REPLACE_OBJECTS="1",
                                      GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull))
    versions = json.loads(checked.stdout)
    paths = versions[-1]["paths"]
    for commit in {versions[-1]["workflow"], revision}:
        if committed_paths(commit, team) != paths:
            raise ValueError("committed paths differ from the approved mapping")
    if tested_paths(PROJECT, team) != paths:
        raise ValueError("working paths differ from the approved mapping")
    return versions


def snapshot_state(repo):
    """Detect changes while creating the pair, including uncommitted inputs."""
    names = local.distribution_git(repo, "ls-files", "-z", "--cached", "--others", "--exclude-standard")
    state = {}
    for name in names.split(b"\0"):
        if not name:
            continue
        path = repo / os.fsdecode(name)
        if path.is_symlink() or path.is_file():
            st = path.lstat()
            state[name] = st.st_ino, st.st_mode, st.st_size, st.st_mtime_ns, st.st_ctime_ns
    return local.distribution_git(repo, "rev-parse", "HEAD"), state


def bind_companion(team, home, copies, runtime, inputs):
    active, paths, branch, raw, operation = inputs

    def confirm():
        if active != local.installation(home, PROJECT, team):
            raise ValueError("changed registration")
        if operation:
            decision, history = raw
            if decision != host_record(home, "pending-status.json") or history != status_history(home, team):
                raise ValueError("changed pending approval")
            approved = json.loads(decision)
            if any(pending_inputs(root, team, operation) != approved for root in (PROJECT, copies[0])):
                raise ValueError("pending inputs changed during copy")
        elif raw != established_approval(home) or any(
                working_branch(root) != branch or tested_paths(root, team) != paths
                for root in (PROJECT, copies[0])):
            raise ValueError("changed branch, path protection or approval")
        for repo, copy in zip((PROJECT, team), copies):
            if local.distribution_git(repo, "rev-parse", "HEAD") != local.distribution_git(copy, "rev-parse", "HEAD"):
                raise ValueError("changed revision")

    confirm()
    base = status_base((home, PROJECT, team), branch, copies[1])
    local.trusted_base(dict(base_sha=base))
    confirm()
    # Only the disposable team copy receives the protected ref.
    local.distribution_git(copies[1], "cat-file", "-e", base + "^{commit}")
    local.distribution_git(copies[1], "update-ref", "refs/anchor/base", base)
    return dict(runtime, test_paths=paths)


def project_command(root, full):
    """Only an opted-in runner understands --readiness. Older ones run as before."""
    command = ["./scripts/run-checks.sh"]
    if not full:
        with contextlib.suppress(OSError):
            if b"# anchor-readiness-v1" in (root / command[0]).read_bytes().splitlines():
                command.append("--readiness")
    return command


class ProjectRun:
    """Only interpret level reports from this invocation, after worker setup."""

    def __init__(self, root, full):
        self.command = project_command(root, full)
        self.token = os.urandom(16).hex()
        self.setup = False
        self.adapted = False
        self.reporting = False
        with contextlib.suppress(OSError):
            self.reporting = b"# anchor-report-v1" in (root / self.command[0]).read_bytes().splitlines()

    def launch(self, command, setup):
        self.setup = bool(setup)
        self.adapted = command != self.command
        report = self.reporting or self.adapted
        if not self.setup and not report:
            return command
        # Supply the marker to the final command only. Setup commands share
        # the worker's scratch space and log, but cannot select a level.
        start = r'printf "\n%s start\n" "$1"; '
        if report:
            start += 'export ANCHOR_STATUS_REPORT="$1"; '
        return ["/bin/sh", "-c", start + 'shift; exec "$@"', "status", self.token, *command]

    def result(self, log):
        token = self.token.encode()
        started = not self.setup
        launched = not self.adapted
        accepts_level = self.reporting or "--readiness" in self.command
        prefix = token + b" " if self.reporting else b"== project level: "
        with log.open("rb") as stream:
            for line in stream:
                line = line.rstrip()
                if line == token + b" start":
                    started = True
                if line == token + b" validation":
                    return "Portable validation", False
                if started and line == token + b" launched":
                    launched = True
                if started and launched and accepts_level and line.startswith(prefix):
                    level = line[len(prefix):]
                    if level in (b"readiness", b"full"):
                        return level.decode().capitalize() + " checks", True
        if not started:
            return "Worker setup", False
        if not launched:
            return "Runner startup", False
        if accepts_level:
            return "Portable validation or runner startup", False
        return "Full checks", True


class InputRefusal(LocalDetail):
    """Preparation rejected the inputs before any worker command ran."""


def dispatch_inputs(team, home, opts):
    """A selector requests pending approval. Its absence does not establish a settled layout."""
    record = PROJECT / "docs/adopted-repo.md"
    if record.is_symlink() or record.parent.is_symlink() or team_repo() != team:
        raise ValueError("team changed")
    operation = os.environ.get("ANCHOR_PENDING_STATUS")
    if operation:
        if opts.upgrade or team == PROJECT:
            raise ValueError("invalid pending operation")
        return pending_companion(team, home, operation, opts.full)
    if home and host_record(home, "pending-status.json") is not None:
        raise ValueError("pending operation missing")
    if team == PROJECT:
        guide = local.read_reference(PROJECT / "CLAUDE.md") or b""
        # Without a verified standalone registration the commit decides. A missing working record
        # or a registration that no longer verifies cannot make a companion standalone.
        if not home and (PROJECT / ".git").exists() and local.distribution_git(
                PROJECT, "ls-tree", "HEAD", "--", "docs/adopted-repo.md"):
            raise ValueError("committed team declaration")
        if record.exists() or record.is_symlink() or re.search(rb"(?m)^- Test paths:.*//", guide):
            raise ValueError("missing team declaration")
        return None
    saved = committed_document("HEAD", "docs/adopted-repo.md")
    if declared_repository(PROJECT, saved.decode(), local.distribution_git) != team:
        raise ValueError("wrong team root")
    pattern = rb"(?m)^- Code repo:.*$"
    names = re.findall(pattern, saved)
    if len(names) != 1 or names != re.findall(pattern, local.read_reference(record)):
        raise ValueError("pending team change")
    return companion_inputs(team, home, full=opts.full)


def check_container(team, runtime, home=None, *, full=True, pending=None):
    """Run the project checks in the review container, with only the files that Git has or would get."""
    log = log_file("container")
    run = None
    try:
        with tempfile.TemporaryDirectory() as folder, log.open("w") as stream, contextlib.redirect_stderr(stream):
            folder = Path(folder).resolve()
            copies = snapshot_roots((PROJECT, team), folder / "copy")
            try:
                pair = PROJECT, team
                before = [snapshot_state(r) for r in pair] if PROJECT != team else None
                inputs = companion_inputs(team, home, full=full)
                if pending is not None and inputs != pending:
                    raise ValueError("pending decision changed")
                for repo, target in dict(zip(pair, copies)).items():
                    clean_copy(repo, target)
                if before and before != [snapshot_state(r) for r in pair]:
                    raise ValueError("inputs changed during copy")
                if inputs:
                    runtime = bind_companion(team, home, copies, runtime, inputs)
            except (OSError, ValueError, KeyError, TypeError, AttributeError, subprocess.SubprocessError):
                if PROJECT == team:
                    raise
                shutil.rmtree(log.parent)
                repair = ("Check the companion registration, approved test paths and default "
                          "branch base. Restore missing inputs and retry with stable files.")
                return "red", InputRefusal(repair, repair)
            (folder / "client").mkdir()
            tree = folder / "copy/tree"
            history = inputs[3][1] if inputs and inputs[-1] else status_history(home, team)
            setup = runtime.get("setup", [])
            if history:
                runtime = dict(runtime, path_history=history)
                setup = [["/bin/sh", "-c", 'unset ANCHOR_PATH_HISTORY; exec "$@"', "setup", *step]
                         for step in setup]
            run = ProjectRun(copies[0], full)
            launch = run.launch(history_command(copies[0], run.command, history), setup)
            review_worker(home, team).run_container(dict(runtime, client=str(folder / "client")), tree,
                                                    str(copies[0].relative_to(tree)), [*setup, launch])
    except (OSError, ValueError, KeyError, TypeError, AttributeError, subprocess.SubprocessError) as error:
        with log.open("a") as stream:
            print(type(error).__name__, getattr(error, "returncode", error), file=stream)
        level = run.result(log)[0] if run else "Snapshot preparation"
        if isinstance(error, OSError) or getattr(error, "returncode", None) in (125, 126, 127):
            if level == "Full checks" and run and not run.reporting:
                level = "Worker or runner startup"
        if level == "Worker setup":
            return "red", LocalDetail(f"Worker setup failed. Read {log} and retry.",
                                      "Worker setup failed. Check the image and setup commands, then retry.")
        return "red", LocalDetail(
            f"{level} failed in the container. Read {log}. Call tools by name and put them in the worker image.",
            f"{level} failed in the offline container. Call tools by name. Restore the worker image and retry.")
    level, reported = run.result(log)
    if not reported:
        return "red", LocalDetail(f"No project result. Read {log} and retry.",
                                  "Check worker setup and the runner level report, then retry.")
    shutil.rmtree(log.parent)
    return "green", f"{level} succeeded on a clean copy in the container."


def engine(command, context):
    """Return the local engine that the approved context names, for a check before the installation."""
    found = ask(command[0], "context", "inspect", *([context] if context else []),
                "--format", "{{.Endpoints.docker.Host}}") or ""
    return dict(socket=found[7:]) if found.startswith("unix:///") else None


def relocation_history(home, team, approval):
    """Match prior boundaries to committed declarations before using the moved working copy."""
    if not home or team == PROJECT:
        raise ValueError("missing relocation registration")
    local.installation(home, PROJECT, team)
    data = json.loads(approval) if isinstance(approval, str) else approval
    if not data or data["roots"] != [str(PROJECT), str(team)]:
        raise ValueError("missing or stale relocation history")
    versions = relative_versions(data["versions"])
    previous = None
    for row in versions:
        rev = row["workflow"]
        if previous:
            if previous["workflow"] == rev:
                raise ValueError("duplicate approval")
            for root, key in ((PROJECT, "workflow"), (team, "code")):
                local.distribution_git(root, "merge-base", "--is-ancestor", previous[key], row[key])
        # Read the old names from Git only. The former checkout need not exist.
        record = committed_document(rev, "docs/adopted-repo.md").decode()
        old = declared_team(record)
        if old == PROJECT or committed_paths(rev, old) != row["paths"]:
            raise ValueError("relocation history does not match committed protections")
        previous = row
    for root, key in ((PROJECT, "workflow"), (team, "code")):
        local.distribution_git(root, "merge-base", "--is-ancestor", previous[key], "HEAD")
    current = committed_document("HEAD", "docs/adopted-repo.md").decode()
    if committed_paths("HEAD", declared_team(current)) != previous["paths"]:
        raise ValueError("incomplete relocation history")
    return versions


def status_history(home, team):
    """Project only the relative versions needed by portable validation."""
    if os.environ.get("ANCHOR_PENDING_STATUS") == "adopt" or not (PROJECT / "scripts/check-starter.sh").is_file():
        return None
    raw, approval = established_approval(home)
    if os.environ.get("ANCHOR_PENDING_STATUS") == "relocate":
        return relocation_history(home, team, approval)
    if raw is not None or approval:
        if team != PROJECT:
            if not home or not approval:
                raise ValueError("missing companion approval")
            active = local.installation(home, PROJECT, team)
            revision = local.distribution_git(PROJECT, "rev-parse", "HEAD").decode().strip()
            return validated_history(active, team, revision, approval)
        data = json.loads(approval) if isinstance(approval, str) else approval
        if data["roots"] != [str(PROJECT), str(team)]:
            raise ValueError("wrong approval roots")
        versions = data["versions"]
    else:
        history = os.environ.get("ANCHOR_PATH_HISTORY")
        if not history:
            return None
        versions = (json.loads(history) if history.startswith("[") else
                    [dict(workflow=rev, code=rev, paths=paths.split(","))
                     for rev, paths in (row.split(" ", 1) for row in history.splitlines())])
    return relative_versions(versions)


def relative_versions(versions):
    if not isinstance(versions, list) or not versions:
        raise ValueError("missing approved versions")
    result = []
    for row in versions:
        paths = row["paths"]
        if (not isinstance(paths, list) or not paths or len(paths) != len(set(paths))
                or any(not p.isprintable() or "\\" in p or "," in p or
                       any(part in ("", ".", "..") for part in p.split("/")) for p in paths)
                or not all(re.fullmatch(HASH, row[k]) for k in ("workflow", "code"))):
            raise ValueError("invalid approved versions")
        result.append(dict(workflow=row["workflow"], code=row["code"], paths=paths))
    return result


# Older stock runners invoke the portable checker themselves but never unset
# its environment. Scope the assignment to that call in a private execution
# copy. Keep the original $0, arguments, directory and exit status.
LEGACY_CHECK = r"""
anchor_report=${ANCHOR_STATUS_REPORT-}
unset ANCHOR_STATUS_REPORT
./scripts/check-starter.sh --portable || {
    status=$?
    printf '\n%s validation\n' "$anchor_report"
    exit "$status"
}
unset anchor_versions
anchor_versions=$ANCHOR_PATH_HISTORY
unset ANCHOR_PATH_HISTORY
[ -x "$0" ] || exit 1
# Inspect logical lines, but preserve physical lines, arguments and interpreter.
file=$(mktemp) || exit 1
trap 'rm -f "$file"' EXIT
awk '
    NR == 1 { shell = $0 == "#!/bin/sh" }
    {
        original = line = $0
        while (sub(/\\$/, "", line)) {
            if (getline <= 0) { failed = 1; exit 1 }
            original = original "\n" $0
            line = line $0
        }
        $0 = line
    }
    /check-starter[.]sh.*--portable/ && !/^[[:space:]]*#/ {
        found = 1
        if (!shell || ($1 != "\"$ANCHOR_SCRIPTS/check-starter.sh\"" &&
            $1 != "./scripts/check-starter.sh" && $1 != "scripts/check-starter.sh")) exit 1
        if ($2 != "--portable" || (NF > 2 && $3 != "||")) exit 1
        print "ANCHOR_PATH_HISTORY=\"$anchor_versions\" " original
        next
    }
    { print original }
    END { if (!found && !failed) exit 3 }
' "$0" > "$file"
case $? in
    0) echo "Using legacy portable validation with scoped path history." >&2 ;;
    3) rm -f "$file" || exit 1
       printf '\n%s launched\n' "$anchor_report"
       exec "$0" "$@" ;;
    *) echo "Unsupported portable check. Use the standard runner form and retry." >&2
       printf '\n%s validation\n' "$anchor_report"
       exit 1 ;;
esac
printf '\n%s launched\n' "$anchor_report"
( . "$file" )
"""


def history_command(root, command, history):
    if history and b"# anchor-private-history-v1" not in (root / command[0]).read_bytes().splitlines():
        return ["/bin/sh", "-c", LEGACY_CHECK, *command]
    return command


def run_local(command, home, stream, report=None):
    env = {key: value for key, value in os.environ.items()
           if key != "HOST_INPUTS" and (not key.startswith("ANCHOR_") or key == "ANCHOR_CHECK_JOBS")}
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    history = status_history(home, team_repo())
    if history:
        env["ANCHOR_PATH_HISTORY"] = json.dumps(history)
    launch = history_command(PROJECT, command, history)
    if report:
        report.adapted = launch != command
        if report.reporting or report.adapted:
            env["ANCHOR_STATUS_REPORT"] = report.token
    result = subprocess.run(launch, cwd=PROJECT, env=env, stdin=subprocess.DEVNULL,
                            stdout=stream, stderr=stream)
    if report and report.adapted and result.returncode in (126, 127):
        raise OSError("could not start the adapted runner")
    return result.returncode == 0


def check_computer(*, full=True, home=None):
    run = ProjectRun(PROJECT, full)
    log = log_file("computer")
    with log.open("w") as stream:
        try:
            passed = run_local(run.command, home, stream, run)
        except (OSError, ValueError, KeyError, TypeError, AttributeError, subprocess.SubprocessError) as error:
            print(error, file=stream)
            return "red", LocalDetail(f"Runner startup failed. Read {log} and retry.",
                                      "Runner startup failed. Check approval and scripts/run-checks.sh permissions, then retry.")
    level, reported = run.result(log)
    if not passed or not reported:
        return "red", LocalDetail(f"{level} failed here. Read {log}, correct the cause and retry scripts/run-checks.sh.",
                                  f"{level} failed here. Correct the cause and retry scripts/run-checks.sh.")
    shutil.rmtree(log.parent)
    return "green", f"{level} succeeded here."


def starter_url():
    return (saved(PROJECT / ".anchor", "starter.json") or {}).get("source") or STARTER


def check_repo(team, origin):
    """The address can hold a token, so never show it."""
    if not team.is_dir():
        return "red", LocalDetail(f"The team's repo is not at {team}. Run /anchor setup with its path.",
                                  "The team folder is missing. Run /anchor setup with its path.")
    if not origin and team != PROJECT:
        return "red", "The team's repo has no remote named origin. Add the address that your team uses."
    if not origin:
        return "red", "The project has no origin. Create its repo with /anchor setup."
    # A companion can work on the starter itself. A new project cannot use the starter as its own repo.
    starter = starter_url()
    if team == PROJECT and (local.github_name(origin) or origin) == (local.github_name(starter) or starter):
        return "red", "origin is the starter itself. Create the project's own repo with /anchor setup."
    if ask("git", "ls-remote", "origin", "HEAD", cwd=team) is None:
        return "red", "The repo at origin does not answer. Check that it exists and that you have access."
    return "green", "The repo exists, and the project uses it as origin."


def check_proof(home):
    try:
        release, pin = saved(home, "current")
        source = home / release / "source"
        tree = local.distribution_git(source, "rev-parse", "--verify", pin + "^{tree}").decode().strip()
    except (OSError, TypeError, ValueError):
        return "red", "No controller is installed, so there is no proof to check. Run /anchor setup."
    if local.saved_proof(home, tree):
        return "green", "The controller tests passed for this content."
    try:
        local.github_groups(source, pin, starter_url())
        return "green", "The controller tests passed on GitHub for this content."
    except (OSError, ValueError, KeyError, TypeError):
        return "red", ("There is no proof for the installed content. Run the six test groups with "
                       "prove --run, as described in docs/workflow.md. The controller continues to work.")


def check_controller(home, team):
    if not home:
        return "red", "No controller is installed. Run /anchor setup."
    try:
        controller = local.status(home, PROJECT, team)["controller"]
    except (OSError, ValueError) as error:
        return "red", LocalDetail(f"The installed controller does not pass its check: {error}.",
                                  "Restore the approved controller installation and retry.")
    if ask(sys.executable, "-IS", controller, "status", home, PROJECT, team) is None:
        return "red", "The installed controller does not start. Restore the approved installation."
    tools = [("Docker", runtime["docker"]) for runtime in saved(home, "runtimes.json") or []]
    tools.append(("gh", (saved(home, "github.json") or {}).get("gh")))
    for tool, path in tools:
        if path and not os.access(path, os.X_OK):
            return "red", LocalDetail(f"The controller uses {path}, which no longer exists.",
                                      f"Restore {tool} or approve its updated location for the controller.")
    return "green", "The controller is installed and passes its check."


def next_line(red, upgrade):
    """Return the value for “Next:”, or None when the line must stay."""
    found = re.search(r"(?m)^- Next: (.*)$", (PROJECT / "CLAUDE.md").read_text())
    if upgrade or not found or not re.match(r"/anchor (setup|adopt|kickoff)\b", found[1]):
        return None
    return "/anchor setup" if red else "/anchor brief"


PROGRESS_INTERVAL = 30


@contextlib.contextmanager
def progress(name):
    started = time.monotonic()
    finished = threading.Event()

    def update():
        while not finished.wait(PROGRESS_INTERVAL):
            print(f"{name} still running — {time.monotonic() - started:.0f}s elapsed", flush=True)

    print(f"Starting {name}", flush=True)
    thread = threading.Thread(target=update, daemon=True)
    thread.start()
    try:
        yield
    finally:
        finished.set()
        thread.join()


def main(argv=None):
    parser = argparse.ArgumentParser(description="Show which parts of the setup work.")
    levels = parser.add_mutually_exclusive_group()
    levels.add_argument("--early", action="store_true", help="check only Docker, the GitHub login and the image")
    levels.add_argument("--full", action="store_true", help="run full project checks even when smoke is configured")
    parser.add_argument("--image", help="the approved image ID, before the controller is installed")
    parser.add_argument("--context", help="the approved Docker context, before the controller is installed")
    parser.add_argument("--home", type=Path, help="the private installation, if it is not in the usual place")
    parser.add_argument("--upgrade", action="store_true", help="keep the “Next:” line after an upgrade")
    parser.add_argument("--mode", choices=("local", "authenticated"), help="the review mode, before the installation")
    opts = parser.parse_args(argv)

    team = team_repo()
    home = private_home(team, opts.home)
    # A recovered registration can explain the failure and preserve the host mode.
    # Only the original lookup can authorize project checks.
    recovered = companion_registration(opts.home) if not home and not opts.early else None
    if recovered:
        home, team = recovered
    # shortcut: checks the first saved engine only, extend it when a project saves several.
    runtime = (saved(home, "runtimes.json") or [None])[0]
    image = runtime["image"] if runtime else opts.image
    # The table shows what the installed controller uses. Only an early check can try other approved values.
    if opts.early and (opts.image or opts.context):
        runtime, image = None, opts.image or image
    began = time.monotonic()
    results = {}

    requested = "prerequisites" if opts.early else "full" if opts.full else "readiness"
    print(f"Requested level: {requested}", flush=True)

    def report(name, result):
        status, message = result
        public = shareable(message)
        results[name] = status, public
        print(f"{name} — {status}. {public}", flush=True)

    def run(name, check, *args, **kwargs):
        with progress(name):
            result = check(*args, **kwargs)
        status, message = result
        if status == "red" and name in (container, computer) and not isinstance(message, LocalDetail):
            # Never relay an unstructured project failure to a shared stream.
            repair = ("Restore the worker image and retry." if name == container
                      else "Check the local runner and retry scripts/run-checks.sh.")
            message = LocalDetail(message, repair)
        report(name, (status, message))
        return message

    computer = "Project checks on this computer"
    container = "Project checks in the review container"
    proof = "Proof for the controller's own tests"
    controller = "Installed controller"
    authenticated = (local.policy(home, PROJECT, team) if home else opts.mode) == "authenticated"
    unused = "not used", "The project uses the authenticated review mode."
    if authenticated:
        report("Docker", unused)
        report("Worker image", unused)
    else:
        with progress("Docker"):
            docker, command = check_docker(runtime, opts.context)
        report("Docker", docker)
        run("Worker image", check_image, command, image)

    origin = ask("git", "config", "--get", "remote.origin.url", cwd=team)
    run("GitHub login", check_login, origin)
    order = ["Docker", "GitHub login", "Worker image"]
    if not opts.early:
        errors = (OSError, ValueError, KeyError, TypeError, AttributeError, subprocess.SubprocessError)
        try:
            if recovered:
                raise ValueError("team registration does not match discovery")
            inputs = dispatch_inputs(team, home, opts)
            refused = False
        except errors:
            refused = True
        blocked = ("red", "Check the pending approval and registered files. Retry adoption with "
                   "--full or repeat relocation. Finish pending work before upgrading.")
        if authenticated:
            report(container, unused)
        elif refused:
            report(container, blocked)
        elif docker[0] == "red" or results["Worker image"][0] == "red":
            missing = "Docker" if docker[0] == "red" else "the worker image"
            report(container, ("red", f"It needs {missing}. Repair that part first."))
        else:
            found = runtime or engine(command, opts.context)
            if found:
                profile = dict(found, docker=str(Path(command[0]).resolve()), image=image)
                detail = run(container, check_container, team, profile, home, full=opts.full, pending=inputs)
                refused = isinstance(detail, InputRefusal)
            else:
                report(container, ("red", "The Docker context is not a local socket. Select a local one."))
        if not refused:
            try:
                refused = dispatch_inputs(team, home, opts) != inputs
            except errors:
                refused = True
        if refused:
            report(computer, blocked)
        elif inputs and inputs[-1] and not inputs[3][1]:
            run(computer, check_computer, full=opts.full)
        else:
            run(computer, check_computer, full=opts.full, home=home)
        run("Repo", check_repo, team, origin)
        run(proof, check_proof, home)
        run(controller, check_controller, home, team)
        order = [computer, container, "Repo", "GitHub login", "Docker", "Worker image", proof, controller]
    parts = [(name, *results[name]) for name in order]
    failed = sum(status == "red" for _, status, _ in parts)
    print(f"\n{len(parts)} parts, {failed} failed, elapsed {time.monotonic() - began:.2f}s", flush=True)
    for name, status, text in parts:
        print(f"{MARKS[status]} {name}: {status}. {text}")
    red = any(status == "red" for _, status, _ in parts)
    if not opts.early:
        print("\nSetup incomplete" if red else "\nSetup complete")
        print(f"Next: {next_line(red, opts.upgrade) or 'unchanged'}", flush=True)
    return int(red)


if __name__ == "__main__":
    sys.exit(main())
