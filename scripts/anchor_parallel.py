"""Read-only discovery for parallel tasks."""

from itertools import combinations
from pathlib import Path
import re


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
    def __init__(self, home, project, team):
        raise NotImplementedError("not implemented")
