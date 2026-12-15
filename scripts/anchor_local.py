"""Private controller installed from the independently approved distribution."""
import hashlib
import json
import os
from pathlib import Path
import sys

if sys.flags.isolated:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
from pr_candidate import within


def roots(home, project, team):
    pair = [Path(root).resolve(strict=True) for root in (project, team)]
    if not home.is_absolute() or home.resolve() != home or any(
            not root.is_dir() or within(home, root) or (home.exists() and within(root, home))
            for root in pair):
        raise ValueError("use a canonical private directory outside both repositories")
    if pair[0] != pair[1] and any(within(a, b) for a, b in (pair, pair[::-1])):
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
        mode = json.loads(data)["mode"]
        if data != registration(pair, mode):
            raise ValueError("repository or policy mismatch")
        return mode
    except (OSError, KeyError, TypeError, ValueError) as error:
        raise ValueError("restore trusted registration before discovery") from error


def install(home, project, team, source, pin):
    raise NotImplementedError


def installation(home, project, team):
    raise NotImplementedError
