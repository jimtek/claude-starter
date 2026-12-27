#!/usr/bin/env -S python3 -IS
"""Trusted controller for disposable checks. Never mount a host path."""
import json
import io
import hashlib
import os
from pathlib import Path
import re
import secrets
import signal
import subprocess
import sys
import tarfile
import tempfile

ANCHOR_WORKER_PROTOCOL = 1
INDEPENDENT_EVIDENCE_PROTOCOL = 2


def docker(runtime, *argv, stdin=None, capture=False):
    env = dict(PATH=os.defpath, HOME=runtime["client"], DOCKER_CONFIG=runtime["client"],
               DOCKER_HOST="unix://" + runtime["socket"])
    proc = subprocess.run([runtime["docker"], *argv], cwd=runtime["client"], env=env,
                          stdin=stdin or subprocess.DEVNULL, timeout=1800 if argv[0] == "run" else 30,
                          stdout=sys.stderr if argv[0] == "run" and not capture else subprocess.PIPE,
                          stderr=sys.stderr if argv[0] == "run" else subprocess.DEVNULL, check=True)
    return (proc.stdout or b"").strip()


def cpu_option(runtime):
    if "cpus" not in runtime:
        return "--cpus=2"
    cpus = runtime["cpus"]
    if type(cpus) is not int or cpus < 1:
        raise ValueError("set cpus to a positive integer in the private runtime profile")
    return f"--cpus={cpus}"


def select_runtime(runtimes):
    for runtime in runtimes:
        cpu_option(runtime)
    for runtime in runtimes:
        try:
            image = runtime["image"]
            if not re.fullmatch(r"sha256:[0-9a-f]{64}", image):
                continue
            if not all(Path(runtime[k]).is_absolute() for k in ("docker", "socket", "client")):
                continue
            if not Path(runtime["socket"]).is_socket():
                continue
            found = docker(runtime, "image", "inspect", "--format", "{{.Id}}", image)
            if found == image.encode():
                return runtime
        except (KeyError, TypeError, OSError, subprocess.SubprocessError):
            continue
    raise ValueError("restore an approved local runtime and image before retrying")


def archive_permissions(info):
    if not (info.isfile() or info.isdir() or info.issym() or info.islnk()):
        raise ValueError("unsupported file in snapshot")
    info.uid = info.gid = 0
    info.uname = info.gname = ""
    info.mode = 0o755 if info.isdir() or info.mode & 0o111 else 0o644
    return info


# The checker is outside /work/tree and this volume is read-only at execution.
CHECK_EVIDENCE = """
import hashlib, os, sys
path = "/work/checker"
with open(path, "rb") as f:
    if hashlib.sha256(f.read()).hexdigest() != sys.argv[1]:
        sys.exit("Invalid evidence checker")
os.execv("/bin/sh", ["/bin/sh", path, *sys.argv[2:]])
"""


