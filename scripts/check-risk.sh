#!/bin/sh
# Self-contained so a caller can execute the exact revision used for the policy.
exec python3 -I - "$@" <<'PY'
import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

TIERS = ("low", "medium", "high")
ROLES = ("project", "companion", "team")


def git(repo, *args, **kwargs):
    return subprocess.run(["git", "-C", repo, *args], stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE, check=True, **kwargs).stdout


def parse_policy(data):
    policy = json.loads(data)
    if not isinstance(policy, dict) or type(policy.get("version")) is not int or policy["version"] != 1:
        raise ValueError("unsupported policy version")
    rules = policy.get("rules")
    if not isinstance(rules, list) or not rules:
        raise ValueError("policy needs a nonempty rules list")
    names = set()
    for rule in rules:
        if not isinstance(rule, dict) or set(rule) != {"name", "paths", "risk", "repo"}:
            raise ValueError("unexpected or missing rule fields")
        name = rule["name"]
        if not isinstance(name, str) or not name.strip() or name in names:
            raise ValueError("rule names must be nonempty and unique")
        names.add(name)
        if rule["risk"] not in TIERS or rule["repo"] not in (*ROLES, "all"):
            raise ValueError("invalid tier or repo role in " + name)
        paths = rule["paths"]
        if not isinstance(paths, list) or not paths or not all(isinstance(p, str) and p and
                not p.startswith(("/", ":")) and ".." not in p.split("/") and "\x00" not in p
                for p in paths):
            raise ValueError("invalid path globs in " + name)
    effects = policy.get("effects", {})
    if not isinstance(effects, dict) or any(not k.strip() or v not in TIERS for k, v in effects.items()):
        raise ValueError("invalid effect tiers")
    options = ("workflowApprovals", "requireHighRiskTestApproval")
    if any(type(policy.get(key, False)) is not bool for key in options):
        raise ValueError("approval settings must be booleans")
    if set(policy) - {"version", "rules", "effects", *options}:
        raise ValueError("unknown policy fields")
    return rules, effects, policy


def names(output):
    return {os.fsdecode(name) for name in output.split(b"\0") if name}


def changed_paths(repo, start):
    # Compare each layer so a staged edit reversed in the worktree still counts.
    git(repo, "merge-base", "--is-ancestor", start, "HEAD")
    opts = ("--ignore-submodules=none", "--no-renames", "--name-only", "-z")
    return (names(git(repo, "diff", *opts, start, "HEAD", "--")) |
            names(git(repo, "diff", *opts, "--cached", "--")) |
            names(git(repo, "diff", *opts, "--")) |
            names(git(repo, "ls-files", "--others", "--exclude-standard", "-z")))


def classify(repo, paths, role, rules, index):
    env = {**os.environ, "GIT_INDEX_FILE": str(index)}
    blob = git(repo, "hash-object", "--stdin", input=b"").strip()
    # Use the synthetic index only for pathspec matching; never read file contents.
    entries = bytearray()
    for path in sorted(paths):
        if any(part in ("", ".", "..", ".git") for part in path.split("/")):
            raise ValueError("expected a repository-relative file path")
        entries.extend(b"100644 " + blob + b"\t" + os.fsencode(path) + b"\0")
    git(repo, "update-index", "-z", "--index-info", input=entries, env=env)
    hits = {p: [] for p in paths}
    for rule in rules:
        if rule["repo"] in (role, "all"):
            patterns = [":(top,glob)" + p for p in rule["paths"]]
            for path in names(git(repo, "ls-files", "-z", "--", *patterns, env=env)):
                hits[path].append(rule)
    details = {}
    for path, matches in sorted(hits.items()):
        tier = max((r["risk"] for r in matches), key=TIERS.index, default="high")
        details[path] = {"risk": tier, "rules": [r["name"] for r in matches]}
    return details


def snapshot(repo, revision, path):
    """Return a regular Git blob, or None for an absent path."""
    if revision == ":":
        rows = git(repo, "ls-files", "-s", "-z", "--", path)
        if not rows:
            return None
        mode, oid, stage = rows.split(b"\t", 1)[0].split()
        if stage != b"0":
            raise ValueError("unmerged workflow record")
    else:
        rows = git(repo, "ls-tree", "-z", revision, "--", path)
        if not rows:
            return None
        mode, _, oid = rows.split(b"\t", 1)[0].split()
    if mode != b"100644":
        raise ValueError("workflow records must be regular non-executable files")
    return git(repo, "cat-file", "blob", oid).decode()


