"""Private controller installed from the independently approved distribution."""
from contextlib import contextmanager
from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile

if sys.flags.isolated:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
from pr_candidate import HASH, WORKFLOW_FILES, within


def roots(home, project, team):
    pair = [Path(root).resolve(strict=True) for root in (project, team)]
    if not home.is_absolute() or home.resolve() != home or any(
            not root.is_dir() or within(home, root) or (home.exists() and within(root, home))
            for root in pair):
        raise ValueError("use a canonical private directory outside both repositories")
    if pair[0].samefile(pair[1]):
        pair[1] = pair[0]
    elif any(within(a, b) for a, b in (pair, pair[::-1])):
        raise ValueError("nested repository roots")
    return list(map(str, pair))


def registration(pair, mode):
    if mode not in ("local", "authenticated"):
        raise ValueError("invalid review mode")
    data = json.dumps([1, pair, mode]).encode()
    # Detect damage. Access control on the installation supplies trust.
    return json.dumps({"roots": pair, "mode": mode, "checksum": hashlib.sha256(data).hexdigest()})


def register(home, project, team, mode="local"):
    """Only trusted setup may create a registration. Never initialize on read."""
    data = registration(roots(home, project, team), mode)
    try:
        home.mkdir(mode=0o700)
    except FileExistsError as error:
        raise ValueError("registration exists, use the trusted upgrade procedure") from error
    with (home / "policy.json").open("x", encoding="utf-8") as stream:
        stream.write(data)


def policy(home, project, team):
    pair = roots(home, project, team)
    record = home / "policy.json"
    try:
        info = home.stat()
        if info.st_uid != os.getuid() or info.st_mode & 0o077 or record.is_symlink():
            raise ValueError("insecure policy location")
        data = record.read_text(encoding="utf-8")
        saved = json.loads(data)
        mode, registered = saved["mode"], saved["roots"]
        if (data != registration(registered, mode) or len(registered) != 2
                or not all(Path(old).resolve(strict=True) == Path(old) and Path(old).samefile(now)
                           for old, now in zip(registered, pair))):
            raise ValueError("repository or policy mismatch")
        return mode
    except (OSError, KeyError, TypeError, ValueError) as error:
        raise ValueError("restore trusted registration before discovery") from error


@dataclass(frozen=True)
class Installation:
    pin: str
    source: Path
    launcher: Path
    git_policy: Path
    worker: Path


def distribution_git(directory, *args):
    # Bootstrap only from the independent distribution, never from a candidate.
    env = dict(PATH=os.environ["PATH"], GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull,
               GIT_NO_REPLACE_OBJECTS="1", GIT_ALLOW_PROTOCOL="file", GIT_TERMINAL_PROMPT="0",
               GIT_CEILING_DIRECTORIES=str(directory.parent))
    try:
        return subprocess.check_output(["git", "-c", "core.hooksPath=/dev/null", "-C",
                                        directory, *args], env=env, stderr=subprocess.PIPE)
    except subprocess.CalledProcessError as error:
        raise ValueError("restore the independently approved distribution and full pin") from error


CONTROLS = {
    "scripts/pr_candidate.py": ("PIN_PROTOCOL", "EVIDENCE_PROTOCOL", "GIT_POLICY_PROTOCOL"),
    "scripts/anchor_git.py": ("ANCHOR_GIT_PROTOCOL",),
    "scripts/anchor_worker.py": ("ANCHOR_WORKER_PROTOCOL",),
    "scripts/anchor_local.py": (),
    "scripts/merge_check.py": (),
}


def validate_installation(stage, pin, *, create=False):
    source = stage / "source"
    if (not re.fullmatch(HASH, pin) or source.resolve(strict=True) != source
            or distribution_git(source, "rev-parse", "--verify", pin + "^{commit}").decode().strip() != pin):
        raise ValueError("restore the installed verifier revision")
    entries = distribution_git(source, "ls-tree", "-r", pin).splitlines()
    files = {line.split(b"\t", 1)[1] for line in entries if line.startswith((b"100644 ", b"100755 "))}
    if any(name.encode() not in files for name in (*WORKFLOW_FILES, *CONTROLS)):
        raise ValueError("incomplete distribution")
    for name, protocols in CONTROLS.items():
        data = distribution_git(source, "cat-file", "blob", pin + ":" + name)
        if any(f"{key} = 1".encode() not in data.splitlines() for key in protocols):
            raise ValueError("incompatible installed controls")
        try:
            compile(data, name, "exec")
        except SyntaxError as error:
            raise ValueError("invalid installed control") from error
        path = stage / name
        if create:
            path.parent.mkdir(exist_ok=True)
            path.write_bytes(data)
            path.chmod(0o700)
        if path.resolve(strict=True) != path or not os.access(path, os.X_OK) or path.read_bytes() != data:
            raise ValueError("restore the installed controls")
    scripts = stage / "scripts"
    return Installation(pin, source, scripts / "pr_candidate.py", scripts / "anchor_git.py",
                        scripts / "anchor_worker.py")


