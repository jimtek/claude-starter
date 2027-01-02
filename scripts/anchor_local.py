"""Private controller installed from the independently approved distribution."""
from contextlib import contextmanager, suppress
from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import signal
import stat
import subprocess
import sys
import tempfile

if sys.flags.isolated:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
from pr_candidate import HASH, WORKFLOW_FILES, within

INDEPENDENT_EVIDENCE_PROTOCOL = 2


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


def install_home(parent, home, flags):
    """Publish an already opened private directory without replacing a competing name."""
    import ctypes
    from contextlib import ExitStack

    # os.rename can silently remove an existing empty directory.
    api = {"darwin": ("renameatx_np", 4), "linux": ("renameat2", 1)}
    if sys.platform not in api:
        raise ValueError("registration requires exclusive directory rename")
    symbol, exclusive = api[sys.platform]  # RENAME_EXCL or RENAME_NOREPLACE
    rename = getattr(ctypes.CDLL(None, use_errno=True), symbol, None)
    if rename is None:
        raise ValueError("registration requires " + symbol)

    def remove_if_ours(directory, entry, fd):
        try:
            info = os.stat(entry, dir_fd=directory, follow_symlinks=False)
        except FileNotFoundError:
            return
        if os.path.samestat(os.fstat(fd), info):
            os.rmdir(entry, dir_fd=directory)

    stage = ".anchor-" + secrets.token_hex(16)
    name = home.name
    with ExitStack() as cleanup:
        os.mkdir(stage, 0o700, dir_fd=parent)
        staging = os.open(stage, flags, dir_fd=parent)
        cleanup.callback(os.close, staging)
        cleanup.callback(remove_if_ours, parent, stage, staging)
        os.mkdir(name, 0o700, dir_fd=staging)
        held = os.open(name, flags, dir_fd=staging)
        cleanup.callback(os.close, held)
        cleanup.callback(remove_if_ours, staging, name, held)
        if not os.path.samefile(home.parent, parent) or home.parent.resolve(strict=True) != home.parent:
            raise ValueError("private parent changed during registration")
        raw = os.fsencode(name)
        if rename(staging, raw, parent, raw, exclusive):
            raise OSError(ctypes.get_errno(), "cannot install private home exclusively, retry at a safe destination",
                          str(home))
        opened = os.open(name, flags, dir_fd=parent)
        cleanup.callback(os.close, opened)
        if not os.path.sameopenfile(held, opened):
            raise ValueError("private home replaced during registration, retry at a safe destination")
        return os.dup(held)


def register(home, project, team, mode="local"):
    """Only trusted setup may create a registration. Never initialize on read."""
    data = registration(roots(home, project, team), mode)
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    current = Path(home.anchor)
    parent = os.open(current, flags)
    try:
        for name in home.parts[1:]:
            current /= name
            try:
                child = os.open(name, flags, dir_fd=parent)
            except FileNotFoundError:
                if current == home:
                    child = install_home(parent, home, flags)
                else:
                    os.mkdir(name, 0o700, dir_fd=parent)
                    child = os.open(name, flags, dir_fd=parent)
            else:
                if current == home:
                    os.close(child)
                    raise ValueError("registration exists, use the trusted upgrade procedure")
            os.close(parent)
            parent = child
            if not os.path.samefile(current, parent) or current.resolve(strict=True) != current:
                raise ValueError("private directory changed during registration")
        if registration(roots(home, project, team), mode) != data:
            raise ValueError("registration roots changed")
        fd = os.open("policy.json", os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW,
                     0o600, dir_fd=parent)
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            stream.write(data)
        if not os.path.samefile(home, parent) or policy(home, project, team) != mode:
            raise ValueError("registration changed")
    finally:
        os.close(parent)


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
    "scripts/pr_candidate.py": ("PIN_PROTOCOL", "EVIDENCE_PROTOCOL", "GIT_POLICY_PROTOCOL",
                                 "INDEPENDENT_EVIDENCE_PROTOCOL"),
    "scripts/anchor_git.py": ("ANCHOR_GIT_PROTOCOL",),
    "scripts/anchor_worker.py": ("ANCHOR_WORKER_PROTOCOL", "INDEPENDENT_EVIDENCE_PROTOCOL"),
    "scripts/anchor_local.py": ("INDEPENDENT_EVIDENCE_PROTOCOL",),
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
    import pr_candidate as verifier
    if verifier.INDEPENDENT_EVIDENCE_PROTOCOL != INDEPENDENT_EVIDENCE_PROTOCOL:
        raise ValueError("incompatible evidence verifier")
    checker = distribution_git(source, "cat-file", "blob", pin + ":scripts/check-starter.sh")
    verifier.require_checker_protocol(checker.decode())
    for name, protocols in CONTROLS.items():
        data = distribution_git(source, "cat-file", "blob", pin + ":" + name)
        versions = {"INDEPENDENT_EVIDENCE_PROTOCOL": INDEPENDENT_EVIDENCE_PROTOCOL}
        if any(f"{key} = {versions.get(key, 1)}".encode() not in data.splitlines() for key in protocols):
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
    from pr_candidate import probe_evidence
    probe_evidence(controls.worker, stage)
    for executable in (controls.git_policy,):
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
def git_session(home, project, team, *, default_branch, approval=None, next_line=None, publication=None):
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
                      default=default_branch, approval=approval, next_line=next_line, publication=publication)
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


def default_check_base(args, branch):
    return trusted_base(merge_status(args, branch, None, check_only=True))


def run_checks(home, project, team, operation, *, default_branch, selection=None, base=None, notices=None):
    """Start a new protected session without changing the installed verifier."""
    if operation not in ("readiness", "merge", "review", "verify"):
        raise ValueError("unsupported worker operation")
    with git_session(home, project, team, default_branch=default_branch) as (active, env):
        session = Path(env["ANCHOR_SESSION"])
        if operation != "readiness":
            if base is None:
                base = default_check_base((home, project, team), default_branch)
            trusted_base(dict(base_sha=base))
            if project != team and os.environ.get("ANCHOR_WORKFLOW_BASE"):
                env["ANCHOR_WORKFLOW_BASE"] = os.environ["ANCHOR_WORKFLOW_BASE"]
            if os.environ.get("ANCHOR_REQUIRED_CHECKS"):
                env["ANCHOR_REQUIRED_CHECKS"] = os.environ["ANCHOR_REQUIRED_CHECKS"]
            if os.environ.get("ANCHOR_TEST_APPROVAL"):
                env["ANCHOR_TEST_APPROVAL"] = os.environ["ANCHOR_TEST_APPROVAL"]
            if project == team and os.environ.get("ANCHOR_UPGRADE_PREVIEW"):
                env["ANCHOR_UPGRADE_PREVIEW"] = os.environ["ANCHOR_UPGRADE_PREVIEW"]
            validator = session / "checker"
            validator.write_bytes(distribution_git(active.source, "cat-file", "blob",
                                                   active.pin + ":scripts/check-starter.sh"))
            env.update(ANCHOR_VALIDATOR=str(validator), ANCHOR_VALIDATOR_PIN=active.pin,
                       ANCHOR_NOTICES=str(session / "notices"))
        if base:
            (session / "base").write_text(base)
        if selection is not None:
            if operation != "review":
                raise ValueError("selection requires a local review")
            session = Path(env["ANCHOR_SESSION"])
            (session / "selection.json").write_text(json.dumps(selection))
        result = subprocess.run([sys.executable, "-IS", active.launcher, "--registered-roots",
                                 project, team, "--host-git", active.git_policy, "isolated-checks",
                                 operation, "--worker", active.worker], cwd=project, env=env,
                                text=True, capture_output=True)
        if result.returncode:
            raise ValueError(f"restore isolation and retry {operation}: {result.stderr.strip()}")
        if selection is not None and not (session / "selection-passed").is_file():
            raise ValueError("missing isolated selection result")
        if active != installation(home, project, team):
            raise ValueError("installation changed, retry checks")
        if notices is not None:
            notices.extend(json.loads((session / "notices").read_text()))
        return json.loads(result.stdout)


def trusted_base(merge):
    """Each operation stops here before its checks when the merge check gave no base."""
    base = merge.get("base_sha")
    if not isinstance(base, str) or not re.fullmatch("[0-9a-f]{40}|[0-9a-f]{64}", base):
        raise ValueError("the merge check reported no base revision, retry the merge check")
    return base


def readiness(args, default_branch):
    merge = merge_status(args, default_branch, None, check_only=True)
    return run_checks(*args, "readiness", default_branch=default_branch, base=trusted_base(merge))


def atomic_save(path, data, prior=None):
    """Serialize cooperating writers and compare the previous bytes before replacing."""
    import fcntl
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as pending:
        temp = Path(pending.name)
        pending.write(data)
        pending.flush()
        os.fsync(pending.fileno())
    try:
        directory = os.open(path.parent, os.O_RDONLY)
        try:
            fcntl.flock(directory, fcntl.LOCK_EX)
            if path.is_symlink() or (path.read_bytes() if path.exists() else None) != prior:
                raise ValueError(f"{path.name} changed during save, inspect and retry")
            if prior is not None:
                temp.chmod(path.stat().st_mode & 0o777)
            os.replace(temp, path)
        finally:
            os.close(directory)
    finally:
        temp.unlink(missing_ok=True)


def read_reference(path):
    if path.is_symlink() or (path.exists() and not path.is_file()):
        raise ValueError("invalid pending capture reference")
    return path.read_bytes() if path.exists() else None


def retire(path, expected):
    """Remove only verified bytes under the same directory lock as atomic_save."""
    import fcntl
    directory = os.open(path.parent, os.O_RDONLY)
    try:
        fcntl.flock(directory, fcntl.LOCK_EX)
        if path.is_symlink() or path.read_bytes() != expected:
            raise ValueError("private record changed during recovery")
        path.unlink()
    finally:
        os.close(directory)


