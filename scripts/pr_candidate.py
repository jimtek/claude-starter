"""Prepare clean checkouts and verify a reviewed candidate. Never publishes."""
import argparse
from dataclasses import dataclass
from contextvars import ContextVar
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import subprocess
import sys
import tempfile

HASH = r"(?:[0-9a-f]{40}|[0-9a-f]{64})"
FINAL = re.compile(rf"- \d{{4}}-\d{{2}}-\d{{2}}, (?:local (?=full |focused ))?"
                   rf"(all tasks|full review|focused review),"
                   rf" round (?P<round>[1-9]\d*), at ({HASH})"
                   rf"(?:, companion ({HASH}))?, clean: (?P<summary>.+)")
COUNTS = re.compile(r"(\d+) unmet, (\d+) important, (\d+) pre-existing, (\d+) diagram, (\d+) nit")
SCOPE = re.compile(r"  - Scope: (?P<criteria>AC[1-9]\d*(?:, AC[1-9]\d*)*)"
                   r" \| Reason: [^\s|][^|]* \| Proof: [^\s|][^|]*"
                   r" \| Blockers: (?P<blockers>none|I[1-9]\d*(?:, I[1-9]\d*)*)")
CRITERIA = r"none|AC[1-9]\d*(?:, AC[1-9]\d*)*"
FINDING = re.compile(rf"  - ([IPDN])([1-9]\d*) \[({CRITERIA})\]: (\S.*)")
RESOLUTION = re.compile(rf"  - Resolved (I[1-9]\d*) \[({CRITERIA})\]: (\S.*)")


def criterion_ids(text):
    """The saved word "none" means a finding affects no criterion."""
    return frozenset() if text == "none" else frozenset(text.split(", "))


GIT = "git"
BASE_REF = "refs/anchor/base"
SESSION = ContextVar("protected_git", default=None)


def git(repo, *args):
    protected = SESSION.get()
    if protected:
        policy, env = protected
        return subprocess.check_output([policy, "-C", repo, *args], env=env)
    return subprocess.check_output([GIT, "-C", repo, *args])


def head(repo):
    return git(repo, "rev-parse", "HEAD").decode().strip()


def within(path, root):
    """Match existing ancestors by identity, even for a new destination."""
    path = path.resolve()
    identity = root.stat()
    for ancestor in (path, *path.parents):
        try:
            current = ancestor.stat()
        except FileNotFoundError:
            continue
        if os.path.samestat(current, identity):
            return True
    return False


def code_repo_path(text):
    """Count declarations before parsing so an empty duplicate cannot disappear."""
    lines = [line for line in text.splitlines() if line.startswith("- Code repo:")]
    if len(lines) == 1:
        value = lines[0].partition(":")[2].strip()
        if value.startswith("`") and value.endswith("`"):
            value = value[1:-1]
        if value.strip() and "`" not in value and not os.path.isabs(value):
            return value
    raise ValueError("expected one relative Code repo path")


def declared_repository(project, text, read):
    name = code_repo_path(text)
    team = (project / name).resolve(strict=True)
    if (os.path.normpath(name) != os.path.relpath(team, project)
            or within(team, project) or within(project, team)
            or Path(os.fsdecode(read(team, "rev-parse", "--show-toplevel")).strip()).resolve() != team):
        raise ValueError("expected a separate team repo at its recorded relative path")
    return team


def team_repo(project):
    path = "docs/adopted-repo.md"
    entry = git(project, "ls-tree", "HEAD", "--", path)
    if not entry:
        return project
    if not entry.startswith(b"100644 blob "):
        raise ValueError("expected a regular adoption record")
    return declared_repository(project, git(project, "show", "HEAD:" + path).decode(), git)


def snapshot_roots(registered, target):
    # Discovery and registration may spell the same shared ancestor differently.
    project, team = registered
    left = [*reversed(project.parents), project]
    right = [*reversed(team.parents), team]
    depth = 0
    for a, b in zip(left, right):
        if not a.samefile(b):
            break
        depth += 1
    return [target.joinpath("tree", *repo.parts[depth:]) for repo in registered]


def session_base():
    """Only the trusted controller writes the merge check's base into its session."""
    session = os.environ.get("ANCHOR_SESSION")
    base = os.environ.get("ANCHOR_BASE_SHA")
    if base is None:
        if not session or not Path(session, "base").is_file():
            return None
        base = Path(session, "base").read_text().strip()
    if not re.fullmatch(HASH, base):
        raise ValueError("invalid base revision: repeat the merge check and retry")
    return base


def snapshot(project, team, target):
    target = target.resolve()
    base = session_base()
    if any(within(target, repo) for repo in (project, team)):
        raise ValueError("choose a new snapshot directory outside the repositories")
    target.mkdir()  # Refuse to reuse or overwrite a snapshot.
    copies = {}
    pair = (project, team)
    for repo, dest in dict(zip(pair, snapshot_roots(pair, target))).items():
        dest.parent.mkdir(parents=True, exist_ok=True)
        revision = head(repo)
        if repo == project:
            check_feature_inputs(project, revision)
        subprocess.run([GIT, "clone", "-q", "--no-checkout", "--no-local", "--", repo, dest], check=True)
        git(dest, "fetch", "-q", "--no-tags", "origin", revision)
        git(dest, "checkout", "-q", "--detach", revision)
        if base and repo == team:
            # The coverage check reads this ref. A clone never copies a live ref of this name.
            try:
                git(dest, "fetch", "-q", "--no-tags", "origin", base)
                git(dest, "update-ref", BASE_REF, base)
            except subprocess.CalledProcessError:
                raise ValueError(f"base revision {base} is not available: repeat the merge check and retry") from None
        git(dest, "remote", "remove", "origin")
        # A clone doesn't copy this setting, and check-starter.sh needs it.
        hooks = subprocess.run([GIT, "-C", repo, "config", "--local", "core.hooksPath"],
                               capture_output=True, text=True)
        if hooks.returncode == 0:
            git(dest, "config", "core.hooksPath", hooks.stdout.strip())
        copies[repo] = dest
    return {"project": str(copies[project]), "code": str(copies[team]),
            "project_commit": head(copies[project]), "code_commit": head(copies[team])}


def split_reviews(text):
    chunks = re.split(r"(?m)^## Reviews[ \t]*$", text)
    if len(chunks) != 2:
        raise ValueError("expected one Reviews section")
    section, heading, tail = chunks[1].partition("\n## ")
    return chunks[0], [line for line in section.splitlines() if line.strip()], heading + tail


def review_entries(lines):
    """Keep report boundaries even when an interim entry ends the history."""
    dated = [i for i, line in enumerate(lines) if re.match(r"^- \d{4}-", line)]
    for start, stop in zip(dated, dated[1:] + [len(lines)]):
        yield start, stop, FINAL.fullmatch(lines[start])


def review_mode(record):
    """The label controls eligibility. Only independent evidence supplies trust."""
    return "local" if record.string.split(", ", 2)[1].startswith("local ") else "authenticated"


def next_round(tasks):
    _, lines, _ = split_reviews(tasks)
    for _, _, record in reversed(list(review_entries(lines))):
        if record and (record["summary"] == "nothing to fix" or COUNTS.fullmatch(record["summary"])):
            return int(record["round"]) + 1
    return 1


@dataclass
class Finding:
    criteria: frozenset
    description: str
    blocker: bool
    accepted: bool = False


def older_resolution(tasks, round_no, key, defined):
    """A summary-only review can have its evidence in a linked task."""
    sections = re.split(r"(?m)^## ", tasks)
    links = [task for task in sections if re.match(r"T\d+: ", task)
             and re.search(rf"\bround {round_no} {key}\b", task)]
    if len(links) == 1 and "- Done: yes" in links[0].splitlines():
        criteria = re.findall(r"(?m)^- Criteria: (AC\d+(?:, AC\d+)*)$", links[0])
        if len(criteria) == 1:
            ids = frozenset(criteria[0].split(", "))
            if ids <= defined:
                # No description to match. The next scope must cover all IDs.
                return Finding(ids, "", False)
    raise ValueError(f"missing or ambiguous older important finding {key}: require a full review")


