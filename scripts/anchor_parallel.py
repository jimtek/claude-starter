"""Coordinate approved tasks, their private records and local integration."""

from contextlib import contextmanager, nullcontext
from fnmatch import fnmatchcase
from itertools import combinations
from pathlib import Path
import re
import json
import os
import subprocess
import time
import unicodedata

from anchor_git import command as protected_git, protected_branch
from anchor_local import atomic_save, digest, read_reference
from pr_candidate import HASH, within

INDEPENDENT_EVIDENCE_PROTOCOL = 2


def approved_tasks(project):
    """Read the current feature only. Preserve task order in the mapping."""
    root = Path(project).resolve(strict=True)
    text = (root / "CLAUDE.md").read_text()
    sections = re.findall(r"^## Current work\n(.*?)(?=^## |\Z)", text, re.M | re.S)
    pointers = re.findall(r"^- Spec: (.*)$", sections[0], re.M) if len(sections) == 1 else []
    if len(pointers) != 1 or not re.fullmatch(r"specs/\d{3}-[a-z0-9-]+/?", pointers[0]):
        raise ValueError("Expected one active feature")
    feature = root / pointers[0]
    for name in ("spec.md", "plan.md", "tasks.md"):
        path = feature / name
        if path.resolve(strict=True) != path:
            raise ValueError("Unexpected feature path")
        text = path.read_text()
        header = text.partition("\n## ")[0]
        if re.findall(r"^Status: (.*)$", header, re.M) != ["approved"]:
            raise ValueError(f"Check approval of {name}")

    tasks = {}
    for section in text.split("\n## ")[1:]:
        title, _, body = section.partition("\n")
        if title.strip() in {"Reviews", "Later"}:
            break
        match = re.match(r"(T[1-9]\d*): ", title)
        if not match:
            continue
        task = match[1]
        done = re.findall(r"^- Done: (.*)$", body, re.M)
        needs = re.findall(r"^- Requires: (.*)$", body, re.M)
        if task in tasks or done not in (["yes"], ["no"]) or len(needs) > 1:
            raise ValueError(f"Ambiguous task record for {task}")
        requires = [] if not needs or needs == ["none"] else re.split(r",\s*", needs[0])
        tasks[task] = (done == ["yes"], requires)
    return tasks


def discover(project, *, available, owners, assessments, pairs, limit=3):
    """Combine task records with the main agent's explicit compatibility findings.

    Each assessed task may supply additional requires, blockers and exclusive
    resources. A pair needs a positive decision and a nonempty explanation.
    """
    if type(limit) is not int or limit < 1 or type(available) is not int or available < 0:
        raise ValueError("Invalid worker capacity")
    tasks = approved_tasks(project)
    ready, blockers, reasons = [], {}, {}
    dependents = {}
    for task, (done, needs) in tasks.items():
        if done:
            continue
        review = assessments.get(task, {})
        issues = list(review.get("blockers", []))
        if task not in assessments:
            issues.append("Missing assessment")
        if task in owners:
            issues.append(f"Owned by {owners[task]}")
        for dep in dict.fromkeys([*needs, *review.get("requires", [])]):
            if dep not in tasks or not tasks[dep][0]:
                issues.append(f"Requires {dep}")
                dependents.setdefault(dep, set()).add(task)
        if issues:
            blockers[task] = issues
        else:
            ready.append(task)

    def downstream(task):
        seen = set()
        pending = [task]
        while pending:
            current = pending.pop()
            if current not in seen:
                seen.add(current)
                pending.extend(dependents.get(current, ()))
        return len(seen) - 1

    ranked = sorted(ready, key=downstream, reverse=True)
    compatible = {task: set() for task in ready}
    for a, b in combinations(ready, 2):
        key = f"{a} {b}"
        shared = set(assessments[a].get("resources", ())).intersection(
            assessments[b].get("resources", ()))
        evidence = [pairs[p] for p in ((a, b), (b, a)) if p in pairs]
        if shared:
            blockers[key] = ["Shared resource: " + ", ".join(sorted(shared))]
        elif len(evidence) != 1 or not isinstance(evidence[0][1], str) or not evidence[0][1].strip():
            blockers[key] = ["Verify independence"]
        elif evidence[0][0] is not True:
            blockers[key] = [evidence[0][1]]
        else:
            compatible[a].add(b)
            compatible[b].add(a)
            reasons[key] = evidence[0][1]

    slots = min(limit, available)
    chosen = []
    commands = []
    if slots < 2:
        blockers["capacity"] = ["Need at least two available worker slots"]
    else:
        for task in ranked:
            if len(chosen) == slots:
                break
            if compatible[task] and all(peer in compatible[task] for peer in chosen):
                chosen.append(task)
        commands = [f"/anchor parallel start {pair}" for pair in reasons]
    recommended = [t for t in ready if t in chosen]
    if recommended:
        command = "/anchor parallel start " + " ".join(recommended)
        commands = [command] + [c for c in commands if c != command]
    elif ranked:
        commands = [f"/anchor build {ranked[0]}"]
    return dict(recommended=recommended, commands=commands, blockers=blockers, reasons=reasons)


class Recovery:
    """One private compare-and-replace record per ordered pair of Git repositories."""

    def __init__(self, home, project, team):
        home = Path(home)
        self.project = Path(project).resolve(strict=True)
        self.team = Path(team).resolve(strict=True)
        self.identities = []
        for root in (self.project, self.team):
            def locate(flag):
                result = subprocess.check_output(
                    ["git", "-C", root, "rev-parse", "--path-format=absolute", flag], text=True)
                return Path(result.rstrip("\n")).resolve(strict=True)

            common = locate("--git-common-dir")
            if root != locate("--show-toplevel"):
                raise ValueError("Expected a repository root")
            for boundary in (root, common):
                if within(home, boundary) or (home.exists() and within(boundary, home)):
                    raise ValueError("Keep recovery storage outside both repositories")
            stat = common.stat()
            self.identities.append([stat.st_dev, stat.st_ino])
        self.path = home / (digest(self.identities) + ".json")
        self._check_home()

    def _check_home(self):
        home = self.path.parent
        if home.resolve() != home:
            raise ValueError("Use a canonical private recovery directory")
        if home.exists():
            info = home.stat()
            if not home.is_dir() or info.st_uid != os.getuid() or info.st_mode & 0o077:
                raise ValueError("Recovery directory must be private")

    def read(self):
        self._check_home()
        raw = read_reference(self.path)
        if raw is None:
            return None
        record = json.loads(raw)
        if not isinstance(record, dict):
            raise ValueError("Invalid recovery record")
        checksum = record.pop("checksum", None)
        if (record.get("version") != 1 or record.get("roots") != self.identities
                or not isinstance(record.get("state"), dict) or checksum != digest(record)):
            raise ValueError("Inconsistent or unsupported recovery record")
        return dict(record, checksum=checksum)

    def save(self, prior, binding, state):
        if self.read() != prior:
            raise ValueError("Recovery state changed. Read the current record and retry.")
        required = {"feature", "target", "mode", "policy", "project_commit", "code_commit"}
        if (not all(binding.get(k) for k in required) or binding["mode"] not in ("auto", "manual")
                or not isinstance(state, dict)):
            raise ValueError("Incomplete recovery inputs")
        self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        self._check_home()
        record = dict(version=1, roots=self.identities, binding=binding, state=state,
                      generation=1 if prior is None else prior["generation"] + 1)
        record["checksum"] = digest(record)

        def encode(value):
            return json.dumps(value, sort_keys=True, allow_nan=False).encode()

        data = encode(record)
        atomic_save(self.path, data, None if prior is None else encode(prior))
        return json.loads(data)


def reserve(store, project, binding, request, ids, *, direct=False, **analysis):
    """Claim a complete selection. Replays must identify the original request."""
    prior = store.read()
    intent = dict(request=request, ids=list(ids), direct=direct)
    if not request or len(set(ids)) != len(ids) or (direct and len(ids) != 1):
        raise ValueError("Invalid task selection")
    if prior:
        state = prior["state"]
        if state.get("intent", {}).get("request") == request:
            if state["intent"] != intent or prior["binding"] != binding:
                raise ValueError("Request changed")
            return prior
        if state.get("owners") or state.get("pending") or state.get("deferred"):
            raise ValueError("Inspect existing task ownership before starting another batch")
    result = discover(project, **analysis)
    selected = list(ids) or result["recommended"]
    tasks = approved_tasks(project)
    active = (Path(project) / "CLAUDE.md").read_text().partition("## Current work\n")[2]
    if f"- Spec: {binding['feature']}" not in active.partition("\n## ")[0].splitlines():
        raise ValueError("Feature changed")
    valid = all(t in tasks and not tasks[t][0] and t not in result["blockers"]
                for t in selected)
    if not direct:
        slots = min(analysis["available"], analysis.get("limit", 3))
        valid = valid and 2 <= len(selected) <= slots and all(
            f"{a} {b}" in result["reasons"] or f"{b} {a}" in result["reasons"]
            for a, b in combinations(selected, 2))
    if not valid:
        raise ValueError(f"Unavailable selection: {result['blockers']}. "
                         + " ".join(result["commands"]))
    # Existing starter requests use the setup default. A custom default
    # must come from the approved host binding before workers start.
    return store.save(prior, binding, dict(intent=intent, selected=selected,
                                          reservation=prior["generation"] + 1 if prior else 1,
                                          default_branch=binding.get("default_branch", "main"),
                                          owners={t: request for t in selected}))


def _require_mutable(record, task):
    pending = record["state"].get("pending") or {}
    if pending.get("operation") in ("advance", "progress") and task in pending["selected"]:
        raise ValueError(f"Reconcile integration and repair progress before changing {task}")


def release(store, prior, task, *, inactive):
    _require_mutable(prior, task)
    if inactive is not True or task not in prior["state"]["owners"]:
        raise ValueError("Verify that the current writer has stopped")
    owners = dict(prior["state"]["owners"])
    del owners[task]
    return store.save(prior, prior["binding"], dict(prior["state"], owners=owners))


def _git(root, *args):
    # Temporary worktrees share configuration with the live checkout.
    # Keep live writes on their normal hook path, including progress updates.
    if args[0] in ("read-tree", "write-tree", "update-ref"):
        command = ["git", "-C", root, *args]
    else:
        command = protected_git(root, *args)
    if "-z" in args and "--name-only" in args:
        raw = subprocess.check_output(command)
        names = raw.decode("utf-8")
        if names and (not names.endswith("\0") or any(
                not path or not path.isprintable() for path in names[:-1].split("\0"))):
            raise ValueError("Unsupported or incomplete Git path")
        return names
    return subprocess.check_output(command, text=True).strip()


def _linked_root(path, primary, common):
    """Identify a linked checkout by its own root and Git registration."""
    root = Path(path)
    marker = root / ".git"
    if (root.resolve(strict=True) != root or (primary is not None and root.samefile(primary))
            or marker.is_symlink() or not marker.is_file()):
        raise ValueError(f"Expected a separate canonical worktree at {root}")
    admin = Path(_git(root, "rev-parse", "--absolute-git-dir"))
    repo = admin.parent.parent.stat()
    if admin.parent.name != "worktrees" or [repo.st_dev, repo.st_ino] != common:
        raise ValueError(f"Wrong repository for {root}")
    backlink = (admin / "gitdir").read_text().rstrip("\n")
    if (admin / backlink).resolve(strict=True) != marker:
        raise ValueError(f"Check the Git worktree registration at {root}")
    directory, registration = root.stat(), admin.stat()
    return (directory.st_dev, directory.st_ino), (registration.st_dev, registration.st_ino)


def _registration(path, common):
    try:
        directory, admin = _linked_root(path, None, common)
        return [*directory, *admin]
    except (OSError, subprocess.CalledProcessError) as error:
        raise ValueError(f"Recheck worktree registration at {path}") from error


def _registrations(checkout, roots):
    return {path: _registration(path, identity)
            for path, identity in zip((checkout["project"], checkout["code"]), roots)}


def _check_registrations(checkout, actual):
    if checkout.get("registrations") != actual:
        raise ValueError("Recheck saved checkout registrations before use")


def _worker_branch(store, record, task, checkout, claimed, *, verify=False):
    state = record["state"]
    if (not state.get("reservation") or task not in state["owners"]
            or checkout["roots"] != record["roots"]):
        raise ValueError("Verify the original task reservation before assigning a writer")
    identities = []
    paths = (checkout["project"], checkout["code"])
    if (paths[0] == paths[1]) != (store.project == store.team):
        raise ValueError("Worker layout differs from the reserved repository pair")
    for path, primary, common in zip(paths, (store.project, store.team), record["roots"]):
        if identities and paths[0] == paths[1]:
            continue
        root, registration = _linked_root(path, primary, common)
        if root in claimed or registration in claimed:
            raise ValueError(f"Worktree already assigned: {path}")
        claimed.update((root, registration))
        identities.append((str(path), root, registration))
    if verify:
        _check_registrations(checkout, {path: [*root, *admin] for path, root, admin in identities})
    # A reassessment can move the approved revision without changing ownership.
    return "feat/worker-" + digest([record["roots"], state["reservation"], state["intent"],
                                    task, checkout["base"], identities])[:20]


def _assign(store, record, *, verify, **changes):
    """Validate the proposed owners while holding the current recovery record lock."""
    import fcntl
    state = dict(record["state"], **changes)
    assignments = [(key, worker["checkout"]) for key, worker in state.get("workers", {}).items()
                   if worker["stage"] != "integrated"]
    assignments.extend(state.get("deferred", {}).items())
    pending = state.get("pending") or {}
    if pending.get("operation") == "launch":
        assignments.append((pending["task"], pending["checkout"]))
    claimed = set()
    try:
        with store.path.open("rb") as current:
            fcntl.flock(current, fcntl.LOCK_EX)
            if store.read() != record:
                raise ValueError("Refresh task ownership before assignment")
            for key, info in assignments:
                # Check exclusivity across the batch, but only grant access to the requested tasks.
                branch = _worker_branch(store, record, key, info, claimed, verify=key in verify)
                if (info["branch"] != branch or _git(info["code"], "branch", "--show-current") != branch
                        or info["project"] != info["code"] and _git(info["project"], "branch", "--show-current")):
                    raise ValueError(f"Recheck the reserved branch and worktrees for {key}")
            # The directory-locked compare-and-replace also excludes a concurrent
            # direct reservation, stop or other write that replaced this inode.
            return store.save(record, record["binding"], state)
    except (OSError, subprocess.CalledProcessError) as error:
        raise ValueError("Restore and verify the reserved worktrees before assignment") from error