def digest(data):
    return hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()


class LocalEvidence:
    """Private continuity for one trusted local registration, without signing."""
    mode = "local"

    def __init__(self, home, project, team):
        self.args = home, project, team
        self.project = Path(project).resolve(strict=True)
        self.directory = home / "reports"
        self.sources = {}
        self.binding = self.registration()
        self.directory.mkdir(mode=0o700, exist_ok=True)
        self.validate()

    def registration(self):
        if policy(*self.args) != self.mode:
            raise ValueError("local evidence is disabled for this registration")
        return digest((self.args[0] / "policy.json").read_text())

    def validate(self):
        if (self.registration() != self.binding or self.directory.is_symlink()
                or self.directory.stat().st_uid != os.getuid() or self.directory.stat().st_mode & 0o077):
            raise ValueError("restore private local evidence and retry")

    def key(self, feature, position, entry):
        if not re.fullmatch(r"specs/\d{3}-[a-z0-9-]+", feature):
            raise ValueError("invalid feature")
        return digest([self.binding, feature, position, entry])

    def path(self, key):
        self.validate()
        if not re.fullmatch("[0-9a-f]{64}", key):
            raise ValueError("invalid evidence reference")
        return self.directory / key

    def persist(self, key, record, prior=None):
        value = json.dumps({"record": record, "digest": digest(record)}).encode()
        atomic_save(self.path(key), value, prior)

    def original(self, key):
        path = self.path(key)
        try:
            if path.is_symlink():
                raise ValueError("invalid record")
            raw = path.read_bytes()
        except (OSError, ValueError) as error:
            raise ValueError("original unavailable, preserve history and request a fresh full review") from error
        return self.decode_record(key, raw)

    def decode_record(self, key, raw):
        """Validate the same bytes that would be preserved on recovery."""
        try:
            data = json.loads(raw)
            record = data["record"]
            if (digest(record) != data["digest"] or self.key(record["feature"], record["position"],
                                                            record["entry"]) != key):
                raise ValueError("damaged record")
            return record
        except (OSError, KeyError, TypeError, ValueError) as error:
            raise ValueError("original unavailable, preserve history and request a fresh full review") from error

    def capture_ref(self, feature, heads, base, number):
        self.validate()
        identity = digest([self.binding, feature, list(heads), base, number])
        return self.directory / ("capture-" + identity)

    @staticmethod
    def reference(ref, key):
        return (key + ":" + digest([ref.name, key])).encode()

    def preserve_damage(self, key, feature, heads, recover):
        path = self.path(key)
        if path.is_symlink() or not path.is_file():
            raise ValueError("private record changed during recovery")
        raw = path.read_bytes()
        try:
            self.decode_record(key, raw)
        except ValueError:
            pass
        else:
            raise ValueError("private record changed during recovery")
        archive = self.directory / ("damaged-" + key + "-" + secrets.token_hex(12))
        offer = dict(path=str(path), backup=str(archive), heads=list(heads),
                     sha256=hashlib.sha256(raw).hexdigest(), size=len(raw))
        if not callable(recover) or recover(offer) is not True:
            raise ValueError(f"private recovery declined, preserve {path} and retry /anchor review {feature}")
        self.validate()
        checked_heads(self.args[1:], heads)
        if path.is_symlink() or path.read_bytes() != raw:
            raise ValueError("private record changed during recovery")
        atomic_save(archive, raw)
        checked_heads(self.args[1:], heads)
        if archive.is_symlink() or archive.read_bytes() != raw:
            raise ValueError("private backup changed during recovery")
        return raw

    def capture(self, feature, heads, base, response, entry, *, recover=None, verification=None):
        from pr_candidate import FINAL, SCOPE, next_round, review_entries, review_mode, split_reviews
        lines = entry.splitlines()
        header = FINAL.fullmatch(lines[0]) if lines else None
        if (not header or review_mode(header) != self.mode or entry != "\n".join(lines)
                or len(lines) < 2 or not SCOPE.fullmatch(lines[1])
                or any(not line.startswith("  - ") for line in lines[1:])
                or ("\n" + response + "\n").count("\n" + entry + "\n") != 1):
            raise ValueError("require the exact local entry from the independent response")
        companion = not self.project.samefile(self.args[2])
        if (bool(header[4]) != companion or tuple(heads) != (header[4] or header[3], header[3])
                or int(header["round"]) != next_round(base)):
            raise ValueError("review round or revisions changed")
        _, history, _ = split_reviews(base)
        position = 1 + sum(1 for i, _, found in review_entries(history)
                           if found or not re.match(r"^- [^,]+, T[1-9]\d*(?:-T[1-9]\d*)?, round ", history[i]))
        key = self.key(feature, position, entry)
        record = dict(feature=feature, heads=list(heads), base=base, response=response,
                      entry=entry, position=position, round=int(header["round"]), decisions={})
        if verification is not None:
            record["verification"] = verification
        path = self.path(key)
        if path.is_symlink() or (path.exists() and not path.is_file()):
            raise ValueError("invalid private record, inspect before recovery")
        ref = self.capture_ref(feature, heads, base, record["round"])
        previous = read_reference(ref)
        prior_bytes = None
        if path.exists():
            raw = path.read_bytes()
            try:
                prior = self.decode_record(key, raw)
            except ValueError:
                if header[1] != "full review":
                    raise
                prior_bytes = self.preserve_damage(key, feature, heads, recover)
            else:
                if dict(prior, decisions={}) != record:
                    raise ValueError("conflicting original report")
                return key

        # A full replacement has a different key from an interrupted focused entry.
        if previous is not None:
            old = previous[:64].decode("ascii", errors="replace")
            if (old != key and re.fullmatch("[0-9a-f]{64}", old)
                    and previous == self.reference(ref, old) and self.path(old).exists()):
                if header[1] != "full review":
                    raise ValueError("require a fresh full review")
                damaged = self.preserve_damage(old, feature, heads, recover)
                if read_reference(ref) != previous:
                    raise ValueError("pending capture changed during recovery")
                retire(self.path(old), damaged)
        atomic_save(ref, self.reference(ref, key), previous)
        self.persist(key, record, prior_bytes)
        return key

    def decide(self, key, finding, reason, *, confirm=None):
        """Only the trusted interaction may call this after an explicit decision."""
        from pr_candidate import FINDING
        prior = self.path(key).read_bytes()
        record = self.original(key)
        lines = record["entry"].splitlines()
        eligible = {m[1] + m[2] for line in lines if (m := FINDING.fullmatch(line)) and m[1] == "I"}
        if (finding not in eligible or not reason.strip()
                or reason.splitlines() != [reason] or reason != reason.strip()):
            raise ValueError("require an eligible finding and explicit one-line reason")
        decisions = record["decisions"]
        if finding in decisions:
            if decisions[finding] != reason:
                raise ValueError("decision conflicts with the saved reason")
            return
        if any(int(old[1:]) > int(finding[1:]) for old in decisions):
            raise ValueError("record decisions in finding order")
        if confirm is not None:
            self.save(key, record["heads"], require_complete=True)
            if confirm(record) is not True:
                raise ValueError("explicit finding decision required")
            self.save(key, record["heads"], require_complete=True)
        decisions[finding] = reason
        self.persist(key, record, prior)

    @staticmethod
    def lines(record):
        return record["entry"].splitlines() + [
            f"- Accepted {record['heads'][1]} round {record['round']} {key}: {reason}"
            for key, reason in record["decisions"].items()]

    def check(self, feature, position, lines):
        end = next((i for i in range(1, len(lines)) if not lines[i].startswith("  - ")), len(lines))
        key = self.key(feature, position, "\n".join(lines[:end]))
        record = self.original(key)
        self.sources[key] = digest(record)
        if self.lines(record) != [line for line in lines if not re.fullmatch(r"- Evidence T[1-9]\d*: \S.*", line)]:
            raise ValueError("review decisions differ from the saved original")

    def save(self, key, heads, *, require_complete=False):
        from pr_candidate import split_reviews
        record = self.original(key)
        if list(heads) != record["heads"]:
            raise ValueError("reviewed revisions changed, request fresh review")
        path = self.project / record["feature"] / "tasks.md"
        if path.resolve(strict=True) != path or not path.is_file():
            raise ValueError("require the original tasks file")
        base = record["base"]
        _, _, tail = split_reviews(base)
        boundary = len(base) - len(tail) + (1 if tail else 0)
        before, after = base[:boundary].encode(), base[boundary:].encode()
        lines = self.lines(record)
        def render(count):
            start = "" if before.endswith(b"\n") else "\n"
            return (start + "\n".join(lines[:count]) + "\n\n").encode()

        addition = render(len(lines))
        expected = before + addition + after
        saved = path.read_bytes()
        middle = saved[len(before):len(saved)-len(after)]
        prior = range(len(lines) - len(record["decisions"]), len(lines))
        matches = addition.startswith(middle) or any(middle == render(n) for n in prior)
        if (saved != before + middle + after or not matches
                or expected.count(record["entry"].encode()) != 1):
            offset = next((i for i, (x, y) in enumerate(zip(saved, expected)) if x != y),
                          min(len(saved), len(expected)))
            hint = ""
            if saved.count(b"\n- Evidence T") > expected.count(b"\n- Evidence T"):
                hint = (". An Evidence line was added after this review. Remove it, "
                        "then add it on one line before the next review")
            raise ValueError(f"conflicting history in {path} at byte {offset}, preserve it and inspect{hint}")
        if self.original(key) != record:
            raise ValueError("private evidence changed during recovery")
        if saved != expected and require_complete:
            raise ValueError("finish saving the original review before deciding")
        if saved != expected:
            atomic_save(path, expected, saved)
        if path.read_bytes() != expected or expected.count(record["entry"].encode()) != 1:
            raise ValueError("cannot confirm a unique saved entry, inspect the history")
        ref = self.capture_ref(record["feature"], heads, base, record["round"])
        if read_reference(ref) == self.reference(ref, key):
            retire(ref, self.reference(ref, key))
        return record["round"], path