def check_entry(record, lines, latest, defined, successor_tasks, position):
    """Earlier findings can be resolved in a later round."""
    kind, round_no, code, _, summary = record.groups()
    legacy = kind == "all tasks"
    unmet = 0
    expected = dict.fromkeys("IPDN", 0)
    if summary != "nothing to fix":
        counts = COUNTS.fullmatch(summary)
        # One Important finding can account for several unmet criteria.
        if not counts or (int(counts[1]) and not int(counts[2])):
            raise ValueError("unmet criterion or invalid review summary")
        unmet = int(counts[1])
        expected = dict(zip("IPDN", map(int, counts.groups()[1:])))
    # Some older summaries have no details.
    start = 1
    blockers = []
    findings = {}
    covered = set()
    if not legacy:
        scope = SCOPE.fullmatch(lines[start]) if start < len(lines) else None
        if not scope:
            raise ValueError("invalid or missing review scope, reason, proof or blockers")
        covered = set(scope["criteria"].split(", "))
        unknown = covered - defined
        if unknown:
            raise ValueError(f"{kind} scope: unknown " + ", ".join(sorted(unknown)))
        inherited = defined - covered
        if kind == "full review" and inherited:
            raise ValueError("full review scope: missing " + ", ".join(sorted(inherited)))
        if scope["blockers"] != "none":
            blockers = scope["blockers"].split(", ")
        start += 1
    link = None
    resolutions = {}
    if kind == "focused review":
        if start >= len(lines) or not lines[start].startswith("  - Previous: "):
            raise ValueError("missing previous entry for focused review")
        link = lines[start]
        start += 1
        # Each ID belongs to Previous, even if this entry reuses it.
        while start < len(lines) and lines[start].startswith("  - Resolved "):
            line = lines[start]
            match = RESOLUTION.fullmatch(line)
            if not match:
                target = line.split()[2:3]
                key = target[0] if target and re.fullmatch(r"I[0-9]+", target[0]) else "?"
                raise ValueError(f"entry {position - 1} {key}: invalid resolution or missing proof")
            key = match[1]
            ids = match[2].split(", ")
            if key in resolutions:
                raise ValueError(f"entry {position - 1} {key}: duplicate resolution")
            if len(set(ids)) != len(ids):
                raise ValueError(f"entry {position - 1} {key}: duplicate resolution criteria")
            resolutions[key] = criterion_ids(match[2])
            start += 1
    seen = dict.fromkeys(expected, 0)
    while start < len(lines) and lines[start].startswith("  - "):
        detail = FINDING.fullmatch(lines[start])
        if not detail or int(detail[2]) != seen[detail[1]] + 1:
            raise ValueError("invalid finding details")
        if detail[1] == "I":
            key = "I" + detail[2]
            findings[key] = Finding(criterion_ids(detail[3]), detail[4], key in blockers)
        seen[detail[1]] += 1
        start += 1
    if (not legacy or any(seen.values())) and seen != expected:
        raise ValueError("finding details must match the review counts")
    if legacy and unmet:
        # Older entries lack blocker IDs, so their blockers can't be verified.
        raise ValueError(f"entry {position}: older entry with unmet criteria: require a full review")
    if blockers:
        if len(set(blockers)) != len(blockers) or any(int(b[1:]) > seen["I"] for b in blockers):
            raise ValueError("invalid blocker IDs")
    blocked = {cid for f in findings.values() if f.blocker for cid in f.criteria}
    if blocked - defined or unmet > len(blocked):
        raise ValueError("unresolved blocker without verifiable criteria: require a full review")
    decisions = lines[start:]
    previous_id = 0
    accepted = set()
    for decision in decisions:
        # A later review can cover readiness evidence saved after this entry.
        if not latest and re.fullmatch(r"- Evidence T[1-9]\d*: \S.*", decision):
            continue
        match = re.fullmatch(rf"- Accepted {code} round {round_no} I([1-9]\d*): \S.*", decision)
        if not match or not previous_id < int(match[1]) <= expected["I"]:
            raise ValueError("each important finding needs its recorded user decision")
        previous_id = int(match[1])
        key = "I" + match[1]
        accepted.add(key)
        finding = findings.get(key)
        if finding:
            finding.accepted = True
    # The owner decides on each finding. A blocker without a decision still stops publication.
    if latest and not accepted.issuperset(blockers):
        raise ValueError(("unmet criterion, " if unmet else "") + "resolve every blocker before publication")
    if latest and len(accepted) != expected["I"]:
        raise ValueError("each important finding needs its recorded user decision")
    if not findings and len(accepted) != expected["I"]:
        for number in range(1, expected["I"] + 1):
            key = f"I{number}"
            if key not in accepted:
                findings[key] = older_resolution(successor_tasks, round_no, key, defined)
    return link, covered, findings, resolutions


def check_successor(position, findings, scope, successor, resolutions):
    """Require one outcome per finding in the preceding final entry."""
    for key in resolutions:
        if key not in findings:
            raise ValueError(f"entry {position} {key}: unknown resolution target")

    carried = set()
    for key, finding in findings.items():
        matches = [number for number, item in successor.items()
                   if item.criteria == finding.criteria and item.description == finding.description]
        label = "unresolved blocker" if finding.blocker else "unresolved important finding"
        context = f"entry {position}: {label} {key}"
        if matches and key in resolutions:
            raise ValueError(f"{context}: conflicting outcomes")
        if matches:
            if (len(matches) != 1 or matches[0] in carried
                    or finding.blocker != successor[matches[0]].blocker):
                raise ValueError(f"{context}: ambiguous carry or changed blocker, require a full review")
            carried.add(matches[0])
            continue
        if key not in resolutions:
            # A decision never closes a finding, but a later review can leave it out.
            if finding.accepted:
                continue
            raise ValueError(f"{context}: missing resolution, require a full review")
        if resolutions[key] != finding.criteria:
            raise ValueError(f"{context}: resolution criteria changed")
        missing = finding.criteria - scope
        if missing:
            raise ValueError(f"{context}: missing " + ", ".join(sorted(missing)))


def open_findings(tasks):
    """Count the decided findings that no later review resolved. The same text is one finding."""
    _, lines, _ = split_reviews(tasks)
    names, still = {}, set()
    for start, stop, record in review_entries(lines):
        if not record:
            continue
        link, texts = None, []
        for line in lines[start:stop]:
            if match := re.fullmatch(rf"  - Previous: entry [1-9]\d*, round ([1-9]\d*), at ({HASH})(?:, .*)?", line):
                link = match[2], match[1]
            elif link and (match := RESOLUTION.fullmatch(line)):
                still.discard(names.get((*link, match[1])))
            elif (match := FINDING.fullmatch(line)) and match[1] == "I":
                text = match[3], match[4]
                names[record[3], record["round"], "I" + match[2]] = *text, texts.count(text)
                texts.append(text)
            elif match := re.fullmatch(rf"- Accepted {record[3]} round {record['round']} (I[1-9]\d*): \S.*", line):
                # An older summary has no finding text, so its ID stands for it.
                key = record[3], record["round"], match[1]
                still.add(names.setdefault(key, key))
    return len(still)


def check_history(repo, path, reviewed, target, prior, final_lines):
    # Each state must be a prefix of the same final record. Its length
    # therefore suffices to check progress along each edge, including merges.
    lengths = {reviewed: len(prior)}
    commits = git(repo, "rev-list", "--ancestry-path", "--parents", "--reverse",
                  "--topo-order", reviewed + ".." + target).decode().splitlines()
    for line in commits:
        commit, *parents = line.split()
        try:
            _, saved, _ = split_reviews(git(repo, "show", commit + ":" + path).decode())
        except (ValueError, subprocess.CalledProcessError) as error:
            raise ValueError(f"{repo} {commit}: cannot read {path}. Request a fresh full review") from error
        # Parents outside this ancestry can predate the reviewed base.
        if (saved != final_lines[:len(saved)]
                or any(len(saved) < lengths[p] for p in parents if p in lengths)):
            raise ValueError(f"{repo} {commit}: committed review evidence changed since review: "
                             f"{path}. Request a fresh full review")
        lengths[commit] = len(saved)


