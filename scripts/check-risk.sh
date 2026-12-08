#!/bin/sh
# Self-contained so a caller can execute the exact revision used for the policy.
exec python3 -I - "$@" <<'PY'
import argparse
import json
import os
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
    if set(policy) - {"version", "rules", "effects"}:
        raise ValueError("unknown policy fields")
    return rules, effects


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


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--validate", type=Path)
    parser.add_argument("--policy-repo", type=Path)
    parser.add_argument("--pin")
    parser.add_argument("--repo", type=Path)
    parser.add_argument("--role", choices=ROLES)
    parser.add_argument("--start")
    parser.add_argument("--planned", nargs="+")
    args = parser.parse_args()
    if args.validate:
        parse_policy(args.validate.read_bytes())
        return
    if not all((args.policy_repo, args.pin, args.repo, args.role, args.start)):
        parser.error("supply --policy-repo, --pin, --repo, --role and --start")
    for ref in (args.pin, args.start):
        if len(ref) not in (40, 64) or any(c not in "0123456789abcdef" for c in ref):
            raise ValueError("expected a full commit hash")
    rules, effects = parse_policy(git(args.policy_repo, "show", args.pin + ":.anchor/risk-policy.json"))
    repo = os.fsdecode(git(args.repo, "rev-parse", "--show-toplevel").rstrip(b"\n"))
    paths = set(args.planned) if args.planned else changed_paths(repo, args.start)
    with tempfile.TemporaryDirectory() as temp:
        details = classify(repo, paths, args.role, rules, Path(temp) / "index")
    overall = max((d["risk"] for d in details.values()), key=TIERS.index, default="high")
    print(json.dumps({"risk": overall, "paths": details, "policy_commit": args.pin,
                      "effects": effects, "matched_rules": sorted({
                          name for d in details.values() for name in d["rules"]})}))


try:
    main()
except (OSError, ValueError, subprocess.CalledProcessError) as error:
    print("Risk policy or evaluation error; manual review required:", error, file=sys.stderr)
    sys.exit(2)
PY