@contextmanager
def verified_session(args, branch, **options):
    import pr_candidate as verifier
    with git_session(*args, default_branch=branch, **options) as (active, env):
        token = verifier.SESSION.set((active.git_policy, env))
        try:
            yield active, env
        finally:
            verifier.SESSION.reset(token)


def invoke(active, env, project, team, *cmd):
    run = subprocess.run([sys.executable, "-IS", active.launcher, "--registered-roots",
                          project, team, "--host-git", active.git_policy, *cmd],
                         cwd=project, env=env, capture_output=True, text=True)
    if run.returncode:
        raise ValueError("protected operation failed: " + run.stderr.strip())
    return run.stdout.strip()


def committed_inputs(project, team, feature):
    import pr_candidate as verifier
    if not re.fullmatch(r"specs/\d{3}-[a-z0-9-]+", feature):
        raise ValueError("expected specs/NNN-name")
    heads = [verifier.head(root) for root in (project, team)]
    verifier.check_feature_inputs(project, heads[0])
    contents = {}
    for name in ("spec", "plan", "tasks"):
        path = f"{feature}/{name}.md"
        if not verifier.git(project, "ls-tree", heads[0], "--", path).startswith(b"100644 blob "):
            raise ValueError("missing regular feature file: " + path)
        contents[name] = verifier.git(project, "show", heads[0] + ":" + path).decode()
        if re.findall(r"(?m)^Status: (.*)$", contents[name]) != ["approved"]:
            raise ValueError("approve the " + name + " before review")
    tasks = [section for section in re.split(r"(?m)^## ", contents["tasks"]) if re.match(r"T\d+:", section)]
    if not tasks or any(re.findall(r"(?m)^- Done: (.*)$", task) != ["yes"] for task in tasks):
        raise ValueError("complete all tasks before final review")
    return heads, contents


def checked_heads(pair, heads, allowed=None):
    import pr_candidate as verifier
    for name, root, expected in zip(("project", "code"), pair, heads):
        if verifier.head(root) != expected:
            raise ValueError(f"{name} revision changed, request a fresh review")
        status = verifier.git(root, "status", "--porcelain", "-z", "--untracked-files=all")
        if status and not (allowed and root.samefile(pair[0]) and status == b" M " + allowed.encode() + b"\0"):
            raise ValueError(f"{name} working files changed, inspect the checkout")


def recover_pending(evidence, pair, heads, feature, base, recover):
    """Separate only an approved insertion at the review boundary. Never parse it as evidence."""
    import difflib
    import pr_candidate as verifier
    name = feature + "/tasks.md"
    path = pair[0] / name
    if path.resolve(strict=True) != path or not path.is_file():
        raise ValueError("require the original tasks file")
    prefix = "pending-" + digest([evidence.binding, feature, heads]) + "-"
    saved = path.read_bytes()
    if saved == base.encode():
        return any(evidence.directory.glob(prefix + "*"))
    checked_heads(pair, heads, name)
    _, _, tail = verifier.split_reviews(base)
    boundary = len(base) - len(tail) + (1 if tail else 0)
    before, after = base[:boundary].encode(), base[boundary:].encode()
    middle = saved[len(before):len(saved)-len(after)]
    diff = "".join(difflib.unified_diff(base.splitlines(True),
                   saved.decode(errors="backslashreplace").splitlines(True),
                   fromfile="committed", tofile=str(path)))
    conflict = f"{path}: preserve conflicting edits and inspect before recovery\n{diff}"
    lines = middle.removeprefix(b"\n" if not before.endswith(b"\n") else b"").split(b"\n")
    header = re.match(rb"- \d{4}-\d{2}-\d{2}, local (?:full|focused) ", lines[0])
    if saved != before + middle + after or not header:
        raise ValueError(conflict)
    # Only the last line may stop inside a marker. A partial round must
    # still be a prefix of the next round for this committed history.
    marker = f"review, round {verifier.next_round(base)}, ".encode()
    rest = lines[0][header.end():]
    if not rest.startswith(marker) and not (len(lines) == 1 and marker.startswith(rest)):
        raise ValueError(conflict)
    details = lines[1:]
    if details and details[-1].startswith(b"- ") and b"- Accepted ".startswith(details[-1]):
        details.pop()
    if any(line and not line.startswith((b"  - ", b"- Accepted ")) for line in details):
        raise ValueError(conflict)
    backup = evidence.directory / (prefix + hashlib.sha256(saved).hexdigest())
    offer = dict(path=str(path), diff=diff, backup=str(backup), heads=heads.copy())
    if not callable(recover) or recover(offer) is not True:
        raise ValueError(f"{path}: retry /anchor review {feature} for recovery or preserve manually\n{diff}")
    evidence.validate()
    if not backup.exists():
        atomic_save(backup, saved)
    if backup.is_symlink() or backup.read_bytes() != saved:
        raise ValueError("private recovery copy changed, inspect " + str(backup))
    checked_heads(pair, heads, name)
    if path.resolve(strict=True) != path:
        raise ValueError(conflict)
    atomic_save(path, base.encode(), saved)
    return True


def review_map(home, project, revision):
    """Only the private host can attest which groups the full runner covers."""
    from pr_candidate import git
    path = home / "review-checks.json"
    if path.is_symlink() or not path.is_file() or path.stat().st_uid != os.getuid() or path.stat().st_mode & 0o022:
        raise ValueError("no trusted check map")
    profile = json.loads(path.read_text())
    commands, always, affected = profile["commands"], profile["always"], profile["affected"]
    if not isinstance(commands, dict) or not commands or not isinstance(affected, dict):
        raise ValueError("invalid check map")
    for name, argv in commands.items():
        if (not re.fullmatch(r"[a-z][a-z0-9_-]*", name) or not isinstance(argv, list) or not argv
                or not all(isinstance(arg, str) and arg and "\0" not in arg for arg in argv)):
            raise ValueError("invalid command")
    for names in (always, *affected.values()):
        if not isinstance(names, list) or not names or not set(names) <= commands.keys():
            raise ValueError("unknown or empty check group")
    # Selection preserves command order, independent of the order in always.
    first = next(iter(commands))
    if first not in always or commands[first] != ["scripts/check-starter.sh", "--portable"]:
        raise ValueError("require mandatory portable validation first")
    for key in affected:
        if (not key.startswith(("project/", "team/")) or not key.split("/", 1)[1].strip("/")
                or any(part in ("", ".", "..") for part in key.rstrip("/").split("/"))):
            raise ValueError("invalid input path")
    runner = "scripts/run-checks.sh"
    if (not git(project, "ls-tree", revision, "--", runner).startswith(b"100755 blob ")
            or hashlib.sha256(git(project, "show", revision + ":" + runner)).hexdigest() != profile["runner_sha256"]):
        raise ValueError("runner differs from the approved map")
    return profile


def changed_inputs(repo, before, after):
    """Include deleted, renamed, reverted and merged inputs, even across a clean endpoint."""
    from pr_candidate import git
    if before == after:
        return
    git(repo, "merge-base", "--is-ancestor", before, after)
    history = git(repo, "rev-list", "--parents", before + ".." + after).decode().splitlines()
    if not history:
        raise ValueError("missing history")
    for row in history:
        commit, *parents = row.split()
        if not parents:
            raise ValueError("unrelated history")
        for parent in parents:
            paths = git(repo, "diff", "--no-ext-diff", "--no-renames", "--ignore-submodules=none",
                        "--name-only", "-z", parent, commit, "--")
            if paths and not paths.endswith(b"\0"):
                raise ValueError("incomplete input path list")
            for path in paths.split(b"\0")[:-1]:
                name = path.decode("utf-8")
                if not name or not name.isprintable():
                    raise ValueError("unsupported input path")
                yield name


def review_context(evidence, revision, pin):
    home, project, _ = evidence.args
    profile = review_map(home, project, revision)
    path = home / "runtimes.json"
    if path.is_symlink() or not path.is_file():
        raise ValueError("no private worker profile")
    runtimes = json.loads(path.read_text())
    if (not isinstance(runtimes, list) or len(runtimes) != 1
            or not re.fullmatch(r"sha256:[a-f0-9]{64}", runtimes[0]["image"])):
        raise ValueError("require a single approved image for reuse")
    # Include command order: a reordering can change the outcome.
    from pr_candidate import INDEPENDENT_EVIDENCE_PROTOCOL, required_checks
    required_checks(project, evidence.args[2])
    context = digest([evidence.binding, pin, INDEPENDENT_EVIDENCE_PROTOCOL, runtimes, profile, list(profile["commands"]),
                      os.environ.get("ANCHOR_WORKFLOW_BASE"),
                      os.environ.get("ANCHOR_UPGRADE_PREVIEW"), os.environ.get("ANCHOR_TEST_APPROVAL"),
                      os.environ.get("ANCHOR_REQUIRED_CHECKS")])
    return profile, runtimes[0], context


def review_checks(evidence, feature, base, heads, pin, force_full, *, sources=None, coverage_base=None):
    """Reuse checks only when the entire chain still proves coverage."""
    prior = {}
    proof, selection = select_checks(evidence, feature, base, heads, pin, force_full, prior)
    if selection is None:
        return proof, None
    if check_proof(evidence, feature, heads[0], pin, prior, coverage_base) != proof["context"]:
        return dict(ran=["scripts/run-checks.sh"], reused=[], context=proof["context"],
                    protocol=INDEPENDENT_EVIDENCE_PROTOCOL,
                    reason="incomplete check proof"), None
    if sources is not None:
        sources.update(prior)
    return proof, selection