@dataclass
class Evidence:
    """Read-only export of authenticated events supplied by the host."""
    mode = "authenticated"
    identity: str
    events: list

    @classmethod
    def load(cls, args):
        if args.identity is None and args.evidence is None:
            return None
        if not args.identity or not args.evidence or not args.evidence.is_file():
            raise ValueError("restore trusted evidence and repository identity and retry")
        events = json.loads(args.evidence.read_bytes())
        if not isinstance(events, list) or not all(isinstance(e, dict) for e in events):
            raise ValueError("restore trusted evidence and retry")
        return cls(args.identity, events)

    def check(self, feature, position, lines):
        end = next((i for i in range(1, len(lines)) if not lines[i].startswith("  - ")), len(lines))
        digest = hashlib.sha256("\n".join(lines[:end]).encode()).hexdigest()
        key = dict(identity=self.identity, feature=feature, position=position)
        matches = [event for event in self.events
                   if all(event.get(k) == v for k, v in key.items())]
        if (len(matches) != 1 or matches[0].get("report") != digest
                or not isinstance(matches[0].get("reviewer"), str) or not matches[0]["reviewer"].strip()):
            raise ValueError(f"entry {position}: unverified report, require a fresh full review")
        # The report digest covers the finding text, its ID and the reviewed revisions.
        decisions = matches[0].get("decisions", {})
        record = FINAL.fullmatch(lines[0])
        for line in lines[end:]:
            if not line.startswith("- Accepted "):
                continue
            match = re.fullmatch(rf"- Accepted {record[3]} round {record['round']} (I[1-9]\d*): (\S.*)", line)
            if not match:
                raise ValueError(f"entry {position}: invalid decision, check the original report and retry")
            finding, reason = match.groups()
            decision = decisions.get(finding) if isinstance(decisions, dict) else None
            if (not isinstance(decision, dict) or not isinstance(decision.get("user"), str)
                    or not decision["user"].strip() or decision.get("reason") != reason):
                raise ValueError(f"entry {position}: verify the user decision for {finding} before retrying")


def final_review(project, team, feature, tasks, evidence=None, *, sources_only=False, pending=None):
    _, lines, _ = split_reviews(tasks)
    finals = []
    for start, stop, record in review_entries(lines):
        # Only interim task reports can be skipped when selecting a source.
        # A damaged final still occupies its position and prevents reuse.
        if record or not re.match(r"^- [^,]+, T[1-9]\d*(?:-T[1-9]\d*)?, round ", lines[start]):
            finals.append((start, stop, record))
    if not finals or not finals[-1][2] or (not sources_only and finals[-1][1] != len(lines)):
        raise ValueError("latest review must be clean and cover all tasks")
    last, _, candidate = finals[-1]
    path = feature + "/tasks.md"
    inherited = set()
    successor = None
    successor_tasks = ""
    for index in reversed(range(len(finals))):
        start, stop, record = finals[index]
        if record is None:
            raise ValueError("invalid previous report, require a full review")
        if review_mode(record) != getattr(evidence, "mode", "authenticated"):
            raise ValueError("review mode changed, require a fresh full review in the selected mode")
        kind, number, code, companion, _ = record.groups()
        if pending is not None and start == last:
            if review_mode(record) != "local" or pending.splitlines() != lines[start:stop]:
                raise ValueError("pending review mismatch")
        elif evidence:
            evidence.check(feature, index + 1, lines[start:stop])
            if review_mode(record) == "local":
                section = re.split(r"(?m)^## Reviews[ \t]*$", tasks)[1].partition("\n## ")[0]
                raw = section.split("\n")
                positions = [i for i, line in enumerate(raw) if line.strip()]
                if raw[positions[start]:positions[stop - 1] + 1] != lines[start:stop]:
                    raise ValueError("local report formatting changed, request a fresh full review")
        if sources_only:
            if kind != "focused review":
                return
            if not index or finals[index - 1][2] is None:
                raise ValueError("missing previous report, require a full review")
            continue
        if (team != project) != bool(companion):
            raise ValueError("review must identify the correct code and companion commits")
        defined = set()
        if kind != "all tasks" or start != last:
            spec = git(project, "show", f"{companion or code}:{feature}/spec.md").decode()
            defined = set(re.findall(r"(?m)^- (AC[0-9]+):", spec))
        if kind == "focused review":
            header = re.split(r"(?m)^##+[ \t]", spec, maxsplit=1)[0]
            if header.splitlines().count("Brief path: Accelerated") != 1:
                raise ValueError("focused review requires the Accelerated path")
        if kind == "all tasks" and any(old and old["round"] == number for _, _, old in finals[:index]):
            # A task naming just the round and ID cannot distinguish these entries.
            successor_tasks = ""
        link, covered, findings, resolutions = check_entry(
            record, lines[start:stop], start == last and pending is None, defined, successor_tasks, index + 1)
        # Walking backwards, every ID omitted by the next focused review
        # must already exist here. Check this even at a legacy full base.
        missing = inherited - defined
        if missing:
            raise ValueError("focused review scope: missing " + ", ".join(sorted(missing)))
        if successor is not None:
            check_successor(index + 1, findings, *successor)
        successor = covered, findings, resolutions
        inherited = defined - covered
        if link is None:
            break
        if not index:
            raise ValueError("focused review requires a full base")
        previous_start, _, previous = finals[index - 1]
        if previous is None:
            raise ValueError("invalid previous entry")
        _, previous_number, old_code, old_companion, _ = previous.groups()
        revision = old_code + (f", companion {old_companion}" if old_companion else "")
        if link != f"  - Previous: entry {index}, round {previous_number}, at {revision}":
            raise ValueError("focused review does not match the previous entry")
        if int(number) != int(previous_number) + 1:
            raise ValueError("focused review round gap")
        if bool(companion) != bool(old_companion):
            raise ValueError("previous entry must identify the same repositories")

        # Each reviewed snapshot must already include its predecessor, but
        # never its own report. Other files can change between reviews.
        before, after = old_companion or old_code, companion or code
        git(team, "merge-base", "--is-ancestor", old_code, code)
        if companion:
            git(project, "merge-base", "--is-ancestor", before, after)
        for rev, position in ((before, previous_start), (after, start)):
            prefix, saved, _ = split_reviews(git(project, "show", rev + ":" + path).decode())
            if rev == after:
                successor_tasks = prefix
            if saved != lines[:position]:
                raise ValueError("review evidence changed between rounds")
        check_history(project, path, before, after, lines[:previous_start], lines[:start])
    if pending is None:
        return candidate[3], candidate[4], lines[last:]


def check_delta(repo, reviewed, feature=None, additions=None, *, target=None):
    if target is None:
        target = head(repo)
    git(repo, "merge-base", "--is-ancestor", reviewed, target)
    commits = git(repo, "rev-list", "--reverse", "--topo-order", "--parents",
                  reviewed + ".." + target).decode().splitlines()
    for line in commits:
        commit, *parents = line.split()
        if not parents:
            raise ValueError(f"{repo} {commit}: unrelated root. Request a fresh review")
        # Evidence can change without a path delta, even on a side branch.
        if feature:
            message = git(repo, "show", "-s", "--format=%B", commit, "--")
            if re.search(rb"(?m)^(?:Approval:|(?:Red|Green|Proof|Recovered) [0-9]+ T[0-9]+:|"
                         rb"Record integrated task progress$)", message):
                raise ValueError(f"{repo} {commit}: workflow evidence changed. Request a fresh review")
        for parent in parents:
            try:
                check_changes(repo, parent, commit, feature, additions, reviewed)
            except ValueError as error:
                raise ValueError(f"{repo} {commit}: {error}. Request a fresh review") from error
        if not feature:
            raise ValueError(f"{repo} {commit}: team HEAD changed since review. Request a fresh review")
    check_changes(repo, reviewed, target, feature, additions)


