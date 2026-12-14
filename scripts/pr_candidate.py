"""Prepare clean checkouts and verify a reviewed candidate. Never publishes."""
import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import sys

HASH = r"(?:[0-9a-f]{40}|[0-9a-f]{64})"
FINAL = re.compile(rf"- \d{{4}}-\d{{2}}-\d{{2}}, (all tasks|full review|focused review),"
                   rf" round (?P<round>[1-9]\d*), at ({HASH})"
                   rf"(?:, companion ({HASH}))?, clean: (?P<summary>.+)")
COUNTS = re.compile(r"(\d+) unmet, (\d+) important, (\d+) pre-existing, (\d+) diagram, (\d+) nit")
SCOPE = re.compile(r"  - Scope: AC[1-9]\d*(?:, AC[1-9]\d*)*"
                   r" \| Reason: [^\s|][^|]* \| Proof: [^\s|][^|]*"
                   r" \| Blockers: (none|I[1-9]\d*(?:, I[1-9]\d*)*)")
FINDING = re.compile(r"  - ([IPDN])([1-9]\d*) \[(?:none|AC[1-9]\d*(?:, AC[1-9]\d*)*)\]: \S.*")


def git(repo, *args):
    return subprocess.check_output(["git", "-C", repo, *args])


def head(repo):
    return git(repo, "rev-parse", "HEAD").decode().strip()


def team_repo(project):
    path = "docs/adopted-repo.md"
    if not git(project, "ls-tree", "HEAD", "--", path):
        return project
    text = git(project, "show", "HEAD:" + path).decode()
    matches = re.findall(r"(?m)^- Code repo: *`?([^`\r\n]+?)`? *$", text)
    if len(matches) != 1 or os.path.isabs(matches[0]):
        raise ValueError("expected one relative Code repo path")
    team = (project / matches[0]).resolve(strict=True)
    if (os.path.normpath(matches[0]) != os.path.relpath(team, project)
            or team == project or team in project.parents or project in team.parents
            or Path(os.fsdecode(git(team, "rev-parse", "--show-toplevel")).strip()).resolve() != team):
        raise ValueError("expected a separate team repo at its recorded relative path")
    return team


def snapshot(project, team, target):
    base = Path(os.path.commonpath([project, team]))
    target = target.resolve()
    if any(target == repo or repo in target.parents for repo in (project, team)):
        raise ValueError("choose a new snapshot directory outside the repositories")
    target.mkdir()  # Refuse to reuse or overwrite a snapshot.
    copies = {}
    for repo in dict.fromkeys((project, team)):
        dest = target / "tree" / repo.relative_to(base)
        dest.parent.mkdir(parents=True, exist_ok=True)
        revision = head(repo)
        subprocess.run(["git", "clone", "-q", "--no-checkout", "--no-local", "--", repo, dest], check=True)
        git(dest, "fetch", "-q", "--no-tags", "origin", revision)
        git(dest, "checkout", "-q", "--detach", revision)
        git(dest, "remote", "remove", "origin")
        # A clone doesn't copy this setting, and check-starter.sh needs it.
        hooks = subprocess.run(["git", "-C", repo, "config", "--local", "core.hooksPath"],
                               capture_output=True, text=True)
        if hooks.returncode == 0:
            git(dest, "config", "core.hooksPath", hooks.stdout.strip())
        copies[repo] = dest
    print(json.dumps({"project": str(copies[project]), "code": str(copies[team]),
                      "project_commit": head(copies[project]), "code_commit": head(copies[team])}))


def split_reviews(text):
    chunks = re.split(r"(?m)^## Reviews[ \t]*$", text)
    if len(chunks) != 2:
        raise ValueError("expected one Reviews section")
    section, heading, tail = chunks[1].partition("\n## ")
    return chunks[0], [line for line in section.splitlines() if line.strip()], heading + tail


def next_round(tasks):
    _, lines, _ = split_reviews(tasks)
    for line in reversed(lines):
        record = FINAL.fullmatch(line)
        if record and (record["summary"] == "nothing to fix" or COUNTS.fullmatch(record["summary"])):
            return int(record["round"]) + 1
    return 1


def final_review(tasks):
    _, lines, _ = split_reviews(tasks)
    dated = [i for i, line in enumerate(lines) if re.match(r"^- \d{4}-", line)]
    record = FINAL.fullmatch(lines[dated[-1]]) if dated else None
    if not record:
        raise ValueError("latest review must be clean and cover all tasks")
    kind, round_no, code, companion, summary = record.groups()
    if kind == "focused review":
        raise ValueError("focused review requires verified prior coverage")
    legacy = kind == "all tasks"
    expected = dict.fromkeys("IPDN", 0)
    if summary != "nothing to fix":
        counts = COUNTS.fullmatch(summary)
        if not counts or int(counts[1]):
            raise ValueError("unmet criterion or invalid review summary")
        expected = dict(zip("IPDN", map(int, counts.groups()[1:])))
    # Older summaries have no details. A new block must account for every finding.
    start = dated[-1] + 1
    blockers = []
    if not legacy:
        scope = SCOPE.fullmatch(lines[start]) if start < len(lines) else None
        if not scope:
            raise ValueError("invalid or missing review scope, reason, proof or blockers")
        if scope[1] != "none":
            blockers = scope[1].split(", ")
        start += 1
    seen = dict.fromkeys(expected, 0)
    while start < len(lines) and lines[start].startswith("  - "):
        detail = FINDING.fullmatch(lines[start])
        if not detail or int(detail[2]) != seen[detail[1]] + 1:
            raise ValueError("invalid finding details")
        seen[detail[1]] += 1
        start += 1
    if (not legacy or any(seen.values())) and seen != expected:
        raise ValueError("finding details must match the review counts")
    if blockers:
        if len(set(blockers)) != len(blockers) or any(int(b[1:]) > seen["I"] for b in blockers):
            raise ValueError("invalid blocker IDs")
        raise ValueError("resolve every blocker before publication")
    decisions = lines[start:]
    if len(decisions) != expected["I"] or any(
            not re.fullmatch(rf"- Accepted {code} round {round_no} I{n}: \S.*", line)
            for n, line in enumerate(decisions, 1)):
        raise ValueError("each important finding needs its recorded user decision")
    return code, companion, lines[dated[-1]:]