def select_checks(evidence, feature, base, heads, pin, force_full, sources):
    """Calculate one selection so replay can walk back one round at a time."""
    import pr_candidate as verifier
    home, project, team = evidence.args
    result = dict(ran=["scripts/run-checks.sh"], reused=[], protocol=INDEPENDENT_EVIDENCE_PROTOCOL,
                  reason="no approved map or runtime")
    try:
        profile, runtime, result["context"] = review_context(evidence, heads[0], pin)
        commands = profile["commands"]
        number = verifier.next_round(base)
        if force_full or number == 1:
            result["reason"] = "recovery" if force_full else "first review"
            return result, None

        result["reason"] = "missing or changed review evidence"
        prior = LocalEvidence(*evidence.args)
        verifier.final_review(project, team, feature, base, prior, sources_only=True)
        key = next(iter(prior.sources))
        record = prior.original(key)
        if (digest(record) != prior.sources[key] or record["round"] != number - 1
                or record.get("verification", {}).get("context") != result["context"]):
            return result, None
        previous = record["heads"]
        old_lines = verifier.split_reviews(record["base"])[1]
        lines = verifier.split_reviews(base)[1]
        if lines[:len(old_lines)] != old_lines:
            return result, None
        verifier.check_history(project, feature + "/tasks.md", previous[0], heads[0], old_lines, lines)
        result["reason"] = "unknown input or changed control"
        selected = set(profile["always"])
        roots = [(project, "project", previous[0], heads[0])]
        if project != team:
            roots.append((team, "team", previous[1], heads[1]))
        for repo, role, before, after in roots:
            for path in changed_inputs(repo, before, after):
                if (path in CONTROLS or path == "scripts/run-checks.sh"
                        or path.startswith((".anchor/", ".githooks/", ".github/", ".claude/settings"))):
                    return result, None
                name = role + "/" + path
                matches = [names for key, names in profile["affected"].items()
                           if name == key or (key.endswith("/") and name.startswith(key))]
                if not matches:
                    return result, None
                for names in matches:
                    selected.update(names)
        if selected == commands.keys():
            result["reason"] = "all groups affected"
            return result, None
        ran = [name for name in commands if name in selected]
        reused = [name for name in commands if name not in selected]
        sources.update(prior.sources)
        result.update(ran=ran, reused=reused, source=previous, reason="verified follow-up")
        return result, dict(heads=heads, runtime=runtime, commands=[commands[name] for name in ran])
    except (OSError, ValueError, KeyError, TypeError, AttributeError, IndexError, StopIteration,
            subprocess.CalledProcessError):
        # Only planning errors can widen the run. Never retry a failed selected check as a pass.
        return result, None


def local_review(home, project, team, feature, *, default_branch, preflight, dispatch, recover=None,
                 merge_base=None):
    """Only the independent host supplies the preflight and fresh reviewer adapters."""
    import pr_candidate as verifier
    args = home, project, team
    evidence = LocalEvidence(*args)
    pair = tuple(map(Path, roots(*args)))
    with verified_session(args, default_branch) as (active, env):
        session = Path(env["ANCHOR_SESSION"])
        workflow = session / "workflow"
        invoke(active, env, *pair, "pinned", "--source", active.source, "--pin", active.pin,
               "prepare", workflow)
        heads, contents = committed_inputs(*pair, feature)
        base = contents["tasks"]
        pending = []
        damaged = False
        for path in evidence.directory.iterdir():
            if re.fullmatch("[0-9a-f]{64}", path.name):
                try:
                    saved = evidence.original(path.name)
                except ValueError:
                    # Legacy damage cannot be attributed by guessing at the entry text.
                    damaged = True
                    continue
                if saved["feature"] == feature and saved["heads"] == heads and saved["base"] == base:
                    pending.append(path.name)
        if len(pending) > 1:
            raise ValueError("conflicting originals, inspect saved responses")
        if pending:
            checked_heads(pair, heads, feature + "/tasks.md")
            return save_response(evidence, pending[0], heads)
        if not callable(dispatch) or not callable(preflight):
            raise ValueError("restore the independent reviewer and preflight before retrying")
        full = recover_pending(evidence, pair, heads, feature, base, recover)
        ref = evidence.capture_ref(feature, heads, base, verifier.next_round(base))
        full = full or damaged or read_reference(ref) is not None
        checked_heads(pair, heads)
        info = dict(feature=feature, mode="local", pin=active.pin, heads=heads.copy(),
                    workflow=str(workflow), round=verifier.next_round(base))
        ready = preflight(dict(info, heads=heads.copy()))
        if isinstance(ready, dict) and ready.get("merged") is True:
            return ready
        if ready != heads:
            raise ValueError("merge or readiness check missing or changed, retry on current commits")
        checked_heads(pair, heads)
        sources = {}
        trusted = merge_base() if merge_base else None
        verification, selection = review_checks(evidence, feature, base, heads, active.pin, full,
                                                sources=sources, coverage_base=trusted)
        if trusted:
            verification["coverage_base"] = trusted
        notices = []
        checks = run_checks(*args, "review", default_branch=default_branch, selection=selection,
                            base=trusted, notices=notices)
        if checks != dict(project_commit=heads[0], code_commit=heads[1]):
            raise ValueError("isolated review inputs changed")
        if trusted:
            (session / "base").write_text(trusted)
        data = json.loads(invoke(active, env, *pair, "snapshot", session / "copies" / "candidate"))
        copies = Path(data["project"]), Path(data["code"])
        checked_heads(copies, heads)
        scope = "full"
        header = re.split(r"(?m)^##+[ \t]", contents["spec"], maxsplit=1)[0]
        if not full and header.splitlines().count("Brief path: Accelerated") == 1:
            try:
                verifier.final_review(*copies, feature, base, evidence, sources_only=True)
                scope = "focused eligible"
            except ValueError:
                pass
        def check_context():
            if "context" not in verification:
                return
            try:
                _, _, current = review_context(evidence, heads[0], active.pin)
            except (OSError, ValueError, KeyError, TypeError, subprocess.CalledProcessError) as error:
                raise ValueError("check map or runtime changed, repeat verification") from error
            if any(digest(evidence.original(key)) != value for key, value in sources.items()):
                raise ValueError("check evidence changed, repeat verification")
            if current != verification["context"]:
                raise ValueError("check map or runtime changed, repeat verification")

        check_context()
        run_id = secrets.token_hex(24)
        reply = dispatch(dict(info, run_id=run_id, scope=scope, checks=heads.copy(),
                              verification=json.loads(json.dumps(verification)), workflow_evidence=notices,
                              skill=str(workflow / ".claude/skills/spec-review/SKILL.md"),
                              project=data["project"], code=data["code"]))
        if not isinstance(reply, dict) or reply.get("run_id") != run_id:
            raise ValueError("missing or stale independent response")
        entry, response = reply.get("entry"), reply.get("response")
        if not isinstance(entry, str) or not isinstance(response, str) or not entry.strip():
            raise ValueError("missing review entry or response")
        if scope == "full" and ", local full review," not in entry.splitlines()[0]:
            raise ValueError("require a fresh full review")
        checked_heads(copies, heads)
        checked_heads(pair, heads)
        _, _, tail = verifier.split_reviews(base)
        position = len(base) - len(tail)
        proposed = base[:position] + "\n" + entry + "\n" + base[position:]
        verifier.final_review(*copies, feature, proposed, evidence, pending=entry)
        if installation(*args) != active:
            raise ValueError("installed controls changed during review")
        checked_heads(pair, heads)
        check_context()
        key = evidence.capture(feature, heads, base, response, entry, recover=recover,
                               verification=verification)
        checked_heads(pair, heads)
        return save_response(evidence, key, heads)


def save_response(evidence, key, heads):
    record = evidence.original(key)
    number, path = evidence.save(key, heads)
    return dict(mode="local", round=number, path=str(path), heads=heads,
                response=record["response"], key=key, verification=record.get("verification"))


def local_coverage(pair, feature, evidence):
    import pr_candidate as verifier
    heads, contents = committed_inputs(*pair, feature)
    checked_heads(pair, heads)
    reviewed, companion, additions = verifier.final_review(*pair, feature, contents["tasks"], evidence)
    if companion:
        verifier.check_delta(pair[1], reviewed, target=heads[1])
    verifier.check_delta(pair[0], companion or reviewed, feature, additions, target=heads[0])
    return heads


def check_proof(evidence, feature, revision, pin, sources, coverage_base=None):
    """Replay targeted selections back to a full run. Only check proof is optional."""
    import pr_candidate as verifier
    _, project, _ = evidence.args
    try:
        _, _, context = review_context(evidence, revision, pin)
        # final_review checks the latest original first, even for focused reviews.
        key = next(iter(sources))
        chain = sources.copy()
        while True:
            record = evidence.original(key)
            proof = record["verification"].copy()
            if type(proof.get("protocol")) is not int or proof["protocol"] != INDEPENDENT_EVIDENCE_PROTOCOL:
                return None
            if proof.pop("coverage_base", None) != coverage_base:
                return None
            heads = record["heads"]
            header = verifier.FINAL.fullmatch(record["entry"].splitlines()[0])
            if (not header or digest(record) != chain[key] or record["feature"] != feature
                    or heads != [header[4] or header[3], header[3]]
                    or record["round"] != int(header["round"]) or proof["context"] != context
                    or record["round"] != verifier.next_round(record["base"])
                    or record["base"].encode() != verifier.git(project, "show", f"{heads[0]}:{feature}/tasks.md")):
                return None
            if (proof["ran"] == ["scripts/run-checks.sh"] and proof["reused"] == []
                    and "source" not in proof and isinstance(proof["reason"], str) and proof["reason"]):
                sources.update(chain)
                return context

            # A full reviewer can still have reused checks from an older review.
            prior = {}
            expected, selection = select_checks(evidence, feature, record["base"], heads, pin, False, prior)
            if selection is None or proof != expected:
                return None
            if any(chain.get(name, value) != value for name, value in prior.items()):
                return None
            key = next(iter(prior))
            chain.update(prior)
    except (OSError, ValueError, KeyError, TypeError, AttributeError, IndexError, StopIteration,
            subprocess.CalledProcessError):
        return None