def install(home, project, team, source, pin):
    """Only trusted setup supplies source and pin. Activation never rewrites policy."""
    mode = policy(home, project, team)
    if not source.is_absolute() or not re.fullmatch(HASH, pin):
        raise ValueError("expected absolute distribution and full pin")
    source = source.resolve(strict=True)
    if any(within(source, Path(root)) for root in (project, team)):
        raise ValueError("distribution must be independent")
    metadata = source / ".git"
    if not metadata.is_dir() or metadata.is_symlink():
        raise ValueError("use a separate distribution checkout")
    stage = Path(tempfile.mkdtemp(prefix="release-", dir=home))
    bare = stage / "source"
    bare.mkdir()
    distribution_git(bare, "init", "--bare", "--object-format=" + ("sha1" if len(pin) == 40 else "sha256"))
    distribution_git(bare, "fetch", "--no-tags", source, pin + ":refs/heads/approved")
    controls = validate_installation(stage, pin, create=True)
    # These are directly executed by the verifier. A valid Python file
    # can still lack a usable interpreter or reside on a noexec volume.
    for executable in (controls.git_policy, controls.worker):
        try:
            subprocess.run([executable, "--anchor-probe"], cwd=stage, check=True,
                           env={"PATH": os.environ["PATH"], "PYTHONNOUSERSITE": "1"},
                           stdin=subprocess.DEVNULL, capture_output=True, timeout=10)
        except (OSError, subprocess.SubprocessError) as error:
            raise ValueError(f"cannot launch {executable.name}") from error
    pending = stage / "activate"
    pending.write_text(json.dumps([stage.name, pin]), encoding="utf-8")
    if policy(home, project, team) != mode:
        raise ValueError("registration changed during installation")
    os.replace(pending, home / "current")
    return controls


def installation(home, project, team):
    policy(home, project, team)
    current = home / "current"
    try:
        if current.is_symlink():
            raise ValueError("invalid activation")
        release, pin = json.loads(current.read_text(encoding="utf-8"))
        if not re.fullmatch(r"release-[a-z0-9_]+", release):
            raise ValueError("invalid installation path")
        return validate_installation(home / release, pin)
    except (ValueError, TypeError, OSError) as error:
        raise ValueError("restore the approved installation and retry") from error


def identity_fallback(session):
    """Export only the two identity defaults, excluding includes and callbacks."""
    env = {key: os.environ[key] for key in ("PATH", "HOME", "XDG_CONFIG_HOME", "GIT_CONFIG_GLOBAL")
           if key in os.environ}
    env["GIT_CONFIG_NOSYSTEM"] = "1"
    env["TMPDIR"] = str(session)
    for key in ("user.name", "user.email"):
        value = subprocess.run(["git", "config", "--global", "--no-includes", "--get", key],
                               cwd=session, env=env, capture_output=True, text=True)
        if value.returncode == 1:
            continue
        if value.returncode:
            raise ValueError("check global Git identity settings and retry")
        subprocess.run(["git", "config", "--file", str(session / "identity"), key,
                        value.stdout.rstrip("\n")], cwd=session, env=env, check=True)


@contextmanager
def git_session(home, project, team, *, default_branch, approval=None, next_line=None):
    """Trusted caller supplies the default branch and any exact write decision."""
    active = installation(home, project, team)
    if not default_branch:
        raise ValueError("restore the default branch before discovery")
    with tempfile.TemporaryDirectory(dir=home, prefix="session-") as directory:
        session = Path(directory)
        copies = session / "copies"
        copies.mkdir(mode=0o700)
        pair = roots(home, project, team)
        if approval:
            target = Path(approval["repository"])
            if not target.is_absolute() or not any(target.samefile(root) for root in pair):
                raise ValueError("write destination differs from registration")
            approval = dict(approval, repository=next(root for root in pair if target.samefile(root)))
            if approval["argv"][0] in ("commit", "merge"):
                identity_fallback(session)
        env = dict(PATH=os.environ["PATH"], ANCHOR_SESSION=directory,
                   TMPDIR=str(copies), PYTHONNOUSERSITE="1")
        identities = []
        for root in pair:
            for path in (Path(root), Path(root) / ".git"):
                info = path.lstat()
                identities.append((info.st_dev, info.st_ino))
        record = dict(roots=pair, pin=active.pin, directories=identities,
                      default=default_branch, approval=approval, next_line=next_line)
        request = session / "request"
        request.write_text(json.dumps(record), encoding="utf-8")
        record["storage"] = json.loads(subprocess.check_output(
            [active.git_policy, "anchor-storage"], env=env, cwd=session))
        request.write_text(json.dumps(record), encoding="utf-8")
        if approval and approval["argv"][0] in ("commit", "merge"):
            # Discovery always goes through the installed policy.
            raw = subprocess.check_output([active.git_policy, "-C", approval["repository"],
                                           "anchor-identity"], env=env)
            record["identity"] = json.loads(raw)
            request.write_text(json.dumps(record), encoding="utf-8")
        yield active, env


def run_checks(home, project, team, operation, *, default_branch):
    """Start a new protected session without changing the installed verifier."""
    if operation not in ("readiness", "merge", "review", "verify"):
        raise ValueError("unsupported worker operation")
    with git_session(home, project, team, default_branch=default_branch) as (active, env):
        result = subprocess.run([sys.executable, "-IS", active.launcher, "--registered-roots",
                                 project, team, "--host-git", active.git_policy, "isolated-checks",
                                 operation, "--worker", active.worker], cwd=project, env=env,
                                text=True, capture_output=True)
        if result.returncode:
            raise ValueError(f"restore isolation and retry {operation}: {result.stderr.strip()}")
        if active != installation(home, project, team):
            raise ValueError("installation changed, retry checks")
        return json.loads(result.stdout)


class LocalEvidence:
    def __init__(self, home, project, team):
        raise NotImplementedError