def current_work(text):
    sections = re.findall(r"(?ms)^## Current work\n(.*?)(?=^## |\Z)", text)
    if len(sections) > 1:
        raise ValueError("ambiguous progress headings")
    section = sections[0] if sections else ""
    fields = re.findall(r"(?m)^- (Spec|Task|Next):", section)
    if len(set(fields)) != len(fields):
        raise ValueError("ambiguous progress fields")
    return section


def check_changes(repo, reviewed, target, feature, additions, base=None):
    paths = git(repo, "diff", "--no-ext-diff", "--no-renames", "--ignore-submodules=none",
                "--name-only", "-z", reviewed, target, "--").split(b"\0")
    for raw in filter(None, paths):
        path = os.fsdecode(raw)
        if not path.isprintable():
            raise ValueError("unsupported changed path since review")
        if not feature or path not in (feature + "/tasks.md", "CLAUDE.md"):
            raise ValueError("changed since review: " + path)
        blobs = []
        for rev in (reviewed, target):
            if not git(repo, "ls-tree", rev, "--", path).startswith(b"100644 blob "):
                raise ValueError("changed file type or mode: " + path)
            blobs.append(git(repo, "show", rev + ":" + path).decode())
        old, new = blobs
        if path == "CLAUDE.md":
            current_work(old)
            current_work(new)
            # Only compare progress inside the existing Current work section.
            def mask(text, next_line=rf"- Next: /anchor (?:review|pr|retro)(?: {re.escape(feature)})?"):
                before, header, rest = text.partition("\n## Current work\n")
                if text.startswith("## Current work\n"):
                    before, header, rest = "", "## Current work\n", text[len("## Current work\n"):]
                section, following, tail = rest.partition("\n## ")
                # Distinct sentinels cannot collide with literal text.
                lines = [None if re.fullmatch(next_line, line) else
                         False if re.fullmatch(r"- Task: (?:none|T[1-9]\d*)", line) else line
                         for line in section.split("\n")]
                return before, header, lines, following, tail
            if mask(old) != mask(new):
                # Equal once every Next line is hidden: the Next line alone caused the difference.
                if mask(old, "- Next:.*") == mask(new, "- Next:.*"):
                    raise ValueError('the "Next:" line in Current work changed since review')
                raise ValueError("project instructions changed since review")
        else:
            prefix, prior, tail = split_reviews(old)
            new_prefix, saved, new_tail = split_reviews(new)
            original = git(repo, "show", base + ":" + path).decode() if base else old
            _, initial, _ = split_reviews(original)
            if additions and ", local " in additions[0]:
                boundary = len(original) - len(tail) + bool(tail)
                before, after = original[:boundary], original[boundary:]
                appended = saved[len(initial):]
                start = "" if before.endswith("\n") else "\n"
                exact = before + start + "\n".join(appended) + "\n\n" + after
                if new != (exact if appended else original):
                    raise ValueError("local review formatting changed: " + path)
            expected = initial + additions
            if ((prefix, tail) != (new_prefix, new_tail) or saved[:len(prior)] != prior
                    or saved != (expected[:len(saved)] if base else expected)):
                raise ValueError("task or prior review evidence changed since review: " + path)



def clean(repo):
    if git(repo, "status", "--porcelain", "--untracked-files=all", "--ignore-submodules=none"):
        raise ValueError("verification needs a clean snapshot")


def check_feature_inputs(project, revision):
    """Validate the whole workflow tree before reading any feature record."""
    def reject(name):
        raise ValueError(f"feature input: {name} must match a regular committed document. "
                         "Restore the feature files and retry verification.")

    entries = git(project, "ls-tree", "-r", "-z", revision, "--", "specs")
    documents = {}
    for entry in filter(None, entries.split(b"\0")):
        metadata, raw = entry.split(b"\t", 1)
        name = os.fsdecode(raw)
        parts = name.split("/")
        if len(parts) <= 2 and metadata.startswith(b"120000 "):
            reject(name)
        if len(parts) != 3 or parts[1] == "_template" or parts[2] not in ("spec.md", "plan.md", "tasks.md"):
            continue
        if not metadata.startswith(b"100644 blob "):
            reject(name)
        documents[name] = metadata.split()[2]

    # Normal edits are checked by clean()/checked_heads(), including the
    # one permitted pending review. Never let index flags mask a change.
    staged = git(project, "ls-files", "-v", "--stage", "-z", "--", "specs")
    for entry in filter(None, staged.split(b"\0")):
        metadata, raw = entry.split(b"\t", 1)
        name = os.fsdecode(raw)
        if name not in documents:
            continue
        tag, mode, oid, stage = metadata.split()
        if (mode, oid, stage) != (b"100644", documents[name], b"0"):
            reject(name)
        path = Path(project) / name
        if any(part.is_symlink() for part in (path.parent.parent, path.parent, path)):
            reject(name)
        if tag != b"H" and (not path.is_file() or path.read_bytes() != git(project, "cat-file", "blob", oid.decode())):
            reject(name)
        del documents[name]
    if documents:
        reject(next(iter(documents)))


def verify(project, team, feature, *, worker=None, evidence=None):
    revisions = {repo: head(repo) for repo in (project, team)}
    check_feature_inputs(project, revisions[project])
    for repo in revisions:
        clean(repo)
    for name in ("spec", "plan", "tasks"):
        text = git(project, "show", f"{revisions[project]}:{feature}/{name}.md").decode()
        if re.findall(r"(?m)^Status: (.*)$", text) != ["approved"]:
            raise ValueError(name + " must be approved")
    tasks = text
    sections = re.split(r"(?m)^## ", tasks)[1:]
    items = [s for s in sections if re.match(r"T\d+:", s)]
    if not items or any(re.findall(r"(?m)^- Done: (.*)$", task) != ["yes"] for task in items):
        raise ValueError("every task must be done")
    code, companion, additions = final_review(project, team, feature, tasks, evidence)
    if companion:
        check_delta(team, code, target=revisions[team])
    check_delta(project, companion or code, feature, additions, target=revisions[project])
    if worker is None:
        # Legacy local diagnostics. Only protected host verification authorizes publication.
        subprocess.run(["scripts/run-checks.sh"], cwd=project, check=True)
    else:
        checked = isolated_checks(project, team, "verify", worker)
        if checked != {"project_commit": revisions[project], "code_commit": revisions[team]}:
            raise ValueError("isolated checks ran on a different candidate")
    for repo, rev in revisions.items():
        clean(repo)
        if head(repo) != rev:
            raise ValueError("candidate moved during checks")
    print("Verified code commit " + revisions[team])


def workflow_base(project, team, revision):
    """Bind a private companion history decision to the registered pair."""
    raw = os.environ.get("ANCHOR_WORKFLOW_BASE")
    if not raw or project == team:
        return None
    try:
        data = json.loads(raw)
        expected = [os.environ.get("ANCHOR_REGISTERED_PROJECT", str(project)),
                    os.environ.get("ANCHOR_REGISTERED_TEAM", str(team))]
        base = data["workflow"]
        if data["roots"] != expected or not re.fullmatch(HASH, base):
            raise ValueError
        if base.encode() not in git(project, "rev-list", "--first-parent", revision, "--").splitlines():
            raise ValueError
        # A shared Git ancestor can predate adoption of this team.
        rules = "docs/adopted-repo.md"
        if not git(project, "ls-tree", base, "--", rules).startswith(b"100644 blob "):
            raise ValueError
        name = code_repo_path(git(project, "show", base + ":" + rules).decode())
        if os.path.normpath(name) != os.path.relpath(team, project):
            raise ValueError
        return base
    except (KeyError, ValueError, TypeError, subprocess.CalledProcessError):
        raise ValueError("restore the approved companion workflow base for this registration") from None