def prepare_checkout(store, record, task, project, team, parent):
    """Create a fresh layout under an unused directory. Never adopt existing files."""
    from pr_candidate import snapshot_roots, team_repo
    project, team = (Path(root).resolve(strict=True) for root in (project, team))
    parent = Path(parent)
    binding = record["binding"]
    state = record["state"]
    if (store.read() != record or not state.get("reservation") or state["intent"]["direct"]
            or state["owners"].get(task) != state["intent"]["request"]
            or task in state.get("workers", {}) or task in state.get("deferred", {})
            or (state.get("pending") or {}).get("task") == task
            or Recovery(store.path.parent, project, team).identities != record["roots"]
            or team_repo(project) != team or parent.resolve() != parent
            or any(within(parent, root) for root in (project, team, store.path.parent))
            or parent.exists() or parent.is_symlink()):
        raise ValueError("Check the reservation, repository pair and unused destination")
    base = binding["code_commit"]
    if (_git(project, "rev-parse", "HEAD") != binding["project_commit"]
            or _git(team, "rev-parse", "HEAD") != base
            or _git(team, "branch", "--show-current") != binding["target"]):
        raise ValueError("Source revision or branch changed")
    project_copy, code = snapshot_roots((project, team), parent)
    parent.mkdir(mode=0o700)
    if project != team:
        project_copy.parent.mkdir(parents=True, exist_ok=True)
        _git(project, "worktree", "add", "-q", "--detach", project_copy, binding["project_commit"])
    code.parent.mkdir(parents=True, exist_ok=True)
    _git(team, "worktree", "add", "-q", "--detach", code, base)
    checkout = dict(project=str(project_copy), code=str(code), base=base,
                    roots=record["roots"], project_commit=binding["project_commit"])
    branch = _worker_branch(store, record, task, checkout, set())
    _git(code, "switch", "-q", "-c", branch)
    return dict(checkout, branch=branch, registrations=_registrations(checkout, record['roots']))


def verify_checkout(checkout, cwd, revision, protected):
    """The host must confirm effective protections for these exact paths."""
    from pr_candidate import team_repo
    code, project = Path(checkout["code"]), Path(checkout["project"])
    cwd = Path(cwd).resolve()
    detail = f"Expected {code} with {project}, tested {cwd} at {revision}"
    if protected is not True or cwd != code or code.resolve() != code or project.resolve() != project:
        raise ValueError(detail)
    if len(checkout["roots"]) != 2:
        raise ValueError(detail)
    try:
        _check_registrations(checkout, _registrations(checkout, checkout["roots"]))
    except ValueError as error:
        raise ValueError(f"{detail}. {error}") from error
    for path, identity in zip((project, code), checkout["roots"]):
        if Path(_git(path, "rev-parse", "--show-toplevel")) != path:
            raise ValueError(detail)
        info = Path(_git(path, "rev-parse", "--path-format=absolute", "--git-common-dir")).stat()
        if [info.st_dev, info.st_ino] != identity:
            raise ValueError(detail)
    if _git(code, "branch", "--show-current") != checkout["branch"]:
        raise ValueError(f"Worker branch changed. {detail}")
    if _git(code, "rev-parse", "HEAD") != revision:
        raise ValueError(f"Worker revision changed. {detail}")
    if project != code and (_git(project, "branch", "--show-current")
                            or _git(project, "rev-parse", "HEAD") != checkout["project_commit"]):
        raise ValueError(f"Companion revision changed. {detail}")
    if (team_repo(project) != code
            or subprocess.run(["git", "-C", code, "merge-base", "--is-ancestor",
                               checkout["base"], revision]).returncode):
        raise ValueError(detail)


def _save(store, record, **changes):
    return store.save(record, record["binding"], dict(record["state"], **changes))


def start_batch(store, project, binding, request, ids, capabilities, **analysis):
    required = ("isolated", "communication", "ownership", "protected")
    missing = [key for key in required if capabilities.get(key) is not True]
    if missing:
        fallback = discover(project, **dict(analysis, available=0))
        raise ValueError(f"Missing {missing}. Sequential options: {fallback['commands']}")
    return reserve(store, project, binding, request, ids, **analysis)


def _paused(state, task):
    # A named resume can release one reservation from a stopped batch.
    if state.get("paused"):
        return task in state["paused"]
    return state.get("stopped", False)


def _launch_destination(store, record, task):
    """Walk completed progress back to the original reservation, never infer a new base."""
    binding = record["binding"]
    project, team = store.project, store.team
    history = {item["progress_commit"]: item["combined"]
               for item in record["state"].get("workers", {}).values()
               if item["stage"] == "integrated"}
    current = _git(project, "rev-parse", "HEAD")
    code = _git(team, "rev-parse", "HEAD")
    if history:
        _destination_default(store, record, binding["target"])
        if project != team and _git(project, "branch", "--show-current") != "main":
            raise ValueError("Return to the approved companion branch")
        for name in ("spec.md", "plan.md", "tasks.md"):
            path = binding["feature"] + "/" + name
            original = _git(project, "show", binding["project_commit"] + ":" + path)
            actual = (project / path).read_text().strip()
            if _approval_scope(name, original, [task]) != _approval_scope(name, actual, [task]):
                raise ValueError("Recheck deferred task approvals")
    while history:
        step = history.pop(current, None)
        if (not step or step["target"] != binding["target"]
                or code != (current if project == team else step["revision"])
                or _git(project, "rev-parse", current + "^") != step["project_commit"]):
            raise ValueError("Recheck intervening progress before dispatch")
        code = step["base"]
        current = code if project == team else step["project_commit"]
    if (_git(team, "branch", "--show-current") != binding["target"]
            or code != binding["code_commit"] or current != binding["project_commit"]):
        raise ValueError("Recheck changed inputs before retrying the launch")


def _verify_launch_retry(store, record, task, checkout, protected, available):
    binding = record["binding"]
    if type(available) is not int or available < 1:
        raise ValueError("Confirm a free worker slot before retrying")
    code = checkout["code"]
    verify_checkout(checkout, code, binding["code_commit"], protected)
    _require_clean_pair(checkout)
    _launch_destination(store, record, task)


def stage_launch(store, record, task, checkout, protected, *, available=0):
    state = record["state"]
    if (_paused(state, task) or state.get("hold") not in (None, "Stopped work")
            or state.get("pending") or state["owners"].get(task) != state["intent"]["request"]
            or task in state.get("workers", {}) or state["intent"]["direct"]):
        raise ValueError("Inspect current ownership and pending operations")
    expected = record["binding"]["code_commit"]
    if (checkout["roots"] != record["roots"] or checkout["base"] != expected
            or checkout["project_commit"] != record["binding"]["project_commit"]):
        raise ValueError("Wrong worker base or repository")
    pending = dict(operation="launch", task=task, checkout=checkout)
    deferred = dict(state.get("deferred", {}))
    if task in deferred:
        if checkout != deferred.pop(task):
            raise ValueError("Return to the reserved launch checkout")
        _verify_launch_retry(store, record, task, checkout, protected, available)
        pending["attempt"] = record["generation"] + 1
        return _assign(store, record, verify={task}, pending=pending, deferred=deferred)
    verify_checkout(checkout, checkout["code"], expected, protected)
    _require_clean_pair(checkout)
    return _assign(store, record, verify={task}, pending=pending)


def confirm_launch(store, record, task, worker, *, attempt=None):
    state = record["state"]
    pending = state.get("pending") or {}
    if (pending.get("operation") != "launch" or pending["task"] != task
            or pending.get("attempt") != attempt or store.read() != record
            or state["owners"].get(task) != state["intent"]["request"]):
        raise ValueError("No matching pending launch")
    hold = state.get("hold")
    launch_hold = f"Verify host ownership of {task}"
    if not worker or worker in state["owners"].values():
        return record if hold else _save(store, record, hold=launch_hold)
    workers = dict(state.get("workers", {}))
    workers[task] = dict(checkout=pending["checkout"], stage="running")
    if worker.startswith("window:"):
        # A takeover replaces the owner. The task must return to the same session.
        workers[task]["session"] = worker.split(":")[1]
    if _paused(state, task):
        workers[task].update(stage="stopping", before_stop="running")
    if hold == launch_hold:
        hold = "Stopped work" if state.get("paused") else None
    return _assign(store, record, verify={task}, workers=workers, pending=None, hold=hold,
                 owners={**state["owners"], task: worker})


def recover_launch(store, record, request, pending, *, outcome, worker=None, protected=False, available=0):
    """Match the host's observation to the exact launch it inspected."""
    state = record["state"]
    if (store.read() != record or request != state["intent"]["request"]
            or not pending or pending != state.get("pending") or pending.get("operation") != "launch"):
        raise ValueError("Refresh the pending launch and confirm the host result again")
    task = pending["task"]
    if state["owners"].get(task) != request or task in state.get("workers", {}):
        raise ValueError("Verify the original task reservation")
    if outcome == "unknown":
        return confirm_launch(store, record, task, None, attempt=pending.get("attempt"))

    checkout = pending["checkout"]
    binding = record["binding"]
    code = checkout["code"]
    if (checkout["roots"] != record["roots"] or checkout["base"] != binding["code_commit"]
            or checkout["project_commit"] != binding["project_commit"]):
        raise ValueError("Check the original launch roots and revisions")
    if outcome == "existing":
        # A worker can commit while the host reply is in flight.
        verify_checkout(checkout, code, _git(code, "rev-parse", "HEAD"), protected)
        return confirm_launch(store, record, task, worker, attempt=pending.get("attempt"))

    if outcome != "absent" or worker is not None:
        raise ValueError("Confirm non-launch before retrying this task")
    hold = state.get("hold")
    if hold == f"Verify host ownership of {task}":
        hold = "Stopped work" if state.get("paused") else None
    if _paused(state, task):
        # The host confirmed absence. Keep the checkout for an explicit resume.
        deferred = {**state.get("deferred", {}), task: checkout}
        return _assign(store, record, verify=set(), pending=None, deferred=deferred, hold=hold)
    if hold not in (None, "Stopped work"):
        raise ValueError("Resolve the current hold before retrying this task")
    _verify_launch_retry(store, record, task, checkout, protected, available)

    # Only the caller that saves this new attempt may ask the host to start it.
    retry = dict(pending, attempt=record["generation"] + 1)
    return _assign(store, record, verify={task}, pending=retry, hold=hold)


def _check_results(checks, revision):
    if not checks or any(
            not c.get("command") or c.get("revision") != revision
            or type(c.get("status")) is not int or c["status"] != 0
            or type(c.get("count")) is not int or c["count"] < 1 for c in checks):
        raise ValueError("Require passing, nonempty checks for the tested revision")


def _update_worker(store, record, task, **fields):
    workers = dict(record["state"]["workers"])
    workers[task] = dict(workers[task], **fields)
    return _save(store, record, workers=workers)


def _test_history(code, worker, proof):
    """Use Git's task history, never a worker-supplied revision expression."""
    base, tip = worker["checkout"]["base"], proof["revision"]
    if not all(isinstance(value, str) and re.fullmatch(HASH, value) for value in (base, tip)):
        raise ValueError("Require full worker commit IDs")
    commits = _git(code, "rev-list", base + ".." + tip).splitlines()
    kind, test = proof.get("kind"), proof.get("test")
    fixes = proof.get("fixes", [])
    if not isinstance(fixes, list):
        raise ValueError("Expected an ordered list of test fixes")
    # Older records may only have the current proof or the proof before transfer.
    for earlier in (worker.get("test_history", {}), worker.get("proof", {}),
                    worker.get("previous_proof", {})):
        if earlier.get("test") is not None and earlier["test"] != test:
            raise ValueError("Keep the original test commit")
        prior = earlier.get("fixes", [])
        if fixes[:len(prior)] != prior:
            raise ValueError("Keep the approved test corrections in order")
    if kind == "setup" and commits != [tip]:
        raise ValueError("Require exactly one verified setup change")
    if kind in ("documentation", "setup", "verification"):
        if test is not None or fixes:
            raise ValueError("This task kind cannot supply test commits")
        if kind == "verification" and tip != base:
            raise ValueError("Verification must leave code unchanged")
        return commits
    if kind not in ("build", "tests-only"):
        raise ValueError("Unknown task kind")
    if kind == "build" and (not proof.get("sequence") or test == tip):
        raise ValueError("Require the sequence and separate test and implementation commits")

    # Membership excludes tags, abbreviations, options and commits outside
    # this task. Check ancestry too, since a merge can join parallel histories.
    previous = base
    corrections = [fix.get("commit") if isinstance(fix, dict) else fix for fix in fixes]
    for commit in [test, *corrections]:
        if (commit not in commits or commit == previous or
                subprocess.run(protected_git(code, "merge-base", "--is-ancestor", previous, commit)).returncode):
            raise ValueError("Require full test commit IDs in task history order")
        previous = commit
    return commits


# The record fields that a worker result saves before its implementation.
RED_FIELDS = {"build": ("Criterion", "Test", "Command", "Revision", "Expected", "Observed"),
              "tests-only": ("Behavior", "Test", "Command", "Revision", "Unchanged", "Defect", "Failure")}


def _evidence_fields(fields):
    if (not isinstance(fields, dict) or not fields
            or not all(isinstance(key, str) and re.fullmatch(r"[A-Z][A-Za-z]*", key) for key in fields)):
        raise ValueError("Supply named evidence fields")
    if fields.keys() & {"Batch", "Commits", "Implementation", "Earlier", "Later", "Stub"}:
        raise ValueError("Keep control fields separate from worker evidence")
    values = {key: _progress_text(value) for key, value in fields.items()}
    if any(" | " in value for value in values.values()):
        raise ValueError("Keep field separators out of evidence values")
    return values


def _task_fields(worker, proof):
    original = (worker.get("red") or {}).get("fields")
    if proof["kind"] != "tests-only":
        return original or proof.get("evidence") or {}
    # Keep the original test ID, but require a new demonstration after a fix.
    fields = proof.get("evidence") if proof.get("fixes") else original or proof.get("evidence")
    if (not fields or fields.get("Revision") != proof["revision"]
            or any(not fields.get(k) for k in RED_FIELDS["tests-only"])
            or original and any(original.get(k) != fields[k] for k in ("Test", "Command"))):
        raise ValueError("Repeat the tests-only proof on the final correction")
    return {k: fields[k] for k in RED_FIELDS["tests-only"]}


def _test_references(root, names, proof):
    revisions = [proof["test"], *(fix["commit"] if isinstance(fix, dict) else fix
                                  for fix in proof.get("fixes", []))]
    if proof["kind"] == "tests-only" and proof["revision"] != revisions[-1]:
        raise ValueError("Verify the final test revision")
    remaining = {name.strip() for name in names.split(";")}
    if any(not name or name.endswith(":") or any(not part.strip() for part in re.split(r"::|\.", name))
           for name in remaining):
        raise ValueError("Invalid test reference")
    files = set()
    for rev in revisions:
        paths = _git(root, "diff-tree", "--no-commit-id", "--name-only", "-z",
                     "--no-renames", "-r", "-m", "--root", rev, "--")
        files.update(paths.split("\0")[:-1])
    for path in files:
        entry = _git(root, "--literal-pathspecs", "ls-tree", revisions[-1], "--", path)
        if not entry.startswith(("100644 blob ", "100755 blob ")):
            continue
        content = subprocess.check_output(protected_git(root, "cat-file", "blob", entry.split()[2])).decode(errors="replace")
        for name in list(remaining):
            leaf = re.split(r"::|\.", name)[-1]
            if re.search(r"(?<!\w)" + re.escape(leaf) + r"(?!\w)", content):
                remaining.remove(name)
    if remaining:
        raise ValueError("Missing test reference at the final correction")


