"""Read-only discovery for parallel tasks."""

from itertools import combinations
from pathlib import Path
import re
import json
import os
import subprocess

from anchor_local import atomic_save, digest, read_reference
from pr_candidate import within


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
        self.identities = []
        for root in (project, team):
            root = Path(root).resolve(strict=True)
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
        if state.get("owners") or state.get("pending"):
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
    return store.save(prior, binding, dict(intent=intent, selected=selected,
                                          owners={t: request for t in selected}))


def release(store, prior, task, *, inactive):
    if inactive is not True or task not in prior["state"]["owners"]:
        raise ValueError("Verify that the current writer has stopped")
    owners = dict(prior["state"]["owners"])
    del owners[task]
    return store.save(prior, prior["binding"], dict(prior["state"], owners=owners))


def _git(root, *args):
    return subprocess.check_output(["git", "-C", root, *args], text=True).strip()


def prepare_checkout(store, record, task, project, team, parent):
    """Create a fresh layout under an unused directory. Never adopt existing files."""
    from pr_candidate import snapshot_roots, team_repo
    project, team = (Path(root).resolve(strict=True) for root in (project, team))
    parent = Path(parent)
    binding = record["binding"]
    if (store.read() != record or task not in record["state"]["owners"]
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
    branch = "feat/worker-" + digest([record["roots"], record["state"]["intent"], task])[:20]
    parent.mkdir(mode=0o700)
    if project != team:
        project_copy.parent.mkdir(parents=True, exist_ok=True)
        _git(project, "worktree", "add", "-q", "--detach", project_copy, binding["project_commit"])
    code.parent.mkdir(parents=True, exist_ok=True)
    _git(team, "worktree", "add", "-q", "-b", branch, code, base)
    return dict(project=str(project_copy), code=str(code), branch=branch, base=base,
                roots=record["roots"], project_commit=binding["project_commit"])


def verify_checkout(checkout, cwd, revision, protected):
    """The host must confirm effective protections for these exact paths."""
    from pr_candidate import team_repo
    code, project = Path(checkout["code"]), Path(checkout["project"])
    cwd = Path(cwd).resolve()
    detail = f"Expected {code} with {project}, tested {cwd} at {revision}"
    if protected is not True or cwd != code or code.resolve() != code or project.resolve() != project:
        raise ValueError(detail)
    for path, identity in zip((project, code), checkout["roots"]):
        info = Path(_git(path, "rev-parse", "--path-format=absolute", "--git-common-dir")).stat()
        if [info.st_dev, info.st_ino] != identity:
            raise ValueError(detail)
    if (_git(code, "branch", "--show-current") != checkout["branch"]
            or _git(code, "rev-parse", "HEAD") != revision
            or (project != code and _git(project, "rev-parse", "HEAD") != checkout["project_commit"])
            or team_repo(project) != code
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


def stage_launch(store, record, task, checkout, protected):
    state = record["state"]
    if (state.get("hold") or state.get("pending") or task not in state["owners"]
            or task in state.get("workers", {}) or state["intent"]["direct"]):
        raise ValueError("Inspect current ownership and pending operations")
    expected = record["binding"]["code_commit"]
    if checkout["roots"] != record["roots"] or checkout["base"] != expected:
        raise ValueError("Wrong worker base or repository")
    verify_checkout(checkout, checkout["code"], expected, protected)
    return _save(store, record, pending=dict(operation="launch", task=task, checkout=checkout))


def confirm_launch(store, record, task, worker):
    state = record["state"]
    pending = state.get("pending") or {}
    if pending.get("operation") != "launch" or pending["task"] != task:
        raise ValueError("No matching pending launch")
    if not worker or worker in state["owners"].values():
        return _save(store, record, hold=f"Verify host ownership of {task}")
    workers = dict(state.get("workers", {}))
    workers[task] = dict(checkout=pending["checkout"], stage="running")
    return _save(store, record, workers=workers, pending=None, hold=None,
                 owners={**state["owners"], task: worker})


def _check_results(checks, revision):
    if not checks or any(
            not c.get("command") or c.get("revision") != revision or c.get("status") != 0
            or type(c.get("count")) is not int or c["count"] < 1 for c in checks):
        raise ValueError("Require passing, nonempty checks for the tested revision")


def _update_worker(store, record, task, **fields):
    workers = dict(record["state"]["workers"])
    workers[task] = dict(workers[task], **fields)
    return _save(store, record, workers=workers)


def collect(store, record, task, owner, proof, *, approved):
    """The main agent confirms the scope and effective controls before collection."""
    state = record["state"]
    worker = state["workers"][task]
    if (approved is not True or state["owners"].get(task) != owner
            or worker["stage"] != "running" or proof.get("task") != task
            or not proof.get("decisions")):
        raise ValueError("Confirm the current worker, task and approvals")
    checkout = worker["checkout"]
    revision = proof["revision"]
    verify_checkout(checkout, proof["cwd"], revision, approved)
    _check_results(proof.get("checks"), revision)
    code = checkout["code"]
    base = checkout["base"]
    if _git(code, "status", "--porcelain", "--untracked-files=all", "--ignore-submodules=none"):
        raise ValueError("Worker has uncommitted changes")
    commits = _git(code, "rev-list", base + ".." + revision).splitlines()
    kind = proof.get("kind")
    if kind == "verification":
        if commits or proof.get("test"):
            raise ValueError("Verification must leave code unchanged")
    elif kind == "build":
        if not proof.get("sequence") or proof.get("test") not in commits[1:]:
            raise ValueError("Require the sequence and separate test and implementation commits")
    elif kind not in ("documentation", "setup", "tests-only"):
        raise ValueError("Unknown task kind")
    changes = _git(code, "diff", "--no-renames", "--name-only", "-z", base, revision).split("\0")
    return _update_worker(store, record, task, stage="ready", proof=proof,
                          changes=list(filter(None, changes)), commits=commits)


def ask(store, record, tasks, question, scope):
    workers = dict(record["state"]["workers"])
    if not question or not scope or not tasks:
        raise ValueError("Identify the decision and its affected scope")
    for task in tasks:
        worker = workers[task]
        if worker["stage"] not in ("running", "ready") or scope in worker.get("answers", {}):
            raise ValueError("Recheck the current task and previous decisions")
        workers[task] = dict(worker, scope=scope, question=question, stage="waiting")
    return _save(store, record, workers=workers)


def answer(store, record, choices):
    if not isinstance(choices, dict) or not choices or store.read() != record:
        raise ValueError("Clarify which pending questions the reply addresses")
    original = record["state"]["workers"]
    workers = dict(original)
    for task, (scope, choice) in choices.items():
        worker = workers[task]
        prior = worker.get("answers", {})
        if choice and prior.get(scope) == choice:
            continue
        if not choice or worker.get("scope") != scope or worker["stage"] != "waiting":
            raise ValueError("Missing or changed decision scope")
        stage = {"decline": "blocked", "revise": "reassess"}.get(choice, "running")
        workers[task] = dict(worker, answers={**prior, scope: choice}, stage=stage,
                             scope=None, question=None)
    return record if workers == original else _save(store, record, workers=workers)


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
        stale = False
        if info and stage != "integrated":
            try:
                stale = (_git(info["code"], "rev-parse", "HEAD") != proof.get("revision", info["base"])
                         or _git(info["code"], "branch", "--show-current") != info["branch"])
            except (OSError, subprocess.CalledProcessError):
                stale = True
        tasks[task] = dict(owner=state["owners"].get(task), stage=stage,
                           question=worker.get("question"), stale=stale,
                           result=proof.get("checks"), blocker=worker.get("blocker"),
                           next_action="verify checkout" if stale else {
                               "waiting": "answer question", "ready": "verify integration",
                               "blocked": "resolve blocker", "reassess": "recheck scope",
                               "integrated": "check progress", "stopped": "resume"
                           }.get(stage, "inspect worker"))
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
    state = record["state"]
    worker = state["workers"][task]
    if (not owner or task not in state["owners"] or owner in state["owners"].values()
            or worker["stage"] in ("integrated", "blocked", "reassess")
            or worker.get("destination", owner) != owner):
        raise ValueError("Check the current owner and pending transfer")
    if inactive is not True:
        return _update_worker(store, record, task, stage="transferring",
                              destination=owner, blocker="Confirm prior writer stopped")
    updated = dict(worker, stage="manual" if owner == "developer" else "running",
                   recheck=True, blocker=None)
    if updated.get("question"):
        updated["stage"] = "waiting"
    updated.pop("destination", None)
    if "proof" in updated:
        updated["previous_proof"] = updated.pop("proof")
    return _save(store, record, workers={**state["workers"], task: updated},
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
                 stopped=task is None or state.get("stopped", False), hold="Stopped work")


def resume(store, record, binding, owners, task=None, *, verified):
    state = record["state"]
    if (not verified or binding != record["binding"] or store.read() != record
            or state.get("pending") or (task and task not in state["selected"])):
        raise ValueError("Reconcile ownership, pending operations and current inputs first")
    paused = set(state.get("paused", ()))
    targets = paused if task is None else paused.intersection([task])
    if not targets:
        return record
    workers = dict(state.get("workers", {}))
    current = dict(state["owners"])
    for key in targets:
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
        stage = item.pop("before_stop")
        if stage == "ready" and (item["proof"]["revision"] != revision
                                 or _git(root, "status", "--porcelain")):
            raise ValueError(f"Stale proof for {key}. Recheck the worker result.")
        if stage in ("running", "waiting"):
            if not owners.get(key) or owners[key] in current.values():
                raise ValueError(f"Confirm a fresh owner for {key}")
            current[key] = owners[key]
        workers[key] = dict(item, stage=stage)
    remaining = paused - targets
    return _save(store, record, workers=workers, owners=current, paused=sorted(remaining),
                 stopped=bool(remaining and state.get("stopped")),
                 hold="Stopped work" if remaining else None)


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
        if stage != "ready" or task not in approved:
            blockers[task] = stage if stage != "ready" else "approval required"
            continue
        try:
            proof = worker["proof"]
            verify_checkout(worker["checkout"], proof["cwd"], proof["revision"], True)
            _check_results(proof["checks"], proof["revision"])
            if _git(proof["cwd"], "--no-optional-locks", "status", "--porcelain",
                    "--ignore-submodules=none"):
                raise ValueError("Worker changed after checks")
        except (KeyError, OSError, ValueError, subprocess.CalledProcessError) as error:
            blockers[task] = str(error)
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
    for task in selected:
        tip = record["state"]["workers"][task]["proof"]["revision"]
        try:
            _git(code, "merge", "--no-edit", "--ff", tip)
        except subprocess.CalledProcessError as error:
            raise ValueError(f"Cannot combine {task}. Inspect {code}") from error
    revision = _git(code, "rev-parse", "HEAD")
    project_commit = project_base if project != team else revision
    if team_repo(pair) != code:
        raise ValueError("Check combined runner location")
    report = check(pair, code, revision, tuple(selected))
    _check_results(report.get("checks"), revision)
    if (report.get("project_commit") != project_commit
            or _git(pair, "rev-parse", "HEAD") != project_commit
            or _git(code, "rev-parse", "HEAD") != revision
            or any(_git(path, "status", "--porcelain", "--ignore-submodules=none")
                   for path in {pair, code})):
        raise ValueError("Combined inputs changed or wrong project revision")
    return dict(base=base, revision=revision, project_commit=project_commit,
                selected=selected, report=report, code=str(code), project=str(pair),
                target=binding["target"], source=record["checksum"])


def _guard_target(team, target, base, revision):
    if (_git(team, "symbolic-ref", "-q", "HEAD") != "refs/heads/" + target
            or _git(team, "rev-parse", "HEAD") != base):
        raise ValueError("The destination moved")
    gitdir = Path(_git(team, "rev-parse", "--absolute-git-dir"))
    if any((gitdir / marker).exists() for marker in (
            "MERGE_HEAD", "CHERRY_PICK_HEAD", "REVERT_HEAD", "rebase-merge",
            "rebase-apply", "sequencer", "index.lock")):
        raise ValueError("Finish the current Git operation first")
    if _git(team, "--no-optional-locks", "status", "--porcelain",
            "--untracked-files=no", "--ignore-submodules=none"):
        raise ValueError("Protect staged and unstaged work before integration")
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


def _fast_forward(team, target, base, revision):
    """Have Git lock the expected ref before touching the checked-out tree."""
    with subprocess.Popen(["git", "-C", team, "update-ref", "--stdin"],
                          stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True) as txn:
        txn.stdin.write(f"start\nupdate refs/heads/{target} {revision} {base}\nprepare\n")
        txn.stdin.flush()
        if txn.stdout.readline() != "start: ok\n" or txn.stdout.readline() != "prepare: ok\n":
            raise ValueError("Git refused the expected branch update")
        try:
            _guard_target(team, target, base, revision)
            _git(team, "read-tree", "-m", "-u", base, revision)
        except Exception:
            txn.communicate("abort\n")
            raise
        result, _ = txn.communicate("commit\n")
        if txn.returncode or result != "commit: ok\n":
            raise ValueError("Check the actual branch, index and files before retrying")


def advance(store, record, team, candidate, *, default, approved):
    import fcntl
    target = candidate["target"]
    base, revision = candidate["base"], candidate["revision"]
    if (approved is not True or not default or target == default or target != record["binding"]["target"]
            or record["state"].get("pending") or candidate["source"] != record["checksum"]
            or not all(re.fullmatch(r"[a-f0-9]{40}(?:[a-f0-9]{24})?", x) for x in (base, revision))):
        raise ValueError("Verify destination, authorization and current selection")
    _check_results(candidate["report"]["checks"], revision)
    common = Path(_git(team, "rev-parse", "--path-format=absolute", "--git-common-dir")).stat()
    if ([common.st_dev, common.st_ino] != record["roots"][1]
            or _git(candidate["code"], "rev-parse", "HEAD") != revision
            or _git(candidate["project"], "rev-parse", "HEAD") != candidate["project_commit"]
            or subprocess.run(["git", "-C", team, "merge-base", "--is-ancestor", base, revision]).returncode):
        raise ValueError("Recheck the combined candidate")
    _guard_target(team, target, base, revision)
    pending = _save(store, record, pending=dict(candidate, operation="advance"))
    directory = os.open(store.path.parent, os.O_RDONLY)
    try:
        fcntl.flock(directory, fcntl.LOCK_EX)
        if store.read() != pending:
            raise ValueError("Stop or record change before integration")
        _guard_target(team, target, base, revision)
        if base != revision:
            _fast_forward(team, target, base, revision)
        if (_git(team, "rev-parse", "HEAD") != revision or
                _git(team, "write-tree") != _git(team, "rev-parse", revision + "^{tree}")):
            raise ValueError("Reconcile the branch and index before retrying")
        return pending
    finally:
        os.close(directory)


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
    actual = _git(team, "rev-parse", "HEAD")
    landed = actual == pending["revision"]
    if operation == "progress":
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
