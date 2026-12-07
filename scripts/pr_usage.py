#!/usr/bin/env python3
"""Saves an estimate of the Claude Code tokens used for a PR in pr-usage.md.

Usage: python3 scripts/pr_usage.py [PR number]

Without a number, it uses the current branch's PR. Needs gh. It reads Claude
Code's own logs, whose format can change in any version.
"""
import argparse
import datetime
import json
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SAVED = ROOT / "pr-usage.md"
COUNTS = (
    "input_tokens",
    "cache_creation_input_tokens",
    "cache_read_input_tokens",
    "output_tokens",
)
HEADER = """# Claude Code usage per PR

Estimates from this machine's logs, saved by `scripts/pr_usage.py`.

| PR | Branch | Updated | Responses | Uncached input | Cache write | Cache read | Output |
|---|---|---|---|---|---|---|---|
"""


def find_pr(number):
    command = ["gh", "pr", "view", *([] if number is None else [str(number)]),
               "--json", "number,headRefName,url"]
    try:
        result = subprocess.run(command, cwd=ROOT, capture_output=True, text=True)
    except OSError as error:
        sys.exit(f"Can't run gh: {error}")
    if result.returncode != 0:
        sys.exit(f"Can't find the PR: {result.stderr.strip()}")
    return json.loads(result.stdout)


def read_sessions():
    """Returns the log entries of each session, including its subagents."""
    # shortcut: only this folder's logs, add other worktrees' if they're used
    config = Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude")
    logs = config / "projects" / re.sub("[^A-Za-z0-9]", "-", str(ROOT))
    sessions = {}
    for path in sorted(logs.rglob("*.jsonl")):
        # A session is ID.jsonl, and its subagents are in ID/subagents/.
        session = path.relative_to(logs).parts[0].removesuffix(".jsonl")
        # A line can be cut inside a character, so bad bytes must not stop the script.
        with path.open(encoding="utf-8", errors="replace") as lines:
            for line in lines:
                try:
                    entry = json.loads(line)
                except json.JSONDecodeError:
                    continue  # Claude Code is still writing this line, or crashed.
                sessions.setdefault(session, []).append(entry)
    if not sessions:
        raise FileNotFoundError(f"none in {logs}")
    return sessions


def count_usage(sessions, pr):
    """Returns the PR's number of responses, then its four token counts."""
    responses = {}
    for entries in sessions.values():
        branches = {pr["headRefName"]}
        if any(e["type"] == "pr-link" and e["prUrl"] == pr["url"] for e in entries):
            branches |= {"HEAD", "main"}
        for entry in entries:
            if entry["type"] != "assistant" or entry["message"]["model"] == "<synthetic>":
                continue
            # Read before filtering, so a missing field stops the script on any branch.
            branch, message = entry["gitBranch"], entry["message"]
            counts = [message["usage"][name] for name in COUNTS]
            if branch in branches:
                responses[message["id"]] = counts  # One response has several entries.
    return [len(responses), *(sum(column) for column in zip(*responses.values()))]


def shorten(tokens):
    if tokens < 1000:
        return str(tokens)
    if tokens < 999_950:  # From here, K would round to 1000.0K.
        return f"{tokens / 1000:.1f}K"
    return f"{tokens / 1_000_000:.1f}M"


def saved_responses(row, name):
    # The branch can contain "|", so match the whole row.
    match = re.fullmatch(
        r"\| #\d+ \| .+ \| \d{4}-\d\d-\d\d \| ([\d,]+) \|( [\d.,]+[KM]? \|){4}", row)
    if not match:
        sys.exit(f"Can't read the row for {name} in {SAVED.name}. Correct or delete it:\n{row}")
    return int(match[1].replace(",", ""))


def save(text):
    """Replaces the file in one step, so a failed save can't lose other rows."""
    temporary = SAVED.with_name(SAVED.name + ".tmp")
    try:
        temporary.write_text(text, encoding="utf-8")
        os.replace(temporary, SAVED)
    except OSError as error:
        temporary.unlink(missing_ok=True)
        sys.exit(f"Can't save {SAVED.name}: {error}")


def main():
    parser = argparse.ArgumentParser(description="Save a PR's Claude Code token usage.")
    parser.add_argument("number", nargs="?", type=int, help="default: the current branch's PR")
    pr = find_pr(parser.parse_args().number)
    try:
        usage = count_usage(read_sessions(), pr)
    except (OSError, KeyError, TypeError) as error:
        sys.exit(f"Can't read the Claude Code logs: {error!r}")

    name = f"PR #{pr['number']}"
    start = f"| #{pr['number']} |"
    text = SAVED.read_text(encoding="utf-8") if SAVED.exists() else ""
    lines = (text or HEADER).splitlines()
    old = next((i for i, line in enumerate(lines) if line.startswith(start)), None)
    if old is not None:
        saved = saved_responses(lines[old], name)
        if usage[0] < saved:
            print(f"Kept the saved row for {name}: it has {saved:,} responses, "
                  f"but the logs now have {usage[0]:,}.")
            return
    if not usage[0]:
        print(f"No usage found for {name}.")
        return

    cells = [pr["headRefName"], datetime.date.today().isoformat(),
             f"{usage[0]:,}", *map(shorten, usage[1:])]
    row = f"{start} {' | '.join(cells)} |"
    if old is None:
        lines.append(row)
    else:
        lines[old] = row
    save("\n".join(lines) + "\n")
    print(f"Saved {name} in {SAVED.name}:\n{row}")


if __name__ == "__main__":
    main()