def _read_red(project, team, record, task, revision):
    from pr_candidate import required_checks
    key = record["binding"]["feature"].split("/")[1][:3] + " " + task
    return required_checks(project, team).get(key, {}).get("red")


def _expected_failure(store, record, task, revision, fields):
    from pr_candidate import red_result
    selection = record["binding"]["required_checks"][task]
    result = red_result(selection, _read_red(store.project, store.team, record, task, revision), revision)
    if fields is not None:
        count = result["count"]
        observed = "1 failure" if count == 1 else f"{count} failures"
        if (fields.get("Test") != result["test"] or fields.get("Command") != result["command"]
                or fields.get("Expected") != result["failure"] or fields.get("Observed") != observed):
            raise ValueError("record the expected failure for the selected test")
    return result


def save_red(store, record, task, owner, commit, fields):
    """Save a worker's failing result after its test commit and before any implementation."""
    _require_mutable(record, task)
    state = record["state"]
    worker = state.get("workers", {}).get(task)
    if store.read() != record or not worker or state["owners"].get(task) != owner or worker["stage"] != "running":
        raise ValueError("Confirm the current worker and its owner")
    if not isinstance(commit, str) or not re.fullmatch(HASH, commit):
        raise ValueError("Require the full test commit ID")
    red = dict(commit=commit, fields=_evidence_fields(fields))
    if "Expected" in fields or "Observed" in fields:
        _expected_failure(store, record, task, commit, fields)
    if worker.get("red"):
        if worker["red"] != red:
            raise ValueError("Keep the saved Red fields of the first test commit")
        return record
    checkout = worker["checkout"]
    _require_clean_pair(checkout)
    # Git shows that no implementation commit follows the test commit yet.
    if (_git(checkout["code"], "rev-parse", "HEAD") != commit
            or commit not in _git(checkout["code"], "rev-list", checkout["base"] + "..HEAD").splitlines()):
        raise ValueError("Save Red only at the test commit, before any implementation commit")
    return _update_worker(store, record, task, red=red)


def _read_primary(project, team, record, task, revision):
    """Read host evidence separately from the worker and combined reports."""
    from pr_candidate import required_checks
    key = record["binding"]["feature"].split("/")[1][:3] + " " + task
    entry = required_checks(project, team).get(key, {})
    for result in [entry.get("primary"), *entry.get("merges", [])]:
        if result and result["revision"] == revision:
            return result
    raise ValueError("missing independent primary test result")


def _primary(project, team, record, task, revision, checks):
    from pr_candidate import primary_result
    result = _read_primary(project, team, record, task, revision)
    primary_result(record["binding"]["required_checks"][task], result, revision)
    if result["command"] not in {c["command"] for c in checks}:
        raise ValueError("primary command missing from checks")
    return result


def _require_commands(record, task, checks, revision, red=None):
    """The coordinator records the selection before worker results arrive."""
    selection = record["binding"].get("required_checks", {}).get(task, {})
    test, command, also = (selection.get(key) for key in ("test", "command", "also"))
    if (not isinstance(test, str) or not test.strip() or not isinstance(command, str) or not command.strip()
            or not isinstance(also, list) or not all(isinstance(c, str) and c.strip() for c in also)):
        raise ValueError("Restore the required checks from the approved task")
    if red is not None and (red.get("Test"), red.get("Command")) != (test, command):
        raise ValueError("The required test differs from the failing result")
    ran = {c["command"] for c in checks}
    observed = selection.get("observed", {})
    matched = command in ran or (observed.get("revision") == revision and observed.get("test") == test
                                 and observed.get("command") in ran)
    if not matched or not set(also) <= ran:
        raise ValueError("Incomplete evidence. Repeat the required test, callers and lint before integration")


def _prior_scope(project, code, binding, revision):
    """Use the coordinator's approved pair captured before launching the worker."""
    path = binding["feature"] + "/spec.md"
    workflow, baseline = binding["project_commit"], binding["code_commit"]
    try:
        approval = _git(project, "log", "-1", "--format=%H", "--grep=^Approval: user$", workflow, "--", path)
        if (not approval or baseline == revision
                or _git(project, "rev-parse", approval + ":" + path) != _git(project, "rev-parse", workflow + ":" + path)):
            raise ValueError
        _git(code, "merge-base", "--is-ancestor", baseline, revision)
    except (ValueError, subprocess.CalledProcessError):
        raise ValueError("Restore the approved scope and earlier registered revision") from None
    return dict(workflow=approval, code=baseline, implementation=revision)


def _setup_evidence(store, record, task, proof):
    from pr_candidate import required_checks
    feature = record["binding"]["feature"]
    key = feature.split("/")[1][:3] + " " + task
    setup = required_checks(store.project, store.team).get(key, {}).get("setup")
    fields = proof.get("evidence", {})
    if (not setup or setup["command"] != fields.get("Check")
            or setup["command"] not in {c["command"] for c in proof["checks"]}
            or setup["before"]["observation"] != fields.get("Before")
            or setup["after"]["observation"] != fields.get("After")
            or setup["after"]["revision"] != proof["revision"]):
        raise ValueError("repeat the approved setup demonstration")
    path = feature + "/tasks.md"
    approved = setup["approval"]
    if (not re.search(r"(?m)^Approval: user$", _git(store.project, "show", "-s", "--format=%B", approved))
            or _git(store.project, "merge-base", "--is-ancestor", approved, record["binding"]["project_commit"])):
        raise ValueError("restore setup approval before collection")
    text = _git(store.project, "show", approved + ":" + path)
    section = re.search(rf"(?ms)^## {task}:.*?(?=^## |\Z)", text)
    if (not section or re.findall(r"(?m)^- Tests: (.+)$", section[0]) != [setup["command"]]
            or re.search(r"(?m)^- Criteria:.*AC[0-9]", section[0])):
        raise ValueError("check the approved setup task")
    return setup


def _exception_outcome(kind, fields):
    if kind == "setup" and (fields.get("Result") != "pass" or not fields.get("Before")
                            or not fields.get("After")):
        raise ValueError("setup requires a successful final demonstration")
    if kind == "documentation" and fields.get("Checks") not in ("pass", "none available"):
        raise ValueError("Documentation proof requires passing checks or none available")
    if kind == "tests-only" and (fields.get("Unchanged") != "pass" or
                                 not re.fullmatch(r"fail|[1-9]\d* failures?", fields.get("Failure", ""))):
        raise ValueError("Tests-only proof requires a pass and an expected failure")
    if kind == "verification" and fields and fields.get("Result") != "pass":
        raise ValueError("Verification proof requires a passing result")


def collect(store, record, task, owner, proof, *, approved):
    """The main agent confirms the scope and effective controls before collection."""
    _require_mutable(record, task)
    state = record["state"]
    worker = state["workers"][task]
    if (approved is not True or state["owners"].get(task) != owner
            or worker["stage"] != "running" or proof.get("task") != task
            or not proof.get("decisions")):
        raise ValueError("Confirm the current worker, task and approvals")
    if worker.get("required_scope"):
        if (proof.get("scope") != worker["required_scope"]
                or proof.get("project_commit") != worker["approved_revision"]):
            raise ValueError("Repeat checks against the reassessed scope and revision")
    checkout = worker["checkout"]
    revision = proof["revision"]
    verify_checkout(checkout, proof["cwd"], revision, approved)
    _check_results(proof.get("checks"), revision)
    code = checkout["code"]
    base = checkout["base"]
    _require_clean_pair(checkout)
    commits = _test_history(code, worker, proof)
    required = RED_FIELDS.get(proof.get("kind"))
    if required and store.project != store.team:
        red = worker.get("red") or {}
        if red.get("commit") != proof.get("test") or not all(red.get("fields", {}).get(key) for key in required):
            raise ValueError("Save the Red fields of this test commit before collection")
    if proof["kind"] == "build":
        _prior_scope(store.project, code, record["binding"], revision)
    _exception_outcome(proof["kind"], _task_fields(worker, proof))
    if proof["kind"] == "setup":
        _setup_evidence(store, record, task, proof)
    if required:
        fields = worker["red"]["fields"] if store.project != store.team else None
        _require_commands(record, task, proof["checks"], revision, fields)
        if proof["kind"] == "build":
            _expected_failure(store, record, task, proof["test"], fields)
        _test_references(code, record["binding"]["required_checks"][task]["test"], proof)
        _primary(store.project, store.team, record, task, revision, proof["checks"])
    changes = _git(code, "diff", "--no-renames", "--name-only", "-z", base, revision).split("\0")
    return _update_worker(store, record, task, stage="ready", proof=proof, recheck=False,
                          test_history=dict(test=proof.get("test"), fixes=proof.get("fixes", [])),
                          changes=list(filter(None, changes)), commits=commits)


def ask(store, record, tasks, question, scope):
    workers = dict(record["state"]["workers"])
    if not question or not scope or not tasks:
        raise ValueError("Identify the decision and its affected scope")
    for task in tasks:
        _require_mutable(record, task)
        worker = workers[task]
        if worker["stage"] not in ("running", "ready") or scope in worker.get("answers", {}):
            raise ValueError("Recheck the current task and previous decisions")
        workers[task] = dict(worker, scope=scope, question=question, stage="waiting")
    return _save(store, record, workers=workers)


def reassess(store, record, tasks, previous, question, scope, *, project_commit, approved):
    """Reopen a decision group only after the coordinator verifies all affected inputs."""
    state = record["state"]
    workers = dict(state["workers"])
    affected = {key for key, item in workers.items()
                if item.get("scope") == previous or previous in item.get("answers", {})}
    if (approved is not True or not previous or not scope or not question or not affected
            or set(tasks) != affected or len(tasks) != len(affected) or state.get("pending")
            or store.read() != record or not any(workers[key]["stage"] in ("blocked", "reassess")
                                                 for key in affected)):
        raise ValueError("Verify the complete affected group and its new approval")
    project, team = store.project, store.team
    binding = record["binding"]
    if any(workers[key]["stage"] == "reassess" for key in affected) and project_commit == binding["project_commit"]:
        raise ValueError("Verify the revised project commit before reassessing")
    if (Recovery(store.path.parent, project, team).identities != record["roots"]
            or _git(project, "rev-parse", "HEAD") != project_commit
            or _git(team, "branch", "--show-current") != binding["target"]
            or (project != team and _git(project, "branch", "--show-current") != "main")):
        raise ValueError("Recheck the approved repository pair and revision")
    feature = binding["feature"]
    from pr_candidate import current_work
    current = current_work((project / "CLAUDE.md").read_text())
    if f"- Spec: {feature}" not in current.splitlines():
        raise ValueError("Active feature changed")
    approved_set = approved_tasks(project)
    for name in ("spec.md", "plan.md", "tasks.md"):
        path = feature + "/" + name
        expected = _git(project, "show", project_commit + ":" + path)
        actual = (project / path).read_text().strip()
        if _approval_scope(name, expected, tasks) != _approval_scope(name, actual, tasks):
            raise ValueError(f"Uncommitted approval inputs in {name}")

    for key in tasks:
        item = workers[key]
        if (key not in approved_set or approved_set[key][0] or _paused(state, key)
                or item["stage"] not in ("blocked", "reassess", "waiting", "running", "ready")
                or item.get("scope") not in (None, previous) or scope in item.get("answers", {})
                or scope == previous or not state["owners"].get(key)):
            raise ValueError(f"Recheck scope and ownership of {key}")
        checkout = dict(item["checkout"], project_commit=project_commit)
        tip = _git(checkout["code"], "rev-parse", "HEAD")
        verify_checkout(checkout, checkout["code"], tip, approved)
        if project != team:
            _require_clean(checkout["project"], "Companion")
        if project == team and subprocess.run(
                ["git", "-C", checkout["code"], "merge-base", "--is-ancestor", project_commit, tip]).returncode:
            raise ValueError(f"Apply the approved revision to {key} before reassessment")
        updated = dict(item, stage="waiting", question=question, scope=scope, checkout=checkout,
                       required_scope=scope, approved_revision=project_commit, recheck=True)
        if "proof" in updated:
            updated["previous_proof"] = updated.pop("proof")
        workers[key] = updated
    revised = dict(binding, project_commit=project_commit)
    if project == team:
        revised["code_commit"] = project_commit
    return store.save(record, revised, dict(state, workers=workers))


def answer(store, record, choices):
    if not isinstance(choices, dict) or not choices or store.read() != record:
        raise ValueError("Clarify which pending questions the reply addresses")
    original = record["state"]["workers"]
    workers = dict(original)
    for task, (scope, choice) in choices.items():
        _require_mutable(record, task)
        worker = workers[task]
        prior = worker.get("answers", {})
        if worker.get("required_scope"):
            if scope not in (worker.get("scope"), worker["required_scope"]):
                raise ValueError("Decision belongs to an earlier scope")
            if worker.get("scope") == scope and _git(store.project, "rev-parse", "HEAD") != record["binding"]["project_commit"]:
                raise ValueError("Recheck the changed project before applying this decision")
        if choice and prior.get(scope) == choice:
            continue
        if not choice or worker.get("scope") != scope or worker["stage"] != "waiting":
            raise ValueError("Missing or changed decision scope")
        stage = {"decline": "blocked", "revise": "reassess"}.get(choice, "running")
        workers[task] = dict(worker, answers={**prior, scope: choice}, stage=stage,
                             scope=None, question=None)
    return record if workers == original else _save(store, record, workers=workers)


def _ordinary_index(path):
    # S marks skip-worktree and lowercase tags mark assume-unchanged.
    # Only ordinary cached files are safe for status checks and removal.
    listing = subprocess.check_output(protected_git(path, "ls-files", "-v", "-z"))
    entries = listing.split(b"\0")
    return not entries.pop() and all(entry.startswith(b"H ") and len(entry) > 2 for entry in entries)


def _require_clean(path, label, *, untracked="all", ignored=False):
    """Read the checkout's own index without refreshing it or clearing flags."""
    try:
        if not _ordinary_index(path):
            raise ValueError(f"{label} index may hide edits in {path}. Recheck the checkout.")
        options = ["--ignored"] if ignored else []
        if _git(path, "--no-optional-locks", "status", "--porcelain", *options,
                "--untracked-files=" + untracked, "--ignore-submodules=none"):
            raise ValueError(f"{label} edits in {path}. Recheck the checkout.")
    except (OSError, subprocess.CalledProcessError) as error:
        raise ValueError(f"Cannot inspect {label} at {path}. Recheck the checkout.") from error


def _require_clean_pair(checkout):
    _require_clean(checkout["code"], "Worker")
    if checkout["project"] != checkout["code"]:
        _require_clean(checkout["project"], "Companion")