def versions(repo, start, path):
    revisions = git(repo, "rev-list", "--reverse", "--first-parent", start + "..HEAD",
                    "--", path).decode().splitlines()
    for rev in [start, *revisions, ":"]:
        yield snapshot(repo, rev, path)
    local = Path(repo) / path
    if local.resolve() != local or local.is_symlink():
        raise ValueError("workflow record uses a symlink")
    if local.exists() and (not local.is_file() or local.stat().st_mode & 0o111):
        raise ValueError("invalid workflow record type")
    yield local.read_text() if local.exists() else None


def current_work(text):
    """Mask only well-formed pointers inside the single Current work section."""
    sections = text.split("## Current work\n")
    if len(sections) != 2:
        return text
    section, heading, rest = sections[1].partition("\n## ")
    section = re.sub(r"(?m)^- Task: (?:none|T[1-9][0-9]*)$", "- Task: POINTER", section)
    section = re.sub(r"(?m)^- Spec: (?:none|specs/\d{3}-[a-z0-9-]+/?)$",
                     "- Spec: POINTER", section)
    section = re.sub(r"(?m)^- Next: /anchor (?:brief specs/\d{3}-[a-z0-9-]+|chart|build T[1-9][0-9]*|review|pr|retro)$",
                     "- Next: POINTER", section)
    return sections[0] + "## Current work\n" + section + heading + rest


def record_step(path, old, new, task, review_line):
    if new is None:
        return False
    if path == "CLAUDE.md":
        return old is not None and current_work(old) == current_work(new)
    # Drafts are still subject to the caller's scope and effect assessment.
    if old is None or re.findall(r"(?m)^Status: (.+)$", old) == ["draft"]:
        status = re.findall(r"(?m)^Status: (.+)$", new)
        return status in (["draft"], ["approved"])
    if review_line and path.endswith("/tasks.md") and review_line not in old.splitlines():
        prefix, heading, reviews = new.partition("\n## Reviews\n")
        entries, following, tail = reviews.partition("\n## ")
        lines = entries.splitlines(keepends=True)
        if heading and entries.rstrip().endswith(review_line) and lines.count(review_line + "\n") == 1:
            lines.remove(review_line + "\n")
            new = prefix + heading + "".join(lines) + following + tail
    if old == new:
        return True
    if not task:
        return False
    # Only progress for the selected task may change inside an approved file.
    boundary = r"(?=^#{1,3} |\Z)"
    if path.endswith("/tasks.md"):
        pattern = r"(?ms)(^## " + task + r": [^\n]*\n)(.*?)" + boundary
        before = re.search(pattern, old)
        after = re.search(pattern, new)
        if not before or not after:
            return False
        expected = before[2]
        if "- Done: yes" in after[2].splitlines():
            expected = re.sub(r"(?m)^- Done: no$", "- Done: yes", expected)
        test_commit = re.search(r"(?m)^- Test commit: ([0-9a-f]{7,64})$", after[2])
        if test_commit:
            expected = re.sub(r"(?m)^- Test commit: none$", test_commit[0], expected)
        return new == old[:before.start(2)] + expected + old[before.end(2):]
    if path.endswith("/plan.md"):
        # Diagrams are bounded by their task heading within Task sequences.
        def without_sequence(text):
            prefix, sep, seq = text.partition("\n## Task sequences\n")
            if not sep:
                return text, 0
            body, heading, tail = seq.partition("\n## ")
            pattern = r"(?ms)^### " + task + r": [^\n]*\n(.*?)" + boundary
            count = 0

            def remove_diagram(match):
                nonlocal count
                content = match[1].strip()
                diagram = (r"(?:Proposed|Implemented) behavior\s*\n\s*```mermaid\n"
                           r"sequenceDiagram\n(?:(?!```).)*?\n```")
                reference = r'(?:Proposed|Implemented) behavior: see "Sequence" in spec\.md'
                if re.fullmatch(diagram, content, re.S) or re.fullmatch(reference, content):
                    count += 1
                    return ""
                return match[0]
            remaining = re.sub(pattern, remove_diagram, body).rstrip()
            return prefix + sep + remaining + heading + tail, count

        original, previous = without_sequence(old)
        updated, current = without_sequence(new)
        return original == updated and previous <= 1 and current == 1
    return False


def bookkeeping(repo, start, path, task, review_line):
    history = iter(versions(repo, start, path))
    old = next(history)
    for new in history:
        if old != new and not record_step(path, old, new, task, review_line):
            return False
        old = new
    return True