def run_container(runtime, tree, directory, checks, *, capture=False, checker_digest=None):
    name = "anchor-" + secrets.token_hex(16)
    image = runtime["image"]
    common = ["--name", name, "--network=none", "--read-only", "--cap-drop=ALL",
              "--security-opt=no-new-privileges", "--pull=never", "--pids-limit=256",
              "--memory=2g", cpu_option(runtime), "--log-driver=none"]
    scratch = name + "-scratch"
    volumes = []

    def run(*args, stdin=None, capture=False):
        try:
            return docker(runtime, "run", *common, *args, stdin=stdin, capture=capture)
        finally:
            docker(runtime, "rm", "-f", name)

    try:
        for volume in (name, scratch):
            volumes.append(volume)
            docker(runtime, "volume", "create", volume)
        with tempfile.TemporaryFile() as stream:
            with tarfile.open(fileobj=stream, mode="w") as tar:
                if checker_digest is not None:
                    command, = checks
                    if not capture or command[0] != "/bin/sh" or command[2] != "--protected-evidence":
                        raise ValueError("invalid checker invocation")
                    path = Path(command[1])
                    if path.is_symlink() or not path.is_file() or tree.resolve() in path.resolve().parents:
                        raise ValueError("invalid checker location")
                    content = path.read_bytes()
                    if hashlib.sha256(content).hexdigest() != checker_digest:
                        raise ValueError("checker changed before delivery")
                    info = tarfile.TarInfo("checker")
                    info.mode, info.size = 0o444, len(content)
                    tar.addfile(info, io.BytesIO(content))
                    checks = [["python3", "-ISB", "-c", CHECK_EVIDENCE, checker_digest, *command[2:]]]
                tar.add(tree, arcname="tree", filter=archive_permissions)
            stream.seek(0)
            run("-i", "--user=0:0", "-v", name + ":/work", "-v", scratch + ":/tmp",
                "-w", "/work", "--entrypoint", "/bin/sh", image, "-ec",
                "chmod 1777 /tmp && exec tar --no-same-owner -xf -", "load", stdin=stream)
        output = None
        mapping = runtime.get("test_paths")
        options = ["-e", "ANCHOR_TEAM_TEST_PATHS=" + "\n".join(mapping)] if mapping else []
        if capture and runtime.get("workflow_base"):
            options.extend(["-e", "ANCHOR_WORKFLOW_REVISION=" + runtime["workflow_base"]])
        if capture and runtime.get("required_checks"):
            options.extend(["-e", "ANCHOR_CHECK_PLAN=" + json.dumps(runtime["required_checks"])])
        if runtime.get("path_history"):
            options.extend(["-e", "ANCHOR_PATH_HISTORY=" + json.dumps(runtime["path_history"])])
        if runtime.get("approved_upgrade"):
            options.extend(["-e", "ANCHOR_UPGRADE_COMMIT=" + runtime["approved_upgrade"]])
        for check in checks:
            output = run("--user=65534:65534", "-v", name + ":/work:ro", "-v", scratch + ":/tmp",
                "-w", "/work/tree/" + directory, "-e", "HOME=/tmp",
                "-e", "GIT_CONFIG_COUNT=1", "-e", "GIT_CONFIG_KEY_0=safe.directory",
                "-e", "GIT_CONFIG_VALUE_0=*", *options, "--entrypoint", check[0], image, *check[1:], capture=capture)
        return output
    finally:
        failures = []
        for volume in reversed(volumes):
            try:
                docker(runtime, "volume", "rm", volume)
            except (OSError, subprocess.SubprocessError):
                failures.append(volume)
        if failures:
            raise ValueError("verify worker cleanup before retrying: " + ", ".join(failures))