def _evidence_issue(worker):
    """Check live inputs without refreshing either checkout's index."""
    try:
        info = worker["checkout"]
        for key in ("code", "project"):
            if not Path(info[key]).is_dir():
                return f"Missing {key} checkout: {info[key]}"
        proof = worker.get("proof")
        if proof is None and worker["stage"] != "ready":
            verify_checkout(info, info["code"], info["base"], True)
            return None
        verify_checkout(info, proof["cwd"], proof["revision"], True)
        _check_results(proof["checks"], proof["revision"])
        _test_history(info["code"], worker, proof)
        _require_clean_pair(info)
        return None
    except (KeyError, TypeError, OSError, ValueError, subprocess.CalledProcessError) as error:
        return f"Cannot verify worker evidence: {error}"


def status(store, eligible=()):
    record = store.read()
    if record is None:
        return {"tasks": {}, "eligible": list(eligible)}
    state, binding = record["state"], record["binding"]
    tasks = {}
    for task in state["selected"]:
        worker = state.get("workers", {}).get(task, {})
        info = worker.get("checkout")
        proof = worker.get("proof", {})
        stage = worker.get("stage", "reserved")
        if _paused(state, task) and stage != "integrated":
            pending = state.get("pending") or {}
            if not worker:
                stage = "stopping" if pending.get("task") == task else "stopped"
            elif stage != "stopped":
                stage = "stopping"
        issue = _evidence_issue(worker) if stage != "integrated" and (info or proof or stage == "ready") else None
        tasks[task] = dict(owner=state["owners"].get(task), stage=stage,
                           question=worker.get("question"), stale=bool(issue),
                           result=proof.get("checks"), blocker=issue or worker.get("blocker"),
                           next_action="restore inputs and recheck the worker" if issue else {
                               "waiting": "answer question", "ready": "verify integration",
                               "blocked": "resolve blocker", "reassess": "recheck scope",
                               "integrated": "check progress", "stopped": "resume",
                               "stopping": "confirm inactivity"
                           }.get(stage, "inspect worker"))
    pending = state.get("pending") or {}
    if pending.get("operation") in ("advance", "progress") and _verification_pending(record):
        for key in pending["selected"]:
            tasks[key]["blocker"] = tasks[key]["blocker"] or "Verification incomplete"
            tasks[key]["next_action"] = ("preserve pending progress and inspect verification"
                                         if pending["operation"] == "progress" else
                                         "reconcile and repeat verification before saving progress")
    return dict(tasks=tasks, eligible=list(eligible), mode=binding["mode"],
                target=binding["target"], hold=state.get("hold"), pending=state.get("pending"))


def focus(store, task=None):
    record = store.read()
    view = status(store)
    if task is None:
        return dict(view, focus=None)
    if not record or task not in record["state"].get("workers", {}) or store.read() != record:
        raise ValueError("Refresh status before focusing on this worker")
    return dict(view, focus=task, detail=record["state"]["workers"][task])


def transfer(store, record, task, owner, *, inactive):
    _require_mutable(record, task)
    state = record["state"]
    worker = state["workers"][task]
    if (_paused(state, task) or not owner or task not in state["owners"] or owner in state["owners"].values()
            or worker["stage"] in ("integrated", "blocked", "reassess")
            or worker.get("destination", owner) != owner):
        raise ValueError("Check the current owner and pending transfer")
    if inactive is not True:
        waiting = dict(worker, stage="transferring", destination=owner, blocker="Confirm prior writer stopped")
        return _assign(store, record, verify={task}, workers={**state["workers"], task: waiting})
    updated = dict(worker, stage="manual" if owner == "developer" else "running",
                   recheck=True, blocker=None)
    if updated.get("question"):
        updated["stage"] = "waiting"
    updated.pop("destination", None)
    if "proof" in updated:
        updated["previous_proof"] = updated.pop("proof")
    return _assign(store, record, verify={task}, workers={**state["workers"], task: updated},
                 owners={**state["owners"], task: owner})


def stop(store, record, task=None, *, inactive):
    state = record["state"]
    workers = dict(state.get("workers", {}))
    stopped = set(state.get("paused", ()))
    for key in state["selected"] if task is None else [task]:
        if key not in state["selected"]:
            raise ValueError("Task outside this batch")
        item = workers.get(key)
        if item and item["stage"] == "integrated":
            continue
        stopped.add(key)
        if item:
            workers[key] = dict(item, before_stop=item.get("before_stop", item["stage"]),
                                stage="stopped" if key in inactive else "stopping")
    return _save(store, record, workers=workers, paused=sorted(stopped),
                 stopped=task is None or state.get("stopped", False),
                 hold=state.get("hold") or "Stopped work")


def resume(store, record, binding, owners, task=None, *, verified):
    state = record["state"]
    if (verified is not True or binding != record["binding"] or store.read() != record
            or state.get("pending") or (task and task not in state["selected"])):
        raise ValueError("Reconcile ownership, pending operations and current inputs first")
    paused = set(state.get("paused", ()))
    targets = paused if task is None else paused.intersection([task])
    if not targets:
        return record
    workers = dict(state.get("workers", {}))
    current = dict(state["owners"])
    for key in targets:
        if key in state.get("deferred", {}):
            _launch_destination(store, record, key)
        if key not in workers:
            continue
        item = dict(workers[key])
        if item["stage"] != "stopped":
            raise ValueError(f"Confirm inactivity of {key}")
        info = item["checkout"]
        root = Path(info["code"])
        if not root.is_dir():
            raise ValueError(f"Missing worktree for {key}: {root}")
        revision = _git(root, "rev-parse", "HEAD")
        verify_checkout(info, root, revision, verified)
        saved = item.get("red")
        if saved and ("Expected" in saved["fields"] or "Observed" in saved["fields"]):
            _expected_failure(store, record, key, saved["commit"], saved["fields"])
        stage = item.pop("before_stop")
        if stage == "ready" and _evidence_issue(item):
            raise ValueError(f"Stale proof for {key}. Recheck the worker result.")
        if stage in ("running", "waiting"):
            if not owners.get(key) or owners[key] in current.values():
                raise ValueError(f"Confirm a fresh owner for {key}")
            current[key] = owners[key]
        workers[key] = dict(item, stage=stage)
    remaining = paused - targets
    hold = state.get("hold")
    if not remaining and hold == "Stopped work":
        hold = None
    return _assign(store, record, verify=targets, workers=workers, owners=current, paused=sorted(remaining),
                 stopped=bool(remaining and state.get("stopped")), hold=hold)


def choose(record, ids=(), *, automatic=False, approved, requires=None, integrated=()):
    """Read-only eligibility. The coordinator supplies current scope decisions."""
    state, binding = record["state"], record["binding"]
    ready, blockers = [], {}
    done = set(integrated)
    for task in state["selected"]:
        worker = state.get("workers", {}).get(task, {})
        stage = worker.get("stage", "reserved")
        if stage == "integrated":
            done.add(task)
            continue
        if _paused(state, task):
            blockers[task] = "stopped"
            continue
        if stage != "ready":
            blockers[task] = stage
            continue
        issue = _evidence_issue(worker)
        if issue:
            blockers[task] = issue
        elif task not in approved:
            blockers[task] = "approval required"
        else:
            ready.append(task)

    def ordered(tasks):
        result = []
        remaining = list(tasks)
        while remaining:
            current = [t for t in remaining if t in ready
                       and set((requires or {}).get(t, ())) <= done.union(result)]
            if not current:
                break
            result.extend(current)
            remaining = [t for t in remaining if t not in current]
        return result

    eligible = ordered(ready)
    for task in ready:
        if task not in eligible:
            blockers[task] = "unmet prerequisites"
    selected = []
    if automatic:
        if binding["mode"] == "auto" and not blockers and not state.get("hold") and not state.get("pending"):
            selected = eligible
    elif ids:
        if len(set(ids)) != len(ids) or any(t not in state["selected"] for t in ids):
            raise ValueError("Choose distinct tasks from this batch")
        wanted = [t for t in ids if t not in done]
        selected = ordered(wanted)
        if len(selected) != len(wanted):
            subset = selected or eligible
            option = "/anchor parallel integrate " + " ".join(subset) if subset else "/anchor parallel status"
            raise ValueError(f"Check prerequisites and blockers {blockers}. Try {option}")
    return dict(target=binding["target"], ready=eligible, selected=selected, blockers=blockers)


def _verify_combined(record, candidate):
    if candidate["project"] == candidate["code"] and candidate["project_commit"] != candidate["revision"]:
        raise ValueError("Recheck the standalone combined revision")
    checkout = dict(candidate, roots=record["roots"], branch="")
    verify_checkout(checkout, checkout["code"], checkout["revision"], True)
    _require_clean_pair(checkout)


def combine(record, project, team, parent, ids, check, *, approved, requires, integrated):
    """Run a trusted check callback on the combined worktree. Leave the target alone."""
    from pr_candidate import snapshot_roots, team_repo
    project, team, parent = map(Path, (project, team, parent))
    binding = record["binding"]
    selected = choose(record, ids, approved=approved, requires=requires,
                      integrated=integrated)["selected"]
    if (not selected or parent.resolve() != parent or within(parent, project) or within(parent, team)
            or team_repo(project) != team or _git(team, "branch", "--show-current") != binding["target"]):
        raise ValueError("Check the selected tasks, roots and destination")
    for root, identity in zip((project, team), record["roots"]):
        info = Path(_git(root, "rev-parse", "--path-format=absolute", "--git-common-dir")).stat()
        if [info.st_dev, info.st_ino] != identity:
            raise ValueError("Different repository")
    base = _git(team, "rev-parse", "HEAD")
    project_base = _git(project, "rev-parse", "HEAD")
    if subprocess.run(["git", "-C", team, "merge-base", "--is-ancestor",
                        binding["code_commit"], base]).returncode:
        raise ValueError("Destination history changed")
    pair, code = snapshot_roots((project, team), parent)
    parent.mkdir(mode=0o700)
    if project != team:
        pair.parent.mkdir(parents=True, exist_ok=True)
        _git(project, "worktree", "add", "-q", "--detach", pair, project_base)
    code.parent.mkdir(parents=True, exist_ok=True)
    _git(team, "worktree", "add", "-q", "--detach", code, base)
    registrations = _registrations(dict(project=str(pair), code=str(code)), record["roots"])
    intermediate = []
    previous = base
    for index, task in enumerate(selected, 1):
        tip = record["state"]["workers"][task]["proof"]["revision"]
        try:
            _git(code, "merge", "--no-edit", "--ff", tip)
        except subprocess.CalledProcessError as error:
            raise ValueError(f"Cannot combine {task}. Inspect {code}") from error
        revision = _git(code, "rev-parse", "HEAD")
        merged = revision not in (previous, tip)
        previous = revision
        if index < len(selected) and not merged:
            continue
        project_commit = project_base if project != team else revision
        candidate = dict(base=base, revision=revision, project_commit=project_commit, registrations=registrations,
                         selected=selected[:index], code=str(code), project=str(pair),
                         target=binding["target"], source=record["checksum"],
                         live_roots=[str(project.resolve()), str(team.resolve())])
        _verify_combined(record, candidate)
        report = check(pair, code, revision, tuple(selected[:index]))
        _check_results(report.get("checks"), revision)
        if report.get("project_commit") != project_commit:
            raise ValueError("Combined inputs changed or wrong project revision")
        _verify_combined(record, candidate)
        for key in selected[:index]:
            if record["state"]["workers"][key]["proof"]["kind"] in RED_FIELDS:
                _require_commands(record, key, report["checks"], revision)
                _primary(project, team, record, key, revision, report["checks"])
        if index == len(selected):
            return dict(candidate, report=report, intermediate=intermediate)
        intermediate.append(dict(revision=revision, checks=_progress_checks(report["checks"], revision, code)))


def _progress_files(original, current, selected, feature):
    """Apply only the selected task sections. Accept exact replay after a partial save."""
    from pr_candidate import current_work
    tasks, plan, pointer = current
    def progress_body(text):
        lines = current_work(text).splitlines(keepends=True)
        return [None if re.fullmatch(r"- Task: (?:none|T[1-9]\d*)\n?", line) else
                False if re.fullmatch(rf"- Next: /anchor (?:build T[1-9]\d*|review {re.escape(feature)})\n?", line)
                else line for line in lines]
    if progress_body(pointer) != progress_body(original[2]):
        raise ValueError("Reconcile changed progress instructions before saving")
    for key, worker in selected.items():
        proof = worker["proof"]
        pattern = rf"(?ms)^## {key}: ([^\n]+)\n.*?(?=^## |\Z)"
        match = re.search(pattern, original[0])
        active = re.search(pattern, tasks)
        if not match or not active or "- Done: no" not in match[0].splitlines():
            raise ValueError(f"Check original task {key}")
        updated = re.sub(r"(?m)^- Done: no$", "- Done: yes", match[0])
        test = proof.get("test")
        if test:
            recorded = re.findall(r"(?m)^- Test commit: (.*)$", updated)
            if recorded and recorded not in (["none"], ["pending"], [test]):
                raise ValueError(f"Keep the original test commit for {key}")
            updated = re.sub(r"(?m)^- Test commit: (?:none|pending)$", "- Test commit: " + test, updated)
            if "- Test commit:" not in updated:
                updated = updated.replace("- Done: yes", f"- Test commit: {test}\n- Done: yes")
        fixes = proof.get("fixes")
        if fixes:
            line = "- Test fixes: " + json.dumps(fixes, ensure_ascii=False)
            recorded = re.findall(r"(?m)^- Test fixes: .*$", updated)
            if recorded and recorded not in (["- Test fixes: none"], [line]):
                raise ValueError(f"Keep the existing test corrections for {key}")
            if recorded:
                updated = updated.replace(recorded[0], line)
            else:
                updated = updated.replace("- Done: yes", line + "\n- Done: yes")
        if active[0] not in (match[0], updated):
            raise ValueError(f"Concurrent edit to {key}")
        tasks = tasks[:active.start()] + updated + tasks[active.end():]
        if not proof.get("sequence"):
            continue
        title = f"### {key}: {match[1]}"
        sequence = proof["sequence"].strip()
        if sequence.startswith("sequenceDiagram"):
            sequence = "```mermaid\n" + sequence + "\n```"
        diagram = f"{title}\n\nImplemented behavior\n\n{sequence}"
        before, label, rest = plan.partition("## Task sequences\n")
        if not label:
            before, label = plan.rstrip() + "\n\n", "## Task sequences\n"
        body, suffix, tail = rest.partition("\n## ")
        section = rf"(?ms)^### {key}: .*?(?=^### |\Z)"
        entry = re.search(section, body)
        if entry:
            prior = re.search(section, original[1].partition(label)[2].partition("\n## ")[0])
            if entry[0].rstrip() != diagram and (not prior or prior[0] != entry[0]):
                raise ValueError(f"Concurrent sequence edit to {key}")
            body = body[:entry.start()] + diagram + "\n\n" + body[entry.end():]
        else:
            body = body.rstrip() + "\n\n" + diagram
        plan = before + label + body.rstrip() + "\n" + suffix + tail

    pending = [task for task, body in re.findall(
        r"(?ms)^## (T\d+): (.*?)(?=^## |\Z)", tasks.partition("\n## Reviews")[0])
        if "- Done: no" in body.splitlines()]
    next_task = pending[0] if pending else "none"
    command = f"build {next_task}" if pending else f"review {feature}"
    prefix, marker, rest = pointer.partition("## Current work\n")
    body, suffix, tail = rest.partition("\n## ")
    for key in selected:
        if f"- Task: {key}" in body.splitlines():
            body = re.sub(rf"(?m)^- Task: {key}$", f"- Task: {next_task}", body)
            body = re.sub(rf"(?m)^- Next: /anchor build {key}$", f"- Next: /anchor {command}", body)
    return tasks, plan, prefix + marker + body + suffix + tail