def verify_local(home, project, team, feature, *, default_branch, base=None):
    """Return the checked commits. No write or publication is authorized here."""
    args = home, project, team
    evidence = LocalEvidence(*args)
    pair = tuple(map(Path, roots(*args)))
    with verified_session(args, default_branch) as (active, _):
        try:
            heads = local_coverage(pair, feature, evidence)
            # Callers without a merge check keep the earlier call.
            checked = run_checks(*args, "verify", default_branch=default_branch,
                                 **(dict(base=base) if base else {}))
            if checked != dict(project_commit=heads[0], code_commit=heads[1]):
                raise ValueError("worker checked different revisions")
            if active != installation(*args) or local_coverage(pair, feature, evidence) != heads:
                raise ValueError("controls or inputs changed, repeat verification")
            checked_heads(pair, heads)
            return checked
        except subprocess.CalledProcessError as error:
            raise ValueError("cannot establish reviewed ancestry, request a fresh full review") from error


def first_review_record(lines, start):
    """Skip one complete published introduction immediately after the Reviews heading."""
    # A project can edit its template, so only the trusted release defines public text.
    introductions = (
        [
            "Keep each dated result, its finding details and user decisions together.",
            "Link a fix task to the round, revision, finding ID and affected criteria.",
            "Find the resolution and proof in the commit that marks the task done.",
        ],
        ["The review action appends its result here. Keep earlier review lines intact."],
        ["One line per `/anchor review`, copied from its report."],
        ["One line per `/spec-review`, copied from its report."],
    )
    for intro in introductions:
        if lines[start:start + len(intro)] == intro:
            return start + len(intro)
    return start


def review_text(text):
    """Compare the visible label of a link and equivalent Unicode spellings."""
    import html
    import unicodedata
    text = unicodedata.normalize("NFKC", html.unescape(text))
    text = re.sub(r"\[([^\]\n]+)\](?:\([^)\n]*\)|\[[^\]\n]*\])", r"\1", text)
    text = re.sub(r"</?[a-zA-Z][^>\n]*>", "", text)
    return re.sub(r"(\*{1,2}|~~|`+)([^\n]+?)\1", r"\2", text)


def review_fields(line):
    """Extract private fields before splitting them into individual statements."""
    from pr_candidate import FINDING, RESOLUTION
    body = line.removeprefix("- ").strip()
    for grammar in (FINDING, RESOLUTION):
        match = grammar.fullmatch("  - " + body)
        if match:
            yield review_description(match.groups()[-1])
            return
    prefix = re.match(rf"(?:Accepted {HASH} round \d+ I\d+|I\d+\s+accepted\b[^:]*):\s*", body, re.I)
    if prefix:
        # Both decision formats can hold a reason alone or an observation and reason.
        content = body[prefix.end():]
        yield content
        yield from re.split(r"(?<![^\W_])Reason[\s_*~`]*:\s*", content, flags=re.I)


def review_description(text):
    return re.sub(r"^(?:Severity P[0-4]|Unconfirmed)\.\s+", "", text, flags=re.I)


def review_statements(field):
    """Split prose at sentence ends, keeping punctuation inside names and numbers."""
    import unicodedata
    start = 0
    for index, char in enumerate(field):
        if not unicodedata.category(char).startswith("P"):
            continue
        name = unicodedata.name(char, "")
        if char not in ".!?;" and not any(term in name for term in (
                "FULL STOP", "QUESTION MARK", "EXCLAMATION MARK", "DANDA", "END OF SENTENCE")):
            continue
        stop = index + 1
        while stop < len(field) and (unicodedata.category(field[stop]) in ("Pe", "Pf")
                                     or field[stop] in "\"'*_~`"):
            stop += 1
        if char in ".;" and stop < len(field) and not field[stop].isspace():
            continue
        yield field[start:stop]
        start = stop
    yield field[start:]


def copies_private_record(project, revision, public, numbers, paths, added):
    """Check committed planning and review records independently of feature labels."""
    import pr_candidate as verifier

    def words(text):
        # Treat underscores like other Markdown delimiters on both sides.
        return " " + " ".join(re.findall(r"[^\W_]+", text.casefold())) + " "

    draft = words(public)
    visible = words(review_text(public))

    def copied(text, *, structured=False, review=False):
        phrase = words(text)
        tokens = phrase.split()
        if review:
            rendered = words(review_text(text))
            return (bool(tokens) and phrase in draft) or (bool(rendered.strip()) and rendered in visible)
        return len(tokens) > 1 and (structured or not numbers.isdisjoint(tokens)) and phrase in draft

    records = [revision + ":" + path for path in sorted(paths)
               if path in ("docs/handoff.md", "docs/lessons-learned.md", "docs/next-features.md")
               or re.fullmatch(r"docs/decisions/[0-9]+-[a-z0-9-]+\.md", path)
               or re.fullmatch(r"specs/[0-9]{3}-[a-z0-9-]+/(spec|plan|tasks)\.md", path)]
    label = re.compile(r"^(?:#+\s*T\d+|(?:-\s*)?(?:Resolved\s+)?"
                       r"(?P<finding>[IPDN]\d+)\s*\[[^]]+\])\s*:\s*", re.I)
    metadata = re.compile(r"^(?:#\s+\d{4}\b|-\s+(?:Scope:|Previous:|Evidence\b|Accepted\b|"
                          r"\d{4}-\d\d-\d\d,))", re.I)

    def sources():
        # Only the verified bookkeeping delta can supplement committed records.
        if added:
            yield "pending", "\n".join(added)
        # A batch of blobs has no file boundaries. End each task section at EOF.
        other = []
        for record in records:
            if record.endswith("/tasks.md"):
                yield "tasks", os.fsdecode(verifier.git(project, "cat-file", "blob", record))
            else:
                other.append(record)
        for start in range(0, len(other), 64):
            yield "other", os.fsdecode(verifier.git(project, "show", "--no-textconv", *other[start:start + 64]))

    for kind, data in sources():
        lines = data.splitlines()
        review_start = 0 if kind == "pending" else None
        for index, line in enumerate(lines):
            if kind == "tasks" and re.match(r"^##(?:[ \t]|$)", line):
                if line.rstrip() == "## Reviews":
                    review_start = first_review_record(lines, index + 1)
                    continue
                review_start = None
            line = line.strip()
            match = label.match(line)
            if match and copied(line[match.end():], structured=True):
                return True
            in_reviews = review_start is not None and index >= review_start
            if copied(line, review=in_reviews, structured=bool(match or metadata.match(line))):
                return True
            if match and match["finding"]:
                # Preserve the old check for labels outside Reviews and older spellings.
                detail = line[match.end():]
                description = review_description(detail)
                if description != detail and copied(description, review=True):
                    return True
            if in_reviews:
                fields = set(review_fields(line))
                fields.update(review_fields(review_text(line)))
                if match and match["finding"]:
                    fields.add(description)
                for field in fields:
                    if copied(field, review=True):
                        return True
                    for form in {field, review_text(field)}:
                        if any(copied(part, review=True) for part in review_statements(form)):
                            return True
        if numbers and any(copied(text) for paragraph in re.split(r"\n\s*\n", data)
                           for text in review_statements(paragraph)):
            return True

    if not numbers:
        return False
    subjects = verifier.git(project, "log", "-z", "--format=%s", "--extended-regexp",
                            "--grep=" + "|".join(sorted(numbers)), revision, "--")
    return any(copied(subject) for subject in os.fsdecode(subjects).split("\0"))


def mentions_private_revision(project, team, heads, public):
    """Distinguish companion-only commits from public and shared history."""
    import pr_candidate as verifier

    refs = set(re.findall(r"(?<![0-9a-f])[0-9a-f]{7,64}(?![0-9a-f])", public))
    if not refs:
        return False
    private = set(verifier.git(project, "rev-list", heads[0]).decode().splitlines())
    private.difference_update(verifier.git(team, "rev-list", heads[1]).decode().splitlines())
    prefixes = {ref[:7] for ref in refs}
    return any(sha[:7] in prefixes and sha.startswith(tuple(refs)) for sha in private)


def mentions_companion_feature(project, team, heads, public, added=()):
    """Match private paths and records against the exact reviewed trees."""
    import pr_candidate as verifier

    def files(repo, revision):
        data = verifier.git(repo, "ls-tree", "-r", "-z", "--name-only", revision)
        return set(os.fsdecode(data).split("\0")) - {""}

    paths = files(project, heads[0])
    team_paths = {path.casefold() for path in files(team, heads[1])}
    # Strip Markdown delimiters at path boundaries, keeping internal underscores.
    raw = public.replace("\\", "/")
    unwrapped = re.sub(r"(?<!\w)_+|_+(?!\w)", "", raw)
    for path in {path.casefold() for path in paths} - team_paths:
        if path in raw:
            pattern = re.compile(r"(?<![\w.-])" + re.escape(path) + r"(?![\w/-]|\.\w)")
            if pattern.search(raw) or pattern.search(unwrapped):
                return True
    public = re.sub(r"[*_`~]+", " ", public)
    # Recognize labeled references even for removed features. Markdown, line
    # breaks and punctuation can separate the parts of a single reference.
    if re.search(r"\b(?:specs?|features?)[\W_]+[0-9]{3}\b", public):
        return True
    # Resolve explicit public references before interpreting ambiguous
    # labels such as an issue's priority as private finding identifiers.
    public = re.sub(r"(?:#|\b(?:issues?|http)\s+)[0-9]{3}\b(?!-[a-z])", " public-number ", public)
    if re.search(r"(?<!\d)[0-9]{3}[\W_]+(?:ac|[tipdn])[0-9]+\b", public):
        return True
    candidates = set(re.findall(r"(?<!\d)[0-9]{3}(?!\d)", public))
    folders = {path.split("/")[1] for path in paths
               if re.match(r"specs/[0-9]{3}-[a-z0-9-]+/", path) and path[6:9] in candidates}
    numbers = {name[:3] for name in folders}
    # Unlabeled ranges and lists need a known feature. Leave public ranges,
    # issue links, HTTP codes and counts alone.
    groups = re.findall(r"(?<!\w)([0-9]{3})\s*"
                        r"(?:[-–—/,]|\b(?:and|or|to|through)\b)\s*([0-9]{3})\b", public)
    if any(first in numbers or last in numbers for first, last in groups):
        return True
    headings = set(re.findall(r"(?<!\w)(\d{3}):(?=[ \t]+\S)", public))
    if any(name in public or name[:3] in headings for name in folders):
        return True

    if any(re.search(rf"\b{number}[\W_]+(?:later|review|round|plan|tasks?|spec)\b", public)
           for number in numbers):
        return True
    return copies_private_record(project, heads[0], raw, numbers, paths, added)