def approved_upgrade(project, team, revision, base):
    """Only a trusted host can supply the original private upgrade preview."""
    raw = os.environ.get("ANCHOR_UPGRADE_PREVIEW")
    if project != team or not raw:
        return None

    def marker(commit):
        path = ".anchor/starter.json"
        if not git(project, "ls-tree", commit, "--", path).startswith(b"100644 blob "):
            raise ValueError("missing upgrade baseline")
        return json.loads(git(project, "show", commit + ":" + path))

    try:
        preview = json.loads(raw)
        start = preview["start"]
        if not all(re.fullmatch(HASH, preview[name]) for name in ("start", "tree", "target", "baseline")):
            raise ValueError("invalid preview")
        previous = marker(start)
        source = preview["source"]
        if (not isinstance(source, str) or not source or previous["source"] != source
                or previous["commit"] != preview["baseline"] or preview["target"] == preview["baseline"]):
            raise ValueError("baseline mismatch")
        candidates = git(project, "rev-list", "--first-parent", "--parents", base + ".." + revision, "--").decode()
        matches = []
        for row in candidates.splitlines():
            commit, *parents = row.split()
            if parents == [start] and git(project, "rev-parse", commit + "^{tree}").decode().strip() == preview["tree"]:
                target = marker(commit)
                if target["source"] == source and target["commit"] == preview["target"]:
                    matches.append(commit)
        if len(matches) == 1:
            return matches[0]
    except (ValueError, TypeError, KeyError, subprocess.CalledProcessError):
        pass
    raise ValueError("cannot match the approved upgrade tree to this branch, refresh the preview and retry")


def path_approvals(project, team):
    """Receive existing setup decisions only from the independent host."""
    raw = os.environ.get("ANCHOR_TEST_APPROVAL")
    if not raw:
        return []
    try:
        data = json.loads(raw)
        roots = [os.environ.get("ANCHOR_REGISTERED_PROJECT", str(project)),
                 os.environ.get("ANCHOR_REGISTERED_TEAM", str(team))]
        versions = data["versions"]
        if data["roots"] != roots or not isinstance(versions, list) or not versions:
            raise ValueError
        for entry in versions:
            paths = entry["paths"]
            if (not re.fullmatch(HASH, entry["workflow"]) or not re.fullmatch(HASH, entry["code"])
                    or not isinstance(paths, list) or not paths or len(set(paths)) != len(paths)
                    or any(not p.isprintable() or "\\" in p or "," in p or
                           any(part in ("", ".", "..") for part in p.split("/")) for p in paths)):
                raise ValueError
        return [dict(workflow=v["workflow"], code=v["code"], paths=v["paths"]) for v in versions]
    except (AttributeError, ValueError, KeyError, TypeError):
        raise ValueError("restore the approved test paths for this registration") from None


def red_result(selection, result, revision):
    """Only the host can attest that the selected test failed as expected."""
    if (not isinstance(result, dict) or not isinstance(revision, str) or not re.fullmatch(HASH, revision)
            or result.get("revision") != revision or type(result.get("status")) is not int
            or result["status"] != 1 or type(result.get("count")) is not int or result["count"] < 1
            or any(not isinstance(result.get(k), str) or not result[k].strip()
                   or not result[k].isprintable() for k in ("expected", "test", "command"))
            or result["test"] != selection.get("test") or result["command"] != selection.get("command")
            or result.get("failure") != result["expected"]):
        raise ValueError("confirm the expected failure of the selected test before implementation")
    return result


def primary_result(selection, result, revision):
    """Validate an independent observation, including a named test in a suite."""
    if (not isinstance(result, dict) or not isinstance(revision, str) or not re.fullmatch(HASH, revision)
            or result.get("revision") != revision or not result.get("test")
            or result["test"] != selection.get("test") or not result.get("command")
            or type(result.get("count")) is not int or result["count"] < 1
            or type(result.get("status")) is not int or result["status"] != 0):
        raise ValueError("repeat the primary test at the selected revision")
    if (result["command"] != selection.get("command")
            and selection.get("observed") != dict(test=result["test"], command=result["command"], revision=revision)):
        raise ValueError("verify the primary test in the substitute suite")
    return result


def setup_result(project, team, key, setup):
    """Both observations belong to the same approved demonstration."""
    try:
        approval, command = setup["approval"], setup["command"]
        before, after = setup["before"], setup["after"]
        if not isinstance(command, str) or not command.strip() or not re.fullmatch(HASH, approval):
            raise ValueError
        for item in (before, after):
            if (item["command"] != command or not re.fullmatch(HASH, item["revision"])
                    or type(item["count"]) is not int or item["count"] < 1
                    or type(item["status"]) is not int or item["status"] != 0
                    or not isinstance(item["observation"], str) or not item["observation"].strip()):
                raise ValueError
        if before["revision"] == after["revision"]:
            raise ValueError
        git(project, "merge-base", "--is-ancestor", approval, "HEAD")
        if project == team:
            baseline = approval
        else:
            decision = setup["boundary"]
            baseline = decision["code"]
            if (decision["task"] != key or decision["workflow"] != approval
                    or decision["command"] != command or not re.fullmatch(HASH, baseline)):
                raise ValueError
        git(team, "merge-base", "--is-ancestor", baseline, before["revision"])
        git(team, "merge-base", "--is-ancestor", before["revision"], after["revision"])
    except (KeyError, TypeError, ValueError, subprocess.CalledProcessError):
        raise ValueError("restore the approved setup command and both successful demonstrations") from None
    return setup


def recovery_result(team, key, entry):
    """Check the private decision and both observations before allowing reuse."""
    try:
        proof = entry["recovery"]
        before, after, decision = proof["before"], proof["after"], proof["decision"]
        for item, status in ((before, 1), (after, 0)):
            if (not re.fullmatch(HASH, item["revision"]) or not item["test"].strip()
                    or not item["command"].strip() or item["test"] != entry["test"]
                    or item["command"] != entry["command"]
                    or type(item["status"]) is not int or item["status"] != status
                    or type(item["count"]) is not int or item["count"] < 1):
                raise ValueError
        if (not proof["expected"].strip() or before["failure"] != proof["expected"]
                or before["revision"] == after["revision"] or decision["task"] != key
                or decision["revision"] != after["revision"] or decision["accepted"] is not True
                or not decision["reason"].strip() or not decision["reason"].isprintable()):
            raise ValueError
        git(team, "merge-base", "--is-ancestor", before["revision"], after["revision"])
        git(team, "merge-base", "--is-ancestor", after["revision"], "HEAD")
    except (KeyError, TypeError, AttributeError, ValueError, subprocess.CalledProcessError):
        raise ValueError("restore the matching recovery runs and affirmative developer decision") from None


def verification_result(project, team, key, result):
    """Bind the successful run to the pair observed at task completion."""
    try:
        workflow, code = result["workflow"], result["code"]
        if (result["task"] != key or not re.fullmatch(HASH, workflow)
                or not re.fullmatch(HASH, code) or result["revision"] != code
                or not result["command"].strip() or not result["command"].isprintable()
                or type(result["count"]) is not int or result["count"] < 1
                or type(result["status"]) is not int or result["status"] != 0):
            raise ValueError
        git(project, "merge-base", "--is-ancestor", workflow, "HEAD")
        git(team, "merge-base", "--is-ancestor", code, "HEAD")
    except (KeyError, TypeError, AttributeError, ValueError, subprocess.CalledProcessError):
        raise ValueError("repeat verification on the exact inputs at completion") from None