def _progress_commit(project, branch, head, paths, planned, message, store, record):
    """Commit only generated bytes. Keep unrelated work and the normal index separate."""
    import tempfile
    with tempfile.TemporaryDirectory() as directory:
        env = dict(os.environ, GIT_INDEX_FILE=str(Path(directory) / "index"))
        def stage(*args, data=None):
            return subprocess.check_output(["git", "-C", project, *args], input=data, env=env)
        stage("read-tree", head)
        modes = {entry.split("\t")[1]: entry.split()[0] for entry in _progress_entries(project, head, paths)}
        for path, text in zip(paths, planned):
            blob = stage("hash-object", "-w", "--stdin", data=text.encode()).decode().strip()
            stage("update-index", "--cacheinfo", modes[path], blob, path)
        tree = stage("write-tree").decode().strip()
        # commit-tree lets us supply the verified parent. Run the commit hooks
        # explicitly against the generated index before publishing its tree.
        note = Path(directory) / "message"
        note.write_bytes(message.encode())
        stage("hook", "run", "--ignore-missing", "pre-commit")
        stage("hook", "run", "--ignore-missing", "prepare-commit-msg", "--", str(note), "message")
        stage("hook", "run", "--ignore-missing", "commit-msg", "--", str(note))
        if note.read_bytes().strip() != message.encode() or stage("write-tree").decode().strip() != tree:
            raise ValueError("Commit hook changed progress evidence")
        signing = _git(project, "config", "--bool", "--default=false", "commit.gpgSign")
        flags = ["-S"] if signing == "true" else []
        revision = stage("commit-tree", tree, "-p", head, *flags, "-F", str(note)).decode().strip()
        if store.read() != record:
            raise ValueError("Check ownership before committing progress")
        _destination_default(store, record, record["binding"]["target"])
        if _git(project, "symbolic-ref", "-q", "HEAD") != branch:
            raise ValueError("Project branch changed before progress save")
        try:
            guard = nullcontext()
            pending = record["state"]["pending"]
            if project != store.team and any(
                    record["state"]["workers"][key]["proof"]["kind"] == "verification"
                    for key in pending["selected"]):
                target = record["binding"]["target"]
                guard = _prepared_ref(store.team, f"verify refs/heads/{target} {pending['revision']}",
                                      "Recheck the team revision before saving verification")
            with guard:
                _git(project, "update-ref", "-m", "Record integrated task progress", branch, revision, head)
        except subprocess.CalledProcessError as error:
            raise ValueError("Progress update refused. Recheck the branch and pending work") from error
        subprocess.run(["git", "-C", project, "hook", "run", "--ignore-missing", "post-commit"], env=env)
        return revision


def _progress_entries(project, revision, paths):
    """Match Git's index format, including file mode and merge stage."""
    return _git(project, "ls-tree", "-r", "--format=%(objectmode) %(objectname) 0%x09%(path)",
                revision, "--", *paths).splitlines()


def _progress_text(value, *, diagram=False):
    """Reject ambiguous host paths rather than guessing how to redact required proof."""
    if not isinstance(value, str) or not value.strip():
        raise ValueError("Supply nonempty text for permanent evidence")
    text = value.replace("\n", " ") if diagram else value
    if (not text.isprintable() or "\\" in text
            or re.search(r"(?<![\w.-])/|//|\.\./|~/|%[0-9a-fA-F]{2}|\$[{(]?(?:HOME|TMPDIR|PWD)\b", text)
            or re.search(r"(?<![\w.-])-{1,2}[A-Za-z][\w.-]*/", text)
            or re.search(r"/(?:Users|home|private|tmp|var|Volumes)/", text)):
        raise ValueError("Supply safe project-relative evidence before recording progress")
    return value


def _progress_checks(checks, revision, root):
    _check_results(checks, revision)
    result = []
    for check in checks:
        command = check["command"]
        if not isinstance(command, str) or type(check["status"]) is not int:
            raise ValueError("Supply a reproducible command and numeric status")
        # Only a complete path prefix from this check's code checkout is portable.
        prefix = r"(?<![\w./-])" + re.escape(str(root)) + r"(?=/|$|[\s'\"])"
        command = re.sub(prefix, ".", command)
        result.append(dict(command=_progress_text(command), revision=revision,
                           count=check["count"], status=check["status"]))
    return result


def _progress_evidence(team, key, item, revision):
    """Project private results into the fields used by both files and commit messages."""
    proof = item["proof"]
    commits = _test_history(team, item, proof)
    tip = proof["revision"]
    checkout = item["checkout"]
    changes = _git(team, "diff", "--no-renames", "--name-only", "-z", checkout["base"], tip)
    paths = list(filter(None, changes.split("\0")))
    if (not re.fullmatch(r"T[1-9]\d*", key) or proof.get("task") != key
            or commits != item["commits"] or paths != item["changes"]
            or subprocess.run(protected_git(team, "merge-base", "--is-ancestor", tip, revision)).returncode):
        raise ValueError("Recheck task identity, history and changed paths")
    decisions = proof.get("decisions")
    if not isinstance(decisions, list) or not decisions:
        raise ValueError("Supply approved decision summaries")
    public = dict(task=key, kind=proof["kind"], revision=tip, test=proof.get("test"),
                  decisions=[_progress_text(value) for value in decisions],
                  checks=_progress_checks(proof["checks"], tip, checkout["code"]))
    evidence = _task_fields(item, proof)
    _exception_outcome(proof["kind"], evidence or {})
    if evidence:
        public["evidence"] = _evidence_fields(evidence)
    if proof.get("sequence"):
        public["sequence"] = _progress_text(proof["sequence"], diagram=True)
    if proof.get("fixes"):
        public["fixes"] = [
            dict(commit=fix["commit"], reason=_progress_text(fix.get("reason")))
            if isinstance(fix, dict) else fix for fix in proof["fixes"]]
    # Only the exact list obtained from Git above is authoritative. A directory
    # named home or tmp inside a tracked path is not a host path.
    if any(not path.isprintable() or Path(path).is_absolute() or ".." in Path(path).parts
           or "\\" in path for path in paths):
        raise ValueError("Recheck tracked paths before recording progress")
    return dict(changes=paths, commits=commits, proof=public)


def _verification_attempt(record):
    """Bind completion to the original candidate, including its source record checksum."""
    state = record["state"]
    pending = state["pending"]
    # Stops and the advance-to-progress transition must preserve this identity.
    inputs = {k: v for k, v in pending.items() if k not in ("operation", "verified_attempt")}
    workers = state["workers"]
    selected = [(state["owners"].get(key), workers[key]["checkout"], workers[key].get("proof"))
                for key in pending["selected"]]
    return digest([record["roots"], record["binding"], inputs, selected])


def _verification_pending(record):
    pending = record["state"]["pending"]
    if not pending.get("base"):
        return True
    if pending["base"] != pending["revision"]:
        return "verified_attempt" in pending
    return not pending.get("verified_attempt") or pending["verified_attempt"] != _verification_attempt(record)


def _progress_data(record, team, pending):
    feature = record["binding"]["feature"]
    revision = pending["revision"]
    selected = {key: record["state"]["workers"][key] for key in pending["selected"]}
    evidence = {key: _progress_evidence(team, key, item, revision) for key, item in selected.items()}
    checks = _progress_checks(pending["report"]["checks"], revision, pending["code"])
    data = dict(revision=revision, tasks=evidence, checks=checks)
    if "intermediate" in pending:
        data["destination"] = pending["base"]
        if pending["intermediate"]:
            data["intermediate"] = [dict(revision=step["revision"], checks=_progress_checks(
                step["checks"], step["revision"], pending["code"])) for step in pending["intermediate"]]
    message = "Record integrated task progress\n\n" + json.dumps(data, sort_keys=True, ensure_ascii=False)
    return (feature + "/tasks.md", feature + "/plan.md", "CLAUDE.md"), evidence, message


def _verify_progress(store, record, candidate, notices):
    """Check the proposed pair without touching the original indexes or refs."""
    import tempfile
    from pr_candidate import snapshot, mapped_test_paths, path_approvals, workflow_base

    import pr_candidate as verifier
    if verifier.INDEPENDENT_EVIDENCE_PROTOCOL != INDEPENDENT_EVIDENCE_PROTOCOL:
        raise ValueError("incompatible evidence verifier")
    project, team = Path(candidate["project"]), Path(candidate["code"])
    paths, evidence, message = _progress_data(record, team, candidate)
    feature = record["binding"]["feature"]
    required = {feature.split("/")[1][:3] + " " + key: value
                for key, value in record["binding"].get("required_checks", {}).items()}
    combined = _progress_checks(candidate["report"]["checks"], candidate["revision"], team)
    completed = {}
    for key in candidate["selected"]:
        if evidence[key]["proof"]["kind"] == "verification":
            proof = evidence[key]["proof"]
            fields = proof.get("evidence", {})
            runs = [c for c in combined if c["command"] == fields.get("Command")]
            if not runs or fields.get("Revision") != proof["revision"]:
                raise ValueError(f"Repeat the {key} verification command on the combined revision, then integrate again")
            if project != team:
                name = feature.split("/")[1][:3] + " " + key
                completed[name] = dict(runs[0], task=name, code=candidate["revision"])
        if evidence[key]["proof"]["kind"] == "setup":
            name = feature.split("/")[1][:3] + " " + key
            required[name] = dict(setup=_setup_evidence(store, record, key, evidence[key]["proof"]))
        if project != team and evidence[key]["proof"]["kind"] == "build":
            name = feature.split("/")[1][:3] + " " + key
            scope = _prior_scope(project, team, record["binding"], evidence[key]["proof"]["revision"])
            required[name] = dict(required[name], scope=scope)
        if evidence[key]["proof"]["kind"] in RED_FIELDS:
            _require_commands(record, key, candidate["report"]["checks"], candidate["revision"])
            name = feature.split("/")[1][:3] + " " + key
            proof = evidence[key]["proof"]
            if proof["kind"] == "build":
                failed = _expected_failure(store, record, key, proof["test"], proof.get("evidence"))
                required[name] = dict(required[name], red=failed)
            primary = _primary(store.project, store.team, record, key, proof["revision"], proof["checks"])
            if proof["kind"] == "tests-only":
                from pr_candidate import required_checks
                host = required_checks(store.project, store.team).get(name, {})
                if not host.get("defect"):
                    raise ValueError("Repeat the defect check at the final correction")
                required[name] = dict(required[name], defect=host["defect"])
            merges = []
            for step in [*candidate["intermediate"], dict(revision=candidate["revision"],
                                                          checks=candidate["report"]["checks"])]:
                rev = step["revision"]
                if rev != proof["revision"] and proof["revision"] in _git(team, "rev-list", rev).splitlines():
                    merges.append(_primary(store.project, store.team, record, key, rev, step["checks"]))
            required[name] = dict(required[name], primary=primary, merges=merges)
    branch = record["state"]["default_branch"]
    base = _git(team, "rev-parse", "--verify", f"refs/remotes/origin/{branch}^{{commit}}")
    patterns = mapped_test_paths(store.project, store.team, candidate["project_commit"])
    history = path_approvals(store.project, store.team)
    with tempfile.TemporaryDirectory() as directory:
        copies = snapshot(project, team, Path(directory) / "proposal")
        if (copies["code_commit"] != candidate["revision"]
                or copies["project_commit"] != candidate["project_commit"]):
            raise ValueError("Combined inputs changed before evidence verification")
        workflow, code = Path(copies["project"]), Path(copies["code"])
        files = [workflow / name for name in paths]
        if any(path.resolve(strict=True) != path or not path.is_file() for path in files):
            raise ValueError("Unexpected progress path")
        original = tuple(path.read_bytes().decode() for path in files)
        planned = _progress_files(original, original, evidence, feature)
        for path, content in zip(files, planned):
            path.write_bytes(content.encode())
        _git(workflow, "add", "--", *paths)
        subprocess.run(protected_git(workflow, "-c", "user.name=Anchor", "-c", "user.email=checks@example.invalid",
                                     "commit", "--allow-empty", "-q", "-F", "-"), input=message.encode(), check=True)
        holder = _git(workflow, "rev-parse", "HEAD")
        for name, run in completed.items():
            required[name] = dict(required.get(name, {}), verification=dict(run, workflow=holder))
        subprocess.run(protected_git(code, "update-ref", "refs/anchor/base", base), check=True)
        source = Path(__file__).with_name("check-starter.sh")
        if source.is_symlink() or not source.is_file():
            raise ValueError("Restore the installed evidence checker")
        validator = source.read_text()
        verifier.require_checker_protocol(validator)
        env = dict(PATH=os.environ["PATH"], HOME=directory, GIT_CONFIG_GLOBAL=os.devnull,
                   GIT_CONFIG_NOSYSTEM="1", GIT_NO_REPLACE_OBJECTS="1",
                   ANCHOR_CHECK_PLAN=json.dumps(required),
                   ANCHOR_TEAM_TEST_PATHS="\n".join(patterns), ANCHOR_PATH_HISTORY=json.dumps(history))
        anchor = workflow_base(store.project, store.team, candidate["project_commit"])
        if anchor:
            env["ANCHOR_WORKFLOW_REVISION"] = anchor
        # Keep the program outside the proposal and out of the argument vector.
        with tempfile.NamedTemporaryFile(dir=directory) as checker:
            checker.write(validator.encode())
            checker.seek(0)
            if checker.read() != source.read_bytes() or not os.path.samefile(checker.name, checker.fileno()):
                raise ValueError("Installed evidence checker changed during integration")
            result = subprocess.run(["/bin/sh", checker.name, "--protected-evidence",
                                     base, os.path.relpath(code, workflow)], cwd=workflow,
                                    capture_output=True, text=True, env=env)
        if (result.returncode or "Workflow evidence verified" not in result.stdout.splitlines()
                or result.stdout.splitlines().count(f"anchor-evidence-v{INDEPENDENT_EVIDENCE_PROTOCOL}") != 1):
            raise ValueError("Combined evidence refused: " + result.stdout + result.stderr)
        notices.extend(line for line in result.stdout.splitlines() if line.startswith("REVIEW "))
        return digest([INDEPENDENT_EVIDENCE_PROTOCOL, message, planned])