def suite(q, session, runtime):
    tree = Path.cwd() / "candidate/tree"
    operation = q["operation"]
    if operation not in ("readiness", "review", "verify", "merge") or not re.fullmatch("[a-f0-9]{32}", q["run_id"]):
        raise ValueError("invalid isolated check")
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import pr_candidate as verifier
    verifier.GIT = str(Path(__file__).with_name("anchor_git.py"))
    os.environ["ANCHOR_SESSION"] = str(session)
    pair = list(map(Path, json.loads((session / "request").read_text())["roots"]))
    copies = verifier.snapshot_roots(pair, tree.parent)

    def verify():
        for live, root, key in zip(pair, copies, ("project", "code")):
            if not root.samefile(q[key]) or root.resolve() != root:
                raise ValueError("worker input differs from expected snapshot")
            if verifier.head(root) != q[key + "_commit"] or verifier.head(live) != q[key + "_commit"]:
                raise ValueError("worker revision changed")
            verifier.clean(root)

    verify()
    report = {}
    profile = {k: v for k, v in runtime.items() if k != "client"}
    if operation != "readiness":
        binding = q["evidence"]
        validator = q["validator"]
        if (type(binding.get("protocol")) is not int or binding["protocol"] != INDEPENDENT_EVIDENCE_PROTOCOL
                or verifier.INDEPENDENT_EVIDENCE_PROTOCOL != INDEPENDENT_EVIDENCE_PROTOCOL):
            raise ValueError("incompatible evidence request")
        verifier.require_checker_protocol(validator)
        if (not validator or hashlib.sha256(validator.encode()).hexdigest() != binding["digest"]
                or not re.fullmatch(verifier.HASH, binding["pin"])
                or binding["base"] != verifier.session_base()):
            raise ValueError("invalid protected evidence inputs")
        # This invocation has its own scratch volume. Only the checker runs
        # here. Candidate setup and commands receive neither code nor output.
        runtime = dict(runtime, test_paths=binding.get("test_paths"), approved_upgrade=binding.get("upgrade"),
                       workflow_base=binding.get("workflow_base"),
                       path_history=binding.get("path_history"), required_checks=binding.get("required_checks"))
        try:
            with tempfile.NamedTemporaryFile(dir=session) as checker:
                checker.write(validator.encode())
                checker.flush()
                command = ["/bin/sh", checker.name, "--protected-evidence", binding["base"],
                           os.path.relpath(copies[1], copies[0])]
                output = run_container(runtime, tree, str(copies[0].relative_to(tree)), [command],
                                       capture=True, checker_digest=binding["digest"])
        except subprocess.CalledProcessError as error:
            detail = (error.output or b"")[:8192].decode(errors="replace")
            raise ValueError("independent workflow evidence failed: " + json.dumps(detail)) from None
        notices = output.decode().splitlines()
        if ("Workflow evidence verified" not in notices
                or notices.count(f"anchor-evidence-v{INDEPENDENT_EVIDENCE_PROTOCOL}") != 1):
            raise ValueError("independent evidence is incomplete")
        report = dict(receipt=binding, notices=notices)
        if copies[0] != copies[1]:
            # Keep the companion approval history out of team commands.
            runtime = dict(runtime, path_history=None)
        verify()
    checks = list(runtime.get("setup", []))
    selection = session / "selection.json"
    targeted = operation == "review" and selection.is_file()
    if operation == "readiness":
        if not runtime.get("readiness"):
            raise ValueError("restore approved readiness checks")
        checks.extend(runtime["readiness"])
    elif targeted:
        # This session is private to the installed controller and worker.
        plan = json.loads(selection.read_text())
        if (plan["heads"] != [q["project_commit"], q["code_commit"]]
                or plan["runtime"] != profile or not plan["commands"]):
            raise ValueError("review selection changed, repeat verification")
        checks.extend(plan["commands"])
    else:
        checks.append(["./scripts/run-checks.sh"])
    run_container(runtime, tree, str(copies[0].relative_to(tree)), checks)
    verify()
    if targeted:
        (session / "selection-passed").touch(exist_ok=False)
    report.update({key: q[key] for key in ("run_id", "operation", "project_commit", "code_commit")})
    return report