def delivered_result(project, team, key, entry):
    """A squash removed the commits of a finished task, so its results cover nothing."""
    names = dict(scope="implementation", primary="revision", stub="revision", verification="code")
    tips = [entry[k].get(name) for k, name in names.items() if isinstance(entry.get(k), dict)]
    tips += [entry[k]["after"].get("revision") for k in ("recovery", "setup")
             if isinstance(entry.get(k), dict) and isinstance(entry[k].get("after"), dict)]
    if not tips or not all(isinstance(tip, str) and re.fullmatch(HASH, tip) for tip in tips) or any(
            subprocess.run(["git", "-C", team, "merge-base", "--is-ancestor", tip, "HEAD"],
                           capture_output=True).returncode == 0 for tip in tips):
        return False
    if project != team:
        return all(git(project, "log", "-1", "--format=%H", "-F", "--grep=" + tip) for tip in tips)
    if git(project, "log", "-1", "--format=%H", "-E", "--grep=^(Green|Proof|Recovered) " + re.escape(key) + ":"):
        return False
    number, _, task = key.partition(" ")
    listed = git(project, "ls-tree", "-r", "--name-only", "HEAD", "--", "specs").decode().splitlines()
    paths = [p for p in listed if re.fullmatch(rf"specs/{re.escape(number)}-[^/]+/tasks\.md", p)]
    text = git(project, "show", "HEAD:" + paths[0]).decode() if len(paths) == 1 else ""
    saved = re.search(rf"(?ms)^## {re.escape(task)}:.*?(?=^## |\Z)", text)
    return bool(saved) and "- Done: yes" in saved[0].splitlines()


def required_checks(project, team):
    raw = os.environ.get("ANCHOR_REQUIRED_CHECKS")
    if not raw:
        return {}
    data = json.loads(raw)
    roots = [os.environ.get("ANCHOR_REGISTERED_PROJECT", str(project)),
             os.environ.get("ANCHOR_REGISTERED_TEAM", str(team))]
    if (not isinstance(data, dict) or data.get("roots") != roots or not isinstance(data.get("tasks"), dict)
            or not data["tasks"]):
        raise ValueError("restore the required checks for this registration")
    approved_stubs, selected = set(), {}
    for key, entry in data["tasks"].items():
        if not isinstance(entry, dict):
            raise ValueError("restore the required check selection")
        if delivered_result(project, team, key, entry):
            continue
        selected[key] = entry
        if "defect" in entry:
            try:
                primary = entry["primary"]
                red_result(entry, entry["defect"], primary["revision"])
            except (TypeError, ValueError, KeyError):
                raise ValueError("repeat the defect check on the final test revision") from None
        if "red" in entry:
            red = entry["red"]
            red_result(entry, red, red.get("revision") if isinstance(red, dict) else None)
        if "verification" in entry:
            verification_result(project, team, key, entry["verification"])
        if "recovery" in entry:
            recovery_result(team, key, entry)
        if "setup" in entry:
            setup_result(project, team, key, entry["setup"])
        if "primary" in entry or "merges" in entry:
            merges = entry.get("merges", [])
            if not isinstance(merges, list):
                raise ValueError("invalid primary merge observations")
            seen = set()
            for item in [entry.get("primary"), *merges]:
                revision = item.get("revision") if isinstance(item, dict) else None
                primary_result(entry, item, revision)
                if revision in seen:
                    raise ValueError("conflicting primary observations")
                seen.add(revision)
        if "scope" in entry:
            try:
                scope = entry["scope"]
                workflow, code, implementation = (scope[k] for k in ("workflow", "code", "implementation"))
                if code == implementation or not all(re.fullmatch(HASH, h) for h in (workflow, code, implementation)):
                    raise ValueError
                git(project, "merge-base", "--is-ancestor", workflow, "HEAD")
                git(team, "merge-base", "--is-ancestor", code, implementation)
                git(team, "merge-base", "--is-ancestor", implementation, "HEAD")
            except (TypeError, KeyError, ValueError, subprocess.CalledProcessError):
                raise ValueError("restore scope approval from before implementation") from None
        if "stub" in entry:
            try:
                stub = entry["stub"]
                revision = stub["revision"]
                if (stub["task"] != key or not re.fullmatch(HASH, revision)
                        or revision in approved_stubs or not isinstance(stub["paths"], list)
                        or not stub["paths"]):
                    raise ValueError
                parents = git(team, "rev-list", "--parents", "-n", "1", revision, "--").decode().split()
                if len(parents) != 2 or parents[0] != revision:
                    raise ValueError
                changed = git(team, "diff", "--no-renames", "--name-only", "-z",
                              parents[1], revision, "--").decode().split("\0")[:-1]
                if sorted(stub["paths"]) != sorted(changed):
                    raise ValueError
                approved_stubs.add(revision)
            except (KeyError, TypeError, ValueError, subprocess.CalledProcessError):
                raise ValueError("restore the exact stub approval for this task and repository") from None
        # Batches carry results in the integration record. A direct selection
        # can also carry the private results of required caller and lint checks.
        if "results" not in entry:
            continue
        results, also = entry["results"], entry.get("also")
        if (not isinstance(also, list) or not isinstance(results, list)
                or not all(isinstance(c, str) and c.strip() for c in also)):
            raise ValueError("restore the required check selection")
        remaining = set(also)
        for result in results:
            if (not isinstance(result, dict) or not isinstance(result.get("command"), str)
                    or result["command"] not in remaining
                    or not isinstance(result.get("revision"), str) or not re.fullmatch(HASH, result["revision"])
                    or type(result.get("count")) is not int or result["count"] < 1
                    or type(result.get("status")) is not int or result["status"] != 0):
                raise ValueError("repeat the required checks for the implementation")
            remaining.remove(result["command"])
        if remaining:
            raise ValueError("missing required caller or lint results")
    return selected


def mapped_test_paths(project, team, revision):
    """Strip only the registered prefix, before the snapshot moves."""
    if project == team or not git(project, "ls-tree", revision, "--", "CLAUDE.md"):
        return []
    rules = git(project, "show", revision + ":CLAUDE.md").decode()
    lines = re.findall(r"(?m)^- Test paths:(.*)$", rules)
    if not lines:
        return []
    if len(lines) != 1:
        raise ValueError("ambiguous companion test path mapping")
    prefix = "/" + os.environ.get("ANCHOR_REGISTERED_TEAM", str(team)) + "/"
    result = []
    for path in lines[0].replace("\x60", "").split(","):
        path = path.strip()
        relative = path.removeprefix(prefix)
        if (not relative.isprintable() or "\\" in relative
                or any(part in ("", ".", "..") for part in relative.split("/"))):
            raise ValueError("invalid companion test path, check the registered team root")
        result.append(relative)
    approved = path_approvals(project, team)
    if not approved or approved[-1]["paths"] != result:
        raise ValueError("test path approval missing or changed, confirm the registered paths")
    return result


def require_checker_protocol(script):
    declarations = [line for line in script.splitlines() if line.startswith("INDEPENDENT_EVIDENCE_PROTOCOL=")]
    if declarations != [f"INDEPENDENT_EVIDENCE_PROTOCOL={INDEPENDENT_EVIDENCE_PROTOCOL}"]:
        raise ValueError("incompatible evidence checker, restore the trusted distribution")


def probe_evidence(worker, directory):
    """Probe in private storage, without a candidate request or host secrets."""
    try:
        result = subprocess.run([worker, "--anchor-probe"], check=True, cwd=directory,
                                env={"PATH": os.defpath, "HOME": str(directory), "TMPDIR": str(directory)},
                                stdin=subprocess.DEVNULL, capture_output=True, timeout=10)
    except (OSError, subprocess.SubprocessError) as error:
        raise ValueError("cannot probe independent evidence support, restore the worker and retry") from error
    expected = f"anchor-evidence-v{INDEPENDENT_EVIDENCE_PROTOCOL}".encode()
    if result.stdout not in (expected, expected + b"\n"):
        raise ValueError("incompatible evidence worker, upgrade the supervisor and retry")