def save_progress(store, record, project, team):
    """Repair missing bookkeeping after a verified branch update."""
    from pr_candidate import team_repo
    state = record["state"]
    pending = state.get("pending")
    if store.read() != record:
        raise ValueError("Refresh saved progress")
    if not pending:
        return record
    feature = record["binding"]["feature"]
    if (pending.get("operation") != "progress" or state.get("stopped")
            or team_repo(project) != team or Recovery(store.path.parent, project, team).identities != record["roots"]
            or _git(team, "branch", "--show-current") != record["binding"]["target"]
            or project != team and _git(project, "branch", "--show-current") != "main"
            or not re.fullmatch(r"specs/\d{3}-[a-z0-9-]+", feature)):
        raise ValueError("Verify the pending progress, branches and roots")
    if _verification_pending(record):
        raise ValueError("Missing verification for this attempt. Preserve progress and recheck.")
    _destination_default(store, record, pending["target"])
    revision = pending["revision"]
    if not isinstance(revision, str) or not re.fullmatch(HASH, revision):
        raise ValueError("Recheck the integrated revision")
    selected = {key: state["workers"][key] for key in pending["selected"]}
    paths, evidence, message = _progress_data(record, team, pending)
    head = _git(project, "rev-parse", "HEAD")
    saved = _git(project, "log", "-1", "--format=%B") == message
    parent = _git(project, "rev-parse", "HEAD^") if saved else head
    if ((parent if project == team else _git(team, "rev-parse", "HEAD")) != revision
            or parent != pending["project_commit"]):
        raise ValueError("Recheck project and team inputs before saving progress")

    def contents(commit):
        return tuple(subprocess.check_output(["git", "-C", project, "show",
                                              commit + ":" + path]).decode() for path in paths)
    original = contents(parent)
    working = []
    for path in paths:
        location = project / path
        if location.resolve() != location or not location.is_file():
            raise ValueError("Unexpected progress path")
        working.append(location.read_bytes().decode())
    approved_tasks(project)
    if f"- Spec: {feature}" not in working[2].partition("## Current work\n")[2].partition("\n## ")[0].splitlines():
        raise ValueError("Active feature changed during progress save")
    planned = _progress_files(original, original, evidence, feature)
    if pending.get("progress_proof") and pending["progress_proof"] != digest([INDEPENDENT_EVIDENCE_PROTOCOL, message, planned]):
        raise ValueError("Recheck the original verified progress evidence")
    updates = _progress_files(original, working, evidence, feature)
    branch = "refs/heads/" + (record["binding"]["target"] if project == team else "main")
    index = Path(_git(project, "rev-parse", "--path-format=absolute", "--git-path", "index"))
    lock = index.with_name("index.lock")
    try:
        stream = lock.open("xb")
    except FileExistsError as error:
        raise ValueError("Index busy. Keep progress pending and retry after the other writer") from error
    try:
        with stream:
            stream.write(index.read_bytes())
        # Work on the locked copy. Never replace individual entries in the live index.
        env = dict(os.environ, GIT_INDEX_FILE=str(lock))
        staged = subprocess.check_output(["git", "-C", project, "ls-files", "--stage", "--", *paths],
                                         env=env, text=True).splitlines()
        allowed = set(_progress_entries(project, parent, paths))
        if saved:
            if contents(head) != planned:
                raise ValueError("Inconsistent progress commit")
            allowed.update(_progress_entries(project, head, paths))
        if len(staged) != len(paths) or not set(staged).issubset(allowed):
            raise ValueError("Preserve staged progress edits. Reconcile the index before retrying")
        _destination_default(store, record, pending["target"])
        if not saved:
            for path, prior, updated in zip(paths, working, updates):
                if updated != prior:
                    atomic_save(project / path, updated.encode(), prior.encode())
            head = _progress_commit(project, branch, parent, paths, planned, message, store, record)
        entries = _progress_entries(project, head, paths)
        subprocess.check_output(["git", "-C", project, "update-index", "--index-info"],
                                input="".join(line + "\n" for line in entries), text=True, env=env)
        if (_git(project, "symbolic-ref", "-q", "HEAD") != branch
                or _git(project, "rev-parse", "HEAD") != head or store.read() != record):
            raise ValueError("Reconcile the progress commit and ownership before repairing the index")
        os.replace(lock, index)
    except BaseException:
        lock.unlink(missing_ok=True)
        raise
    workers = dict(state["workers"])
    owners = dict(state["owners"])
    for key, item in selected.items():
        workers[key] = dict(item, stage="integrated", integrated_revision=revision,
                            progress_commit=head, combined=pending)
        owners.pop(key, None)
    return _save(store, record, workers=workers, owners=owners, pending=None)


def _destination_default(store, record, target):
    """Compare the actual team ref with the private reservation, including on retry."""
    binding = record["binding"]
    default = record["state"].get("default_branch")
    if (not isinstance(default, str) or not default or default.startswith(("-", "refs/"))
            or default != binding.get("default_branch", "main")
            or target != binding["target"] or protected_branch(target, default)
            or _git(store.team, "symbolic-ref", "-q", "HEAD") != "refs/heads/" + target):
        raise ValueError("Verify the reserved default and the live feature branch")
    if store.project != store.team:
        rules = _git(store.project, "show", binding["project_commit"] + ":docs/adopted-repo.md")
        names = re.findall(r"(?m)^- Default branch:[ \t]*(.*)$", rules)
        if names:
            name = names[0].strip()
            quoted = re.fullmatch(r"`([^`\s]+)`(?:\.(?:[ \t]+[^`]+)?)?", name)
            if len(names) != 1 or (quoted[1] if quoted else name) != default:
                raise ValueError("Recheck the approved team default branch")
    return default


def _guard_target(team, target, base, revision):
    if (_git(team, "symbolic-ref", "-q", "HEAD") != "refs/heads/" + target
            or _git(team, "rev-parse", "HEAD") != base):
        raise ValueError("The destination moved")
    gitdir = Path(_git(team, "rev-parse", "--absolute-git-dir"))
    if any((gitdir / marker).exists() for marker in (
            "MERGE_HEAD", "CHERRY_PICK_HEAD", "REVERT_HEAD", "rebase-merge",
            "rebase-apply", "sequencer", "index.lock")):
        raise ValueError("Finish the current Git operation first")
    _require_clean(team, "Destination", untracked="no")
    # Check every new path, including ignored entries and dangling symlinks.
    paths = subprocess.check_output(["git", "-C", team, "diff", "-z", "--name-only",
                                     "--no-renames", "--diff-filter=A", base, revision, "--"])
    for name in paths.split(b"\0"):
        if not name:
            continue
        path = Path(team)
        for part in Path(os.fsdecode(name)).parts:
            path /= part
            if path.is_symlink() or path.exists() and not path.is_dir():
                raise ValueError(f"Local path blocks integration: {path}")
        if path.exists():
            raise ValueError(f"Local directory blocks integration: {path}")


@contextmanager
def _prepared_ref(root, command, refusal):
    """Keep Git's ref lock until the caller commits or leaves the block."""
    with subprocess.Popen(["git", "-C", root, "update-ref", "--stdin"],
                          stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True) as txn:
        txn.stdin.write(f"start\n{command}\nprepare\n")
        txn.stdin.flush()
        if txn.stdout.readline() != "start: ok\n" or txn.stdout.readline() != "prepare: ok\n":
            raise ValueError(refusal)
        try:
            yield txn
        finally:
            if txn.poll() is None:
                txn.communicate("abort\n")


def _approval_scope(name, text, selected):
    """Exclude independent progress and task sequences from the approval check."""
    header = text.partition("\n## ")[0]
    approvals = re.findall(r"^Approval: (.*)$", header, re.M)
    if approvals and (len(approvals) != 1 or not re.fullmatch(r"user|rule .+", approvals[0])):
        raise ValueError(f"Recheck approval in {name}")
    if name == "plan.md":
        return text.partition("\n## Task sequences")[0].rstrip()
    if name == "tasks.md":
        sections = text.split("\n## ")[1:]
        return [header] + [section.rstrip() for section in sections if section.partition(":")[0] in selected]
    return text


def _check_companion(store, record, candidate):
    """Verify the live inputs after Git has prepared the team update."""
    from pr_candidate import team_repo

    project = store.project
    tested = candidate["project_commit"]
    if (_git(project, "branch", "--show-current") != "main"
            or _git(project, "rev-parse", "HEAD") != tested or team_repo(project) != store.team
            or Recovery(store.path.parent, project, store.team).identities != record["roots"]):
        raise ValueError("Live companion branch, revision or repository pair changed")

    feature = record["binding"]["feature"]
    from pr_candidate import current_work
    current = current_work((project / "CLAUDE.md").read_text())
    if f"- Spec: {feature}" not in current.splitlines():
        raise ValueError("Active companion feature changed")
    tasks = approved_tasks(project)
    selected = candidate["selected"]
    if not selected or any(task not in tasks or tasks[task][0] for task in selected):
        raise ValueError("Recheck the current task selection")

    # Compare actual files even when Git flags hide edits. Allow independent
    # progress in other task sections and in the sequence history.
    for name in ("spec.md", "plan.md", "tasks.md"):
        path = feature + "/" + name
        expected = _git(project, "show", tested + ":" + path)
        actual = (project / path).read_text().strip()
        if _approval_scope(name, actual, selected) != _approval_scope(name, expected, selected):
            raise ValueError(f"Companion requirements or approvals changed in {path}")
    if _git(project, "diff", "--cached", "--name-only", tested, "--", feature, "CLAUDE.md"):
        raise ValueError("Recheck staged companion inputs before integration")


def _fast_forward(team, target, base, revision, recheck):
    """Have Git lock the expected ref before touching the checked-out tree."""
    command = f"update refs/heads/{target} {revision} {base}"
    with _prepared_ref(team, command, "Git refused the expected branch update") as txn:
        _guard_target(team, target, base, revision)
        recheck()
        _git(team, "read-tree", "-m", "-u", base, revision)
        result, _ = txn.communicate("commit\n")
        if txn.returncode or result != "commit: ok\n":
            raise ValueError("Check the actual branch, index and files before retrying")


def advance(store, record, team, candidate, *, default, approved):
    import fcntl
    team = Path(team).resolve(strict=True)
    if team != store.team or candidate.get("live_roots") != [str(store.project), str(team)]:
        raise ValueError("Recombine and check the candidate in the original live roots")
    target = candidate["target"]
    base, revision = candidate["base"], candidate["revision"]
    if (approved is not True or default != _destination_default(store, record, target)
            or record["state"].get("pending") or candidate["source"] != record["checksum"]
            or not all(re.fullmatch(r"[a-f0-9]{40}(?:[a-f0-9]{24})?", x)
                       for x in (base, revision, candidate["project_commit"]))):
        raise ValueError("Verify destination, authorization and current selection")
    if "verified_attempt" in candidate:
        raise ValueError("Start a fresh attempt without prior completion evidence")
    if candidate["report"].get("project_commit") != candidate["project_commit"]:
        raise ValueError("Combined proof belongs to a different project revision")
    _check_results(candidate["report"]["checks"], revision)
    common = Path(_git(team, "rev-parse", "--path-format=absolute", "--git-common-dir")).stat()
    if ([common.st_dev, common.st_ino] != record["roots"][1]
            or subprocess.run(["git", "-C", team, "merge-base", "--is-ancestor", base, revision]).returncode):
        raise ValueError("Recheck the combined candidate")
    _verify_combined(record, candidate)
    _guard_target(team, target, base, revision)
    notices = []
    proof = _verify_progress(store, record, candidate, notices)
    _verify_combined(record, candidate)
    # Keep checker notices out of the team commit and worker-supplied report.
    pending = _save(store, record, pending=dict(candidate, operation="advance",
                                                progress_proof=proof, notices=notices))
    directory = os.open(store.path.parent, os.O_RDONLY)
    try:
        fcntl.flock(directory, fcntl.LOCK_EX)
        if store.read() != pending:
            raise ValueError("Stop or record change before integration")
        _guard_target(team, target, base, revision)
        guard = nullcontext()
        if store.project != team:
            guard = _prepared_ref(store.project, "verify refs/heads/main " + candidate["project_commit"],
                                  "Cannot hold companion main at the tested revision. Recheck approvals")

        def recheck():
            if store.project != team:
                _check_companion(store, record, candidate)
            selected = candidate["selected"]
            selection = choose(record, approved=set(selected))
            if not selected or not set(selected).issubset(selection["ready"]):
                raise ValueError(f"Recheck selected workers: {selection['blockers']}")
            _verify_combined(record, candidate)
            _guard_target(team, target, base, revision)
            _destination_default(store, record, target)
            if store.read() != pending:
                raise ValueError("Refresh ownership before integration")

        with guard:
            if base == revision:
                recheck()
            else:
                _fast_forward(team, target, base, revision, recheck)
        if (_git(team, "rev-parse", "HEAD") != revision or
                _git(team, "write-tree") != _git(team, "rev-parse", revision + "^{tree}")):
            raise ValueError("Reconcile the branch and index before retrying")
    finally:
        os.close(directory)

    if base == revision:
        # Recovery.save acquires the same directory lock. Its compare-and-replace
        # rejects a stop or competing recovery between the checks and this save.
        verified = dict(pending["state"]["pending"], verified_attempt=_verification_attempt(pending))
        return _save(store, pending, pending=verified)
    return pending


def reconcile(store, record, team, *, continuing=False):
    """Report the actual outcome. Only an explicit continuation advances recovery."""
    state = record["state"]
    pending = state.get("pending") or {}
    operation = pending.get("operation")
    if operation not in ("advance", "progress") or store.read() != record:
        raise ValueError("Refresh pending integration before proceeding")
    common = Path(_git(team, "rev-parse", "--path-format=absolute", "--git-common-dir")).stat()
    if ([common.st_dev, common.st_ino] != record["roots"][1]
            or _git(team, "branch", "--show-current") != pending["target"]):
        raise ValueError("Return to the recorded destination")
    _destination_default(store, record, pending["target"])
    actual = _git(team, "rev-parse", "HEAD")
    unverified = _verification_pending(record)
    landed = actual == pending["revision"] and not unverified
    if operation == "progress":
        if unverified:
            raise ValueError("Missing verification for this attempt. Preserve progress and recheck.")
        # A standalone progress commit may already follow the integrated code.
        landed = not subprocess.run(["git", "-C", team, "merge-base", "--is-ancestor",
                                     pending["revision"], actual]).returncode
    if not landed and (operation == "progress" or actual != pending["base"]):
        raise ValueError(f"Unexpected destination {actual}. Inspect before retrying.")
    if operation == "advance":
        _guard_target(team, pending["target"], actual, pending["revision"])
    if continuing and (operation == "advance" or state.get("stopped") or state.get("paused")):
        next_op = dict(pending, operation="progress") if landed else None
        changes = {}
        if landed:
            remaining = sorted(set(state.get("paused", [])) - set(pending["selected"]))
            changes.update(paused=remaining, stopped=False)
            if not remaining and state.get("hold") == "Stopped work":
                changes["hold"] = None
        record = _save(store, record, pending=next_op, **changes)
    done = [key for key in state["selected"] if state["workers"].get(key, {}).get("stage") == "integrated"
            or landed and key in pending["selected"]]
    return dict(record=record, revision=actual, landed=done,
                remaining=[key for key in state["selected"] if key not in done])