def criterion_exists(repo, revision, criterion):
    match = re.fullmatch(r"(\d{3})-(AC[1-9]\d*)", criterion or "")
    if not match:
        return False
    folders = git(repo, "ls-tree", "--name-only", revision + ":specs").decode().splitlines()
    folders = [f for f in folders if f.startswith(match[1] + "-")]
    if len(folders) != 1:
        return False
    spec = snapshot(repo, revision, "specs/" + folders[0] + "/spec.md") or ""
    sections = re.split(r"(?m)^## Acceptance criteria[ \t]*$", spec)
    if len(sections) != 2 or re.findall(r"(?m)^Status: (.+)$", spec) != ["approved"]:
        return False
    criteria = sections[1].partition("\n## ")[0]
    return bool(re.search(r"(?m)^- " + match[2] + r":[ \t]*\S", criteria))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--validate", type=Path)
    parser.add_argument("--policy-repo", type=Path)
    parser.add_argument("--pin")
    parser.add_argument("--repo", type=Path)
    parser.add_argument("--role", choices=ROLES)
    parser.add_argument("--start")
    parser.add_argument("--planned", nargs="+")
    parser.add_argument("--effect", action="append", default=[])
    parser.add_argument("--criterion")
    parser.add_argument("--focused-test")
    parser.add_argument("--feature", help="current specs/NNN-name folder")
    parser.add_argument("--task", help="current task ID")
    parser.add_argument("--review-line", help="exact result returned by the independent reviewer")
    args = parser.parse_args()
    if args.review_line and not re.fullmatch(
            r"- \d{4}-\d{2}-\d{2}, (?:T\d+(?:-T\d+)?|all tasks), round \d+, at [a-f0-9]{7,64}(?:, companion [a-f0-9]{40,64})?(?:, clean)?: [^\r\n]+",
            args.review_line):
        parser.error("invalid review line")
    if args.feature and not re.fullmatch(r"specs/\d{3}-[a-z0-9-]+", args.feature):
        parser.error("invalid feature folder")
    if args.task and not re.fullmatch(r"T[1-9]\d*", args.task):
        parser.error("invalid task ID")
    if args.validate:
        parse_policy(args.validate.read_bytes())
        return
    if not all((args.policy_repo, args.pin, args.repo, args.role, args.start)):
        parser.error("supply --policy-repo, --pin, --repo, --role and --start")
    for ref in (args.pin, args.start):
        if len(ref) not in (40, 64) or any(c not in "0123456789abcdef" for c in ref):
            raise ValueError("expected a full commit hash")
    rules, effects, policy = parse_policy(git(args.policy_repo, "show", args.pin + ":.anchor/risk-policy.json"))
    repo = os.fsdecode(git(args.repo, "rev-parse", "--show-toplevel").rstrip(b"\n"))
    paths = set(args.planned) if args.planned else changed_paths(repo, args.start)
    with tempfile.TemporaryDirectory() as temp:
        details = classify(repo, paths, args.role, rules, Path(temp) / "index")
    enabled = policy.get("workflowApprovals", False)
    records = {f"{args.feature}/{name}.md" for name in ("spec", "plan", "tasks")} if args.feature else set()
    if enabled:
        for path, detail in details.items():
            local = Path(repo) / path
            if local.resolve() != local:
                detail.update(risk="high", rules=["symlink"])
            elif "feature-tests" in detail["rules"] and git(repo, "ls-tree", args.start, "--", path):
                detail.update(risk="high", rules=["existing-test"])
    if enabled and args.role != "team" and not args.planned:
        for path, detail in details.items():
            if path == "CLAUDE.md" or path in records:
                # Explicit high rules always take precedence over bookkeeping.
                if not (detail["rules"] and detail["risk"] == "high") and bookkeeping(
                        repo, args.start, path, args.task, args.review_line):
                    details[path] = {"risk": "low", "rules": ["workflow-progress"]}
                else:
                    detail["risk"] = "high"
    overall = max((d["risk"] for d in details.values()), key=TIERS.index, default="high")
    effective = max([overall, *(effects.get(e, "high") for e in args.effect)], key=TIERS.index)
    automatic = enabled and bool(args.effect) and effective != "high"
    if automatic and effective == "medium":
        automatic = bool((args.focused_test or "").strip()) and criterion_exists(
            args.policy_repo, args.pin if args.role == "team" else args.start, args.criterion)
        if not automatic:
            effective = "high"
    print(json.dumps({"risk": overall, "effective_risk": effective if args.effect else "high",
                      "approval": "automatic" if automatic else "manual",
                      "workflowApprovals": enabled,
                      "requireHighRiskTestApproval": policy.get("requireHighRiskTestApproval", False), "paths": details, "policy_commit": args.pin,
                      "effects": effects, "matched_rules": sorted({
                          name for d in details.values() for name in d["rules"]})}))


try:
    main()
except (OSError, ValueError, subprocess.CalledProcessError) as error:
    print("Risk policy or evaluation error; manual review required:", error, file=sys.stderr)
    sys.exit(2)
PY