def check_delta(repo, reviewed, feature=None, additions=None):
    git(repo, "merge-base", "--is-ancestor", reviewed, "HEAD")
    paths = git(repo, "diff", "--no-ext-diff", "--no-renames", "--ignore-submodules=none",
                "--name-only", "-z", reviewed, "HEAD", "--").split(b"\0")
    for raw in filter(None, paths):
        path = os.fsdecode(raw)
        if not feature or path not in (feature + "/tasks.md", "CLAUDE.md"):
            raise ValueError("changed since review: " + path)
        blobs = []
        for rev in (reviewed, "HEAD"):
            if not git(repo, "ls-tree", rev, "--", path).startswith(b"100644 blob "):
                raise ValueError("changed file type or mode: " + path)
            blobs.append(git(repo, "show", rev + ":" + path).decode())
        old, new = blobs
        if path == "CLAUDE.md":
            # Only compare progress inside the existing Current work section.
            def mask(text, next_line=rf"- Next: /anchor (?:review|pr|retro)(?: {re.escape(feature)})?"):
                before, header, rest = text.partition("\n## Current work\n")
                if text.startswith("## Current work\n"):
                    before, header, rest = "", "## Current work\n", text[len("## Current work\n"):]
                section, following, tail = rest.partition("\n## ")
                section = re.sub(r"(?m)^- Task: (?:none|T[1-9]\d*)$", "- Task:", section)
                # None is not text, so no line in CLAUDE.md can equal a hidden Next line.
                lines = [None if re.fullmatch(next_line, line) else line for line in section.split("\n")]
                return before, header, lines, following, tail
            if mask(old) != mask(new):
                # Equal once every Next line is hidden: the Next line alone caused the difference.
                if mask(old, "- Next:.*") == mask(new, "- Next:.*"):
                    raise ValueError('the "Next:" line in Current work changed since review')
                raise ValueError("project instructions changed since review")
        else:
            prefix, prior, tail = split_reviews(old)
            if split_reviews(new) != (prefix, prior + additions, tail):
                raise ValueError("task or prior review evidence changed since review")
            # The final diff alone cannot distinguish an appended result from
            # a result that was committed and later rewritten.
            commits = git(repo, "rev-list", "--ancestry-path", "--full-history",
                          reviewed + "..HEAD", "--", path).decode().splitlines()
            final_lines = prior + additions
            for commit in commits:
                _, saved, _ = split_reviews(git(repo, "show", commit + ":" + path).decode())
                if saved[:len(prior)] != prior or saved != final_lines[:len(saved)]:
                    raise ValueError("committed review evidence changed since review")


def clean(repo):
    if git(repo, "status", "--porcelain", "--untracked-files=all", "--ignore-submodules=none"):
        raise ValueError("verification needs a clean snapshot")


def verify(project, team, feature):
    revisions = {repo: head(repo) for repo in (project, team)}
    for repo in revisions:
        clean(repo)
    for name in ("spec", "plan", "tasks"):
        text = git(project, "show", f"HEAD:{feature}/{name}.md").decode()
        if re.findall(r"(?m)^Status: (.*)$", text) != ["approved"]:
            raise ValueError(name + " must be approved")
    tasks = text
    sections = re.split(r"(?m)^## ", tasks)[1:]
    items = [s for s in sections if re.match(r"T\d+:", s)]
    if not items or any(re.findall(r"(?m)^- Done: (.*)$", task) != ["yes"] for task in items):
        raise ValueError("every task must be done")
    code, companion, additions = final_review(tasks)
    if (team != project) != bool(companion):
        raise ValueError("review must identify the correct code and companion commits")
    if companion:
        check_delta(team, code)
    check_delta(project, companion or code, feature, additions)
    subprocess.run(["scripts/run-checks.sh"], cwd=project, check=True)
    for repo, rev in revisions.items():
        clean(repo)
        if head(repo) != rev:
            raise ValueError("candidate moved during checks")
    print("Verified code commit " + revisions[team])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    cmd = parser.add_subparsers(dest="command", required=True)
    cmd.add_parser("snapshot").add_argument("directory", type=Path)
    cmd.add_parser("verify").add_argument("feature")
    cmd.add_parser("next-round").add_argument("feature")
    args = parser.parse_args()
    project = Path(os.fsdecode(git(".", "rev-parse", "--show-toplevel")).strip()).resolve()
    if args.command != "snapshot" and not re.fullmatch(r"specs/\d{3}-[a-z0-9-]+", args.feature):
        raise ValueError("expected specs/NNN-name")
    if args.command == "next-round":
        print(next_round(git(project, "show", f"HEAD:{args.feature}/tasks.md").decode()))
        return
    team = team_repo(project)
    if args.command == "snapshot":
        snapshot(project, team, args.directory)
    else:
        verify(project, team, args.feature)


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        sys.exit(f"PR verification stopped: {error}")