def check_draft(home, project, team, feature, heads, contents, added, title, body):
    if project != team:
        public = (title + "\n" + body).casefold()
        # Preserve raw paths, but treat Markdown emphasis and code delimiters
        # as separators around identifiers, including trailing underscores.
        plain = re.sub(r"[*_`~]+", " ", public)
        history = re.findall(r", companion ([a-f0-9]{40,64})", contents["tasks"])
        private = [project.name + "/", feature.split("/")[1], str(home), str(project), "../",
                   heads[0][:7], *(value[:7] for value in history)]
        if (any(value.casefold() in public for value in private)
                or mentions_companion_feature(project, team, heads, public, added)
                or mentions_private_revision(project, team, heads, plain)
                or re.search(r",\s*companion\s+[a-f0-9]{7,}|, local (full|focused) review,", plain)):
            raise ValueError("remove private companion references")


def publish_local(home, project, team, feature, *, default_branch, title, body, approve, lookup, submit,
                  existing=None, base=None):
    """The installed host owns all three callbacks. Only the public fields reach the service."""
    import difflib
    import pr_candidate as verifier
    args = home, project, team
    evidence = LocalEvidence(*args)
    project, team = pair = tuple(map(Path, roots(*args)))
    relative = feature + "/tasks.md"
    path = project / relative
    if not title.strip() or not body.strip():
        raise ValueError("supply the proposed title and body")

    def read(repo, *cmd):
        return verifier.git(repo, *cmd).decode().strip()

    def branches():
        from anchor_git import protected_branch
        names = []
        for repo in pair:
            ref = read(repo, "symbolic-ref", "HEAD")
            if (not ref.startswith("refs/heads/") or
                    (repo == team and protected_branch(ref[11:], default_branch))):
                raise ValueError("require a non-default feature branch")
            names.append(ref[11:])
        return names

    with verified_session(args, default_branch) as (active, _):
        heads, contents = committed_inputs(*pair, feature)
        checked_heads(pair, heads, relative)
        names = branches()
        url = read(team, "anchor-destination")
        route = dict(destination=url, base=default_branch, head=names[1])
        if path.resolve(strict=True) != path or not path.is_file():
            raise ValueError("restore the original tasks file")
        data = path.read_bytes()
        original = contents["tasks"]
        pending = data != original.encode()
        added = []
        if pending:
            code, companion, added = verifier.final_review(*pair, feature, data.decode(), evidence)
            _, _, tail = verifier.split_reviews(original)
            offset = len(original) - len(tail) + bool(tail)
            start = "" if original[:offset].endswith("\n") else "\n"
            expected = original[:offset] + start + "\n".join(added) + "\n\n" + original[offset:]
            if [companion or code, code] != heads or expected.encode() != data:
                raise ValueError("bookkeeping differs from the reviewed inputs")
        else:
            local_coverage(pair, feature, evidence)
        check_draft(home, project, team, feature, heads, contents, added, title, body)
        count = verifier.open_findings(data.decode())
        heading = f"## Known issues and risks: {count} open from the review"
        if count and heading not in body.splitlines():
            raise ValueError(f'write the line "{heading}" in the pull request and list each open finding below it')
        kept = None
        diff = "".join(difflib.unified_diff(original.splitlines(True), data.decode().splitlines(True),
                                            relative, relative))
        def remote():
            return read(team, "anchor-remote", url, names[1])

        def current():
            found = lookup(route.copy())
            if found is None:
                return None
            if (not isinstance(found, dict) or found.get("route") != route
                    or type(found.get("number")) is not int or found["number"] < 1
                    or not all(isinstance(found.get(k), str) for k in ("title", "body", "revision"))):
                raise ValueError("conflicting PR, check the host and retry")
            return dict(found, route=route.copy())

        def matches_text(found):
            return found["title"] == title and found["body"] == body

        publication = dict(branches=names, policy=evidence.binding, sources=evidence.sources.copy())
        # A saved report may still authorize review when its check proof
        # predates the merge base binding. Run full checks in that case.
        context = None
        if base is not None:
            trusted_base(dict(base_sha=base))
            context = check_proof(evidence, feature, heads[0], active.pin, publication["sources"], base)
        remote_ref = "refs/heads/" + names[1]
        baseline = remote()
        prior = current()
        if existing is not None:
            if prior is None or prior != existing or prior["revision"] != baseline:
                raise ValueError("PR changed, refresh the draft before requesting approval")
        elif prior is not None and not matches_text(prior):
            raise ValueError("conflicting PR or human edit, preserve it and request fresh approval")
        scope = dict(mode="local", route=route, branches=names, heads=heads, title=title,
                     body=body, bookkeeping=diff, existing=prior, remote_ref=remote_ref,
                     remote_head=baseline, pin=active.pin)
        if approve(json.loads(json.dumps(scope))) is not True:
            raise ValueError("publication declined, explicit approval required")

        def recheck(expected, remote_revision):
            if (installation(*args) != active or branches() != names
                    or read(team, "anchor-destination") != url
                    or path.resolve(strict=True) != path or path.read_bytes() != data
                    or remote() != remote_revision):
                raise ValueError("publication scope changed, request fresh approval")
            evidence.validate()
            if any(digest(evidence.original(key)) != value for key, value in publication["sources"].items()):
                raise ValueError("original evidence changed, request fresh approval")
            checked_heads(pair, expected, relative if pending else None)
            if context is not None:
                try:
                    _, _, current_context = review_context(evidence, expected[0], active.pin)
                except (OSError, ValueError, KeyError, TypeError, AttributeError, subprocess.CalledProcessError) as error:
                    raise ValueError("check map or runtime changed, request fresh approval") from error
                if current_context != context:
                    raise ValueError("check map or runtime changed, request fresh approval")

        def write(repo, branch, argv, **extra):
            grant = dict(repository=str(repo), argv=argv, heads=heads, branch=branch,
                         tree=read(repo, "rev-parse", "HEAD^{tree}"), **extra)
            with verified_session(args, default_branch, approval=grant, publication=publication) as (installed, env):
                if installed != active:
                    raise ValueError("installation changed, request fresh approval")
                recheck(heads, baseline)
                if argv[0] == "commit":
                    return read(repo, "anchor-bookkeeping")
                # Only the controller can query the host. Closing the pipe refuses the push.
                cmd = [installed.git_policy, "-C", repo, "anchor-push", *argv[1:]]
                with subprocess.Popen(cmd, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE) as push:
                    if push.stdout.readline() != b"check-pr\n":
                        raise ValueError("push check failed, request fresh approval")
                    try:
                        if current() != prior:
                            raise ValueError("PR changed, request fresh approval")
                    except (TimeoutError, subprocess.TimeoutExpired) as error:
                        raise ValueError("PR lookup timed out, request fresh approval") from error
                    recheck(heads, baseline)
                    push.communicate(b"push\n")
                    if push.returncode:
                        raise subprocess.CalledProcessError(push.returncode, cmd)

        recheck(heads, baseline)
        if current() != prior:
            raise ValueError("PR changed, request fresh approval")
        if pending:
            revision = write(project, names[0], ["commit", "-m", "Record local final review"],
                             path=relative, content=hashlib.sha256(data).hexdigest())
            heads = [revision, revision if project == team else heads[1]]
            pending = False
            kept = f", the review record is kept in commit {revision} on {names[0]}"
        if context is None:
            verified = verify_local(*args, feature, default_branch=default_branch, base=base)
            checked = [verified["project_commit"], verified["code_commit"]]
        else:
            checked = local_coverage(pair, feature, evidence)
        if checked != heads:
            raise ValueError("verified revisions changed, request fresh approval")
        revision = heads[1]
        if current() != prior:
            raise ValueError("PR changed, request fresh approval")
        recheck(heads, baseline)
        if baseline != revision:
            try:
                write(team, names[1], ["push", "origin", revision + ":" + remote_ref],
                      destination=url, remote_head=baseline)
            except subprocess.CalledProcessError as error:
                raise ValueError(f"push refused or unconfirmed{kept or ''}, "
                                 "inspect the branch and request fresh approval") from error
            except (TimeoutError, subprocess.TimeoutExpired):
                if remote() != revision:
                    raise ValueError("push unconfirmed, inspect the destination before retrying")
        found = current()
        recheck(heads, revision)
        if local_coverage(pair, feature, evidence) != heads:
            raise ValueError("coverage changed, repeat verification")
        if prior is not None:
            # The approved push may advance the PR head, but cannot change its text or identity.
            if found != dict(prior, revision=revision):
                raise ValueError("PR changed, inspect before retrying")
            if matches_text(found):
                return found
        elif found is not None:
            raise ValueError("PR appeared after approval, inspect before retrying")
        try:
            submit(route.copy(), found, title, body, revision)
        except TimeoutError:
            pass
        found = current()
        if (not found or (prior and found["number"] != prior["number"]) or not matches_text(found)
                or found["revision"] != revision or remote() != revision):
            raise ValueError("PR unconfirmed, inspect the remote before retrying /anchor pr")
        return found