def isolated_checks(project, team, operation, worker):
    """Request one run from a trusted, host-selected isolation supervisor.

    The supervisor establishes isolation before dependency setup or checks,
    protects Git metadata, and tears down its worker even on interruption.
    stdin carries the request. Reserve stdout for the supervisor's result.
    Send candidate logs to stderr and never use them to decide success.
    """
    retry = "restore isolation and retry with fresh snapshots"
    if worker is None or not worker.is_absolute():
        raise ValueError("isolation unavailable: supply an absolute host worker path and retry")
    worker = worker.resolve()
    if (not worker.is_file() or not os.access(worker, os.X_OK)
            or within(worker, project) or within(worker, team)):
        raise ValueError("isolation unavailable: supply a worker outside both repositories and retry")

    try:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            if os.environ.get("ANCHOR_VALIDATOR") and operation != "readiness":
                probe_evidence(worker, root)
            copies = snapshot(project, team, root / "candidate")
            revisions = {key: copies[key] for key in ("project_commit", "code_commit")}
            run = dict(revisions, run_id=secrets.token_hex(16), operation=operation)
            request = dict(copies, **run)
            path = os.environ.get("ANCHOR_VALIDATOR")
            if path and operation != "readiness":
                script = Path(path).read_text()
                require_checker_protocol(script)
                pin = os.environ["ANCHOR_VALIDATOR_PIN"]
                base = session_base()
                if not base or not re.fullmatch(HASH, pin) or not script:
                    raise ValueError("missing protected base or evidence validator")
                paths = mapped_test_paths(project, team, revisions["project_commit"])
                upgrade = approved_upgrade(project, team, revisions["project_commit"], base)
                history = path_approvals(project, team)
                request.update(validator=script, evidence=dict(base=base, pin=pin, test_paths=paths,
                               protocol=INDEPENDENT_EVIDENCE_PROTOCOL,
                               workflow_base=workflow_base(project, team, revisions["project_commit"]),
                               path_history=history, upgrade=upgrade, required_checks=required_checks(project, team),
                               digest=hashlib.sha256(script.encode()).hexdigest()))
            process = subprocess.run(
                [worker], cwd=root, input=json.dumps(request).encode(), stdout=subprocess.PIPE,
                env={"PATH": os.defpath, "HOME": directory, "TMPDIR": directory})
            if process.returncode:
                raise ValueError(f"worker exited with status {process.returncode}")
            try:
                result = json.loads(process.stdout)
            except ValueError:
                raise ValueError("missing or invalid worker result") from None
            if not isinstance(result, dict) or result.get("isolated") is not True:
                raise ValueError("isolation unavailable")
            if any(result.get(key) != value for key, value in run.items()):
                raise ValueError("worker result does not match this run and its revisions")
            if result.get("status") != "passed" or result.get("clean") is not True:
                raise ValueError("worker checks failed or left a dirty snapshot")
            for key, repo in (("project", project), ("code", team)):
                copy = Path(copies[key])
                clean(copy)
                if head(copy) != revisions[key + "_commit"] or head(repo) != revisions[key + "_commit"]:
                    raise ValueError("candidate moved during checks")
            if "evidence" in request:
                notices = result.get("notices")
                receipt = result.get("receipt")
                if (not isinstance(receipt, dict) or type(receipt.get("protocol")) is not int
                        or receipt["protocol"] != INDEPENDENT_EVIDENCE_PROTOCOL
                        or receipt != request["evidence"] or not isinstance(notices, list)
                        or not all(isinstance(line, str) for line in notices)):
                    raise ValueError("missing or stale independent evidence")
                output = os.environ.get("ANCHOR_NOTICES")
                if output:
                    with open(output, "x") as dest:
                        json.dump(notices, dest)
                else:
                    print(json.dumps(dict(workflow_evidence=notices)), file=sys.stderr)
            return revisions
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        raise ValueError(f"{error}. {retry}") from error


PIN_PROTOCOL = 1
INDEPENDENT_EVIDENCE_PROTOCOL = 2
EVIDENCE_PROTOCOL = 1
GIT_POLICY_PROTOCOL = 1
WORKFLOW_FILES = (
    "scripts/pr_candidate.py", "scripts/check-starter.sh", "scripts/merge_check.py", "docs/workflow.md",
    ".claude/skills/anchor/actions/pr.md", ".claude/skills/anchor/actions/review.md",
    ".claude/skills/anchor/diagrams.md", ".claude/skills/spec-review/SKILL.md",
)


def pinned(project, team, args):
    """Only the host supplies this launcher, its source, the full pin and the worker."""
    def outside(path):
        return all(not within(path, repo) for repo in (project, team, *args.live_roots))

    if not (sys.flags.isolated and sys.flags.no_site) or not outside(Path(__file__).resolve()):
        raise ValueError("retry with python3 -I -S and a trusted launcher outside both repositories")
    if not args.source or not args.source.is_absolute() or not outside(args.source.resolve()):
        raise ValueError("retry with an absolute trusted source outside both repositories")
    source = args.source.resolve()
    authenticated = args.identity is not None or args.evidence is not None or args.action == "sources"
    if authenticated and (not args.identity or not args.evidence or not args.evidence.is_absolute()
                          or not outside(args.evidence.resolve())):
        raise ValueError("restore independent evidence and identity and retry")
    pin = args.pin or ""
    if not re.fullmatch(HASH, pin):
        raise ValueError("missing or invalid pin: retry with the full trusted commit ID")
    try:
        resolved = git(source, "rev-parse", "--verify", pin + "^{commit}").decode().strip()
        if resolved != pin:
            raise ValueError("pin must be the full commit ID")
        paths = WORKFLOW_FILES if args.action == "prepare" else WORKFLOW_FILES[:1]
        independent = (args.command == "protected" and (args.action == "verify" or
                       args.action == "isolated-checks" and args.argument != "readiness"))
        if independent:
            if not args.base_sha or not re.fullmatch(HASH, args.base_sha):
                raise ValueError("missing protected base, repeat the merge check")
            paths += ("scripts/check-starter.sh",)
        files = {}
        for path in paths:
            entry = git(source, "ls-tree", pin, "--", path)
            if not entry.startswith((b"100644 blob ", b"100755 blob ")):
                raise ValueError("missing or invalid pinned file: " + path)
            files[path] = git(source, "cat-file", "blob", pin + ":" + path)
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        raise ValueError(f"cannot verify pin: {error}. Restore the trusted source and retry") from error
    script = files["scripts/pr_candidate.py"]
    if f"PIN_PROTOCOL = {PIN_PROTOCOL}".encode() not in script.splitlines():
        raise ValueError("incompatible pin: retry with a trusted revision supporting isolated verification")
    if args.command == "protected":
        if "scripts/check-starter.sh" in files:
            require_checker_protocol(files["scripts/check-starter.sh"].decode())
        capability = f"INDEPENDENT_EVIDENCE_PROTOCOL = {INDEPENDENT_EVIDENCE_PROTOCOL}".encode()
        if capability not in script.splitlines():
            raise ValueError("incompatible evidence verifier, restore a compatible trusted pin and retry")
        if (not authenticated or not outside(Path(GIT))
                or b"GIT_POLICY_PROTOCOL = 1" not in script.splitlines()):
            raise ValueError("restore trusted Git policy, independent evidence and compatible pin")
    if authenticated and b"EVIDENCE_PROTOCOL = 1" not in script.splitlines():
        raise ValueError("incompatible evidence pin: restore a compatible trusted pin and retry")
    if args.action == "prepare":
        target = Path(args.argument).resolve()
        if not outside(target):
            raise ValueError("retry in a new directory outside both repositories")
        target.mkdir(mode=0o700)
        for path, content in files.items():
            dest = target / path
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(content)
        print(target)
        return

    command = [args.action, args.argument]
    if args.action in ("verify", "isolated-checks"):
        if not args.worker or not outside(args.worker.resolve()):
            raise ValueError("isolation unavailable: supply the trusted worker and retry")
        if args.action == "verify":
            command[0] = "verify-isolated"
        command.extend(["--worker", args.worker])
    if authenticated and args.action in ("sources", "verify"):
        command.extend(["--identity", args.identity, "--evidence", str(args.evidence)])
    with tempfile.TemporaryDirectory() as directory:
        verifier = Path(directory).resolve() / "pr_candidate.py"
        if not outside(verifier):
            raise ValueError("retry with a private temporary directory outside the candidate")
        verifier.write_bytes(script)
        if args.command == "protected":
            command[:0] = ["--host-git", GIT]
            if args.registered_roots:
                command[:0] = ["--registered-roots", *args.registered_roots]
        env = dict(os.environ)
        if args.command == "protected" and args.base_sha:
            env["ANCHOR_BASE_SHA"] = args.base_sha
            env["ANCHOR_REGISTERED_PROJECT"] = str(args.live_roots[0] if args.live_roots else project)
            env["ANCHOR_REGISTERED_TEAM"] = str(args.live_roots[1] if args.live_roots else team)
        if independent:
            if args.notices:
                output = args.notices
                if not output.is_absolute() or not outside(output) or output.exists():
                    raise ValueError("choose a fresh private evidence output outside the candidate")
                env["ANCHOR_NOTICES"] = str(output)
            checker = verifier.with_name("check-starter.sh")
            checker.write_bytes(files["scripts/check-starter.sh"])
            env.update(ANCHOR_VALIDATOR=str(checker), ANCHOR_VALIDATOR_PIN=pin)
        result = subprocess.run([sys.executable, "-I", "-S", verifier, *command], cwd=project, env=env)
        if result.returncode:
            raise ValueError("pinned command failed: correct the reported problem and retry")