def _retire_checkout(root, path, revision, branch, *, registration=None):
    """Remove a registered, unchanged worktree without forcing removal."""
    path = Path(path)
    if path.is_symlink() or path == root or path.resolve() != path:
        return False
    if not path.exists():
        return True
    if not (path / ".git").is_file() or (path / ".git").is_symlink():
        return False
    listing = _git(root, "worktree", "list", "--porcelain", "-z").split("\0")
    if "worktree " + str(path) not in listing:
        return False
    try:
        if (_git(path, "branch", "--show-current") != branch
                or _git(path, "rev-parse", "HEAD") != revision):
            return False
        _require_clean(path, "Cleanup", ignored=True)
        if registration is not None:
            common, expected = registration
            if not expected or _registration(path, common) != expected:
                return False
        _git(root, "worktree", "remove", str(path))
        return True
    except (OSError, ValueError, subprocess.CalledProcessError):
        return False


def complete(store, record, project, team, analysis):
    state = record["state"]
    if (store.read() != record or state.get("pending")
            or Recovery(store.path.parent, project, team).identities != record["roots"]
            or _git(team, "branch", "--show-current") != record["binding"]["target"]):
        raise ValueError("Reconcile outstanding updates and verify the destination first")
    integrated, retained = {}, []
    cleaned = set(state.get("cleaned", []))
    tasks = approved_tasks(project)
    for task, worker in state.get("workers", {}).items():
        if worker["stage"] != "integrated":
            continue
        revision = worker["integrated_revision"]
        for root, commit in [(team, revision), (project, worker["progress_commit"])]:
            if (not tasks[task][0] or subprocess.run(
                    ["git", "-C", root, "merge-base", "--is-ancestor", commit, "HEAD"]).returncode):
                raise ValueError(f"Missing integration or progress for {task}")
        integrated[task] = dict(revision=revision, checks=worker["combined"]["report"]["checks"],
                                progress=worker["progress_commit"])
        info = worker["checkout"]
        for pair, commit, branch in [(info, worker["proof"]["revision"], info["branch"]),
                                     (worker["combined"], revision, "")]:
            copies = [(team, pair["code"], commit, branch)]
            if team != project:
                copies.append((project, pair["project"], pair["project_commit"], ""))
            for root, path, tip, name in copies:
                if path in cleaned or path in retained:
                    continue
                import fcntl
                directory = os.open(store.path.parent, os.O_RDONLY)
                try:
                    fcntl.flock(directory, fcntl.LOCK_EX)
                    if store.read() != record:
                        raise ValueError("Refresh ownership before cleanup")
                    common = record["roots"][int(root == team)]
                    expected = pair.get("registrations", {}).get(path)
                    if _retire_checkout(root, path, tip, name, registration=(common, expected)):
                        cleaned.add(path)
                    else:
                        retained.append(path)
                finally:
                    os.close(directory)
    if cleaned != set(state.get("cleaned", [])):
        record = _save(store, record, cleaned=sorted(cleaned))
    remaining = [task for task in state["selected"] if task not in integrated]
    options = discover(project, **dict(analysis, owners={**analysis["owners"], **state["owners"]}))
    eligible = [task for task, (done, _) in tasks.items() if not done and task not in options["blockers"]]
    commands = options["commands"]
    if remaining:
        ready = choose(record, approved=set(remaining), integrated=integrated,
                       requires={t: analysis["assessments"].get(t, {}).get("requires", [])
                                 for t in remaining})["ready"]
        commands = ["/anchor parallel status"] + ["/anchor parallel integrate " + t for t in ready]
    return dict(target=record["binding"]["target"], integrated=integrated, remaining=remaining,
                retained=retained, eligible=eligible, commands=commands)


PERMISSION_MODES = ("default", "acceptEdits", "plan", "auto", "dontAsk", "bypassPermissions")


def _session_messages(projects, session):
    """List (role, origin, text, mode) from one Claude Code session record, oldest first.

    The format is internal to Claude Code. Return None if the record is
    missing, ambiguous or unreadable, so that the caller holds the task.
    """
    if not isinstance(session, str) or not re.fullmatch(r"[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}", session):
        return None
    found = list(Path(projects).glob(f"*/{session}.jsonl"))
    if len(found) != 1:
        return None
    messages = []
    try:
        # A message can hold other line separators, so splitlines would cut it.
        for line in found[0].read_text(encoding="utf-8").rstrip("\n").split("\n"):
            entry = json.loads(line)
            role = entry.get("type")
            source, content = entry, None
            if role in ("user", "assistant"):
                content = entry["message"]["content"]
            elif role == "attachment" and entry["attachment"].get("type") == "queued_command":
                # Text that arrives while the session is busy. It has no mode.
                role, source = "user", entry["attachment"]
                content = source["prompt"]
            if content is None or entry.get("isSidechain"):
                continue
            if not isinstance(content, str):
                # The panel adds the open file or the selection as its own part. The user did not type it.
                content = "\n".join(part["text"] for part in content if part.get("type") == "text"
                                    and not re.fullmatch(r"\s*<(ide_\w+)>.*</\1>\s*", part["text"], re.DOTALL))
            origin = (source.get("origin") or {}).get("kind")
            messages.append((role, origin, content, entry.get("permissionMode")))
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return None
    return messages


def window_mode(projects, session, mark=None):
    """Return the permission mode of the last message with this mark, or of the last message with a mode."""
    modes = [mode for role, origin, text, mode in _session_messages(projects, session) or ()
             if role == "user" and (mode is not None if mark is None
                                    else origin in ("human", "peer") and mark in text)]
    return modes[-1] if modes and modes[-1] in PERMISSION_MODES else "unknown"


def typed_replies(projects, session, mark):
    """Return (text, mode) of each message that the user typed after the last answer with this mark."""
    messages = _session_messages(projects, session) or []
    asked = [i for i, (role, _, text, _) in enumerate(messages) if role == "assistant" and mark in text]
    return [(text, mode if mode in PERMISSION_MODES else "unknown")
            for role, origin, text, mode in messages[asked[-1] + 1:]
            if role == "user" and origin == "human"] if asked else []


def _below(path, folder):
    """Return the parts of a path below a folder. Match the folder itself, whatever its spelling or link."""
    for parent in (path, *path.parents):
        try:
            if os.path.samefile(parent, folder):
                # A disk can store an accented letter in two forms. Claude Code compares the composed one.
                return Path(unicodedata.normalize("NFC", str(path.relative_to(parent)))).parts
        except (OSError, ValueError):
            continue
    return None


def _covers(pattern, parts):
    """Match path parts with the parts of a permission rule."""
    if not pattern:
        return not parts
    if pattern[0] == "**":
        return any(_covers(pattern[1:], parts[i:]) for i in range(len(parts) + 1))
    return bool(parts) and fnmatchcase(parts[0], pattern[0]) and _covers(pattern[1:], parts[1:])


def _misses_copy(text, root, copy):
    """Report a text rule that names the root, or that matches it and not the copy."""
    text = re.sub(r"(?<![\w/.-])(~|\$HOME|\$\{HOME\})(?=/)", lambda _: str(Path.home()), text).replace("\\ ", " ")
    for start in re.finditer(r"(?<![\w.~-])/", text):
        for end in re.finditer(r"(?<=\*)|(?![\w.-])", text[start.start() + 1:]):
            name = text[start.start():start.start() + 1 + end.start()]
            fixed, star, _ = name.partition("*")
            folder = fixed.rpartition("/")[0] + "/" if star else fixed
            if _below(Path(folder), root) is not None:
                return True
            below = _below(root, Path(folder))
            if star and below is not None:
                pattern = ".*".join(map(re.escape, name[len(folder):].split("*")))
                same = _below(copy, Path(folder))
                if (re.fullmatch(pattern, "/".join(below), re.IGNORECASE)
                        and (same is None or not re.fullmatch(pattern, "/".join(same)))):
                    return True
    return False


FILE_RULE = r"(Edit|MultiEdit|Write|NotebookEdit|Read|Glob|Grep)\((//|~/|/|)(.*)\)"


def _reaches_only_root(pattern, folder, root, copy):
    """Report if a pattern below this folder can match the root and miss the copy."""
    names, same = _below(root, folder), _below(copy, folder)
    if names is None:
        return False
    # Python and Claude Code read a character class in different ways.
    return "[" in "".join(pattern) or any(
        _covers([part.casefold() for part in start], [name.casefold() for name in names])
        and (same is None or not _covers(start, same))
        for start in (*(pattern[:i] for i in range(1, len(pattern) + 1)), (*pattern, "**")))


def _worker_rule(rule, roots, project=None):
    """List the rules that protect the copies as this rule protects the roots. An empty list means no change.

    Claude Code applies a path rule to the path as written and to the real folder
    behind its links. Refuse a rule that reaches a root in a form that is not
    certain. Without it the worker would lose a protection that the original has.
    """
    match = re.fullmatch(FILE_RULE, rule)
    start = match[2] if match else ""
    full = start in ("//", "~/")
    refused = ValueError("Cannot convert this rule for a worker, so its files would lose protection. Write it "
                         + ("with the plain full path, without a backslash or a pattern for the project folder"
                            if full else "without the project folder") + f": {rule}")
    if full and "\\" in rule or not full and any(_misses_copy(rule, root, copy) for root, copy in roots):
        raise refused
    base = {"//": Path("/"), "~/": Path.home(), "/": project}.get(start)
    if base is None:
        return []
    parts = [part for part in match[3].rstrip().split("/") if part]
    fixed = next((i for i, part in enumerate(parts) if re.search(r"[*?[]", part)), len(parts))
    written, rest = Path(os.path.normpath(base.joinpath(*parts[:fixed]))), parts[fixed:]
    # The copy has the same project folder, so a rule from there needs only the real folder behind a link.
    paths = dict.fromkeys((written, Path(os.path.realpath(written))))
    if not full:
        del paths[written]
    moved = []
    for path in paths:
        for root, copy in roots:
            below = _below(path, root)
            if below is not None:
                folder = re.sub(r"[\\\[\]*]", r"\\\g<0>", str(copy.joinpath(*below)))
                moved.append(f"{match[1]}(/{'/'.join((folder, *rest))})")
                break
        else:
            if any(_reaches_only_root(rest, path, root, copy) for root, copy in roots):
                raise refused
    return list(dict.fromkeys(moved if full or not moved else [rule, *moved]))


def _permission_rules(path):
    try:
        permissions = json.loads(path.read_text()).get("permissions", {})
        rules = {kind: permissions.get(kind, []) for kind in ("ask", "deny")}
        if not all(isinstance(value, list) and all(isinstance(rule, str) for rule in value)
                   for value in rules.values()):
            raise ValueError
        return rules
    except FileNotFoundError:
        return dict(ask=[], deny=[])
    except (OSError, ValueError, AttributeError) as error:
        raise ValueError(f"Cannot read the permission rules in {path}") from error


LOCAL_SETTINGS = ".claude/settings.local.json"


def _converted_rules(project, team, worker, code):
    """Yield each ask and deny rule of the project with the rules that replace it for a worker."""
    roots = sorted({(team, code), (project, worker)}, key=lambda pair: -len(pair[0].parts))
    for source in (".claude/settings.json", LOCAL_SETTINGS):
        for kind, originals in _permission_rules(project / source).items():
            for rule in originals:
                yield source, kind, rule, _worker_rule(rule, roots, project)


def _original_rule(rule, project):
    """Write a rule for the project folder with its full path, so that it holds in a worker's window too."""
    match = re.fullmatch(FILE_RULE, rule)
    if not match or match[2] in ("//", "~/") or match[3].startswith("!"):
        return []
    path = match[3] if match[2] else match[3].removeprefix("./")
    # A relative rule for one name, such as .env or secrets/**, covers each folder below the project.
    deep = "" if match[2] or "/" in re.sub(r"(/(\*\*)?)*\s*$", "", path) else "**/"
    folder = re.sub(r"[\\\[\]*]", r"\\\g<0>", str(project))
    return [f"{match[1]}(/{folder}/{deep}{path})"]


def unclear_rules(project, team):
    """List the rules that the user must see before a start. Refuse a rule that would stop it later.

    A command can name a folder in any way that a shell permits, so the helper
    cannot prove that such a rule covers the worker's folder.
    """
    from pr_candidate import snapshot_roots
    project, team = Path(project).resolve(), Path(team).resolve()
    # No worker exists yet. Only the place of its folder matters here.
    copies = snapshot_roots((project, team), project.parent / (project.name + "-windows") / "task")
    names, shown = {project.name.casefold(), team.name.casefold()}, []
    for _, _, rule, _ in _converted_rules(project, team, *copies):
        match = re.fullmatch(FILE_RULE, rule)
        if rule in shown or match and match[2] in ("//", "~/"):
            continue
        # A relative path is normal in a rule for files.
        if (re.search(r"[~$\\]|\.\." if match else r"[/~$\\]", rule)
                or any(name in rule.casefold() for name in names)):
            shown.append(rule)
    return shown


def write_window_files(store, checkout, folder, task, name, feature):
    """Write the path rules and the workspace file of one worker. On a refusal write nothing."""
    if (not re.fullmatch(r"[a-z0-9]+(-[a-z0-9]+)*", name)
            or not re.fullmatch(r"specs/\d{3}-[a-z0-9-]+/?", feature)):
        raise ValueError("Use a short task name and the full feature path")
    folder, worker, code = Path(folder), Path(checkout["project"]), Path(checkout["code"])
    present = _permission_rules(worker / ".claude/settings.json")
    rules = dict(ask=[], deny=[])
    for source, kind, rule, moved in _converted_rules(store.project, store.team, worker, code):
        # The worker also needs the original rule: a file that Git ignores, such as .env, is only in the original folder.
        copied = [rule] if source == LOCAL_SETTINGS or rule not in present[kind] else []
        rules[kind] += [new for new in dict.fromkeys((*copied, *moved, *_original_rule(rule, store.project)))
                        if new not in rules[kind]]

    label, short = f"{task.lower()} {name}", feature.strip("/").partition("-")[2]
    title = f"{short} / {label}"
    names = [(label, code)] if worker == code else [(label + " - companion", worker), (label + " - code", code)]
    settings, workspace = worker / LOCAL_SETTINGS, folder / (label.replace(" ", "-") + ".code-workspace")
    texts = {settings: json.dumps(dict(permissions=rules), indent=2) + "\n",
             workspace: json.dumps(dict(folders=[dict(name=key, path=str(path.relative_to(folder))) for key, path in names],
                                        settings={"window.title": title}), indent=2) + "\n"}
    # Removal compares these digests, so an edit by the user is never deleted.
    texts[folder / "window.json"] = json.dumps(dict(settings=digest(texts[settings]), workspace=digest(texts[workspace]),
                                                    name=workspace.name))
    for path in texts:
        if path.exists() or path.is_symlink():
            raise ValueError(f"Inspect the existing file {path}")
    if subprocess.run(protected_git(worker, "check-ignore", "-q", LOCAL_SETTINGS)).returncode:
        raise ValueError(f"Git must ignore {LOCAL_SETTINGS} before a worker starts")
    try:
        for path, text in texts.items():
            path.parent.mkdir(exist_ok=True)
            path.write_text(text)
    except OSError:
        for path in texts:
            path.unlink(missing_ok=True)
        raise
    return dict(workspace=str(workspace), title=title)