def proof_path(home, tree):
    """Projects on this computer share a proof. Its name is the content that it covers."""
    return home.parent / ".proofs" / (tree + ".json")


def saved_proof(home, tree):
    """Return the saved proof for exactly this content, or None."""
    path = proof_path(home, tree)
    try:
        folder = path.parent.lstat()
        if (not stat.S_ISDIR(folder.st_mode) or folder.st_uid != os.getuid() or folder.st_mode & 0o077
                or not stat.S_ISREG(path.lstat().st_mode)):
            return None
        proof = json.loads(path.read_bytes())
    except (OSError, ValueError):
        return None
    valid = isinstance(proof, dict) and proof.get("version") == 1 and proof.get("tree") == tree and proof.get("groups")
    return proof if valid else None


def save_proof(home, proof):
    path = proof_path(home, proof["tree"])
    # A mode applies to the last folder only, so create each missing folder on its own.
    for folder in reversed([path.parent, *path.parent.parents]):
        folder.mkdir(mode=0o700, exist_ok=True)
    prior = path.read_bytes() if path.is_file() and not path.is_symlink() else None
    atomic_save(path, json.dumps(proof).encode(), prior)
    if saved_proof(home, proof["tree"]) != proof:
        raise ValueError(f"make {path.parent} private to your account and retry")
    return proof


def github_name(url):
    """Return OWNER/NAME in lowercase for each form of an address on github.com, or None."""
    found = re.fullmatch(r"(?:[a-z+]+://)?(?:[^/@]*@)?(?:www[.]|ssh[.])?github[.]com(?::[0-9]+/|[:/])"
                         r"([\w.-]+/[\w.-]+?)(?:[.]git)?/?", (url or "").lower())
    return found and found[1]


def controller_groups(source, pin):
    workflow = distribution_git(source, "show", pin + ":.github/workflows/starter-checks.yml").decode()
    groups = re.findall(r"^  (controller_[0-9]+):$", workflow, re.M)
    if not groups:
        raise ValueError("this revision has no controller test groups")
    return groups


def github_groups(source, pin, url=None):
    """Return the tested commit and its groups, or raise when GitHub does not prove this content."""
    import http.client
    import urllib.request

    def read(*args):
        return distribution_git(source, *args).decode().strip()

    groups = controller_groups(source, pin)
    name = github_name(url or read("remote", "get-url", "origin"))
    try:
        tested = read("rev-parse", "--verify", pin + "^2")
        same = read("rev-parse", tested + "^{tree}") == read("rev-parse", pin + "^{tree}")
    except ValueError:
        same = False
    if not name or not same:
        raise ValueError("no tested pull request has this content")
    request = f"https://api.github.com/repos/{name}/commits/{tested}/check-runs?per_page=100"
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            answer = json.load(response)
    except http.client.HTTPException as error:
        raise ValueError("GitHub sent an incomplete answer") from error
    runs = [run for run in answer["check_runs"] if run["name"] in groups]
    if (answer["total_count"] != len(answer["check_runs"]) or {run["name"] for run in runs} != set(groups)
            or any(run["conclusion"] != "success" or run["app"]["slug"] != "github-actions" for run in runs)):
        raise ValueError("a controller group has no pass on GitHub")
    return tested, groups


def local_groups(source, pin):
    """Run every controller group of the approved revision here, or raise when one fails."""
    groups = controller_groups(source, pin)
    with tempfile.TemporaryDirectory() as folder:
        copy = Path(folder) / "source"
        copy.mkdir()
        distribution_git(copy, "init", "-q")
        distribution_git(copy, "fetch", "-q", "--no-tags", source.resolve(strict=True), pin)
        distribution_git(copy, "checkout", "-q", "--detach", pin)
        runs = []
        try:
            for group in groups:
                log = Path(folder) / group
                with log.open("wb") as stream:
                    command = [sys.executable, "-B", ".github/controller_groups.py", group.rpartition("_")[2]]
                    # A group starts its own processes. One session per group lets a stop reach all of them.
                    runs.append((group, log, subprocess.Popen(
                        command, cwd=copy, stdin=subprocess.DEVNULL, stdout=stream, stderr=stream,
                        start_new_session=True)))
            failed = [(group, log) for group, log, run in runs if run.wait()]
        finally:
            for _, _, run in runs:
                if run.poll() is None:
                    # A group that ends at this moment must not protect the others from the stop.
                    with suppress(OSError):
                        os.killpg(run.pid, signal.SIGKILL)
                    run.wait()
        if failed:
            raise ValueError("\n".join(f"{group} failed:\n{log.read_text(errors='replace')[-2000:]}"
                                       for group, log in failed))
    return groups


def approved_tree(source, pin):
    """Return the content of the approved revision. A branch can move between two reads, a full hash cannot."""
    if not re.fullmatch(HASH, pin):
        raise ValueError("expected the full hash of the approved commit")
    return distribution_git(source, "rev-parse", "--verify", pin + "^{tree}").decode().strip()


def prove(home, source, pin, *, run=False):
    """Find a pass of every controller group for the content of the approved revision."""
    tree = approved_tree(source, pin)
    proof = saved_proof(home, tree)
    if proof:
        return proof
    if run:
        groups = local_groups(source, pin)
        return save_proof(home, dict(version=1, tree=tree, tested=pin, groups=groups, source="local"))
    try:
        tested, groups = github_groups(source, pin)
    except (OSError, ValueError, KeyError, TypeError) as error:
        raise ValueError(f"no proof on GitHub for {pin}: {error}. "
                         "Retry, or run the tests here with prove --run") from error
    return save_proof(home, dict(version=1, tree=tree, tested=tested, groups=groups, source="github"))


def require_proof(home, source, pin):
    """Stop an installation when no saved proof covers the content of the approved revision."""
    tree = approved_tree(source, pin)
    if not saved_proof(home, tree):
        raise ValueError(f"no proof that the controller tests passed for {pin}. Use prove, then retry")


def configure(home, project, team, source, pin, *, operation, runtimes, mode=None, github=None,
              replace_image=False):
    """Run only from the approved distribution. The application supplies its runtime profile."""
    args = home, project, team
    pair = roots(*args)
    if operation == "upgrade":
        existing = policy(*args)
        if mode is not None and mode != existing:
            raise ValueError("upgrade cannot change the registered review mode")
        mode = existing
    elif operation in ("setup", "adopt", "migrate"):
        if operation == "migrate" and mode is None:
            raise ValueError("confirm the previous review policy before migration")
        if operation != "migrate" and (operation == "setup") != (pair[0] == pair[1]):
            raise ValueError("use setup for one root or adopt for a companion")
        mode = mode or "local"
    else:
        raise ValueError("unknown installation action")

    records = {}
    if mode == "local":
        from anchor_worker import cpu_option
        if not isinstance(runtimes, list) or not runtimes:
            raise ValueError("restore the approved worker profile and retry")
        for runtime in runtimes:
            cpu_option(runtime)
            if (not re.fullmatch("sha256:[a-f0-9]{64}", runtime["image"])
                    or any(not Path(runtime[name]).is_absolute() or any(
                        within(Path(runtime[name]), Path(root)) for root in pair)
                           for name in ("docker", "socket"))):
                raise ValueError("require independent Docker, socket and approved image ID")
        records["runtimes.json"] = runtimes
        if github:
            cli = Path(github["gh"]).resolve(strict=True)
            if (not cli.is_file() or not os.access(cli, os.X_OK)
                    or any(within(cli, Path(root)) for root in pair)
                    or not re.fullmatch(r"https://github[.]com/[\w.-]+/[\w.-]+", github["destination"])):
                raise ValueError("require independent GitHub CLI and exact HTTPS repository")
            records["github.json"] = dict(destination=github["destination"], gh=str(cli))
    if operation != "upgrade":
        register(*args, mode=mode)
    replaced = None
    for name, values in records.items():
        path = home / name
        if path.is_symlink():
            raise ValueError("restore private installation files")
        prior = path.read_bytes() if path.exists() else None
        if prior is not None and json.loads(prior) != values:
            saved = json.loads(prior)
            # Only the image may differ, so the setup, readiness and CPU choices stay.
            if (not replace_image or operation != "upgrade" or name != "runtimes.json" or len(saved) != 1
                    or len(values) != 1 or dict(saved[0], image=values[0]["image"]) != values[0]):
                raise ValueError("keep the approved runtime and destination during upgrade")
            backup = path.with_name("runtimes.previous.json")
            if backup.is_symlink():
                raise ValueError("restore private installation files")
            replaced = path, backup, prior, json.dumps(values).encode()
        if prior is None:
            atomic_save(path, json.dumps(values).encode())
    install(*args, source, pin)
    if replaced:
        # A failed installation keeps the old image. The same request finishes a stopped save.
        path, backup, prior, data = replaced
        atomic_save(backup, prior, backup.read_bytes() if backup.exists() else None)
        atomic_save(path, data, prior)
    return status(*args)


def status(home, project, team):
    active = installation(home, project, team)
    mode = policy(home, project, team)
    return dict(mode=mode, pin=active.pin, controller=str(active.worker.with_name("anchor_local.py")),
                next="/anchor review <spec folder>" if mode == "local" else "Use authenticated /anchor review")


def exchange(event, **details):
    """One request and response per line on the trusted application's private pipe."""
    nonce = secrets.token_hex(16)
    print(json.dumps(dict(event=event, nonce=nonce, details=details)), flush=True)
    message = json.loads(sys.stdin.readline())
    if message.get("nonce") != nonce:
        raise ValueError("stale application response, restart the command")
    return message["result"]