def hook_checks(q, session, runtime):
    """Give the worker only a copy of the proposed tree, never the live Git directory."""
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import anchor_git as policy
    import pr_candidate as verifier
    verifier.GIT = str(Path(__file__).with_name("anchor_git.py"))
    roots = list(map(Path, q["roots"]))
    repo = Path(q["repository"])
    if repo not in roots or [verifier.head(root) for root in roots] != q["heads"]:
        raise ValueError("hook inputs changed")
    action = q["argv"][0]
    if action not in ("merge", "commit", "push"):
        raise ValueError("unsupported hook operation")
    with tempfile.TemporaryDirectory(dir=session / "copies") as directory:
        tree = Path(directory)
        copies = verifier.snapshot(*roots, tree / "candidate")
        target = Path(copies["project" if repo == roots[0] else "code"])
        env = dict(PATH=os.defpath, HOME=directory, GIT_CONFIG_NOSYSTEM="1",
                   GIT_CONFIG_GLOBAL=os.devnull, GIT_ALLOW_PROTOCOL="file",
                   GIT_NO_REPLACE_OBJECTS="1", GIT_TERMINAL_PROMPT="0")

        def private(*args, data=None):
            return subprocess.check_output(policy.command(target, *args), env=env, input=data)

        if "prepared" in q:
            prepared = Path(q["prepared"]).resolve(strict=True)
            if session / "copies" not in prepared.parents or verifier.head(prepared) != q["revision"]:
                raise ValueError("missing prepared merge")
            private("fetch", "--no-tags", str(prepared), q["revision"])
        elif action == "commit":
            pack = subprocess.check_output(policy.command(repo, "pack-objects", "--stdout", "--revs"),
                                           env=env, input=(q["tree"] + "\n").encode())
            private("unpack-objects", "-q", data=pack)
        ref = "refs/heads/" + q["branch"]
        private("update-ref", ref, q["heads"][roots.index(repo)])
        private("symbolic-ref", "HEAD", ref)
        if action != "push":
            private("read-tree", "--reset", "-u", q["tree"])
            if private("write-tree").decode().strip() != q["tree"]:
                raise ValueError("hook tree changed")
        if "merge_head" in q:
            (target / ".git/MERGE_HEAD").write_text(q["merge_head"] + "\n")
        message = q["argv"][-1] if q["argv"][:2] == ["commit", "-m"] else ""
        if "revision" in q:
            message = private("show", "-s", "--format=%B", q["revision"]).decode()
        (target / ".git/COMMIT_EDITMSG").write_text(message + "\n")
        checks = list(runtime.get("setup", []))
        hooks = target / ".githooks"
        manifest = policy.hook_manifest(hooks)
        if q["required"] is not None and any(manifest.get(name) != digest
                                             for name, digest in q["required"].items()):
            raise ValueError("required hook differs in isolated copy")
        if action == "push":
            hook = hooks / "pre-push"
            if hook.is_symlink():
                raise ValueError("unsupported hook link")
            if "pre-push" in (q["required"] or {}):
                # Never invent a successful check without an approved remote baseline.
                if "remote_head" not in q:
                    raise ValueError("supply a verified remote head for pre-push")
                update = " ".join((ref, q["heads"][roots.index(repo)], ref, q["remote_head"]))
                checks.append(["/bin/sh", "-ec", 'echo "$1" | .githooks/pre-push "$2" "$3"',
                               "push", update, q["argv"][1], q["destination"]])
        else:
            names = ["pre-merge-commit"] if action == "merge" else ["pre-commit", "prepare-commit-msg", "commit-msg"]
            for name in names:
                hook = hooks / name
                if hook.is_symlink():
                    raise ValueError("unsupported hook link")
                if name in (q["required"] or {}):
                    params = [] if name.startswith("pre-") else [".git/COMMIT_EDITMSG"]
                    if name == "prepare-commit-msg":
                        params.append("merge" if "merge_head" in q else "message")
                    checks.append(["./.githooks/" + name, *params])
        base = tree / "candidate/tree"
        run_container(runtime, base, str(target.relative_to(base)), checks or [["/bin/true"]])
    return q


def interrupted(*_):
    raise SystemExit("worker interrupted")


def main():
    hook = sys.argv[1:] == ["--anchor-hook"]
    session = Path(os.environ["ANCHOR_SESSION"]) if hook else Path.cwd().parents[1]
    session = session.resolve(strict=True)
    home = Path(__file__).resolve().parents[2]
    if session.parent != home or not session.name.startswith("session-"):
        raise ValueError("worker requires a private session")
    record = home / "runtimes.json"
    if record.is_symlink() or not record.is_file():
        raise ValueError("restore approved worker runtimes and retry")
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from pr_candidate import within
    roots = list(map(Path, json.loads((session / "request").read_text())["roots"]))
    runtimes = [runtime for runtime in json.loads(record.read_text())
                if all(not within(Path(runtime[key]), root)
                       for key in ("docker", "socket") for root in roots)]
    q = json.load(sys.stdin)
    for signum in (signal.SIGTERM, signal.SIGHUP):
        signal.signal(signum, interrupted)
    with tempfile.TemporaryDirectory(dir=session) as client:
        runtime = select_runtime([dict(item, client=client) for item in runtimes])
        result = hook_checks(q, session, runtime) if hook else suite(q, session, runtime)
    if not hook:
        result["clean"] = True
    print(json.dumps(dict(result, isolated=True, status="passed")))


if __name__ == "__main__" and sys.argv[1:] == ["--anchor-probe"]:
    print(f"anchor-evidence-v{INDEPENDENT_EVIDENCE_PROTOCOL}")
elif __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, TypeError, KeyError, subprocess.SubprocessError) as error:
        sys.exit(f"Isolated worker stopped: {error}")