def bind_snapshot(args):
    """The host owns the snapshot destination and keeps the live registration."""
    args.live_roots = []
    target = getattr(args, "snapshot_directory", None)
    if target is None:
        return
    if (args.command != "protected" or not args.registered_roots or not target.is_absolute()
            or args.action in ("prepare", "snapshot")
            or (args.action == "isolated-checks" and args.argument not in ("review", "verify"))):
        raise ValueError("use the registered live roots and a private snapshot for review")
    if any(not root.is_absolute() for root in args.registered_roots):
        raise ValueError("use absolute registered roots")
    live = [root.resolve(strict=True) for root in args.registered_roots]
    target = target.resolve(strict=True)
    copies = snapshot_roots(live, target)
    if (any(within(target, root) or within(root, target) for root in live)
            or any(root.resolve(strict=True) != root for root in copies)):
        raise ValueError("expected separate private snapshot roots")
    args.live_roots = live
    args.registered_roots = copies


def check_snapshot_heads(args):
    if args.live_roots:
        for live, copy in zip(args.live_roots, args.registered_roots):
            if head(live) != head(copy):
                raise ValueError("snapshot differs from live registration, retry with fresh copies")


def unsafe_policy(policy, registered, live):
    if registered:
        if any(not root.is_absolute() or not root.is_dir() for root in registered):
            return True
        if not registered[0].samefile(Path.cwd()):
            return True
        return any(parent.samefile(root) for parent in policy.resolve(strict=True).parents
                   for root in (*registered, *live))

    # Both helpers must run standalone. Git cannot discover the second
    # checkout safely until we know the policy is external.
    for parent in policy.resolve(strict=True).parents:
        if parent.samefile(Path.cwd()):
            return True
        try:
            (parent / ".git").lstat()  # Includes linked worktrees.
        except FileNotFoundError:
            continue
        return True
    return False


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    global GIT
    parser.add_argument("--registered-roots", nargs=2, type=Path)
    parser.add_argument("--host-git", type=Path)
    cmd = parser.add_subparsers(dest="command", required=True)
    cmd.add_parser("snapshot").add_argument("directory", type=Path)
    cmd.add_parser("verify").add_argument("feature")
    cmd.add_parser("next-round").add_argument("feature")
    checks = cmd.add_parser("isolated-checks")
    checks.add_argument("operation", choices=("review", "verify", "readiness", "merge"))
    checks.add_argument("--worker", type=Path)
    isolated = cmd.add_parser("verify-isolated")
    isolated.add_argument("feature")
    isolated.add_argument("--worker", type=Path, required=True)
    sources = cmd.add_parser("sources")
    sources.add_argument("feature")
    for action in (sources, isolated):
        action.add_argument("--identity")
        action.add_argument("--evidence", type=Path)
    trusted = cmd.add_parser("pinned", aliases=["protected"])
    trusted.add_argument("--registered-roots", nargs=2, type=Path, default=argparse.SUPPRESS)
    trusted.add_argument("--snapshot-directory", type=Path)
    trusted.add_argument("--git-policy", type=Path)
    trusted.add_argument("--source", type=Path)
    trusted.add_argument("--identity")
    trusted.add_argument("--evidence", type=Path)
    trusted.add_argument("--pin")
    trusted.add_argument("--base-sha")
    trusted.add_argument("--notices", type=Path)
    trusted.add_argument("--worker", type=Path)
    trusted.add_argument("action", choices=("prepare", "sources", "snapshot", "next-round", "verify", "isolated-checks"))
    trusted.add_argument("argument")
    args = parser.parse_args()
    bind_snapshot(args)
    if args.command == "protected" or args.host_git:
        policy = args.git_policy if args.command == "protected" else args.host_git
        if (not policy or not policy.is_absolute() or not policy.is_file()
                or unsafe_policy(policy, args.registered_roots, args.live_roots) or not os.access(policy, os.X_OK)):
            raise ValueError("restore trusted Git policy outside the candidate and retry")
        GIT = str(policy.resolve())
    if args.command in ("pinned", "protected"):
        # Ignore repository selection, replacement objects and config inherited from the caller.
        for name in list(os.environ):
            if name.startswith("GIT_"):
                del os.environ[name]
        os.environ.update(GIT_NO_REPLACE_OBJECTS="1", GIT_CONFIG_NOSYSTEM="1",
                          GIT_CONFIG_GLOBAL=os.devnull, GIT_ALLOW_PROTOCOL="file",
                          GIT_TERMINAL_PROMPT="0", GIT_NO_LAZY_FETCH="1")
    project = Path(os.fsdecode(git(".", "rev-parse", "--show-toplevel")).strip()).resolve()
    if hasattr(args, "feature") and not re.fullmatch(r"specs/\d{3}-[a-z0-9-]+", args.feature):
        raise ValueError("expected specs/NNN-name")
    if args.command == "next-round":
        print(next_round(git(project, "show", f"HEAD:{args.feature}/tasks.md").decode()))
        return
    team = team_repo(project)
    if args.registered_roots and not all(a.samefile(b) for a, b in
                                         zip(args.registered_roots, (project, team))):
        raise ValueError("discovered repositories differ from trusted registration")
    if args.command in ("pinned", "protected"):
        check_snapshot_heads(args)
        pinned(project, team, args)
        check_snapshot_heads(args)
    elif args.command == "verify-isolated":
        verify(project, team, args.feature, worker=args.worker, evidence=Evidence.load(args))
    elif args.command == "sources":
        evidence = Evidence.load(args)
        if not evidence:
            raise ValueError("restore independent evidence and retry")
        tasks = git(project, "show", f"HEAD:{args.feature}/tasks.md").decode()
        final_review(project, team, args.feature, tasks, evidence, sources_only=True)
        print("Verified review sources")
    elif args.command == "isolated-checks":
        print(json.dumps(isolated_checks(project, team, args.operation, args.worker)))
    elif args.command == "snapshot":
        print(json.dumps(snapshot(project, team, args.directory)))
    else:
        verify(project, team, args.feature)


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        sys.exit(f"PR verification stopped: {error}")