def merge_status(args, default_branch, feature, *, for_pr=False, expected=None, check_only=False):
    """A merge ends this attempt. Only a fresh review may cover the new revision."""
    import pr_candidate as verifier
    _, project, team = args
    standalone = project.samefile(team)
    with verified_session(args, default_branch) as (active, env):
        head = verifier.head(team)
        if expected is not None and expected != head:
            raise ValueError("review revision changed before merge check")

        def invoke_merge(session, action, *options):
            process = subprocess.run(
                [sys.executable, "-IS", active.worker.with_name("merge_check.py"),
                 action, "--registered-roots", project, team, "--git-policy", active.git_policy,
                 "--expected-head", head, *options], cwd=team, env=session, capture_output=True, text=True)
            if process.returncode:
                raise ValueError(process.stderr.strip() or "merge check failed")
            return json.loads(process.stdout)

        options = ["--base", default_branch]
        if standalone:
            options.append("--current-work")
        result = invoke_merge(env, "check", *options)
        if check_only or result["status"] == "clean":
            return result
        if not standalone or result["status"] != "current-work" or result["paths"] != ["CLAUDE.md"]:
            raise ValueError("resolve merge conflicts and repeat /anchor review: " + json.dumps(result))

        pair, heads = (project, team), [head, head]
        checked_heads(pair, heads)
        ref = verifier.git(team, "symbolic-ref", "HEAD").decode().strip()
        branch = ref.removeprefix("refs/heads/")
        from anchor_git import protected_branch
        if branch == ref or protected_branch(branch, default_branch):
            raise ValueError("require a non-default feature branch")
        base = result["base_sha"]
        next_line = "/anchor review" if for_pr else None
        grant = dict(repository=str(team), branch=branch, heads=heads,
                     tree=verifier.git(team, "rev-parse", "HEAD^{tree}").decode().strip(),
                     argv=["merge", "--no-commit", "--no-ff", "--no-overwrite-ignore", base])
        if exchange("merge", branch=branch, head=head, base=default_branch, base_sha=base,
                    paths=result["paths"], next_line=next_line) is not True:
            raise ValueError("merge declined, resolve the conflict before review or CI")
        checked_heads(pair, heads)
        if invoke_merge(env, "check", *options) != result:
            raise ValueError("merge inputs changed, request fresh approval")
        with verified_session(args, default_branch, approval=grant, next_line=next_line) as (current, session):
            if active != current:
                raise ValueError("installation changed before merge")
            checked_heads(pair, heads)
            merged = invoke_merge(session, "merge", "--base-sha", base,
                                  *(["--next", next_line] if next_line else []))
        revision = merged["merge_sha"]
        if not merged["merged"] or verifier.head(team) != revision:
            raise ValueError("inspect the changed merge result before review")
        try:
            checks = run_checks(*args, "merge", default_branch=default_branch, base=base)
            if checks != dict(project_commit=revision, code_commit=revision):
                raise ValueError("isolated merge revisions changed")
            checked_heads(pair, [revision, revision])
        except (ValueError, OSError, subprocess.SubprocessError) as error:
            raise ValueError(f"merge {revision} kept {merged['kept']}, checks failed: {error}") from error
        return dict(merged, checks=checks, next="/anchor review " + feature)


def local_profile(profile, pair):
    """Resolve the approved local image and the active Docker context during setup."""
    import shutil
    import anchor_worker

    def independent(value):
        path = Path(value)
        if not path.is_absolute() or any(within(path, Path(root)) for root in pair):
            raise ValueError("require independent runtime tools and sockets")
        return str(path.resolve())

    if "image" in profile:
        anchor_worker.cpu_option(profile)
        docker = shutil.which("docker")
        if not docker:
            raise ValueError("start an approved local Docker context before setup")
        endpoint = subprocess.check_output(
            [independent(docker), "context", "inspect", "--format", "{{.Endpoints.docker.Host}}"],
            text=True, timeout=30).strip()
        if not endpoint.startswith("unix:///"):
            raise ValueError("select a local Unix socket Docker context")
        runtime = dict(docker=str(Path(docker).resolve(strict=True)),
                       socket=str(Path(endpoint[7:]).resolve(strict=True)), image=profile["image"],
                       setup=profile.get("setup", []), readiness=profile.get("readiness", []))
        if "cpus" in profile:
            runtime["cpus"] = profile["cpus"]
        profile["runtimes"] = [runtime]
    runtimes = profile.get("runtimes", [])
    for runtime in runtimes:
        anchor_worker.cpu_option(runtime)
        for name in ("docker", "socket"):
            independent(runtime[name])
    with tempfile.TemporaryDirectory() as client:
        anchor_worker.select_runtime([dict(item, client=client) for item in runtimes])
    if "destination" in profile:
        gh = shutil.which("gh")
        if not gh:
            raise ValueError("install the trusted GitHub CLI before registering GitHub access")
        profile["github"] = dict(destination=profile["destination"], gh=gh)
    return profile


def command_line():
    import argparse
    # A shortened option would pass the permission rule that asks about --replace-image.
    parser = argparse.ArgumentParser(allow_abbrev=False)
    setup = ("setup", "adopt", "upgrade", "migrate")
    parser.add_argument("action", choices=(*setup, "prove", "status", "review", "pr", "decide", "readiness"))
    for root in ("home", "project", "team"):
        parser.add_argument(root, type=Path)
    parser.add_argument("--source", type=Path)
    parser.add_argument("--pin")
    parser.add_argument("--mode", choices=("local", "authenticated"))
    parser.add_argument("--feature")
    parser.add_argument("--run", action="store_true")
    parser.add_argument("--base")
    parser.add_argument("--replace-image", metavar="ID")
    opts = parser.parse_args()
    args = opts.home, opts.project.resolve(strict=True), opts.team.resolve(strict=True)
    if opts.action in setup:
        if not opts.source or not opts.pin:
            raise ValueError("require an independent checkout and approved revision")
        profile = json.loads(sys.stdin.readline())
        selected = policy(*args) if opts.action == "upgrade" else opts.mode
        replacement = opts.replace_image
        if replacement is not None and (opts.action != "upgrade" or profile or selected == "authenticated"):
            raise ValueError("replace the image alone, in the upgrade of a local installation")
        if selected != "authenticated":
            if opts.action == "upgrade" and not profile:
                record = opts.home / "runtimes.json"
                if record.is_symlink():
                    raise ValueError("restore the private worker profile")
                profile["runtimes"] = json.loads(record.read_bytes())
                if replacement is not None:
                    if len(profile["runtimes"]) != 1:
                        raise ValueError("replace the image of a single saved runtime")
                    profile["runtimes"] = [dict(profile["runtimes"][0], image=replacement)]
            profile = local_profile(profile, roots(*args))
        require_proof(opts.home, opts.source, opts.pin)
        return configure(*args, opts.source, opts.pin, operation=opts.action, mode=opts.mode,
                         runtimes=profile.get("runtimes", []), github=profile.get("github"),
                         replace_image=replacement is not None)
    if opts.action == "prove":
        roots(*args)
        if not opts.source or not opts.pin:
            raise ValueError("require an independent checkout and approved revision")
        # A stop must also end the test groups and remove their copy. A background job inherits an ignored SIGINT.
        for number in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
            signal.signal(number, lambda *_: sys.exit("Anchor stopped: the test run was stopped"))
        return prove(opts.home, opts.source, opts.pin, run=opts.run)
    info = status(*args)
    if Path(info["controller"]) != Path(__file__).resolve():
        raise ValueError("restart with the active installed controller")
    if opts.action == "status":
        return info
    if info["mode"] != "local":
        raise ValueError("authenticated policy required, use the protected host")
    if not opts.base:
        raise ValueError("supply the trusted default branch")
    if opts.action == "readiness":
        return readiness(args, opts.base)
    if opts.action == "decide":
        key, finding, reason = json.loads(sys.stdin.readline())
        evidence = LocalEvidence(*args)
        record = evidence.original(key)
        with verified_session(args, opts.base):
            checked_heads(args[1:], record["heads"], record["feature"] + "/tasks.md")
            def confirm(original):
                if original != record:
                    raise ValueError("review changed before decision")
                answer = exchange("decision", record=original, finding=finding, reason=reason)
                checked_heads(args[1:], record["heads"], record["feature"] + "/tasks.md")
                return answer

            evidence.decide(key, finding, reason, confirm=confirm)
            return save_response(evidence, key, record["heads"])
    if not opts.feature:
        raise ValueError("supply the spec folder")

    reported = {}

    def preflight(request):
        merge = merge_status(args, opts.base, opts.feature, expected=request["heads"][1])
        if merge.get("merged"):
            return merge
        reported["base_sha"] = trusted_base(merge)
        return exchange("preflight", request=request, merge=merge)

    if opts.action == "review":
        return local_review(*args, opts.feature, default_branch=opts.base, preflight=preflight,
                            recover=lambda offer: exchange("recovery", **offer),
                            dispatch=lambda request: exchange("dispatch", request=request),
                            merge_base=lambda: trusted_base(reported))
    merge = merge_status(args, opts.base, opts.feature, for_pr=True)
    if merge.get("merged"):
        return merge
    base = trusted_base(merge)
    content = exchange("draft", merge=merge)

    def submit(route, previous, title, body, revision):
        reply = exchange("submit", route=route, previous=previous, title=title, body=body, revision=revision)
        if reply == "timeout":
            raise TimeoutError

    return publish_local(*args, opts.feature, default_branch=opts.base, title=content["title"],
                         body=content["body"], existing=content.get("existing"),
                         base=base, approve=lambda scope: exchange("approve", scope=scope),
                         lookup=lambda route: exchange("lookup", route=route), submit=submit)


if __name__ == "__main__":
    try:
        if not (sys.flags.isolated and sys.flags.no_site):
            raise ValueError("use python3 -IS with the trusted controller")
        print(json.dumps(command_line()))
    except (ValueError, OSError, KeyError, TypeError, subprocess.SubprocessError) as error:
        sys.exit(f"Anchor stopped: {error}. Restore controls and retry the same /anchor action.")