def remove_window_files(checkout, folder, *, live):
    """Call this before and after the worktrees are removed. Return False if anything must stay."""
    folder, worker = Path(folder), Path(checkout["project"])
    if live is not False:
        return False
    if not folder.exists():
        return True
    manifest, settings = folder / "window.json", worker / LOCAL_SETTINGS
    try:
        saved = json.loads(manifest.read_text())
        workspace = folder / Path(saved["name"]).name
        for path, expected in ((settings, saved["settings"]), (workspace, saved["workspace"])):
            if path.is_symlink() or path.exists() and digest(path.read_text()) != expected:
                return False
        trees = [root for root in {worker, Path(checkout["code"])} if root.exists()]
        for root in trees:
            entries = _git(root, "--no-optional-locks", "status", "--porcelain", "--ignored=matching",
                           "--untracked-files=all").splitlines()
            if entries and (root != worker or entries != ["!! " + LOCAL_SETTINGS]):
                return False
        if trees:
            settings.unlink(missing_ok=True)
            return True
        folders = []
        for path in folder.rglob("*"):
            if path.is_dir() and not path.is_symlink():
                folders.append(path)
            elif path not in (workspace, manifest):
                return False
        workspace.unlink(missing_ok=True)
        manifest.unlink()
        for path in [*sorted(folders, reverse=True), folder]:
            path.rmdir()
    except (OSError, ValueError, KeyError, TypeError, subprocess.CalledProcessError):
        return False
    try:
        # The batch folder goes with its last task.
        folder.parent.rmdir()
    except OSError:
        pass
    return True


def save_again(store, change):
    """Call change with the current record. Repeat it if another window saved the record first."""
    for _ in range(5):
        record = store.read()
        if record is None:
            raise ValueError("No saved batch. Check the original folders")
        try:
            return change(record)
        except ValueError:
            # The text of a conflict differs between the operations, so compare the record.
            if store.read() == record:
                raise
    raise ValueError("Other windows changed the record five times. Nothing was saved. Try again")


def worker_batch(home, folder):
    """Return the store of the original folders and the task of the worker that uses this folder."""
    from pr_candidate import team_repo
    refused = f"This is not a worker folder of a saved batch: {folder}"
    try:
        root = Path(_git(folder, "rev-parse", "--show-toplevel"))
        # Git lists the original folder first.
        project = Path(_git(root, "worktree", "list", "--porcelain").splitlines()[0].removeprefix("worktree "))
        store = Recovery(home, project, team_repo(project))
        record = store.read()
    except (OSError, subprocess.CalledProcessError) as error:
        raise ValueError(refused) from error
    tasks = [task for task, worker in (record["state"].get("workers", {}) if record else {}).items()
             if worker["checkout"]["project"] == str(root)]
    if len(tasks) != 1:
        raise ValueError(refused)
    if record["binding"].get("live_roots") != [str(store.project), str(store.team)]:
        raise ValueError(f"The original folders differ from the saved batch: {store.project}, {store.team}")
    return store, tasks[0]


def claim_integration(store, sessions, session, window):
    """Let one window integrate the batch. A claim ends with its session."""
    if not session:
        raise ValueError("No session ID. Integrate from a window of this batch")

    def change(record):
        owner = record["state"].get("integrating")
        if owner and owner["session"] == session:
            return record
        if owner and window_session(sessions, owner["session"])["state"] != "closed":
            raise ValueError(f"Another window integrates this batch: {owner['window']}. Nothing changed here. "
                             "Wait for it, or close it and try again")
        return _save(store, record, integrating=dict(session=session, window=window))
    return save_again(store, change)


def release_integration(store, session):
    """End the claim of this session. Leave the claim of another window."""
    def change(record):
        if (record["state"].get("integrating") or {}).get("session") != session:
            return record
        return _save(store, record, integrating=None)
    return save_again(store, change)


def typed_approvals(record, projects, session):
    """List the typed replies to each saved decision, and the tasks with a decision that has none.

    A decision can affect several tasks, and the user can also answer in the
    window that integrates. So read each worker's session and then this one.
    """
    state = record["state"]
    sessions = [owner.split(":")[1] for owner in state["owners"].values() if owner.startswith("window:")]
    sessions = [item for item in sessions if item != session] + [session]
    replies = {}
    for task in state["selected"]:
        worker = state.get("workers", {}).get(task, {})
        if worker.get("stage") != "integrated":
            replies[task] = {mark: [(text, mode) for item in sessions for text, mode in typed_replies(projects, item, mark)
                                    if mode in (*WINDOW_MODES, "unknown") and not text.lstrip().startswith("<command-")]
                             for mark in worker.get("answers", {})}
    return dict(missing=[task for task, marks in replies.items() if not marks or not all(marks.values())],
                replies=replies)


def task_mark(projects, session, task):
    """Return the approval mark of the task message that this session received.

    Return "" if the message did not arrive, and None if the session record cannot be read.
    """
    messages = _session_messages(projects, session)
    if messages is None:
        return None
    marks = [mark for role, origin, text, _ in messages if role == "user" and origin == "peer"
             for mark in re.findall(rf"\bapprove-{task}-[0-9a-f]{{4}}\b", text, re.IGNORECASE)]
    return marks[-1] if marks else ""


def worker_inactive(sessions, projects, session, mark):
    """A worker is inactive if its session is closed, or idle after its answer to the stop message with this mark."""
    current = window_session(sessions, session)
    if current["state"] != "live":
        return current["state"] == "closed"
    messages = _session_messages(projects, session) or []
    asked = [i for i, (role, _, text, _) in enumerate(messages) if role == "user" and mark in text]
    return bool(asked) and current["status"] == "idle" and any(
        role == "assistant" for role, *_ in messages[asked[-1] + 1:])


def _worker_window(state, task):
    """Return the session of a window worker, also after the user took the task over."""
    owner = state["owners"].get(task) or ""
    return (state.get("workers", {}).get(task, {}).get("session")
            or (owner.split(":")[1] if owner.startswith("window:") else None))


def next_window_owner(record, task):
    """Return a new worker ID for the same session. The number of the record always increases."""
    session = _worker_window(record["state"], task)
    if not session:
        raise ValueError(f"The saved batch does not name the session of {task}. Find its window first")
    return f"window:{session}:{record['generation'] + 1}"


def _window_word(state, task, sessions, projects, expected):
    """Choose the first word that fits, in the order that the user sees in the guide."""
    worker = state.get("workers", {}).get(task)
    if not worker:
        return ("Stopped", "Run resume") if _paused(state, task) else ("On hold", "Its window is not open yet")
    stage, session = worker["stage"], _worker_window(state, task)
    if stage == "integrated":
        return "Integrated", None
    issue = _evidence_issue(worker) if stage == "ready" else None
    if stage == "ready" and not issue:
        return "Ready", None
    if state["owners"].get(task) == "developer":
        return "Taken over", None
    if _paused(state, task):
        return "Stopped", None if stage == "stopped" else "Confirm that the worker stopped"
    current = window_session(sessions, session)
    if current["state"] == "closed":
        return "Not reachable", issue
    if current["state"] != "live":
        return "On hold", "The state of its session cannot be read"
    if issue or worker.get("blocker") or stage in ("blocked", "reassess"):
        return "On hold", issue or worker.get("blocker") or "Your decision changes this task. Recheck it"
    if not (worker.get("scope") or worker.get("answers") or worker.get("previous_proof")):
        mark = task_mark(projects, session, task)
        if mark is None:
            return "On hold", "The record of its session cannot be read"
        if not mark:
            try:
                check_worker_mode(expected, window_mode(projects, session))
            except ValueError as error:
                return "On hold", str(error)
            return "On hold", "The task was not sent"
    if current["status"] == "waiting":
        return "Permission prompt", current["waiting"]
    if stage == "waiting" or current["status"] == "idle":
        return "Waiting for your approval", worker.get("question")
    return "Working", None


def window_status(store, sessions, projects, session):
    """Describe each task of a window batch for the window with this session. Change nothing."""
    record = store.read()
    if record is None:
        return dict(tasks={}, integrating=None)
    state = record["state"]
    claim = state.get("integrating")
    if claim and claim["session"] != session and window_session(sessions, claim["session"])["state"] == "closed":
        claim = None
    expected, tasks = window_mode(projects, session), {}
    for task in state["selected"]:
        word, reason = _window_word(state, task, sessions, projects, expected)
        row = word
        if claim and claim["session"] != session and word != "Integrated":
            row = "Another window integrates"
        elif word == "On hold":
            row += ", task not sent or a problem" if task in state.get("workers", {}) else ", session not open"
        tasks[task] = dict(word=word, reason=reason, state=row, session=_worker_window(state, task))
    return dict(tasks=tasks, integrating=claim and claim["window"])


# The next step of resume, stop, takeover and integrate in each state.
WINDOW_STEPS = {
    "On hold, session not open": ("open", "stop", "refuse", "refuse"),
    "On hold, task not sent or a problem": ("send", "stop", "transfer", "refuse"),
    "Working": ("nothing", "stop later", "transfer later", "refuse"),
    "Permission prompt": ("nothing", "stop later", "transfer later", "refuse"),
    "Waiting for your approval": ("nothing", "stop", "transfer", "refuse"),
    "Not reachable": ("reopen", "stop", "transfer", "refuse"),
    "Stopped": ("continue", "nothing", "refuse", "refuse"),
    "Taken over": ("return", "stop", "nothing", "refuse"),
    "Ready": ("nothing", "stop", "transfer", "integrate"),
    "Integrated": ("nothing", "nothing", "refuse", "report"),
    "Another window integrates": ("nothing", "stop", "refuse", "refuse"),
}


def window_step(state, command):
    commands = ("resume", "stop", "takeover", "integrate")
    if state not in WINDOW_STEPS or command not in commands:
        raise ValueError(f"Unknown state or command: {state}, {command}")
    return WINDOW_STEPS[state][commands.index(command)]


def uses_windows(operation, record, *, platform, entrypoint):
    """A start depends on the host. For an open batch its saved request decides."""
    if operation == "start":
        return platform == "darwin" and entrypoint == "claude-vscode"
    return bool(record) and record["state"]["intent"]["request"].startswith("window:")


WINDOW_MODES = {"default": "Ask before edits", "acceptEdits": "Edit automatically"}


def confirmed_mode(replies):
    """Return the coordinator's mode from the user's last typed reply, given as (text, mode)."""
    if not replies or replies[-1][0].strip().rstrip(".!").casefold() != "ok":
        raise ValueError("Nothing started. Type ok to start these tasks.")
    mode = replies[-1][1]
    if mode not in WINDOW_MODES:
        raise ValueError(f"Nothing started. The permission mode is {mode}. Change it to "
                         + " or ".join(f'"{name}"' for name in WINDOW_MODES.values()) + " and type ok again.")
    return mode


def check_worker_mode(expected, found):
    if found != expected or expected not in WINDOW_MODES:
        raise ValueError(f"Hold this task. Its window has the permission mode {found}, and this "
                         f"conversation has {expected}. Both need the same permitted mode.")


def window_session(sessions, session):
    """Report whether a session is live, from the files that Claude Code keeps for running sessions."""
    found, readable, unreadable = [], 0, False
    for path in Path(sessions).glob("*.json"):
        try:
            entry = json.loads(path.read_text())
            name = entry["sessionId"]
        except FileNotFoundError:
            continue
        except (OSError, ValueError, KeyError, TypeError):
            unreadable = True
            continue
        readable += 1
        if name != session:
            continue
        pid = entry.get("pid")
        if type(pid) is not int or pid < 1:
            return dict(state="unknown")
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            continue
        except PermissionError:
            pass
        found.append(entry)
    # The coordinator has a file too. With none, the format or the place changed.
    if len(found) > 1 or not found and (unreadable or not readable):
        return dict(state="unknown")
    if not found:
        return dict(state="closed")
    folder, status = found[0].get("cwd"), found[0].get("status")
    if not isinstance(folder, str) or not isinstance(status, str):
        return dict(state="unknown")
    return dict(state="live", status=status, waiting=found[0].get("waitingFor"), folder=folder)


def open_window(sessions, workspace, session, folder, *, run=subprocess.run, sleep=time.sleep):
    """Show one worker window with its session. Return live, closed, unknown or wrong folder.

    The session link goes to the window in front, and VS Code can drop it.
    Check for a live session before each link, so that none opens twice.
    """
    def show(*command):
        try:
            failed = run(command, stdin=subprocess.DEVNULL).returncode
        except OSError as error:
            raise ValueError(f"Cannot run {command[0]}: {error}") from error
        if failed:
            raise ValueError(f"The command {command[0]} failed with exit code {failed}")

    def state(seconds):
        unclear = 0
        while True:
            current = window_session(sessions, session)
            # A new session file has no status for about half a second.
            unclear += current["state"] == "unknown"
            seconds -= current["state"] == "closed"
            if current["state"] == "live" or unclear == 5 or not seconds:
                break
            sleep(1)
        if current["state"] == "live" and Path(current["folder"]).resolve() != Path(folder).resolve():
            return "wrong folder"
        return current["state"]

    link = ("open", "vscode://anthropic.claude-code/open?session=" + session)
    result = state(1)
    if result == "live":
        show("code", str(workspace))
    if result != "closed":
        return result
    for command, seconds in ((("code", "-n", str(workspace)), 8), (link, 20), (("code", str(workspace)), 4), (link, 20)):
        show(*command)
        result = state(seconds)
        if result != "closed":
            break
    return result


def parse_request(request):
    """Validate the entire action before calling a host or touching Git."""
    words = request.split()
    if not words or words[0] not in ("parallel", "build-parallel"):
        raise ValueError("Expected parallel or build-parallel")
    if len(words) == 1:
        return "discover", [], False
    operation, ids = words[1], words[2:]
    manual = operation == "start" and "--manual-integration" in ids
    if manual:
        ids.remove("--manual-integration")
    valid = {"status": (0,), "unfocus": (0,), "focus": (1,), "takeover": (1,),
             "resume": (0, 1), "stop": (0, 1)}
    if (operation not in ("start", "integrate") and len(ids) not in valid.get(operation, ())
            or operation == "start" and len(ids) == 1 or len(ids) != len(set(ids))
            or any(not re.fullmatch(r"T[1-9][0-9]*", task) for task in ids)):
        raise ValueError("Invalid parallel request. See /anchor help parallel")
    return operation, ids, manual
