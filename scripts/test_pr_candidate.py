"""Verify publication against disposable project and companion commits."""
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

import anchor_local
import anchor_worker as worker
import pr_candidate
import pr_candidate as v
import pr_candidate as verifier
from pr_candidate import red_result
import setup_status

SCRIPT = Path(__file__).with_name("pr_candidate.py").resolve()
FEATURE = "specs/001-demo"


def git(repo, *args):
    return subprocess.check_output(["git", "-C", str(repo), *args], text=True).strip()


def init(repo):
    repo.mkdir()
    git(repo, "init", "-q")
    git(repo, "config", "user.name", "Test")
    git(repo, "config", "user.email", "test@example.invalid")


def commit(repo):
    git(repo, "add", "-A")
    git(repo, "-c", "commit.gpgsign=false", "commit", "-qm", "fixture")
    return git(repo, "rev-parse", "HEAD")


def path_history_fixture(project, team):
    """Install a real portable checker and record two test boundaries in a disposable pair."""

    root = SCRIPT.parents[1]
    for name in ("README.md", "CLAUDE.md", "SPEC.md", "REVIEW.md", ".gitignore", "docs",
                 "specs/_template", "scripts", "tests/README.md", ".anchor", ".claude/settings.json",
                 ".claude/skills", ".githooks"):
        source = root / name
        if source.is_dir():
            shutil.copytree(source, project / name, dirs_exist_ok=True, symlinks=True,
                            ignore=shutil.ignore_patterns("__pycache__"))
        elif source.exists():
            (project / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, project / name)
    for name in ("CLAUDE.md", "SPEC.md", "REVIEW.md"):
        file = project / name
        body = re.sub(r"\{\{[A-Z_]+\}\}", "filled in", file.read_text())
        if name == "SPEC.md":
            body = re.sub(r"(?m)^Status:.*$", "Status: approved", body)
        file.write_text(body)
    guide = project / "CLAUDE.md"
    settings = project / ".claude/settings.json"
    runner = project / "scripts/run-checks.sh"
    probe = 'test -z "$ANCHOR_PATH_HISTORY$ANCHOR_TEST_APPROVAL" && echo project-ran'
    text = runner.read_text().replace("{{TEST_COMMAND}}", probe).replace("{{SMOKE_COMMAND}}", probe)
    runner.write_text("".join(line for line in text.splitlines(True) if "{{" not in line))
    if project != team:
        (project / "docs/adopted-repo.md").write_text("- Code repo: ../team\n- Default branch: main\n")
        guide.write_text(re.sub(r"(?m)^If this file still has.*\n", "", guide.read_text()).replace("@docs/handoff.md", "@docs/handoff.md\n@docs/adopted-repo.md"))
    versions = []
    for pattern in ("tests/**", "new-tests/**"):
        declaration = pattern if team == project else f"/{team}/{pattern}"
        guide.write_text(re.sub(r"(?m)^- Test paths:.*$", "- Test paths: " + declaration, guide.read_text()))
        rules = json.loads(settings.read_text())
        rules["permissions"]["ask"].append(f"Edit({declaration})")
        settings.write_text(json.dumps(rules))
        git(project, "add", "-A")
        git(project, "-c", "commit.gpgsign=false", "commit", "-qm", "Update paths\n\nHotfix: fixture")
        workflow = git(project, "rev-parse", "HEAD")
        versions.append(dict(workflow=workflow, code=git(team, "rev-parse", "HEAD"), paths=[pattern]))
    git(team, "update-ref", "refs/remotes/origin/main", versions[0]["code"])
    return dict(roots=[str(project), str(team)], versions=versions)


def legacy_history_runner():
    # The pre-readiness POSIX runner calls portable validation again before project work.
    return """#!/bin/sh
ANCHOR_SCRIPTS=$(cd "$(dirname "$0")" && pwd) || exit 2
export ANCHOR_SCRIPTS
if [ -f "$ANCHOR_SCRIPTS/check-starter.sh" ]; then
  status=0
  "$ANCHOR_SCRIPTS/check-starter.sh" --portable || status=$?
  [ "$status" = 0 ] || exit "$status"
fi
test -z "$ANCHOR_PATH_HISTORY$ANCHOR_TEST_APPROVAL" || exit 3
echo project-ran
"""


class CandidateTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.repo = self.root / "companion"
        init(self.repo)
        self.feature = self.repo / FEATURE
        self.feature.mkdir(parents=True)
        (self.feature / "plan.md").write_text("Status: approved\n")
        (self.feature / "spec.md").write_text("Status: approved\n\n## Acceptance criteria\n- AC1: Demo works.\n")
        self.tasks = self.feature / "tasks.md"
        self.tasks.write_text("Status: approved\n\n## T1: Demo\n- Done: yes\n\n## Reviews\n\n## Later\n")
        self.check = self.repo / "scripts/run-checks.sh"
        self.check.parent.mkdir()
        self.check.write_text("#!/bin/sh\nexit 0\n")
        self.check.chmod(0o755)
        (self.repo / "CLAUDE.md").write_text("## Current work\n- Task: none\n- Next: /anchor review\n")
        self.base = commit(self.repo)

    def record(self, scope="all tasks", marker=", clean", companion="", summary="nothing to fix"):
        line = f"- 2026-12-08, {scope}, round 1, at {self.base}{companion}{marker}: {summary}"
        self.tasks.write_text(self.tasks.read_text().replace("## Later", line + "\n\n## Later"))
        return commit(self.repo)

    def invoke(self, *args, repo=None):
        return subprocess.run([sys.executable, str(SCRIPT), *args], cwd=repo or self.repo,
                              text=True, capture_output=True)

    def verify(self, ok, repo=None):
        proc = self.invoke("verify", FEATURE, repo=repo)
        self.assertEqual(proc.returncode == 0, ok, proc.stdout + proc.stderr)
        return proc

    def test_local_final_counts_once(self):
        # AC3, AC5: legacy, local and interim entries share one history.
        for code, _ in self.finding_histories([None]):
            self.finding_entry(code, 1, None)
            self.record(scope="T1", marker="", summary="1 nit")
            self.finding_entry(code, 2, "AC1, AC2, AC3, AC5", findings=("[AC2]: Missing title",))
            text = self.tasks.read_text().replace(", full review,", ", local full review,")
            self.tasks.write_text(text)
            commit(self.repo)
            self.record(scope="T1-T2", marker="", summary="nothing to fix")
            with self.subTest(companion=bool(code)):
                self.assertEqual(self.invoke("next-round", FEATURE).stdout.strip(), "3")
                _, lines, _ = verifier.split_reviews(self.tasks.read_text())
                entries = list(verifier.review_entries(lines))
                self.assertEqual([record["round"] for _, _, record in entries if record], ["1", "2"])
                start, end, entry = entries[2]
                _, _, findings, _ = verifier.check_entry(
                    entry, lines[start:end], False, {"AC1", "AC2", "AC3", "AC5"}, "", 2)
                self.assertEqual(findings["I1"].description, "Missing title")

    def test_local_record_cannot_supply_authenticated_coverage(self):
        for code, _ in self.finding_histories([None]):
            team = self.root / "team" if code else self.repo
            base = self.finding_entry(code, 1, "AC1, AC2, AC3, AC5")
            self.finding_entry(code, 2, "AC2", base)
            text = self.tasks.read_text()
            first = text.replace(", full review,", ", local full review,")
            second = text.replace(", focused review,", ", local focused review,")
            local = Mock(mode="local")
            auth = Mock(mode="authenticated")
            with self.subTest(companion=bool(code)):
                for history, source in ((first, auth), (second, local), (second, auth), (second, None)):
                    with self.assertRaisesRegex(ValueError, "mode|local"):
                        verifier.final_review(self.repo, team, FEATURE, history, source, sources_only=True)
                both = first.replace(", focused review,", ", local focused review,")
                verifier.final_review(self.repo, team, FEATURE, both, local, sources_only=True)
                self.assertEqual(verifier.next_round(both), 3)
                self.assertEqual(self.tasks.read_text(), text)

    def test_mixed_registration_workflow(self):
        # AC1, AC2: preserve distinct spellings of a shared parent.

        original = self.root
        alias = original.with_name(original.name.upper())
        if not alias.exists():
            alias.symlink_to(original, target_is_directory=True)
            self.addCleanup(alias.unlink)
        self.assertTrue(alias.samefile(original))
        self.root = alias  # The fixture creates the code checkout through this path.
        record = self.record

        def register_pair(**kwargs):
            args = original.resolve() / "private", self.repo, alias / "team"
            anchor_local.register(*args)
            self.assertEqual(anchor_local.policy(*args), "local")
            return record(**kwargs)

        with patch.object(self, "record", register_pair):
            self.snapshot_workflow(True)

    def test_single_relative_team_declaration(self):
        project = self.repo.resolve()
        team = project.parent / "team with spaces"
        init(team)
        (team / "app").write_text("ok")
        commit(team)
        record = project / "docs/adopted-repo.md"
        record.parent.mkdir()
        self.assertEqual(pr_candidate.team_repo(project), project)
        valid = "- Code repo: `../team with spaces`\n"
        for bad in ("- Code repo: " + str(team) + "\n", valid * 2, valid + "- Code repo:\n",
                    "- Code repo: .\n", "- Code repo: specs\n"):
            record.write_text(bad)
            commit(project)
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                pr_candidate.team_repo(project)
            record.write_text(valid)
            commit(project)
            self.assertEqual(pr_candidate.team_repo(project), team)

    def test_companion_snapshot_workflow(self):
        self.snapshot_workflow(True)

    def test_standalone_snapshot_workflow(self):
        self.snapshot_workflow(False)

    def snapshot_workflow(self, companion):
        # AC1, AC2: keep the original registration through the entire run.
        self.trusted_source()
        team = self.repo
        suffix = ""
        if companion:
            team = self.root / "team"
            init(team)
            (team / "app").write_text("ready\n")
            self.base = commit(team)
            (self.repo / "docs").mkdir()
            (self.repo / "docs/adopted-repo.md").write_text("- Code repo: ../team\n")
            suffix = ", companion " + commit(self.repo)
        self.record(companion=suffix)
        events = self.root / "events"
        events.write_text(json.dumps([self.report_event()]))
        worker = self.simulated_worker("pass")
        marker = self.root / "calls"
        policy = self.source / "policy"
        policy.write_text('#!/bin/sh\necho call >> "' + str(marker) + '"\nexec git "$@"\n')
        policy.chmod(0o700)
        target = self.root / "candidate"

        def run(action, argument, cwd=None, tool=policy, ok=True):
            options = ["--snapshot-directory", target] if cwd else []
            options.extend(["--base-sha", self.base])
            result = subprocess.run(
                [sys.executable, "-I", "-S", SCRIPT, "protected", "--source", self.source,
                 "--pin", self.pin, "--identity", "project", "--evidence", events,
                 "--worker", worker, "--git-policy", tool, "--registered-roots", self.repo,
                 team, *options, action, argument], cwd=cwd or self.repo,
                text=True, capture_output=True)
            self.assertEqual(result.returncode == 0, ok, result.stderr)
            return result.stdout.strip()

        run("prepare", self.root / "workflow")
        copies = json.loads(run("snapshot", target))
        project, code = Path(copies["project"]), Path(copies["code"])
        expected = {"project_commit": git(self.repo, "rev-parse", "HEAD"),
                    "code_commit": git(team, "rev-parse", "HEAD")}
        self.assertEqual(run("next-round", FEATURE, project), "2")
        marker.unlink()
        for root in {self.repo, team, project, code}:
            inside = root / "policy"
            inside.write_bytes(policy.read_bytes())
            inside.chmod(0o700)
            run("next-round", FEATURE, project, inside, ok=False)
            self.assertFalse(marker.exists())
            inside.unlink()
        self.assertEqual(json.loads(run("isolated-checks", "review", project)), expected)
        self.assertEqual(run("verify", FEATURE, project),
                         "Verified code commit " + expected["code_commit"])
        self.assertEqual(json.loads(run("isolated-checks", "merge")), expected)
        (team / "moved").write_text("new head")
        commit(team)
        run("next-round", FEATURE, project, ok=False)

    def test_registered_roots_allow_independent_checkout_policy(self):
        self.trusted_source()
        host = self.root / "host"
        init(host)
        marker = self.root / "dispatch"
        policy = host / "policy"
        policy.write_text('#!/bin/sh\necho called >> "' + str(marker) + '"\nexec git "$@"\n')
        policy.chmod(0o700)
        commit(host)
        team = self.root / "team"
        init(team)
        (team / "app").write_text("ok")
        commit(team)
        (self.repo / "docs").mkdir()
        (self.repo / "docs/adopted-repo.md").write_text("- Code repo: ../team\n")
        commit(self.repo)
        roots = ["--registered-roots", str(self.repo), str(team)]
        for repo in (team, self.repo):
            inside = repo / "policy"
            inside.write_bytes(policy.read_bytes())
            inside.chmod(0o700)
            alias = repo.with_name(repo.name.upper())
            if not alias.exists():
                alias.symlink_to(repo, target_is_directory=True)
            run = self.protected_call(*roots, "--git-policy", str(alias / "policy"))
            self.assertNotEqual(run.returncode, 0)
            self.assertFalse(marker.exists())
        run = self.protected_call(*roots, "--git-policy", str(policy))
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertTrue(marker.exists())
        self.assertEqual(json.loads(run.stdout)["code_commit"], git(team, "rev-parse", "HEAD"))

    def test_no_policy_calls_from_either_checkout(self):
        self.trusted_source()
        team = self.root / "team"
        init(team)
        (team / "label").write_text("ok")
        commit(team)
        (self.repo / "docs").mkdir()
        (self.repo / "docs/adopted-repo.md").write_text("- Code repo: ../team\n")
        commit(self.repo)
        marker = self.root / "calls"
        for repo in (self.repo, team):
            with self.subTest(repo=repo.name):
                policy = repo / "policy"
                policy.write_text('#!/bin/sh\necho called >> "' + str(marker) + '"\nexec git "$@"\n')
                policy.chmod(0o700)
                alias = repo.with_name(repo.name.upper())
                if not alias.exists():
                    alias.symlink_to(repo, target_is_directory=True)
                run = self.protected_call("--git-policy", str(alias / "policy"))
                self.assertFalse(marker.exists())
                self.assertNotEqual(run.returncode, 0)
                self.assertFalse((self.root / "trial").exists())
        outside = self.root / "external"
        policy.rename(outside)
        run = self.protected_call("--git-policy", str(outside))
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertTrue(marker.exists())

    def test_verifier_rejects_directory_aliases(self):
        self.trusted_source()
        alias = self.root / self.repo.name.upper()
        if not alias.exists():
            alias.symlink_to(self.repo, target_is_directory=True)
        self.assertTrue(alias.samefile(self.repo))
        for operation in ("snapshot", "prepare", "policy"):
            with self.subTest(operation=operation):
                dest = alias / operation
                if operation == "policy":
                    run = self.protected_call("--git-policy", str(alias / "scripts/run-checks.sh"))
                    self.assertIn("restore trusted Git policy", run.stderr)
                elif operation == "prepare":
                    run = self.pinned_call("prepare", dest)
                else:
                    run = self.invoke("snapshot", dest)
                self.assertNotEqual(run.returncode, 0)
                self.assertFalse(dest.exists())
        good = self.invoke("snapshot", self.root / "outside")
        self.assertEqual(good.returncode, 0, good.stderr)

    def test_reverted_change_blocks_publication(self):
        self.record()
        hidden = self.repo / "unreviewed"
        hidden.write_text("temporary")
        bad = commit(self.repo)
        hidden.unlink()
        commit(self.repo)
        failure = self.verify(False).stderr
        for token in (bad, "unreviewed", str(self.repo), "review"):
            self.assertIn(token, failure)
        self.base = git(self.repo, "rev-parse", "HEAD")
        self.record()
        self.verify(True)

    def test_merge_cannot_hide_unreviewed_history(self):
        branch = git(self.repo, "branch", "--show-current")
        git(self.repo, "branch", "side")
        (self.repo / "approved").write_text("approved")
        self.base = commit(self.repo)
        self.record()
        git(self.repo, "checkout", "-q", "side")
        (self.repo / "hidden").write_text("side")
        bad = commit(self.repo)
        git(self.repo, "checkout", "-q", branch)
        git(self.repo, "merge", "-q", "-s", "ours", "side", "-m", "merge")
        self.assertIn(bad, self.verify(False).stderr)

    def test_history_refusal_and_retry(self):
        team = self.root / "team"
        init(team)
        code = team / "app"
        code.write_text("ok")
        self.base = commit(team)
        (self.repo / "docs").mkdir()
        (self.repo / "docs/adopted-repo.md").write_text("- Code repo: ../team\n")
        self.record(companion=", companion " + commit(self.repo))
        pointer = self.repo / "CLAUDE.md"
        original = pointer.read_text()
        pointer.write_text(original.replace("review", "pr"))
        commit(self.repo)
        self.verify(True)
        pointer.write_text("other instructions")
        bad = commit(self.repo)
        pointer.write_text(original)
        commit(self.repo)
        self.assertIn(bad, self.verify(False).stderr)
        self.record(companion=", companion " + git(self.repo, "rev-parse", "HEAD"))
        self.verify(True)
        code.write_text("different")
        bad = commit(team)
        code.write_text("ok")
        self.base = commit(team)
        self.assertIn(bad, self.verify(False).stderr)
        self.record(companion=", companion " + git(self.repo, "rev-parse", "HEAD"))
        self.verify(True)

    def report_event(self, position=1, identity="project"):
        lines = self.tasks.read_text().split("## Reviews\n")[1].split("## Later")[0]
        reports = []
        for line in lines.splitlines():
            if line.startswith("- 20"):
                reports.append([line])
            elif line.startswith("  - "):
                reports[-1].append(line)
        digest = hashlib.sha256("\n".join(reports[position-1]).encode()).hexdigest()
        return dict(identity=identity, feature=FEATURE, position=position,
                    report=digest, reviewer="independent")

    def authenticated(self, events, identity="project", action="verify"):
        source = self.root / "events"
        if events is not None:
            source.write_text(json.dumps(events))
        return subprocess.run([sys.executable, "-I", "-S", str(SCRIPT), "pinned",
                               "--source", str(self.source), "--pin", self.pin,
                               "--identity", identity, "--evidence", str(source),
                               "--worker", str(self.simulated_worker("pass")), action, FEATURE],
                              cwd=self.repo, text=True, capture_output=True)

    def optional_report(self, code):
        project = git(self.repo, "rev-parse", "HEAD")
        revision = f"{code}, companion {project}" if code else project
        report = (
            f"- 2026-12-14, full review, round 1, at {revision}, clean: "
            "0 unmet, 0 important, 0 pre-existing, 1 diagram, 1 nit\n"
            "  - Scope: AC1, AC2, AC3, AC5 | Reason: export | Proof: export checks | Blockers: none\n"
            "  - D1 [AC2]: Severity P3. Diagram omits the export label.\n"
            "  - N1 [none]: Severity P2. help.md omits the retry step.\n")
        self.tasks.write_text(self.tasks.read_text().replace("## Later", report + "## Later"))
        return self.report_event()

    def test_optional_lines_with_severity_pass_verification(self):
        """AC19: neither optional line needs a user decision."""
        self.trusted_source()
        for code, _ in self.finding_histories((None,)):
            with self.subTest(companion=bool(code)):
                event = self.optional_report(code)
                commit(self.repo)
                run = self.authenticated([event])
                self.assertEqual(run.returncode, 0, run.stderr)

    def test_changed_optional_line_fails_authenticated_verification(self):
        """AC19: the authenticated report covers each optional line."""
        self.trusted_source()
        for code, phrase in self.finding_histories(("export label", "retry step")):
            with self.subTest(companion=bool(code), changed=phrase):
                original = self.optional_report(code)
                self.tasks.write_text(self.tasks.read_text().replace(phrase, "button"))
                commit(self.repo)
                run = self.authenticated([original])
                self.assertNotEqual(run.returncode, 0)
                self.assertIn("entry 1: unverified report", run.stderr)
                fresh = self.authenticated([self.report_event()])
                self.assertEqual(fresh.returncode, 0, fresh.stderr)

    def check_suspicion_follow_up(self, first, case):
        # Publication can stop at the latest entry before checking the focused link.
        defined = {"AC1", "AC2", "AC3", "AC5"}
        _, lines, _ = verifier.split_reviews(self.tasks.read_text())
        (start, stop, base), (next_start, next_stop, follow) = verifier.review_entries(lines)
        _, _, prior, _ = verifier.check_entry(base, lines[start:stop], False, defined, "", 1)
        details = lines[next_start:next_stop]
        link, scope, current, resolved = verifier.check_entry(follow, details, False, defined, "", 2)
        self.assertEqual(link, f"  - Previous: entry 1, round 3, at {first}")
        verifier.check_successor(1, prior, scope, current, resolved)
        if case == "confirmed":
            with self.assertRaisesRegex(ValueError, "important finding I1: missing resolution"):
                verifier.check_successor(1, prior, scope, current, {})
            attempt = details + [f"- Accepted {follow[3]} round 4 I1: limited release"]
            _, _, decided, _ = verifier.check_entry(follow, attempt, True, defined, "", 2)
            self.assertTrue(decided["I1"].blocker and decided["I1"].accepted)

    def test_unconfirmed_finding_requires_decision_or_proof(self):
        """AC6, AC11: distinguish the suspicion from a confirmed data-loss blocker."""
        self.trusted_source()
        full = "AC1, AC2, AC3, AC5"
        suspicion = "[AC2]: Unconfirmed. Export may lose rows. Compare input and output row counts."
        decision = "each important finding needs its recorded user decision"
        blocker = "resolve every blocker before publication"
        cases = ("pending", "accepted", "missing proof", "disproved", "inconclusive", "confirmed")
        for code, case in self.finding_histories(cases):
            with self.subTest(companion=bool(code), case=case):
                accepted = case in ("accepted", "missing proof")
                missing = case == "missing proof"
                findings = (suspicion,)
                if missing:
                    findings += ("[AC3]: Required read test evidence is missing.",)
                first = self.finding_entry(code, 3, full, findings=findings, accepted=(1,) if accepted else (),
                                           blockers="I2" if missing else "none")
                events = [self.report_event()]
                if accepted:
                    unsigned = self.authenticated(events)
                    self.assertNotEqual(unsigned.returncode, 0)
                    self.assertIn("entry 1: verify the user decision for I1", unsigned.stderr)
                    events[0]["decisions"] = {"I1": {"user": "owner", "reason": "limited release"}}
                if case == "disproved":
                    self.finding_entry(code, 4, "AC2", first, resolved=("I1 [AC2]: All 50 rows exported.",))
                elif case == "inconclusive":
                    self.finding_entry(code, 4, "AC2", first, findings=(suspicion,))
                elif case == "confirmed":
                    self.finding_entry(code, 4, "AC2", first, blockers="I1",
                                       resolved=("I1 [AC2]: Only 49 of 50 rows exported.",),
                                       findings=("[AC2]: Export drops the last row.",))
                if case in ("disproved", "inconclusive", "confirmed"):
                    events.append(self.report_event(2))
                    self.check_suspicion_follow_up(first, case)
                run = self.authenticated(events)
                if case in ("accepted", "disproved"):
                    self.assertEqual(run.returncode, 0, run.stderr)
                else:
                    self.assertNotEqual(run.returncode, 0)
                    self.assertIn(blocker if missing or case == "confirmed" else decision, run.stderr)

    def test_sources_after_interim_reviews(self):
        """AC2: authenticate final positions independently of interim reports."""
        self.trusted_source()
        for code, scope in self.finding_histories((None, "AC1, AC2, AC3, AC5")):
            with self.subTest(team=bool(code), scope=scope):
                base = self.finding_entry(code, 1, scope)
                events = [self.report_event()]
                for number in (1, 2):
                    self.record(scope="T2-T3", marker="", summary="1 nit")
                    self.record(scope="T4", marker="")
                    self.assertEqual(self.invoke("next-round", FEATURE).stdout.strip(), str(number + 1))
                    run = self.authenticated(events, action="sources")
                    self.assertEqual(run.returncode, 0, run.stderr)
                    self.assertIn("unverified report", self.authenticated(events[1:], action="sources").stderr)
                    self.assertIn("latest review", self.authenticated(events).stderr)
                    if number == 1:
                        self.finding_entry(code, 2, "AC1", base)
                        # Two interim headers separate the two final reports.
                        events.append(dict(self.report_event(4), position=2))
                        verified = self.authenticated(events)
                        self.assertEqual(verified.returncode, 0, verified.stderr)

    def test_interim_history_keeps_publication_strict(self):
        """AC5, AC7: never skip a damaged final or publish after an interim."""
        self.trusted_source()
        for code, marker in self.finding_histories(("full review", "focused review", "all tasks")):
            with self.subTest(team=bool(code), marker=marker):
                self.record(scope="T1", marker="")
                self.assertNotEqual(self.authenticated([], action="sources").returncode, 0)
                self.finding_entry(code, 1, "AC1, AC2, AC3, AC5")
                event = dict(self.report_event(2), position=1)
                self.record(scope="T2", marker="")
                self.assertIn("latest review", self.authenticated([event]).stderr)
                run = self.authenticated([event], action="sources")
                self.assertEqual(run.returncode, 0, run.stderr)
                self.record(scope=marker, marker="")
                self.record(scope="T3", marker="")
                self.assertNotEqual(self.authenticated([event], action="sources").returncode, 0)
                self.finding_entry(code, 2, "AC1, AC2, AC3, AC5")
                fresh = dict(self.report_event(6), position=3)
                result = self.authenticated([fresh])
                self.assertEqual(result.returncode, 0, result.stderr)

    def test_same_id_on_distinct_reports(self):
        """AC3, AC5: even the same reason and ID require two host decisions."""
        self.trusted_source()
        for code, _ in self.finding_histories((None,)):
            with self.subTest(team=bool(code)):
                first = self.finding_entry(code, 1, "AC1, AC2, AC3, AC5",
                                           findings=("[AC1]: Filename",), accepted=(1,))
                old = self.report_event()
                old["decisions"] = {"I1": {"user": "owner", "reason": "limited release"}}
                second = self.finding_entry(code, 2, "AC1", first,
                                            findings=("[AC1]: File suffix",), accepted=(1,))
                new = self.report_event(2)
                self.assertNotEqual(first, second)
                self.assertNotEqual(old["report"], new["report"])
                for action in ("sources", "verify"):
                    for event, error in ((new, "decision for I1"),
                                         (dict(old, position=2), "unverified report"),
                                         (dict(new, decisions={"I1": {"user": "owner", "reason": "publish"}}),
                                          "decision for I1")):
                        run = self.authenticated([old, event], action=action)
                        self.assertNotEqual(run.returncode, 0)
                        self.assertIn("entry 2:", run.stderr)
                        self.assertIn(error, run.stderr)
                    approved = dict(new, decisions={"I1": {"user": "owner", "reason": "limited release"}})
                    run = self.authenticated([old, approved], action=action)
                    self.assertEqual(run.returncode, 0, run.stderr)

    def test_renew_open_decision_beside_resolution(self):
        """AC7: resolve a blocker and renew only the remaining eligible finding."""
        self.trusted_source()
        for code, _ in self.finding_histories((None,)):
            with self.subTest(team=bool(code)):
                first = self.finding_entry(code, 1, "AC1, AC2, AC3, AC5",
                                           findings=("[AC2]: Missing column", "[AC1]: Filename"),
                                           accepted=(2,), blockers="I1")
                original = self.report_event()
                self.finding_entry(code, 2, "AC2", first, resolved=("I1 [AC2]: Column verified",))
                current = self.report_event(2)
                before = self.tasks.read_bytes()
                for action in ("sources", "verify"):
                    run = self.authenticated([original, current], action=action)
                    self.assertNotEqual(run.returncode, 0)
                    self.assertIn("entry 1: verify the user decision for I2", run.stderr)
                    self.assertNotIn("decision for I1", run.stderr)
                    renewed = dict(original, decisions={"I2": {"user": "owner", "reason": "limited release"}})
                    for _ in range(2):
                        run = self.authenticated([renewed, current], action=action)
                        self.assertEqual(run.returncode, 0, run.stderr)
                    self.assertEqual(self.tasks.read_bytes(), before)

    def test_verified_legacy_base_and_fresh_fallback(self):
        self.trusted_source()
        self.accelerate()
        self.record()
        self.follow_up(self.base)
        events = [self.report_event(), self.report_event(2)]
        self.assertIn("full review", self.authenticated(events[1:]).stderr)
        self.assertEqual(self.authenticated(events).returncode, 0)
        self.base = git(self.repo, "rev-parse", "HEAD")
        self.record()
        self.assertEqual(self.authenticated([self.report_event(3)]).returncode, 0)

    def test_every_report_requires_matching_origin(self):
        self.trusted_source()
        team = self.root / "team"
        init(team)
        (team / "app").write_text("ok")
        self.base = commit(team)
        (self.repo / "docs").mkdir()
        (self.repo / "docs/adopted-repo.md").write_text("- Code repo: ../team\n")
        self.record(companion=", companion " + commit(self.repo))
        event = self.report_event(identity="project/team")
        for field, value in (("identity", "other/team"), ("report", "changed"),
                             ("position", 2), ("reviewer", ""), ("feature", "other")):
            run = self.authenticated([dict(event, **{field: value})], "project/team")
            self.assertNotEqual(run.returncode, 0)
            self.assertIn("full review", run.stderr)
        self.assertEqual(self.authenticated([event], "project/team").returncode, 0)

    def test_host_contract_rejects_missing_evidence_source(self):
        self.trusted_source()
        self.record()
        run = self.authenticated(None)
        self.assertNotEqual(run.returncode, 0)
        self.assertIn("restore", run.stderr)
        self.assertFalse((self.root / "request").exists())

    def test_acceptance_requires_authenticated_user_decision(self):
        self.trusted_source()
        self.scoped_review(finding="optional note", accept=True)
        event = self.report_event()
        run = self.authenticated([event])
        self.assertNotEqual(run.returncode, 0)
        self.assertIn("decision for I1", run.stderr)
        event["decisions"] = {"I1": {"user": "owner", "reason": "user accepts the limitation"}}
        self.assertEqual(self.authenticated([event]).returncode, 0)

    def test_decision_cannot_move_between_reports(self):
        self.trusted_source()
        self.scoped_review(finding="optional note", accept=True)
        event = self.report_event()
        for key, user, reason in (("I2", "owner", "user accepts the limitation"),
                                  ("I1", "", "user accepts the limitation"),
                                  ("I1", "owner", "approve publication")):
            event["decisions"] = {key: {"user": user, "reason": reason}}
            run = self.authenticated([event])
            self.assertNotEqual(run.returncode, 0)
            self.assertIn("decision for I1", run.stderr)

    def test_renew_only_unverified_open_decisions(self):
        self.trusted_source()
        self.record(summary="0 unmet, 2 important, 0 pre-existing, 0 diagram, 0 nit\n"
                    "  - I1 [AC1]: optional A\n  - I2 [AC1]: optional B")
        lines = "".join(f"- Accepted {self.base} round 1 I{i}: scope {i}\n" for i in (1, 2))
        self.tasks.write_text(self.tasks.read_text().replace("## Later", lines + "## Later"))
        commit(self.repo)
        event = self.report_event()
        event["decisions"] = {"I1": {"user": "owner", "reason": "scope 1"}}
        run = self.authenticated([event])
        self.assertIn("decision for I2", run.stderr)
        self.assertNotIn("decision for I1", run.stderr)
        event["decisions"]["I2"] = {"user": "owner", "reason": "scope 2"}
        before = self.tasks.read_bytes()
        for _ in range(2):
            self.assertEqual(self.authenticated([event]).returncode, 0)
        self.assertEqual(before, self.tasks.read_bytes())

    def protected_call(self, *policy):
        return subprocess.run([sys.executable, "-I", "-S", str(SCRIPT), "protected",
                               "--source", str(self.source), "--pin", self.pin,
                               "--identity", "project", "--evidence", str(self.root / "events"),
                               *policy, "snapshot", str(self.root / "trial")],
                              cwd=self.repo, text=True, capture_output=True)

    def test_host_git_requires_trusted_policy(self):
        self.trusted_source()
        for args in ((), ("--git-policy", "relative")):
            run = self.protected_call(*args)
            self.assertNotEqual(run.returncode, 0)
            self.assertIn("restore trusted Git policy", run.stderr)
            self.assertFalse((self.root / "trial").exists())

    def test_host_policy_precedes_repository_discovery(self):
        self.trusted_source()
        policy = self.root / "policy"
        policy.write_text('#!/bin/sh\necho "$@" >> "' + str(self.root / "calls") + '"\nexec git "$@"\n')
        policy.chmod(0o700)
        run = self.protected_call("--git-policy", str(policy))
        self.assertEqual(run.returncode, 0, run.stderr)
        calls = (self.root / "calls").read_text().splitlines()
        self.assertIn("rev-parse --show-toplevel", calls[0])
        self.assertTrue(any("clone " in call for call in calls))
        self.assertTrue(any("checkout " in call for call in calls))

    def test_empty_project_requires_a_project_command(self):
        runner = SCRIPT.with_name("run-checks.sh").read_text()
        checker = self.check.with_name("check-starter.sh")
        checker.write_text("#!/bin/sh\nexit 0\n")
        checker.chmod(0o755)
        self.check.with_name("test_anchor_local.py").write_text("print('controller passed')\n")
        for harness in (False, True):
            with self.subTest(harness=harness):
                configured = runner.replace("{{TEST_COMMAND}}", "echo harness ran") if harness else runner
                self.check.write_text("".join(line for line in configured.splitlines(True) if "{{" not in line))
                result = subprocess.run([self.check], cwd=self.repo, text=True, capture_output=True)
                if harness:
                    self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                    self.assertIn("harness ran", result.stdout.splitlines())
                else:
                    self.assertNotEqual(result.returncode, 0, result.stdout)
                    self.assertNotIn("All checks passed", result.stdout)
                    self.assertIn("incomplete", result.stderr.lower())
                    self.assertIn("check test '", result.stderr)
                    self.assertIn("scripts/run-checks.sh", result.stderr)

    def run_single_check(self, line):
        template = SCRIPT.with_name("run-checks.sh").read_text()
        configured = template.replace("check test '{{TEST_COMMAND}}'", line)
        self.check.write_text("".join(row for row in configured.splitlines(True) if "{{" not in row))
        return subprocess.run([self.check], cwd=self.repo, text=True, capture_output=True)

    def test_team_controller_label_counts(self):
        tests = self.repo / "tests"
        tests.mkdir()
        (tests / "test_controller.py").write_text("print('team test ran')\n")
        result = self.run_single_check("check controller 'python3 -B tests/test_controller.py'")
        self.assertIn("team test ran", result.stdout.splitlines())
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("All checks passed", result.stdout)

    def test_stock_controller_alone_is_incomplete(self):
        self.check.with_name("test_anchor_local.py").write_text("print('stock suite ran')\n")
        for label in ("controller", "test"):
            for command in ('python3 "$ANCHOR_SCRIPTS/test_anchor_local.py"', 'python3 -B scripts/test_anchor_local.py'):
                with self.subTest(label=label, command=command):
                    result = self.run_single_check(f"check {label} '{command}'")
                    self.assertIn("stock suite ran", result.stdout.splitlines())
                    self.assertIn(f"== {label} exit code: 0", result.stdout)
                    self.assertNotEqual(result.returncode, 0)
                    self.assertIn("Verification incomplete", result.stderr)
                    self.assertNotIn("All checks passed", result.stdout)

    def test_blank_command_exits_two(self):
        for command in ("", "   ", " \t\n "):
            with self.subTest(command=command):
                result = self.run_single_check(f"check test '{command}'")
                self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
                self.assertIn("test needs one quoted command", result.stderr)
                self.assertNotIn("All checks passed", result.stdout)

    def test_controller_mode_runs_only_the_source_suite(self):
        template = SCRIPT.with_name("run-checks.sh").read_text()
        suite = self.check.with_name("test_anchor_local.py")
        self.check.with_name("anchor_local.py").touch()
        marker = self.repo / "project-ran"

        def maintenance():
            return subprocess.run([self.check, "--controller"], cwd=self.root, text=True, capture_output=True)

        self.check.write_text(template.replace("{{TEST_COMMAND}}", "touch project-ran"))
        passed = 'from pathlib import Path\nassert Path("scripts/test_anchor_local.py").samefile(__file__)\nprint("suite ran")\n'
        suite.write_text(passed)
        result = maintenance()
        self.assertFalse(marker.exists(), "maintenance executed a project command")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("suite ran", result.stdout.splitlines())
        self.assertNotIn("All checks passed", result.stdout)
        self.check.write_text(template)
        suite.write_text("raise SystemExit('controller regression')\n")
        failed = maintenance()
        self.assertNotEqual(failed.returncode, 0)
        self.assertIn("controller regression", failed.stderr)
        suite.unlink()
        self.assertNotEqual(maintenance().returncode, 0)
        suite.write_text(passed)
        self.assertEqual(maintenance().returncode, 0)

    def project_runner(self, team=False, test="echo project"):
        runner = SCRIPT.with_name("run-checks.sh").read_text()
        if team:
            runner = runner.replace('cd "$(dirname "$0")/.."', 'cd "$(dirname "$0")/../../team repo"')
        runner = runner.replace("{{TEST_COMMAND}}", test).replace("{{LINT_COMMAND}}", "echo lint")
        self.check.write_text("".join(line for line in runner.splitlines(True) if "{{" not in line))
        self.check.with_name("test_anchor_local.py").write_text("print('maintenance')\n")
        self.check.with_name("anchor_local.py").touch()
        checker = self.check.with_name("check-starter.sh")
        checker.write_text('#!/bin/sh\n[ "$1" = --portable ] || exit 2\necho workflow\n'
                           'exit "${VALIDATION_STATUS:-0}"\n')
        checker.chmod(0o755)
        return checker

    def test_older_runner_starts_unchanged(self):
        project = self.root.resolve() / "standalone"
        init(project)
        history = path_history_fixture(project, project)["versions"]
        runner = project / "scripts/run-checks.sh"
        current = runner.read_text()
        notice = "Portable workflow validation passed"
        work = 'test -z "$ANCHOR_PATH_HISTORY$ANCHOR_TEST_APPROVAL" && echo project-ran\n'

        def run():
            with tempfile.TemporaryFile(mode="w+") as stream:
                passed = setup_status.run_local(["./scripts/run-checks.sh"], None, stream)
                stream.seek(0)
                return passed, stream.read()

        with patch.object(setup_status, "PROJECT", project), \
                patch.dict(os.environ, ANCHOR_PATH_HISTORY=json.dumps(history), ANCHOR_TEST_APPROVAL=""):
            # The table validates with the history. A runner without a validation of its own then runs.
            runner.write_text("#!/bin/sh\necho runner-started\n" + work)
            passed, output = run()
            self.assertTrue(passed, output)
            self.assertEqual(output.count(notice), 1)
            self.assertIn("project-ran", output)
            # An older runner that validates by itself starts unchanged and gets no history. In a standalone
            # project with changed test paths its own validation refuses, as it does without the table.
            for call in ('"$ANCHOR_SCRIPTS/check-starter.sh" --portable', "scripts/check-starter.sh \\\n  --portable",
                         "# see the notes \\\nscripts/check-starter.sh --portable"):
                source = ('#!/bin/sh\nset -e\necho runner-started\nANCHOR_SCRIPTS=$(cd "$(dirname "$0")" && pwd)\n'
                          + call + "\n" + work)
                runner.write_text(source)
                passed, output = run()
                self.assertFalse(passed, output)
                self.assertEqual(output.count(notice), 1, output)
                self.assertIn("runner-started", output)
                self.assertIn("test path approval", output)
                self.assertNotIn("project-ran", output)
                self.assertEqual(runner.read_text(), source)
            # A history that the checker refuses stops the row before the runner starts.
            for refused in (history[:1], [dict(history[0], paths=["**"]), history[1]]):
                with patch.dict(os.environ, ANCHOR_PATH_HISTORY=json.dumps(refused)):
                    passed, output = run()
                self.assertFalse(passed, output)
                self.assertIn("test path approval", output)
                self.assertNotIn("runner-started", output)
            # The repair is the current runner, which scopes the history itself.
            runner.write_text(current)
            passed, output = run()
            self.assertTrue(passed, output)
            self.assertEqual(output.count(notice), 1)
            self.assertIn("project-ran", output)

    def test_project_checks_use_the_workflow_root_and_code_root(self):
        team = self.root / "team repo"
        team.mkdir()
        for root in (self.repo, team):
            with self.subTest(root=root):
                checker = self.project_runner(root == team, "pwd -P")
                result = subprocess.run([self.check], cwd=self.root, text=True, capture_output=True)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                lines = result.stdout.splitlines()
                self.assertNotIn("maintenance", lines)
                self.assertIn("workflow", lines)
                self.assertLess(lines.index("workflow"), lines.index(str(root.resolve())))
                self.assertIn("lint", lines)
                checker.unlink()
                missing = subprocess.run([self.check], cwd=self.root, text=True, capture_output=True)
                self.assertNotEqual(missing.returncode, 0)
                self.assertNotIn(str(root.resolve()), missing.stdout.splitlines())

    def test_readiness_runs_only_project_smoke(self):
        def invoke(*args, workflow=0):
            return subprocess.run([self.check, *args], cwd=self.root, capture_output=True, text=True,
                                  env=dict(os.environ, VALIDATION_STATUS=str(workflow)))

        team = self.root / "team repo"
        team.mkdir()
        for target in (self.repo, team):
            self.project_runner(target == team, test="echo project")
            plain = self.check.read_text()
            def smoke(command):
                self.check.write_text(plain.replace("check lint 'echo lint'",
                                                    f"check lint 'echo lint'\ncheck smoke '{command}'"))

            smoke("pwd -P")
            result = invoke("--readiness")
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("workflow", result.stdout.splitlines())
            self.assertIn(str(target.resolve()), result.stdout.splitlines())
            self.assertNotIn("== test:", result.stdout)
            self.assertNotIn("== lint:", result.stdout)
            for command in ("", "   ", None):
                if command is None:
                    self.check.write_text(plain)
                else:
                    smoke(command)
                for args in ([], ["--readiness"]):
                    full = invoke(*args)
                    self.assertEqual(full.returncode, 0, full.stderr)
                    self.assertIn("project", full.stdout.splitlines())
                    self.assertIn("lint", full.stdout.splitlines())
            smoke("exit 6")
            failed = invoke("--readiness")
            self.assertEqual(failed.returncode, 1)
            self.assertIn("smoke exit code: 6", failed.stdout)
            self.assertNotIn("== test:", failed.stdout)
            self.assertIn("project", invoke().stdout.splitlines())
            self.assertNotIn("== smoke:", invoke("--readiness", workflow=2).stdout)
            self.check.write_text(plain.replace("check test 'echo project'", "")
                                  .replace("check lint 'echo lint'", "check smoke ''"))
            self.assertIn("Verification incomplete", invoke("--readiness").stderr)

    def test_workflow_failure_limits_project_execution(self):
        self.project_runner()
        for status in (1, 2, 3, 42):
            with self.subTest(status=status):
                result = subprocess.run([self.check], cwd=self.repo, text=True, capture_output=True,
                                        env=dict(os.environ, VALIDATION_STATUS=str(status)))
                self.assertNotEqual(result.returncode, 0, result.stdout)
                self.assertIn("workflow", result.stdout.splitlines())
                for marker in ("project", "lint"):
                    self.assertEqual(marker in result.stdout.splitlines(), status == 3)
                self.assertNotIn("All checks passed", result.stdout)
        self.project_runner(test="exit 5")
        failed = subprocess.run([self.check], cwd=self.repo, text=True, capture_output=True)
        self.assertNotEqual(failed.returncode, 0)
        self.assertIn("test exit code: 5", failed.stdout)
        self.assertIn("lint exit code: 0", failed.stdout)

    def configure_smoke(self, command):
        runner = SCRIPT.with_name("run-checks.sh").read_text()
        self.check.write_text(runner.replace("{{TEST_COMMAND}}", "python3 -B -m unittest")
                              .replace("{{LINT_COMMAND}}", ":").replace("{{BUILD_COMMAND}}", ":")
                              .replace("{{SMOKE_COMMAND}}", command))
        (self.repo / "labels.py").write_text('def label(): return "ready"\n')
        (self.repo / "test_labels.py").write_text(
            'import unittest\nfrom labels import label\n'
            'class Labels(unittest.TestCase):\n'
            '    def test_label(self): self.assertEqual(label(), "ready")\n')
        self.base = commit(self.repo)
        self.record()

    def test_broken_cli_blocks_candidate_despite_passing_unit_tests(self):
        (self.repo / "cli.py").write_text("from labels import missing_entry_point\n")
        self.configure_smoke("python3 -B cli.py")
        result = self.verify(False)
        self.assertIn("test exit code: 0", result.stdout)
        self.assertIn("smoke exit code: 1", result.stdout)

    def test_misquoted_smoke_command_cannot_pass_by_running_only_its_first_word(self):
        runner = SCRIPT.with_name("run-checks.sh").read_text()
        runner = runner.replace("'{{SMOKE_COMMAND}}'", "true missing-consumer-script")
        for placeholder in ("{{TEST_COMMAND}}", "{{LINT_COMMAND}}", "{{BUILD_COMMAND}}"):
            runner = runner.replace(placeholder, ":")
        self.check.write_text(runner)
        self.base = commit(self.repo)
        self.record()
        result = self.verify(False)
        self.assertIn("smoke needs one quoted command", result.stderr)

    def test_library_consumer_passes_candidate_smoke(self):
        (self.repo / "consumer.py").write_text('from labels import label\nassert label() == "ready"\n')
        self.configure_smoke("python3 -B consumer.py")
        self.assertIn("smoke exit code: 0", self.verify(True).stdout)

    def test_review_line_and_pointer_allowed_and_repeatable(self):
        self.record()
        p = self.repo / "CLAUDE.md"
        p.write_text(p.read_text().replace("/anchor review", "/anchor pr"))
        head = commit(self.repo)
        for _ in range(2):
            self.assertIn(head, self.verify(True).stdout)

    def change_next(self, reviewed, new):
        p = self.repo / "CLAUDE.md"
        text = f"## Current work\n- Task: none\n- Next: {reviewed}\n"
        if p.read_text() != text:
            p.write_text(text)
            self.base = commit(self.repo)
        self.record()
        p.write_text(f"## Current work\n- Task: none\n- Next: {new}\n")
        commit(self.repo)

    def assert_next_refused(self, reviewed, new):
        self.change_next(reviewed, new)
        self.assertIn("Next:", self.verify(False).stderr)

    def test_next_with_feature_folder_can_become_bare_pr(self):
        self.change_next("/anchor review " + FEATURE, "/anchor pr")
        self.verify(True)

    def test_next_with_feature_folder_can_become_retro_with_feature_folder(self):
        self.change_next("/anchor review " + FEATURE, "/anchor retro " + FEATURE)
        self.verify(True)

    def test_bare_next_can_become_pr_with_feature_folder(self):
        self.change_next("/anchor review", "/anchor pr " + FEATURE)
        self.verify(True)

    def test_companion_instruction_edit_is_not_progress(self):
        team = self.root / "team"
        init(team)
        (team / "app").write_text("ok")
        base = commit(team)
        git(team, "update-ref", "refs/anchor/base", base)
        (self.repo / "docs").mkdir()
        (self.repo / "docs/adopted-repo.md").write_text("- Code repo: ../team\n")
        (self.repo / ".claude").mkdir()
        (self.repo / ".claude/settings.json").write_text(json.dumps({"permissions":{"ask":["Edit(tests/**)"]}}))
        path = self.repo / "CLAUDE.md"
        original = path.read_text() + "@docs/adopted-repo.md\n- Test paths: tests/**\n## Rules\nCheck work\n"
        path.write_text(original)
        for name in ("spec.md", "plan.md", "tasks.md"):
            (self.feature / name).write_text("Status: draft\n")
        workflow = commit(self.repo)
        progress = original.replace("/anchor review", "/anchor pr")
        path.write_text(progress)
        pointer = commit(self.repo)
        verifier.check_delta(self.repo, workflow, FEATURE, [])
        path.write_text(progress.replace("Check work", "Private instruction"))
        edit = commit(self.repo)
        path.write_text(progress)
        restored = commit(self.repo)
        with self.assertRaisesRegex(ValueError, "instructions changed"):
            verifier.check_delta(self.repo, workflow, FEATURE, [])
        history = [dict(workflow=workflow, code=base, paths=["tests/**"])]
        output = subprocess.check_output([SCRIPT.with_name("check-starter.sh"), "--protected-evidence",
                                          base, "../team"], cwd=self.repo, text=True,
                                         env=dict(os.environ, ANCHOR_PATH_HISTORY=json.dumps(history)))
        def notice(revision):
            return f"REVIEW {git(self.repo, 'rev-parse', '--short', revision)}: loaded instructions: CLAUDE.md"
        self.assertIn(notice(edit), output)
        self.assertIn(notice(restored), output)
        self.assertNotIn(notice(pointer), output)
        self.assertNotIn("Private instruction", output)

    def test_only_progress_fields_are_exempt(self):
        path = self.repo / "CLAUDE.md"
        text = path.read_text()
        for extra in ("- Task: T2\n", "- Next: /anchor review\n", "## Current work\n"):
            git(self.repo, "reset", "--hard", self.base)
            path.write_text(text + extra)
            self.base = commit(self.repo)
            self.record()
            path.write_text(text.replace("- Task: none", "- Task: T1") + extra)
            commit(self.repo)
            self.assertIn("ambiguous", self.verify(False).stderr)
            path.write_text(text)
            self.tasks.write_text("Status: approved\n## T1: Demo\n- Done: yes\n## Reviews\n\n## Later\n")
            self.base = commit(self.repo)
            self.record()
            self.verify(True)

    def test_bare_next_can_become_bare_retro(self):
        self.change_next("/anchor review", "/anchor retro")
        self.verify(True)

    def test_next_with_free_text_is_refused_by_name(self):
        self.assert_next_refused("/anchor review " + FEATURE, "/anchor retro, after the user merges")

    def test_next_with_other_feature_folder_is_refused_by_name(self):
        self.assert_next_refused("/anchor review " + FEATURE, "/anchor retro specs/005-other")

    def test_reviewed_next_with_other_feature_folder_is_refused_by_name(self):
        self.assert_next_refused("/anchor review specs/005-other", "/anchor pr")

    def test_next_with_malformed_folder_is_refused_by_name(self):
        self.assert_next_refused("/anchor review " + FEATURE, "/anchor retro specs/001")

    def test_next_changed_to_literal_accepted_is_refused_by_name(self):
        self.assert_next_refused("/anchor review " + FEATURE, "ACCEPTED")

    def test_next_changed_from_literal_accepted_is_refused_by_name(self):
        self.assert_next_refused("ACCEPTED", "/anchor pr")

    def test_unchanged_next_with_other_feature_folder_is_accepted(self):
        p = self.repo / "CLAUDE.md"
        p.write_text("## Current work\n- Task: T1\n- Next: /anchor review specs/005-other\n")
        self.base = commit(self.repo)
        self.record()
        p.write_text(p.read_text().replace("- Task: T1", "- Task: none"))
        commit(self.repo)
        self.verify(True)

    def test_revised_criterion_requires_review(self):
        self.record()
        (self.feature / "spec.md").write_text("Status: approved\nAC1: new behavior\n")
        commit(self.repo)
        self.verify(False)

    def test_partial_or_legacy_review_blocks(self):
        self.record(scope="T1")
        self.verify(False)
        self.record(marker="")
        self.verify(False)

    def test_changed_prior_evidence_blocks(self):
        self.tasks.write_text(self.tasks.read_text().replace("## Reviews", "## Reviews\n- Earlier review"))
        self.base = commit(self.repo)
        self.record()
        self.tasks.write_text(self.tasks.read_text().replace("Earlier review", "Altered review"))
        commit(self.repo)
        self.verify(False)

    def test_rewriting_committed_final_result_requires_another_review(self):
        self.record(summary="1 unmet, 1 important, 0 pre-existing, 0 diagram, 0 nit")
        self.tasks.write_text(self.tasks.read_text().replace(
            "1 unmet, 1 important, 0 pre-existing, 0 diagram, 0 nit", "nothing to fix"))
        commit(self.repo)
        self.assertIn("review evidence changed", self.verify(False).stderr)

    def test_unmet_criterion_blocks(self):
        self.record(summary="1 unmet, 1 important, 0 pre-existing, 0 diagram, 0 nit")
        self.verify(False)

    def test_findings_need_individual_decisions_for_this_review(self):
        self.record(summary="0 unmet, 2 important, 0 pre-existing, 0 diagram, 0 nit")
        self.assertIn("each important finding", self.verify(False).stderr)
        decisions = [f"- Accepted {self.base} round 1 I{n}: user accepts finding {n} because of scope" for n in (1, 2)]
        self.tasks.write_text(self.tasks.read_text().replace("## Later", "\n".join(decisions) + "\n## Later"))
        commit(self.repo)
        self.verify(True)
        self.tasks.write_text(self.tasks.read_text().replace("round 1 I2", "round 2 I2"))
        commit(self.repo)
        self.assertIn("each important finding", self.verify(False).stderr)

    def test_final_round_follows_the_feature_across_verification_and_interim_reviews(self):
        team = self.root / "team"
        init(team)
        (team / "app").write_text("ready\n")
        self.base = commit(team)
        (self.repo / "docs").mkdir()
        (self.repo / "docs/adopted-repo.md").write_text("- Code repo: ../team\n")
        first = commit(self.repo)
        self.record(companion=", companion " + first, summary=(
            "0 unmet, 1 important, 0 pre-existing, 0 diagram, 0 nit\n"
            "  - I1 [AC1, AC2, AC3, AC4]: Missing four interviews"))
        self.tasks.write_text(self.tasks.read_text().replace(
            "## Reviews", "## T2: Verify round 1 I1\n- Done: yes\n\n## Reviews"))
        self.record(scope="T2", marker="")
        other = "specs/002-other"
        (self.repo / other).mkdir()
        (self.repo / other / "tasks.md").write_text("## Reviews\n")
        second = commit(self.repo)
        for feature, expected in ((FEATURE, "2"), (other, "1")):
            result = self.invoke("next-round", feature)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stdout.strip(), expected)
        self.tasks.write_text(self.tasks.read_text().replace("## Later", (
            f"- 2026-12-09, all tasks, round 2, at {self.base}, companion {second}, clean: nothing to fix\n## Later")))
        commit(self.repo)
        self.verify(True)
        self.assertEqual(self.invoke("next-round", FEATURE).stdout.strip(), "3")

    def scoped_review(self, blockers="none", finding="", accept=False,
                      detail="  - Scope: AC1 | Reason: initial review | Proof: demo test"):
        summary = "0 unmet, 1 important, 0 pre-existing, 0 diagram, 0 nit" if finding else "nothing to fix"
        lines = [f"- 2026-12-08, full review, round 1, at {self.base}, clean: {summary}"]
        if detail:
            lines.append(f"{detail} | Blockers: {blockers}")
        if finding:
            lines.append(f"  - I1 [AC1]: {finding}")
        if accept:
            lines.append(f"- Accepted {self.base} round 1 I1: user accepts the limitation")
        self.tasks.write_text("Status: approved\n\n## T1: Demo\n- Done: yes\n\n## Reviews\n\n"
                              + "\n".join(lines) + "\n\n## Later\n")
        return commit(self.repo)

    def test_new_final_entries_advance_the_round(self):
        self.scoped_review()
        result = self.invoke("next-round", FEATURE)
        self.assertEqual(result.stdout.strip(), "2", result.stderr)
        prior = self.base
        revision = git(self.repo, "rev-parse", "HEAD")
        follow_up = (f"- 2026-12-09, focused review, round 2, at {revision}, clean: nothing to fix\n"
                     "  - Scope: AC1 | Reason: new proof | Proof: demo test | Blockers: none\n"
                     f"  - Previous: entry 1, round 1, at {prior}\n")
        self.tasks.write_text(self.tasks.read_text().replace("## Later", follow_up + "## Later"))
        commit(self.repo)
        self.assertIn("focused review", self.verify(False).stderr)
        interim = f"- 2026-12-09, T1, round 8, at {revision}: 1 nit\n"
        self.tasks.write_text(self.tasks.read_text().replace("## Later", interim + "## Later"))
        commit(self.repo)
        result = self.invoke("next-round", FEATURE)
        self.assertEqual(result.stdout.strip(), "3", result.stderr)

    def test_complete_new_full_review_passes(self):
        candidate = self.scoped_review()
        self.assertEqual(self.verify(True).stdout.strip(), "Verified code commit " + candidate)

    def test_blockers_need_the_decision_of_the_owner(self):
        self.scoped_review(blockers="I1", finding="Regression in demo")
        self.assertIn("blocker", self.verify(False).stderr)
        self.scoped_review(blockers="I1", finding="Regression in demo", accept=True)
        self.verify(True)

    def test_new_full_review_needs_individual_decisions(self):
        self.scoped_review(finding="Limited support")
        self.assertIn("each important finding", self.verify(False).stderr)
        self.tasks.write_text(self.tasks.read_text().replace(
            "## Later", f"- Accepted {self.base} round 1 I1: user accepts limited support\n## Later"))
        commit(self.repo)
        self.verify(True)

    def test_new_full_review_requires_scope_and_proof(self):
        self.scoped_review(detail="  - Scope: AC1 | Reason: initial review")
        self.assertIn("scope", self.verify(False).stderr)

    def test_blocker_must_name_a_reported_important_finding(self):
        self.scoped_review(blockers="I2", finding="Regression in demo")
        self.assertIn("invalid blocker", self.verify(False).stderr)

    def check_full_scope(self, focused):
        team = self.root / "team"
        init(team)
        (team / "app").write_text("ready\n")
        original = self.base
        ids = [f"AC{i}" for i in range(1, 8)]
        complete = ", ".join(ids)
        spec = self.feature / "spec.md"
        path = "Brief path: Accelerated\n" if focused else ""
        header = f"Status: approved\n{path}\n## Acceptance criteria\n"
        for code in (None, commit(team)):
            for criteria, scope, error in (
                    (ids, "AC1", "missing AC2"),
                    (ids, "AC99", "unknown AC99"),
                    (ids, complete + ", AC99", "unknown AC99"),
                    ([], "AC1", "unknown AC1"),
                    (ids, complete, None)):
                with self.subTest(companion=bool(code), criteria=criteria, scope=scope):
                    git(self.repo, "checkout", "-q", "--detach", original)
                    if code:
                        (self.repo / "docs").mkdir()
                        (self.repo / "docs/adopted-repo.md").write_text("- Code repo: ../team\n")
                    spec.write_text(header + "".join(f"- {cid}: Demo result.\n" for cid in criteria))
                    reviewed = commit(self.repo)
                    self.base = code or reviewed
                    companion = f", companion {reviewed}" if code else ""
                    self.record(scope="full review", companion=companion, summary=(
                        f"nothing to fix\n  - Scope: {scope} | Reason: initial review | Proof: demo | Blockers: none"))
                    if focused:
                        # The base must match the old criteria, even when the new spec differs.
                        spec.write_text(header + "- AC1: Revised result.\n- AC2: Demo result.\n")
                        commit(self.repo)
                        self.follow_up(self.base + companion, code=code)
                    if error:
                        self.assertIn(error, self.verify(False).stderr)
                    else:
                        self.verify(True)

    def test_full_review_matches_reviewed_spec(self):
        self.check_full_scope(focused=False)

    def test_focused_base_matches_reviewed_spec(self):
        self.check_full_scope(focused=True)

    def accelerate(self, extra=""):
        (self.feature / "spec.md").write_text("Status: approved\nBrief path: Accelerated\n\n"
                                              "## Acceptance criteria\n- AC1: Demo works.\n" + extra)
        self.base = commit(self.repo)

    def follow_up(self, previous, number=2, code=None, entry=None, linked_round=None, resolved=""):
        project = git(self.repo, "rev-parse", "HEAD")
        revision = f"{code}, companion {project}" if code else project
        lines = (f"- 2026-12-09, focused review, round {number}, at {revision}, clean: nothing to fix\n"
                 "  - Scope: AC1 | Reason: new proof | Proof: demo result | Blockers: none\n"
                 f"  - Previous: entry {entry or number-1}, round {linked_round or number-1}, at {previous}\n" + resolved)
        self.tasks.write_text(self.tasks.read_text().replace("## Later", lines + "## Later"))
        commit(self.repo)
        return revision

    def check_focused_chain(self, cases):
        team = self.root / "team"
        init(team)
        (team / "app").write_text("ready\n")
        spec = self.feature / "spec.md"
        self.accelerate()
        initial = self.base
        for code in (None, commit(team)):
            for links, error, legacy in cases:
                with self.subTest(companion=bool(code), links=links, legacy=legacy):
                    git(self.repo, "checkout", "-q", "--detach", initial)
                    if code:
                        (self.repo / "docs").mkdir()
                        (self.repo / "docs/adopted-repo.md").write_text("- Code repo: ../team\n")
                        commit(self.repo)
                    original = spec.read_text()
                    previous = None
                    reviews = list(links)
                    if error:
                        # A fresh full review must restore coverage after the refusal.
                        has_ac2 = links[-1][0]
                        reviews.append((has_ac2, "AC1, AC2" if has_ac2 else "AC1"))
                    for number, (has_ac2, scope) in enumerate(reviews, 1):
                        if number > len(links):
                            self.assertIn(error, self.verify(False).stderr)
                            previous = None
                        criteria = original + ("- AC2: Export works.\n" if has_ac2 else "")
                        if spec.read_text() != criteria:
                            spec.write_text(criteria)
                            if has_ac2 and "## T2:" not in self.tasks.read_text():
                                self.tasks.write_text(self.tasks.read_text().replace(
                                    "## Reviews", "## T2: Export\n- Done: yes\n\n## Reviews"))
                            commit(self.repo)
                        project = git(self.repo, "rev-parse", "HEAD")
                        revision = f"{code}, companion {project}" if code else project
                        kind = "focused review" if previous else "full review"
                        if legacy and number == 1:
                            kind = "all tasks"
                        line = (f"- 2026-12-09, {kind}, round {number}, at {revision}, "
                                "clean: nothing to fix\n")
                        if kind != "all tasks":
                            line += f"  - Scope: {scope} | Reason: demo | Proof: tests | Blockers: none\n"
                        if previous:
                            line += f"  - Previous: entry {number-1}, round {number-1}, at {previous}\n"
                        self.tasks.write_text(self.tasks.read_text().replace("## Later", line + "## Later"))
                        commit(self.repo)
                        previous = revision
                    self.verify(True)

    def test_focused_scope_matches_reviewed_spec(self):
        base = (False, "AC1")
        unknown = (False, "AC99")
        self.check_focused_chain([
            ([base, unknown], "unknown AC99", False),
            ([base, (False, "AC1, AC99")], "unknown AC99", False),
            ([base, unknown, base], "unknown AC99", True),
            ([base, base], None, True),
        ])

    def test_focused_chain_covers_new_criteria(self):
        base = (False, "AC1")
        missed = (True, "AC1")
        covered = (True, "AC2")
        self.check_focused_chain([
            ([base, missed], "missing AC2", False),
            ([base, missed, covered], "missing AC2", True),
            ([base, covered, base, missed], "missing AC2", False),
            ([base, covered, base, covered], None, False),
            ([base, covered, missed], None, True),
        ])

    def blocker_review(self, code, number, scope, previous=None, blocked=None, unmet=0, resolved=""):
        project = git(self.repo, "rev-parse", "HEAD")
        revision = f"{code}, companion {project}" if code else project
        kind = "focused review" if previous else "full review"
        summary = (f"{unmet} unmet, 1 important, 0 pre-existing, 0 diagram, 0 nit"
                   if blocked else "nothing to fix")
        entry = (f"- 2026-12-10, {kind}, round {number}, at {revision}, clean: {summary}\n"
                 f"  - Scope: {scope} | Reason: export check | Proof: result | Blockers: "
                 f"{'I1' if blocked else 'none'}\n")
        if previous:
            entry += f"  - Previous: entry {number-1}, round {number-1}, at {previous}\n"
        entry += resolved
        if blocked:
            entry += f"  - I1 [{blocked}]: Export unavailable\n"
        self.tasks.write_text(self.tasks.read_text().replace("## Later", entry + "## Later"))
        commit(self.repo)
        return revision

    def check_blocker_history(self, cases):
        team = self.root / "team"
        init(team)
        (team / "app").write_text("ready\n")
        self.accelerate("- AC2: Export works.\n")
        result = self.repo / "result"
        for code in (None, commit(team)):
            for blocked, unmet, action in cases:
                with self.subTest(companion=bool(code), blocked=blocked, unmet=unmet, action=action):
                    git(self.repo, "checkout", "-q", "--detach", self.base)
                    if code:
                        (self.repo / "docs").mkdir()
                        (self.repo / "docs/adopted-repo.md").write_text("- Code repo: ../team\n")
                    result.write_text("Export unavailable\n")
                    commit(self.repo)
                    first = self.blocker_review(code, 1, "AC1, AC2", blocked=blocked, unmet=unmet)
                    result.write_text("AC1 passed\n")
                    commit(self.repo)
                    carry = blocked if action == "carry" else None
                    second = self.blocker_review(code, 2, "AC1", first, carry)
                    if carry:
                        self.assertIn("resolve every blocker", self.verify(False).stderr)
                    if action in ("carry", "middle"):
                        result.write_text("AC2 export passed\n")
                        commit(self.repo)
                        self.blocker_review(code, 3, "AC2", second,
                                            resolved="  - Resolved I1 [AC2]: export passed\n" if carry else "")
                    if not carry:
                        self.assertIn("unresolved blocker", self.verify(False).stderr)
                        result.write_text("AC1 and AC2 passed\n")
                        commit(self.repo)
                        self.blocker_review(code, 4 if action == "middle" else 3, "AC1, AC2")
                    self.verify(True)

    def test_focused_review_cannot_inherit_blocked_criteria(self):
        self.check_blocker_history([
            ("AC2", 1, "drop"),
            ("AC1, AC2", 2, "drop"),
            ("AC2", 0, "drop"),
            ("none", 0, "drop"),
        ])

    def test_focused_chain_preserves_unresolved_blockers(self):
        self.check_blocker_history([
            ("AC2", 1, "middle"),
            ("AC2", 1, "carry"),
        ])

    def finding_histories(self, cases):
        team = self.root / "team"
        init(team)
        (team / "app").write_text("ready\n")
        self.accelerate("- AC2: Export works.\n- AC3: Read results.\n- AC5: Verify results.\n")
        for code in (None, commit(team)):
            for case in cases:
                git(self.repo, "checkout", "-q", "--detach", self.base)
                if code:
                    (self.repo / "docs").mkdir()
                    (self.repo / "docs/adopted-repo.md").write_text("- Code repo: ../team\n")
                    commit(self.repo)
                yield code, case

    def finding_entry(self, code, number, scope, previous=None, findings=(), accepted=(),
                      unmet=0, proof="export checks", position=1, resolved=(), blockers="none"):
        project = git(self.repo, "rev-parse", "HEAD")
        revision = f"{code}, companion {project}" if code else project
        kind = "focused review" if previous else "full review" if scope else "all tasks"
        summary = (f"{unmet} unmet, {len(findings)} important, 0 pre-existing, 0 diagram, 0 nit"
                   if findings else "nothing to fix")
        lines = [f"- 2026-12-14, {kind}, round {number}, at {revision}, clean: {summary}"]
        if scope:
            lines.append(f"  - Scope: {scope} | Reason: export | Proof: {proof} | Blockers: {blockers}")
        if previous:
            lines.append(f"  - Previous: entry {position}, round {number-1}, at {previous}")
        lines.extend(f"  - Resolved {item}" for item in resolved)
        for index, finding in enumerate(findings, 1):
            lines.append(f"  - I{index} {finding}")
        for index in accepted:
            lines.append(f"- Accepted {code or project} round {number} I{index}: limited release")
        self.tasks.write_text(self.tasks.read_text().replace("## Later", "\n".join(lines) + "\n## Later"))
        commit(self.repo)
        return revision

    def test_focused_review_requires_proof_per_finding(self):
        """AC3, AC5: scope and general proof cannot close individual findings."""
        full = "AC1, AC2, AC3, AC5"
        findings = ("[AC2]: Missing column", "[AC2]: Wrong time zone")
        column = "I1 [AC2]: export check found the column"
        zone = "I2 [AC2]: export check confirmed UTC"
        cases = {
            "missing": ((), "I1", "missing"),
            "only I1": ((column,), "I2", "missing"),
            "duplicate": ((column, zone, zone), "I2", "duplicate"),
            "unknown": ((column, zone, "I3 [AC2]: checked"), "I3", "unknown"),
            "changed": ((column, "I2 [AC1]: UTC passed"), "I2", "criteria"),
            "empty": ((column, "I2 [AC2]:   "), "I2", "proof"),
            "accepted and resolved": ((column, zone), None, None),
            "carried and resolved": ((column, zone), "I2", "conflict"),
            "decision": ((column,), None, None),
            "both": ((column, zone), None, None),
        }
        for code, case in self.finding_histories(cases):
            with self.subTest(companion=bool(code), case=case):
                resolved, key, reason = cases[case]
                accepted = (2,) if case in ("decision", "accepted and resolved") else ()
                first = self.finding_entry(code, 1, full, findings=findings, accepted=accepted)
                carry = case == "carried and resolved"
                self.finding_entry(code, 2, "AC2", first, findings[1:] if carry else (),
                                   (1,) if carry else (), proof="export check resolves I1",
                                   resolved=resolved)
                if key:
                    error = self.verify(False).stderr
                    for detail in ("entry 1", key, reason):
                        self.assertIn(detail, error)
                    self.finding_entry(code, 3, full)
                self.verify(True)

    def test_focused_chain_checks_each_resolution(self):
        """AC3, AC5: a later review cannot repair a missing resolution."""
        full = "AC1, AC2, AC3, AC5"
        findings = ("[AC2]: Missing column", "[AC2]: Overwrite on retry")
        column = "I1 [AC2]: export check found the column"
        retry = "I2 [AC2]: retry kept both files"
        cases = ("latest", "middle", "middle open", "carry", "both", "waiver", "legacy")
        for code, case in self.finding_histories(cases):
            with self.subTest(companion=bool(code), case=case):
                blockers = "none" if case in ("middle open", "legacy") else "I1, I2"
                first = self.finding_entry(code, 1, None if case == "legacy" else full,
                                           findings=findings, blockers=blockers,
                                           accepted=(2,) if case == "waiver" else ())
                carry = case == "carry"
                resolved = (column, retry) if case in ("both", "legacy") else (column,)
                second = self.finding_entry(code, 2, "AC2", first, findings[1:] if carry else (),
                                            proof="export check resolves I1", resolved=resolved,
                                            blockers="I1" if carry else "none")
                if carry:
                    self.assertIn("resolve every blocker", self.verify(False).stderr)
                    # The old I2 is now I1. Resolve it against entry 2.
                    self.finding_entry(code, 3, "AC2", second, position=2,
                                       resolved=("I1 [AC2]: retry kept both files",))
                if case.startswith("middle"):
                    self.finding_entry(code, 3, "AC2", second, position=2, proof="retry passed")
                if case in ("latest", "middle", "middle open"):
                    error = self.verify(False).stderr
                    for detail in ("entry 1", "I2", "missing"):
                        self.assertIn(detail, error)
                    self.finding_entry(code, 4 if case.startswith("middle") else 3, full)
                self.verify(True)

    def test_focused_review_preserves_important_findings(self):
        complete = "AC1, AC2, AC3, AC5"
        limit = "[AC2]: Export supports text only"
        other = "[AC2]: Export uses local time"
        cases = ("drop", "middle", "partial decision", "reused ID", "accepted", "carry", "resolve")
        for code, case in self.finding_histories(cases):
            with self.subTest(companion=bool(code), case=case):
                findings = (limit, other) if case == "partial decision" else (limit,)
                accepted = (1,) if case in ("partial decision", "accepted") else ()
                first = self.finding_entry(code, 1, complete, findings=findings, accepted=accepted)
                (self.repo / "result").write_text("AC1 passed\n")
                commit(self.repo)
                carry = (limit,) if case in ("carry", "resolve") else ()
                if case == "reused ID":
                    carry = (other,)
                decision = (1,) if case in ("carry", "reused ID") else ()
                second = self.finding_entry(code, 2, "AC1", first, carry, decision)
                if case in ("middle", "resolve"):
                    (self.repo / "result").write_text("AC2 export supports all formats\n")
                    commit(self.repo)
                    self.finding_entry(code, 3, "AC2", second, proof="result resolves I1", position=2,
                                       resolved=("I1 [AC2]: result shows all formats",) if case == "resolve" else ())
                if case in ("drop", "middle", "partial decision", "reused ID"):
                    error = self.verify(False).stderr
                    self.assertIn("important finding", error.lower())
                    self.assertIn("I2" if case == "partial decision" else "I1", error)
                    self.finding_entry(code, 4 if case == "middle" else 3, complete,
                                       findings=findings, accepted=tuple(range(1, len(findings) + 1)))
                self.verify(True)

    def test_focused_review_resolves_legacy_findings(self):
        complete = "AC1, AC2, AC3, AC5"
        for code, case in self.finding_histories(("resolved", "partial", "waiver", "ambiguous")):
            with self.subTest(companion=bool(code), case=case):
                findings = ("[AC3, AC5]: Missing both export checks",)
                if case == "ambiguous":
                    findings = ("[none]: Missing both export checks",)
                base = self.finding_entry(code, 4, None, findings=findings, unmet=2,
                                          accepted=(1,) if case == "waiver" else ())
                (self.repo / "result").write_text("AC3 and AC5 passed\n")
                commit(self.repo)
                scope = "AC3" if case == "partial" else "AC3, AC5"
                self.finding_entry(code, 5, scope, base, proof="result resolves round 4 I1",
                                   resolved=("I1 [AC3, AC5]: both export checks passed",))
                # An older entry with unmet criteria never supports a focused review.
                self.assertIn("require a full review", self.verify(False).stderr)
                self.finding_entry(code, 6, complete, proof="all export results")
                self.verify(True)

    def test_older_entry_with_unmet_criteria_requires_full_review(self):
        """AC5, AC7: no focused review builds on an older entry with unmet criteria."""
        complete = "AC1, AC2, AC3, AC5"
        export = "[AC2]: Export fails"
        notes = "[none]: Release notes missing"
        # (older findings, unmet, accepted, focused scope, resolutions, refused)
        cases = {
            "unmet with [none], accepted": ((export, notes), 1, (2,), "AC2",
                                            ("I1 [AC2]: export passed",), True),
            "unmet with [none], undecided": ((export, notes), 1, (), "AC2",
                                             ("I1 [AC2]: export passed", "I2 [none]: notes added"), True),
            "grouped unmet": (("[AC3, AC5]: Missing both export checks",), 2, (), "AC3, AC5",
                              ("I1 [AC3, AC5]: both export checks passed",), True),
            "no unmet": (("[AC2]: Export uses local time",), 0, (), "AC2",
                         ("I1 [AC2]: export uses UTC",), False),
            "nothing to fix": ((), 0, (), "AC2", (), False),
        }
        for code, case in self.finding_histories(cases):
            with self.subTest(companion=bool(code), case=case):
                findings, unmet, accepted, scope, resolved, refused = cases[case]
                base = self.finding_entry(code, 4, None, findings=findings, unmet=unmet, accepted=accepted)
                if not findings:
                    # A clean older entry can still be the reviewed candidate.
                    self.verify(True)
                (self.repo / "result").write_text("Export passed\n")
                commit(self.repo)
                self.finding_entry(code, 5, scope, base, proof="result resolves round 4",
                                   resolved=resolved)
                if refused:
                    error = self.verify(False).stderr
                    for detail in ("entry 1", "require a full review"):
                        self.assertIn(detail, error)
                    self.finding_entry(code, 6, complete, proof="all export results")
                self.verify(True)

    def test_focused_review_resolves_blocker_without_criteria(self):
        """AC5: reviewed proof resolves a blocker that affects no criterion."""
        full = "AC1, AC2, AC3, AC5"
        notes = "[none]: Release notes missing"
        export = "[AC2]: Export fails"
        fixed = "I1 [none]: release notes added"
        both = (notes, export)
        # (findings, blockers, unmet, accepted, resolutions, expected refusal)
        cases = {
            "resolved": ((notes,), "I1", 0, (), (fixed,), None),
            "with named blocker": (both, "I1, I2", 1, (), (fixed, "I2 [AC2]: export passed"), None),
            "dropped": ((notes,), "I1", 0, (), (), ("entry 1", "I1", "missing resolution")),
            "waived": ((notes,), "I1", 0, (1,), (fixed,), None),
            "criteria changed": ((notes,), "I1", 0, (), ("I1 [AC2]: release notes added",),
                                 ("entry 1", "I1", "criteria changed")),
            "no proof": ((notes,), "I1", 0, (), ("I1 [none]:   ",), ("entry 1", "I1", "missing proof")),
            "named blocker dropped": (both, "I1, I2", 1, (), (fixed,), ("entry 1", "I2", "missing resolution")),
            "unmet without criteria": ((notes,), "I1", 1, (), (fixed,), ("full review",)),
            "unmet beyond criteria": (both, "I1, I2", 2, (), (fixed, "I2 [AC2]: export passed"), ("full review",)),
            "unknown criterion": (("[AC9]: Import fails",), "I1", 1, (), ("I1 [AC9]: import passed",),
                                  ("full review",)),
        }
        for code, case in self.finding_histories(cases):
            with self.subTest(companion=bool(code), case=case):
                findings, blockers, unmet, accepted, resolved, refusal = cases[case]
                first = self.finding_entry(code, 1, full, findings=findings, blockers=blockers,
                                           unmet=unmet, accepted=accepted)
                (self.repo / "result").write_text("Release notes added\n")
                commit(self.repo)
                self.finding_entry(code, 2, "AC2", first, proof="release check resolves I1",
                                   resolved=resolved)
                if refusal:
                    error = self.verify(False).stderr
                    for detail in refusal:
                        self.assertIn(detail, error)
                    self.finding_entry(code, 3, full, proof="all release results")
                self.verify(True)

    OWNER_FULL = "AC1, AC2, AC3, AC5"
    OWNER_DATA = "[AC2]: Export loses rows"
    OWNER_PROOF = "[AC3]: Required read test evidence is missing."

    def test_owner_decision_on_a_blocker_allows_publication(self):
        data, proof = self.OWNER_DATA, self.OWNER_PROOF
        blocker = "resolve every blocker before publication"
        decision = "each important finding needs its recorded user decision"
        # (findings, blockers, unmet, accepted, expected refusal)
        cases = {
            "decided": ((data,), "I1", 0, (1,), None),
            "decided with an unmet criterion": ((data,), "I1", 1, (1,), None),
            "two decided": ((data, proof), "I1, I2", 2, (1, 2), None),
            "blocker and other finding decided": ((data, proof), "I1", 1, (1, 2), None),
            "not decided": ((data,), "I1", 1, (), blocker),
            "one of two decided": ((data, proof), "I1, I2", 0, (1,), blocker),
            "only the other finding decided": ((data, proof), "I1", 0, (2,), blocker),
            "blocker decided and other finding open": ((data, proof), "I1", 0, (1,), decision),
        }
        for code, case in self.finding_histories(cases):
            with self.subTest(companion=bool(code), case=case):
                findings, blockers, unmet, accepted, refusal = cases[case]
                self.finding_entry(code, 1, self.OWNER_FULL, findings=findings, blockers=blockers,
                                   unmet=unmet, accepted=accepted)
                before = self.tasks.read_text()
                if refusal:
                    self.assertIn(refusal, self.verify(False).stderr)
                else:
                    self.verify(True)
                self.assertEqual(self.tasks.read_text(), before)

    def test_damaged_rows_beside_a_decided_blocker_stop_publication(self):
        row = f"  - I1 {self.OWNER_DATA}"
        # (old text, new text, expected refusal)
        cases = {
            "malformed sibling": (row, row + "\n  - I2 AC3 Evidence is missing", "invalid finding details"),
            "repeated row": (row, row + "\n" + row, "invalid finding details"),
            "repeated ID with other text": (row, row + "\n  - I1 [AC3]: Other", "invalid finding details"),
            "row not counted": (row, row + "\n  - I2 " + self.OWNER_PROOF, "finding details must match"),
            "repeated blocker": ("Blockers: I1", "Blockers: I1, I1", "invalid blocker IDs"),
            "unknown blocker": ("Blockers: I1", "Blockers: I1, I2", "invalid blocker IDs"),
            "repeated decision": ("I1: limited release", "I1: limited release\n- Accepted", None),
        }
        for code, case in self.finding_histories(cases):
            with self.subTest(companion=bool(code), case=case):
                old, new, refusal = cases[case]
                self.finding_entry(code, 1, self.OWNER_FULL, findings=(self.OWNER_DATA,), blockers="I1",
                                   accepted=(1,))
                self.verify(True)
                text = self.tasks.read_text()
                if refusal is None:
                    line = next(x for x in text.splitlines() if x.startswith("- Accepted "))
                    old, new, refusal = line, line + "\n" + line, "recorded user decision"
                self.assertEqual(text.count(old), 1)
                self.tasks.write_text(text.replace(old, new))
                commit(self.repo)
                self.assertIn(refusal, self.verify(False).stderr)

    def test_restricted_project_needs_an_authenticated_decision_on_a_blocker(self):
        self.trusted_source()
        for code, _ in self.finding_histories([None]):
            with self.subTest(companion=bool(code)):
                self.finding_entry(code, 1, self.OWNER_FULL, findings=(self.OWNER_DATA,), blockers="I1",
                                   unmet=1, accepted=(1,))
                events = [self.report_event()]
                unsigned = self.authenticated(events)
                self.assertNotEqual(unsigned.returncode, 0)
                self.assertIn("entry 1: verify the user decision for I1", unsigned.stderr)
                events[0]["decisions"] = {"I1": {"user": "owner", "reason": "other reason"}}
                self.assertIn("verify the user decision for I1", self.authenticated(events).stderr)
                events[0]["decisions"] = {"I1": {"user": "owner", "reason": "limited release"}}
                run = self.authenticated(events)
                self.assertEqual(run.returncode, 0, run.stderr)

    def test_open_findings_stay_counted_until_a_review_resolves_them(self):
        data, proof = self.OWNER_DATA, self.OWNER_PROOF
        rows, read = "I1 [AC2]: all rows exported", "I2 [AC3]: read test passed"
        both = dict(findings=(data, proof), blockers="I1", unmet=1, accepted=(1, 2))
        # (later reviews, open findings). A full review has no link to the entry before it.
        cases = {
            "no later review": ((), 2),
            "focused review omits both": ((dict(scope="AC2"),), 2),
            "focused review resolves the blocker": ((dict(scope="AC2", resolved=(rows,)),), 1),
            "focused review resolves both": ((dict(scope="AC2, AC3", resolved=(rows, read)),), 0),
            "focused review repeats both": ((dict(scope="AC2", **both),), 2),
            "full review omits both": ((dict(scope=self.OWNER_FULL, full=True),), 2),
            "full review repeats both": ((dict(scope=self.OWNER_FULL, full=True, **both),), 2),
            "full review repeats both, then resolved": (
                (dict(scope=self.OWNER_FULL, full=True, **both), dict(scope="AC2, AC3", resolved=(rows, read))), 0),
            "full review adds one": ((dict(scope=self.OWNER_FULL, full=True, accepted=(1,),
                                           findings=("[AC5]: Export is slow",)),), 3),
        }
        for code, case in self.finding_histories(cases):
            with self.subTest(companion=bool(code), case=case):
                later, count = cases[case]
                previous = self.finding_entry(code, 1, self.OWNER_FULL, **both)
                for number, review in enumerate(later, 2):
                    options = {k: v for k, v in review.items() if k not in ("scope", "full")}
                    (self.repo / "result").write_text(f"Export passed {number}\n")
                    commit(self.repo)
                    previous = self.finding_entry(code, number, review["scope"],
                                                  None if review.get("full") else previous,
                                                  position=number - 1, **options)
                self.verify(True)
                self.assertEqual(verifier.open_findings(self.tasks.read_text()), count)

    def test_a_false_resolution_cannot_close_a_decided_finding(self):
        # (scope, resolution, expected refusal)
        cases = {
            "other criteria": ("AC2, AC3", "I1 [AC3]: all rows exported", "resolution criteria changed"),
            "criterion not in scope": ("AC3", "I1 [AC2]: all rows exported", "missing AC2"),
        }
        for code, case in self.finding_histories(cases):
            with self.subTest(companion=bool(code), case=case):
                scope, resolution, refusal = cases[case]
                first = self.finding_entry(code, 1, self.OWNER_FULL, findings=(self.OWNER_DATA,), blockers="I1",
                                           accepted=(1,))
                self.finding_entry(code, 2, scope, first, resolved=(resolution,))
                self.assertIn(refusal, self.verify(False).stderr)

    def test_focused_chain_preserves_blocker_without_criteria(self):
        """AC3, AC5: every focused link keeps a blocker that affects no criterion."""
        full = "AC1, AC2, AC3, AC5"
        notes = "[none]: Release notes missing"
        export = "[AC2]: Export fails"
        fixed = "I1 [none]: release notes added"
        # (first findings, first blockers, unmet, second resolutions, second carry,
        #  second blockers, third resolutions, expected refusal)
        cases = {
            "carry then resolve": ((notes,), "I1", 0, (), (notes,), "I1", (fixed,), None),
            "resolve in middle": ((notes,), "I1", 0, (fixed,), (), "none", (), None),
            "with named blocker": ((notes, export), "I1, I2", 1, ("I2 [AC2]: export passed",),
                                   (notes,), "I1", (fixed,), None),
            "dropped in middle": ((notes,), "I1", 0, (), (), "none", (), ("entry 1", "I1", "missing resolution")),
            "blocker removed": ((notes,), "I1", 0, (), (notes,), "none", (fixed,),
                                ("entry 1", "I1", "changed blocker")),
            "criteria changed": ((notes,), "I1", 0, (), ("[AC2]: Release notes missing",), "I1",
                                 ("I1 [AC2]: release notes added",), ("entry 1", "I1", "missing resolution")),
            "named blocker dropped": ((notes, export), "I1, I2", 1, (), (notes,), "I1", (fixed,),
                                      ("entry 1", "I2", "missing resolution")),
        }
        for code, case in self.finding_histories(cases):
            with self.subTest(companion=bool(code), case=case):
                findings, blockers, unmet, middle, carry, carried, last, refusal = cases[case]
                first = self.finding_entry(code, 1, full, findings=findings, blockers=blockers, unmet=unmet)
                (self.repo / "result").write_text("AC2 export passed\n")
                commit(self.repo)
                second = self.finding_entry(code, 2, "AC2", first, carry, proof="export check",
                                            resolved=middle, blockers=carried)
                if carried != "none":
                    # A carried blocker prevents publication until a later link resolves it.
                    self.assertIn("resolve every blocker", self.verify(False).stderr)
                (self.repo / "result").write_text("Release notes added\n")
                commit(self.repo)
                self.finding_entry(code, 3, "AC2", second, proof="release check resolves I1",
                                   position=2, resolved=last)
                if refusal:
                    # A later focused review cannot repair the gap. A full review can.
                    error = self.verify(False).stderr
                    for detail in refusal:
                        self.assertIn(detail, error)
                    self.finding_entry(code, 4, full, proof="all release results")
                self.verify(True)

    def check_saved_evidence(self, code=None, companion=""):
        self.record(companion=companion, summary=(
            "0 unmet, 1 important, 0 pre-existing, 0 diagram, 0 nit\n"
            "  - I1 [AC1]: Limited support"))
        evidence = f"- Evidence T2: Demo passed at {self.base}"
        decision = f"- Accepted {self.base} round 1 I1: user accepts limited support"
        self.tasks.write_text(self.tasks.read_text().replace("## Later", evidence + "\n## Later"))
        commit(self.repo)
        self.assertIn("each important finding", self.verify(False).stderr)
        self.tasks.write_text(self.tasks.read_text().replace("## Later", decision + "\n## Later"))
        commit(self.repo)
        self.follow_up(self.base + companion, code=code)
        self.verify(True)
        self.tasks.write_text(self.tasks.read_text().replace("Demo passed", "Different result"))
        commit(self.repo)
        self.assertIn("review evidence changed", self.verify(False).stderr)

    def test_saved_evidence_between_final_reviews(self):
        self.accelerate()
        self.check_saved_evidence()

    def test_saved_evidence_between_companion_final_reviews(self):
        team = self.root / "team"
        init(team)
        (team / "app").write_text("ready\n")
        code = commit(team)
        (self.repo / "docs").mkdir()
        (self.repo / "docs/adopted-repo.md").write_text("- Code repo: ../team\n")
        self.accelerate()
        companion = ", companion " + self.base
        self.base = code
        self.check_saved_evidence(code, companion)

    def check_resolved_grouped_finding(self, code=None):
        self.accelerate("- AC2: Demo checks pass.\n")
        revision = f"{code}, companion {self.base}" if code else self.base
        prior = (f"- 2026-12-08, full review, round 1, at {revision}, clean: "
                 "2 unmet, 1 important, 0 pre-existing, 0 diagram, 0 nit\n"
                 "  - Scope: AC1, AC2 | Reason: initial review | Proof: demo checks | Blockers: I1\n"
                 "  - I1 [AC1, AC2]: Both required checks lack proof\n")
        self.tasks.write_text(self.tasks.read_text().replace("## Later", prior + "## Later"))
        commit(self.repo)
        self.assertIn("unmet criterion", self.verify(False).stderr)
        (self.repo / "result").write_text("AC1 and AC2 demo checks passed\n")
        commit(self.repo)
        successor = git(self.repo, "rev-parse", "HEAD")
        reviewed = f"{code}, companion {successor}" if code else successor
        follow_up = (f"- 2026-12-09, focused review, round 2, at {reviewed}, clean: nothing to fix\n"
                     "  - Scope: AC1, AC2 | Reason: resolved I1 | Proof: result | Blockers: none\n"
                     f"  - Previous: entry 1, round 1, at {revision}\n"
                     "  - Resolved I1 [AC1, AC2]: both demo checks passed\n")
        self.tasks.write_text(self.tasks.read_text().replace("## Later", follow_up + "## Later"))
        commit(self.repo)
        self.verify(True)

    def test_resolved_grouped_finding_covers_two_unmet_criteria(self):
        self.check_resolved_grouped_finding()

    def test_resolved_grouped_finding_in_companion(self):
        team = self.root / "team"
        init(team)
        (team / "app").write_text("ready\n")
        code = commit(team)
        (self.repo / "docs").mkdir()
        (self.repo / "docs/adopted-repo.md").write_text("- Code repo: ../team\n")
        self.check_resolved_grouped_finding(code)

    def test_standard_path_requires_full_review(self):
        (self.feature / "spec.md").write_text("Status: approved\n## Example\nBrief path: Accelerated\n")
        self.base = commit(self.repo)
        self.scoped_review()
        self.follow_up(self.base)
        self.assertIn("Accelerated", self.verify(False).stderr)

    def test_verifiable_older_base_supports_follow_up(self):
        self.accelerate()
        self.record()
        self.base = git(self.repo, "rev-parse", "HEAD")
        self.record()
        self.follow_up(self.base, entry=2)
        self.verify(True)

    def test_linked_reviews_cover_candidate(self):
        self.accelerate()
        self.scoped_review(blockers="I1", finding="Missing demo result")
        (self.repo / "result").write_text("passed\n")
        commit(self.repo)
        second = self.follow_up(self.base, resolved="  - Resolved I1 [AC1]: demo result passed\n")
        (self.repo / "app").write_text("fixed\n")
        commit(self.repo)
        self.follow_up(second, number=3)
        self.verify(True)
        (self.repo / "app").write_text("unreviewed\n")
        commit(self.repo)
        self.assertIn("changed since review: app", self.verify(False).stderr)

    def test_focused_review_needs_full_base(self):
        self.accelerate()
        self.follow_up(self.base)
        self.assertIn("full base", self.verify(False).stderr)

    def test_focused_review_cannot_skip_round(self):
        self.accelerate()
        self.scoped_review()
        self.follow_up(self.base, number=3, entry=1, linked_round=1)
        self.assertIn("round gap", self.verify(False).stderr)

    def test_wrong_entry_blocks_until_fresh_full_review(self):
        self.accelerate()
        self.scoped_review()
        self.follow_up(self.base, entry=2)
        self.assertIn("previous entry", self.verify(False).stderr)
        revision = git(self.repo, "rev-parse", "HEAD")
        full = (f"- 2026-12-10, full review, round 3, at {revision}, clean: nothing to fix\n"
                "  - Scope: AC1 | Reason: new base | Proof: demo test | Blockers: none\n")
        self.tasks.write_text(self.tasks.read_text().replace("## Later", full + "## Later"))
        commit(self.repo)
        self.verify(True)

    def test_missing_prior_scope_blocks_reuse(self):
        self.accelerate()
        self.scoped_review(detail="")
        self.follow_up(self.base)
        self.assertIn("scope", self.verify(False).stderr)

    def test_review_transitions_across_boundaries(self):
        """AC5: restoring a report must not conceal an earlier rewrite."""
        full = "AC1, AC2, AC3, AC5"
        cases = [(linked, change) for linked in (True, False)
                 for change in ("truncate", "replace", "reorder", "delete")]
        for code, (linked, change) in self.finding_histories(cases):
            with self.subTest(team=bool(code), linked=linked, change=change):
                before = self.tasks.read_text()
                first = self.finding_entry(code, 1, full)
                saved = self.tasks.read_text()
                header, scope = saved.split("## Reviews\n")[1].strip().split("\n## Later")[0].splitlines()
                changes = {
                    "truncate": saved.replace(scope, ""),
                    "replace": saved.replace("export checks", "other proof"),
                    "reorder": saved.replace(header + "\n" + scope, scope + "\n" + header),
                    "delete": before,
                }
                self.tasks.write_text(changes[change])
                bad = commit(self.repo)
                self.tasks.write_text(saved)
                commit(self.repo)
                if linked:
                    self.finding_entry(code, 2, "AC1", first)
                self.assertIn(bad, self.verify(False).stderr)

    def test_review_progress_on_merge_parents(self):
        """AC5, AC7: compare the merge to both parents, not parallel siblings."""
        full = "AC1, AC2, AC3, AC5"
        cases = [(linked, drop) for linked in (True, False) for drop in (True, False)]
        for code, (linked, drop) in self.finding_histories(cases):
            with self.subTest(team=bool(code), linked=linked, drop=drop):
                base = git(self.repo, "rev-parse", "HEAD")
                first = self.finding_entry(code, 1, full)
                report = git(self.repo, "rev-parse", "HEAD")
                saved = self.tasks.read_bytes()
                git(self.repo, "checkout", "-q", "--detach", base)
                pointer = self.repo / "CLAUDE.md"
                pointer.write_text(pointer.read_text().replace("/anchor review", "/anchor pr"))
                commit(self.repo)
                strategy = ("-s", "ours") if drop else ()
                git(self.repo, "-c", "commit.gpgsign=false", "merge", "-q", *strategy, report, "-m", "join")
                merge = git(self.repo, "rev-parse", "HEAD")
                if drop:
                    self.tasks.write_bytes(saved)
                    commit(self.repo)
                if linked:
                    self.finding_entry(code, 2, "AC1", first)
                if drop:
                    self.assertIn(merge, self.verify(False).stderr)
                    self.finding_entry(code, 3 if linked else 2, full)
                self.verify(True)

    def test_removed_report_between_reviews_requires_new_base(self):
        """AC5, AC7: a restored report cannot hide a gap in its history."""
        self.trusted_source()
        full = "AC1, AC2, AC3, AC5"
        for code, _ in self.finding_histories((None,)):
            with self.subTest(team=bool(code)):
                before = self.tasks.read_bytes()
                first = self.finding_entry(code, 1, full)
                event = self.report_event()
                saved = self.tasks.read_bytes()
                self.tasks.write_bytes(before)
                deletion = commit(self.repo)
                self.tasks.write_bytes(saved)
                commit(self.repo)
                self.finding_entry(code, 2, "AC1", first)
                refused = self.authenticated([event, self.report_event(2)])
                self.assertNotEqual(refused.returncode, 0)
                self.assertIn(str(self.repo), refused.stderr)
                self.assertIn(deletion, refused.stderr)
                self.assertIn("review evidence changed", refused.stderr)
                self.finding_entry(code, 3, full)
                fresh = self.authenticated([self.report_event(3)])
                self.assertEqual(fresh.returncode, 0, fresh.stderr)

    def test_rewritten_proof_between_rounds_blocks_reuse(self):
        self.accelerate()
        self.scoped_review()
        self.tasks.write_text(self.tasks.read_text().replace("Proof: demo test", "Proof: different test"))
        commit(self.repo)
        self.follow_up(self.base)
        self.assertIn("review evidence changed", self.verify(False).stderr)

    def test_protected_walkthrough_requires_approved_steps(self):
        (self.repo / "SPEC.md").write_text("Status: approved\n")
        (self.repo / ".claude").mkdir()
        (self.repo / ".claude/settings.json").write_text(json.dumps({"permissions":{"ask":["Edit(tests/**)"]}}))
        (self.repo / "CLAUDE.md").write_text("- Test paths: tests/**\n")
        (self.feature / "spec.md").write_text("Status: approved\nApproval: user\n## Acceptance criteria\n- AC1: Stop\n")
        self.tasks.write_text("Status: approved\n## T1: Stop\n- Criteria: AC1\n- Done: no\n")
        git(self.repo, "add", ".")
        git(self.repo, "commit", "-qm", "Scope\n\nApproval: user")
        base = git(self.repo, "rev-parse", "HEAD")
        git(self.repo, "update-ref", "refs/anchor/base", base)
        for ref, after, expected in (("missing.md T1", "", 1), ("missing.md T1", "stopped", 1),
                                     ("plan.md T1", "", 1), ("plan.md T1", "stopped", 0)):
            git(self.repo, "reset", "--hard", base)
            (self.feature / "plan.md").write_text("Status: approved\nApproval: user\n### T1: Stop\n"
                                                 "Walkthrough steps\n1. Ask to edit.\n2. Check for a stop.\n")
            name = "walkthrough " + ref
            git(self.repo, "commit", "-qam", "Steps\n\nApproval: user\nRed 001 T1: Criterion: AC1 | Test: " +
                name + " | Command: session | Revision: tree | Expected: no stop | Observed: no stop")
            self.tasks.write_text(self.tasks.read_text().replace("Done: no", "Done: yes"))
            git(self.repo, "commit", "-qam", "Apply\n\nGreen 001 T1: Test: " + name +
                " | Command: session | Result: pass" + (" | Observed: " + after if after else ""))
            plan = {"001 T1":dict(test=name, command="session", also=[])}
            result = subprocess.run([SCRIPT.with_name("check-starter.sh"), "--protected-evidence", base, "."],
                                    text=True, capture_output=True, cwd=self.repo,
                                    env=dict(os.environ, ANCHOR_CHECK_PLAN=json.dumps(plan)))
            self.assertEqual(result.returncode, expected, result.stdout + result.stderr)
            self.assertIn("incomplete walkthrough" if expected else "Workflow evidence verified", result.stdout)

    def test_structural_result_cannot_authorize_delivery(self):
        session = self.root.resolve() / "session"  # macOS names the temp folder through a link
        project = session / "copies/run/candidate/tree"
        project.parent.mkdir(parents=True)
        init(project)
        (project / ".claude").mkdir()
        (project / ".claude/settings.json").write_text(json.dumps({"permissions": {"ask": ["Edit(tests/**)"]}}))
        (project / "CLAUDE.md").write_text("- Test paths: tests/**\n")
        spec = project / "SPEC.md"
        spec.write_text("Status: draft\n")
        base = commit(project)
        git(project, "update-ref", "refs/anchor/base", base)
        (session / "request").write_text(json.dumps(dict(roots=[str(project)] * 2)))
        (session / "base").write_text(base)
        source = SCRIPT.with_name("check-starter.sh").read_text()
        binding = dict(protocol=2, base=base, pin=base, digest=hashlib.sha256(source.encode()).hexdigest())
        calls = []

        def container(runtime, tree, directory, checks, **kwargs):
            if kwargs.get("capture"):
                return subprocess.check_output(checks[0], cwd=project)
            calls.append(checks)

        def run(operation, tip):
            q = dict(run_id="1"*32, operation=operation, project=str(project), code=str(project),
                     code_commit=tip, project_commit=tip, validator=source, evidence=binding)
            return worker.suite(q, session, {})

        with patch.object(worker, "run_container", container), patch.dict(os.environ), \
                patch.object(Path, "cwd", return_value=project.parents[1]), \
                patch.object(verifier, "GIT", "git"), patch.object(verifier, "git",
                    side_effect=lambda repo, *args: subprocess.check_output(["git", "-C", repo, *args])):
            for operation in ("review", "merge", "verify"):
                with self.assertRaisesRegex(ValueError, "project approval"):
                    run(operation, base)
            self.assertEqual(calls, [])
            spec.write_text("Status: approved\n")
            approved = commit(project)
            self.assertEqual(run("review", approved)["receipt"], binding)
            self.assertEqual(calls, [[["./scripts/run-checks.sh"]]])
            (project / "later").write_text("behavior")
            with self.assertRaisesRegex(ValueError, "uncovered"):
                run("verify", commit(project))
            self.assertEqual(len(calls), 1)

    def test_stub_requires_the_approved_change(self):
        (self.repo / "stub.py").write_text("raise NotImplementedError")
        revision = commit(self.repo)
        stub = dict(task="001 T1", revision=revision, paths=["stub.py"])
        entry = dict(test="count", command="test", also=[], stub=stub)
        data = dict(roots=[str(self.repo)] * 2, tasks={"001 T1": entry})
        for change in (dict(paths=["other.py"]), dict(paths=[]), dict(revision="HEAD"),
                       dict(paths=["stub.py", "extra.py"])):
            entry["stub"] = dict(stub, **change)
            with patch.dict(os.environ, ANCHOR_REQUIRED_CHECKS=json.dumps(data)):
                with self.assertRaisesRegex(ValueError, "stub"):
                    verifier.required_checks(self.repo, self.repo)
        entry["stub"] = stub
        with patch.dict(os.environ, ANCHOR_REQUIRED_CHECKS=json.dumps(data)):
            self.assertEqual(verifier.required_checks(self.repo, self.repo), data["tasks"])

    def test_recovery_requires_matching_observations(self):
        (self.repo / "feature").write_text("implemented")
        tip = commit(self.repo)
        before = dict(test="count", command="check", revision=self.base, status=1, count=1, failure="missing")
        after = dict(test="count", command="check", revision=tip, status=0, count=1)
        decision = dict(task="001 T1", revision=tip, accepted=True, reason="shared")
        proof = dict(before=before, after=after, expected="missing", decision=decision)
        entry = dict(test="count", command="check")
        data = dict(roots=[str(self.repo)]*2, tasks={"001 T1":entry})
        for bad in (dict(before=dict(before, status=0)), dict(before=dict(before, count=0)),
                    dict(before=dict(before, failure="unrelated error")), dict(after=dict(after, test="other")),
                    dict(after=dict(after, revision=self.base)), dict(decision=dict(decision, task="001 T2")),
                    dict(decision=dict(decision, accepted=1)), dict(decision=dict(decision, reason=" "))):
            entry["recovery"] = dict(proof, **bad)
            with patch.dict(os.environ, ANCHOR_REQUIRED_CHECKS=json.dumps(data)):
                with self.assertRaisesRegex(ValueError, "recovery"):
                    v.required_checks(self.repo, self.repo)
        entry["recovery"] = proof
        with patch.dict(os.environ, ANCHOR_REQUIRED_CHECKS=json.dumps(data)):
            self.assertEqual(v.required_checks(self.repo, self.repo), data["tasks"])

    def test_companion_batch_verifies_the_completed_pair(self):
        team = self.root / "team"
        init(team)
        (team / "app").write_text("unchanged")
        base = commit(team)
        git(team, "update-ref", "refs/anchor/base", base)
        (self.repo / "docs").mkdir()
        (self.repo / "docs/adopted-repo.md").write_text("- Code repo: ../team\n")
        (self.repo / ".claude").mkdir()
        (self.repo / ".claude/settings.json").write_text(json.dumps({"permissions":{"ask":["Edit(tests/**)"]}}))
        (self.repo / "CLAUDE.md").write_text("- Test paths: tests/**\n@docs/adopted-repo.md\n")
        (self.feature / "spec.md").write_text("Status: approved\nApproval: user\n## Acceptance criteria\n- AC1: Verify\n")
        self.tasks.write_text("Status: approved\n## T1: Check\n- Criteria: AC1\n- Done: no\n")
        git(self.repo, "add", ".")
        git(self.repo, "commit", "-qm", "Approve\n\nApproval: user")
        workflow = git(self.repo, "rev-parse", "HEAD")
        self.tasks.write_text(self.tasks.read_text().replace("Done: no", "Done: yes"))
        check = dict(command="verify", revision=base, count=1, status=0)
        fields = dict(Command="verify", Revision=base, Result="pass")
        proof = dict(kind="verification", task="T1", revision=base, evidence=fields, checks=[check])
        data = dict(revision=base, checks=[check], tasks=dict(T1=dict(commits=[], proof=proof)))
        git(self.repo, "commit", "-qam", "Record integrated task progress\n\n" + json.dumps(data))
        holder = git(self.repo, "rev-parse", "HEAD")
        paths = [dict(workflow=workflow,code=base,paths=["tests/**"])]
        for completion, expected in ((holder, 0), (workflow, 1)):
            entry = dict(verification=dict(check, workflow=completion, code=base, task="001 T1"))
            env = dict(os.environ, ANCHOR_PATH_HISTORY=json.dumps(paths), ANCHOR_CHECK_PLAN=json.dumps({"001 T1":entry}))
            result = subprocess.run([SCRIPT.with_name("check-starter.sh"), "--protected-evidence", base, "../team"],
                                    cwd=self.repo, env=env, text=True, capture_output=True)
            self.assertEqual(result.returncode, expected, result.stdout + result.stderr)
            self.assertNotIn("COVERED ", result.stdout)
            self.assertIn("Workflow evidence verified" if not expected else "at completion", result.stdout)

    def test_verify_completion_uses_registered_heads(self):
        team, base, workflow = self.companion_base()
        (team / "app").write_text("later")
        tip = commit(team)
        valid = dict(task="001 T1", command="check", workflow=workflow, code=base,
                     revision=base, count=1, status=0)
        entry = {}
        data = dict(roots=[str(self.repo),str(team)], tasks={"001 T1":entry})
        for invalid in (dict(code=tip), dict(workflow=tip), dict(task="001 T2"), dict(status=1),
                        dict(command=""), dict(revision="HEAD"), dict(count=0)):
            entry["verification"] = dict(valid, **invalid)
            with patch.dict(os.environ, ANCHOR_REQUIRED_CHECKS=json.dumps(data)):
                with self.assertRaisesRegex(ValueError, "verification"):
                    v.required_checks(self.repo, team)
        entry["verification"] = valid
        with patch.dict(os.environ, ANCHOR_REQUIRED_CHECKS=json.dumps(data)):
            self.assertEqual(v.required_checks(self.repo, team), data["tasks"])

    def test_setup_approval_precedes_both_runs(self):
        team, base, approval = self.companion_base()
        (team / "input").write_text("sample")
        prior = commit(team)
        (team / "check").write_text("ready")
        tip = commit(team)
        before = dict(command="format", observation="before", revision=prior, status=0, count=1)
        after = dict(before, observation="after", revision=tip)
        item = dict(approval=approval, command="format", before=before, after=after)
        data = dict(roots=[str(self.repo), str(team)], tasks={"001 T1":dict(setup=item)})
        boundary = dict(task="001 T1", workflow=approval, code=base, command="format")
        other = git(team, "commit-tree", "HEAD^{tree}", "-m", "Other history")
        for wrong in (None, dict(code=tip), dict(code=other), dict(workflow=tip),
                      dict(command="other"), dict(task="001 T2")):
            if wrong:
                item["boundary"] = dict(boundary, **wrong)
            with patch.dict(os.environ, ANCHOR_REQUIRED_CHECKS=json.dumps(data)):
                with self.assertRaisesRegex(ValueError, "setup"):
                    v.required_checks(self.repo, team)
        for revision in (base, prior):
            item["boundary"] = dict(boundary, code=revision)
            with patch.dict(os.environ, ANCHOR_REQUIRED_CHECKS=json.dumps(data)):
                self.assertEqual(v.required_checks(self.repo, team), data["tasks"])
        data["roots"].reverse()
        with patch.dict(os.environ, ANCHOR_REQUIRED_CHECKS=json.dumps(data)):
            with self.assertRaisesRegex(ValueError, "registration"):
                v.required_checks(self.repo, team)

    def test_setup_check_matches_approval(self):
        (self.repo / "formatter").write_text("check")
        tip = commit(self.repo)
        before = dict(revision=self.base, command="format", count=1, status=0, observation="accepts bad code")
        after = dict(before, revision=tip, observation="rejects bad code")
        valid = dict(approval=self.base, command="format", before=before, after=after)
        entry = {}
        data = dict(roots=[str(self.repo)]*2, tasks={"001 T1":entry})
        for invalid in (dict(before=None), dict(command="other"), dict(approval=tip),
                        dict(after=dict(after, status=1)), dict(after=dict(after, revision=self.base))):
            entry["setup"] = dict(valid, **invalid)
            with patch.dict(os.environ, ANCHOR_REQUIRED_CHECKS=json.dumps(data)):
                with self.assertRaisesRegex(ValueError, "setup"):
                    v.required_checks(self.repo, self.repo)
        entry["setup"] = valid
        with patch.dict(os.environ, ANCHOR_REQUIRED_CHECKS=json.dumps(data)):
            self.assertEqual(v.required_checks(self.repo, self.repo), data["tasks"])

    def test_stale_tests_only_proof_cannot_pass(self):
        (self.repo / "test").write_text("test_count")
        tip = commit(self.repo)
        primary = dict(test="test_count", command="check", revision=tip, count=1, status=0)
        entry = dict(test="test_count", command="check", primary=primary, also=[])
        data = dict(roots=[str(self.repo)]*2, tasks={"001 T1":entry})
        valid = dict(primary, status=1, expected="off by one", failure="off by one")
        for bad in (dict(revision=self.base), dict(test="other"), dict(status=0), dict(failure="syntax error")):
            entry["defect"] = dict(valid, **bad)
            with patch.dict(os.environ, ANCHOR_REQUIRED_CHECKS=json.dumps(data)):
                with self.assertRaisesRegex(ValueError, "defect"):
                    v.required_checks(self.repo, self.repo)
        entry["defect"] = valid
        with patch.dict(os.environ, ANCHOR_REQUIRED_CHECKS=json.dumps(data)):
            self.assertEqual(v.required_checks(self.repo, self.repo), data["tasks"])

    def test_invalid_red_cannot_authorize_delivery(self):
        red = dict(test="count", command="check", expected="count missing", failure="count missing",
                   revision=self.base, status=1, count=1)
        entry = dict(test="count", command="check", also=[])
        data = dict(roots=[str(self.repo)]*2, tasks={"001 T1":entry})
        for bad in (dict(status=0), dict(status=True), dict(test="other"), dict(count=0),
                    dict(failure="broken environment"), dict(revision="HEAD"), dict(command="other")):
            entry["red"] = dict(red, **bad)
            with patch.dict(os.environ, ANCHOR_REQUIRED_CHECKS=json.dumps(data)):
                with self.assertRaisesRegex(ValueError, "failure"):
                    v.required_checks(self.repo, self.repo)
        entry["red"] = red
        with patch.dict(os.environ, ANCHOR_REQUIRED_CHECKS=json.dumps(data)):
            self.assertEqual(v.required_checks(self.repo, self.repo), data["tasks"])

    def test_primary_result_matches_the_named_test(self):
        result = dict(test="count", command="test", revision=self.base, status=0, count=1)
        entry = dict(test="count", command="test", also=[])
        plan = dict(roots=[str(self.repo)]*2, tasks={"001 T1":entry})
        for bad in (dict(test="other"), dict(status=False), dict(count=0), dict(command="lint"),
                    dict(revision="HEAD"), dict(count=True)):
            entry["primary"] = dict(result, **bad)
            with patch.dict(os.environ, ANCHOR_REQUIRED_CHECKS=json.dumps(plan)):
                with self.assertRaisesRegex(ValueError, "primary"):
                    v.required_checks(self.repo, self.repo)
        entry["primary"] = result
        with patch.dict(os.environ, ANCHOR_REQUIRED_CHECKS=json.dumps(plan)):
            self.assertEqual(v.required_checks(self.repo, self.repo), plan["tasks"])

    def test_required_results_match_the_implementation(self):
        revision = git(self.repo, "rev-parse", "HEAD")
        result = dict(command="lint", revision=revision, count=1, status=0)
        entry = dict(test="count", command="test", also=["lint"], results=[result])
        data = dict(roots=[str(self.repo)] * 2, tasks={"001 T1": entry})
        for bad in (dict(status=False), dict(count=0), dict(revision="HEAD"), dict(command="other")):
            entry["results"] = [dict(result, **bad)]
            with patch.dict(os.environ, ANCHOR_REQUIRED_CHECKS=json.dumps(data)):
                with self.assertRaisesRegex(ValueError, "required"):
                    verifier.required_checks(self.repo, self.repo)
        entry["results"] = [result]
        with patch.dict(os.environ, ANCHOR_REQUIRED_CHECKS=json.dumps(data)):
            self.assertEqual(verifier.required_checks(self.repo, self.repo), data["tasks"])

    def test_focused_candidate_runs_required_checks(self):
        self.check.write_text("#!/bin/sh\nexit 1\n")
        self.accelerate()
        self.scoped_review()
        self.follow_up(self.base)
        self.assertIn("run-checks.sh", self.verify(False).stderr)

    def companion_base(self):
        team = self.root / "team"
        init(team)
        (team / "app").write_text("ready\n")
        code = commit(team)
        (self.repo / "docs").mkdir()
        (self.repo / "docs/adopted-repo.md").write_text("- Code repo: ../team\n")
        self.accelerate()
        companion = self.base
        self.base = code
        self.record(companion=", companion " + companion)
        (self.repo / "result").write_text("passed\n")
        commit(self.repo)
        return team, code, companion

    def test_same_code_with_new_companion_proof(self):
        team, code, companion = self.companion_base()
        self.follow_up(f"{code}, companion {companion}", code=code)
        self.assertIn(code, self.verify(True).stdout)
        (team / "app").write_text("unreviewed\n")
        commit(team)
        self.assertIn("changed since review: app", self.verify(False).stderr)

    def test_companion_change_after_focused_review_blocks(self):
        _, code, companion = self.companion_base()
        self.follow_up(f"{code}, companion {companion}", code=code)
        (self.repo / "result").write_text("changed\n")
        commit(self.repo)
        self.assertIn("changed since review: result", self.verify(False).stderr)

    def test_link_must_match_prior_companion_revision(self):
        _, code, _ = self.companion_base()
        wrong = git(self.repo, "rev-parse", "HEAD")
        self.follow_up(f"{code}, companion {wrong}", code=code)
        self.assertIn("previous entry", self.verify(False).stderr)

    def test_unrelated_team_history_blocks_reuse(self):
        team, code, companion = self.companion_base()
        git(team, "checkout", "-q", "--orphan", "replacement")
        (team / "app").write_text("different\n")
        replacement = commit(team)
        self.follow_up(f"{code}, companion {companion}", code=replacement)
        self.assertIn("ancestor", self.verify(False).stderr)

    def test_follow_up_cannot_skip_intervening_final(self):
        self.accelerate()
        self.scoped_review()
        second = self.follow_up(self.base)
        self.follow_up(second, number=3, entry=1)
        self.assertIn("previous entry", self.verify(False).stderr)

    def test_missing_middle_link_blocks_latest_review(self):
        self.accelerate()
        self.scoped_review()
        second = self.follow_up(self.base, entry=2)
        self.follow_up(second, number=3)
        self.assertIn("previous entry", self.verify(False).stderr)

    def test_repeated_legacy_rounds_survive_a_new_review(self):
        self.record()
        self.base = self.record()
        self.assertEqual(self.invoke("next-round", FEATURE).stdout.strip(), "2")
        self.record()
        self.verify(True)

    def test_saved_findings_are_distinct_from_user_acceptance(self):
        self.record(summary=(
            "0 unmet, 1 important, 1 pre-existing, 1 diagram, 1 nit\n"
            "  - I1 [AC1]: Missing error message\n"
            "  - P1 [none]: Earlier empty label\n"
            "  - D1 [AC1]: Old reply in diagram\n"
            "  - N1 [none]: Spelling"))
        self.assertIn("each important finding", self.verify(False).stderr)
        self.tasks.write_text(self.tasks.read_text().replace(
            "## Later", f"- Accepted {self.base} round 1 I1: user accepts the missing message\n## Later"))
        commit(self.repo)
        self.verify(True)

    def test_finding_details_must_match_the_summary(self):
        self.record(summary=(
            "0 unmet, 0 important, 0 pre-existing, 0 diagram, 1 nit\n"
            "  - N2 [none]: Unexpected number"))
        self.assertIn("finding details", self.verify(False).stderr)

    def test_post_review_evidence_requires_fresh_review(self):
        for team in (self.repo, self.root / "team"):
            if team != self.repo:
                init(team)
                (team / "app").write_text("ready")
                commit(team)
                (self.repo / "docs").mkdir()
                (self.repo / "docs/adopted-repo.md").write_text("- Code repo: ../team\n")
            reviewed = commit(self.repo) if team != self.repo else self.base
            for line in ("Red 001 T1: Test: new", "Green 001 T1: Result: pass",
                         "Proof 001 T1: setup", "Recovered 001 T1: Decision: new",
                         "Record integrated task progress", "Approval: user"):
                git(self.repo, "commit", "-qm", "Record progress\n\n" + line, "--allow-empty")
                with self.assertRaisesRegex(ValueError, "evidence"):
                    verifier.check_delta(self.repo, reviewed, FEATURE, [])
                git(self.repo, "reset", "-q", "--hard", reviewed)
                git(self.repo, "commit", "-qm", "Record local final review", "--allow-empty")
                verifier.check_delta(self.repo, reviewed, FEATURE, [])

    def test_candidate_cannot_reclassify_its_changes(self):
        team = self.root / "team"
        init(team)
        (team / "app").write_text("old")
        base = commit(team)
        path = self.repo / "CLAUDE.md"
        path.write_text(f"- Test paths: /{team}/tests/**\n")
        approved = commit(self.repo)
        approval = dict(roots=[str(self.repo),str(team)],
                        versions=[dict(workflow=approved, code=base, paths=["tests/**"])])
        with patch.dict(os.environ, ANCHOR_TEST_APPROVAL=json.dumps(approval)):
            path.write_text(f"- Test paths: /{team}/tests/**, /{team}/src/**\n")
            changed = commit(self.repo)
            with self.assertRaisesRegex(ValueError, "test path"):
                verifier.mapped_test_paths(self.repo, team, changed)
            git(self.repo, "reset", "--hard", approved)
            self.assertEqual(verifier.mapped_test_paths(self.repo, team, approved), ["tests/**"])
        with patch.dict(os.environ, ANCHOR_TEST_APPROVAL=""):
            with self.assertRaisesRegex(ValueError, "test path"):
                verifier.mapped_test_paths(self.repo, team, approved)

    def test_contributing_records_require_regular_blobs(self):
        other = self.repo / "specs/002-other"
        shutil.copytree(self.feature, other)
        for folder in (other, self.feature):
            for part in ("plan.md", "tasks.md", "spec.md", ""):
                with self.subTest(feature=folder.name, part=part):
                    path = folder / part
                    target = self.root / "external"
                    path.rename(target)
                    path.symlink_to(target)
                    self.base = commit(self.repo)
                    if folder == other or part == "plan.md":
                        self.record()
                    run = self.invoke("verify", FEATURE)
                    path.unlink()
                    target.rename(path)
                    self.tasks.write_text("Status: approved\n\n## T1: Demo\n- Done: yes\n\n## Reviews\n\n## Later\n")
                    self.base = commit(self.repo)
                    self.record()
                    self.verify(True)
                    git(self.repo, "reset", "--hard", self.base)
                    self.assertNotEqual(run.returncode, 0)
                    self.assertIn("feature input", run.stderr)
                    self.assertIn(str(path.relative_to(self.repo)), run.stderr)

    def test_changed_test_requires_review(self):
        self.record()
        (self.repo / "test_demo.py").write_text("def test_demo(): pass\n")
        commit(self.repo)
        self.assertIn("changed since review: test_demo.py", self.verify(False).stderr)

    def test_merge_of_base_branch_after_review_requires_review(self):
        feature = git(self.repo, "branch", "--show-current")
        git(self.repo, "checkout", "-q", "-b", "base")
        (self.repo / "fix.py").write_text("FIXED = True\n")
        commit(self.repo)
        git(self.repo, "checkout", "-q", feature)
        (self.repo / "feature.py").write_text("FEATURE = True\n")
        self.base = commit(self.repo)
        self.record()
        git(self.repo, "-c", "commit.gpgsign=false", "merge", "-q", "--no-edit", "base")
        self.assertIn("changed since review: fix.py", self.verify(False).stderr)

    def trusted_source(self):
        source = self.root / "trusted"
        init(source)
        for path in ("scripts/merge_check.py", ".claude/skills/anchor/actions/pr.md",
                     ".claude/skills/anchor/actions/review.md", ".claude/skills/spec-review/SKILL.md",
                     ".claude/skills/anchor/diagrams.md", "docs/workflow.md"):
            (source / path).parent.mkdir(parents=True, exist_ok=True)
            (source / path).write_text("trusted instructions\n")
        (source / "scripts/check-starter.sh").write_bytes(SCRIPT.with_name("check-starter.sh").read_bytes())
        script = source / "scripts/pr_candidate.py"
        script.write_text("raise SystemExit('old verifier executed')\n")
        self.old_pin = commit(source)
        self.selected = self.root / "selected"
        script.write_text(SCRIPT.read_text() + f"\nPath({str(self.selected)!r}).write_text('pinned')\n")
        self.pin = commit(source)
        script.write_text("raise SystemExit('working copy executed')\n")
        self.source = source

    def pinned_call(self, action, argument, *, pin=None, worker=None, source=None):
        args = [sys.executable, "-I", "-S", str(SCRIPT), "pinned", "--source", str(source or self.source)]
        if pin != "":
            args.extend(["--pin", self.pin if pin is None else pin])
        if worker:
            args.extend(["--worker", str(worker)])
        return subprocess.run([*args, action, str(argument)], cwd=self.repo,
                              text=True, capture_output=True)

    def test_candidate_cannot_select_the_verifier(self):
        """AC8: instructions and commands come from the host pin."""
        self.trusted_source()
        (self.repo / "scripts/pr_candidate.py").write_text("raise SystemExit('candidate ran')\n")
        (self.repo / "json.py").write_text("raise SystemExit('candidate import')\n")
        self.base = commit(self.repo)
        self.record()
        bundle = self.root / "workflow"
        proc = self.pinned_call("prepare", bundle)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual((bundle / ".claude/skills/anchor/actions/pr.md").read_text(),
                         "trusted instructions\n")
        self.assertEqual(bundle.stat().st_mode & 0o077, 0)
        proc = self.pinned_call("snapshot", self.root / "snapshot")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(json.loads(proc.stdout)["code_commit"], git(self.repo, "rev-parse", "HEAD"))
        self.assertEqual(self.selected.read_text(), "pinned")
        self.selected.unlink()
        proc = self.pinned_call("next-round", FEATURE)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stdout.strip(), "2")
        self.assertEqual(self.selected.read_text(), "pinned")

    def test_missing_or_incompatible_pin_stops_verification(self):
        """AC8: reject absent, moving, unavailable and incompatible trust inputs."""
        self.trusted_source()
        self.record()
        worker = self.simulated_worker("pass")
        for pin in ("", "HEAD", self.pin[:10], "0" * 40, self.old_pin):
            with self.subTest(pin=pin):
                proc = self.pinned_call("verify", FEATURE, pin=pin, worker=worker)
                self.assertNotEqual(proc.returncode, 0)
                self.assertIn("pin", proc.stderr)
                self.assertIn("retry", proc.stderr)
                self.assertNotIn("old verifier executed", proc.stderr)
                self.assertFalse((self.root / "request").exists())
        proc = self.pinned_call("verify", FEATURE, source=self.repo, worker=worker)
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("outside", proc.stderr)
        proc = self.pinned_call("verify", FEATURE, worker=worker)
        self.assertEqual(proc.returncode, 0, proc.stderr)

    def test_pinned_verification_checks_the_exact_candidate(self):
        """AC5, AC7, AC9: only an isolated pass for the reviewed pair can succeed."""
        self.trusted_source()
        marker = self.root / "local"
        (self.repo / "scripts/pr_candidate.py").write_text(f"open({str(marker)!r}, 'w').close()\n")
        self.check.write_text(f"#!/bin/sh\ntouch '{marker}'\nexit 1\n")
        self.base = commit(self.repo)
        self.record()
        for companion in (False, True):
            if companion:
                team = self.root / "team"
                init(team)
                (team / "app").write_text("reviewed")
                code = commit(team)
                (self.repo / "docs").mkdir()
                (self.repo / "docs/adopted-repo.md").write_text("- Code repo: ../team\n")
                project = commit(self.repo)
                self.base = code
                self.record(companion=", companion " + project)
            else:
                team = self.repo
            for mode in (None, "failed", "wrong code", "dirty", "pass"):
                with self.subTest(companion=companion, mode=mode):
                    worker = self.simulated_worker(mode) if mode else None
                    proc = self.pinned_call("verify", FEATURE, worker=worker)
                    self.assertFalse(marker.exists())
                    if mode != "pass":
                        self.assertNotEqual(proc.returncode, 0)
                        self.assertIn("retry", proc.stderr)
                        self.assertNotIn("Verified code commit", proc.stdout)
                        continue
                    self.assertEqual(proc.returncode, 0, proc.stderr)
                    request = json.loads((self.root / "request").read_text())
                    self.assertEqual(request["operation"], "verify")
                    self.assertEqual(request["project_commit"], git(self.repo, "rev-parse", "HEAD"))
                    self.assertEqual(request["code_commit"], git(team, "rev-parse", "HEAD"))
                    self.assertEqual(proc.stdout.strip(), "Verified code commit " + request["code_commit"])
                    self.assertTrue(self.selected.exists())
        (self.root / "request").unlink(missing_ok=True)
        (team / "app").write_text("unreviewed")
        commit(team)
        proc = self.pinned_call("verify", FEATURE, worker=self.simulated_worker("pass"))
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("changed since review", proc.stderr)
        self.assertFalse((self.root / "request").exists())

    def simulated_worker(self, mode):
        """Simulate the trusted host protocol, without OS isolation."""
        worker = self.root / "worker"
        worker.write_text(f"""#!/usr/bin/env python3
import json
from pathlib import Path
import subprocess
import sys

mode = {mode!r}
if sys.argv[1:] == ["--anchor-probe"]:
    print("ok" if mode == "old worker" else "anchor-evidence-v2")
    sys.exit(0)
root = Path(__file__).parent
request = json.load(sys.stdin)
(root / "request").write_text(json.dumps(request))
project = Path(request["project"])
code = Path(request["code"])
def head(path):
    return subprocess.check_output(["git", "-C", path, "rev-parse", "HEAD"], text=True).strip()

result = dict(run_id=request["run_id"], operation=request["operation"],
              project_commit=head(project), code_commit=head(code),
              isolated=True, clean=True, status="passed")
if "evidence" in request and mode != "missing evidence":
    result.update(receipt=request["evidence"], notices=[])
    if mode == "wrong base":
        result["receipt"] = dict(result["receipt"], base="0"*40)
if mode == "missing":
    sys.exit(0)
if mode == "interrupted":
    sys.exit(1)
if mode == "stale":
    result["run_id"] = (root / "previous").read_text()
if mode == "wrong project":
    result["project_commit"] = (root / "old-project").read_text()
if mode == "wrong code":
    result["code_commit"] = "0" * 40
if mode == "reported dirty":
    result["clean"] = False
if mode == "dirty":
    (code / "unexpected").write_text("changed")
if mode == "moved":
    subprocess.run(["git", "checkout", "-q", "--detach", "HEAD^"], cwd=project, check=True)
if mode == "not isolated":
    result["isolated"] = False
if mode == "failed":
    print("Verified code commit " + head(code), file=sys.stderr)
    result["status"] = "failed"
if mode == "wrong operation":
    result["operation"] = "merge"
print(json.dumps(result))
if mode == "nonzero":
    sys.exit(1)
""")
        worker.chmod(0o755)
        return worker

    def worker_run(self, mode, operation="verify"):
        proc = self.invoke("isolated-checks", operation, "--worker", self.simulated_worker(mode))
        log = self.root / "request"
        self.assertTrue(log.exists(), proc.stderr)
        request = json.loads(log.read_text())
        log.unlink()
        self.assertEqual(request["operation"], operation)
        self.assertTrue(request["run_id"])
        for key in ("project", "code"):
            path = Path(request[key])
            self.assertFalse(path.exists(), f"snapshot left behind: {path}")
        return proc, request

    def test_evidence_version_matrix(self):
        worker = self.simulated_worker("pass")
        text = worker.read_text()
        for response in ("anchor-evidence-v1", "ok", "anchor-evidence-v2 extra", "anchor-evidence-v2"):
            worker.write_text(text.replace("anchor-evidence-v2", response))
            if response != "anchor-evidence-v2":
                with self.assertRaisesRegex(ValueError, "evidence"):
                    v.probe_evidence(worker, self.root)
            else:
                v.probe_evidence(worker, self.root)
        env = dict(ANCHOR_VALIDATOR=str(SCRIPT.with_name("check-starter.sh")),
                   ANCHOR_VALIDATOR_PIN=self.base, ANCHOR_BASE_SHA=self.base)
        with patch.dict(os.environ, **env):
            for op in ("review", "merge", "verify"):
                worker.write_text(text.replace('result.update(receipt=request["evidence"]',
                                               'result.update(receipt=dict(request["evidence"], protocol=1)'))
                with self.assertRaisesRegex(ValueError, "evidence"):
                    v.isolated_checks(self.repo, self.repo, op, worker)
                worker.write_text(text)
                result = v.isolated_checks(self.repo, self.repo, op, worker)
                self.assertEqual(result["code_commit"], self.base)
                self.assertEqual(json.loads((self.root / "request").read_text())["evidence"]["protocol"], 2)

    def test_protected_pin_requires_evidence_capability(self):
        self.trusted_source()
        script = self.source / "scripts/pr_candidate.py"
        script.write_text(SCRIPT.read_text().replace("INDEPENDENT_EVIDENCE_PROTOCOL = 2", ""))
        old = commit(self.source)
        policy = self.source / "policy"
        policy.write_text("#!/bin/sh\nexec git \"$@\"\n")
        policy.chmod(0o755)
        for pin, mode in [(old, "pass"), (old, "old worker"), (self.pin, "old worker"), (self.pin, "pass")]:
            for operation in ("review", "merge", "verify"):
                log = self.root / "request"
                log.unlink(missing_ok=True)
                worker = self.simulated_worker(mode)
                proc = subprocess.run([sys.executable, "-IS", SCRIPT, "protected", "--source", self.source,
                                       "--pin", pin, "--identity", "fixture", "--evidence", self.root / "events",
                                       "--registered-roots", self.repo, self.repo, "--git-policy", policy,
                                       "--worker", worker, "--base-sha", self.base, "isolated-checks", operation],
                                      cwd=self.repo, text=True, capture_output=True)
                if pin == self.pin and mode == "pass":
                    self.assertEqual(proc.returncode, 0, proc.stderr)
                    self.assertTrue(log.exists())
                else:
                    self.assertNotEqual(proc.returncode, 0)
                    self.assertIn("evidence", proc.stderr)
                    self.assertFalse(log.exists())

    def test_protected_verification_requires_independent_evidence(self):
        self.trusted_source()
        policy = self.source / "policy"
        policy.write_text("#!/bin/sh\nexec git \"$@\"\n")
        policy.chmod(0o755)
        for mode in ("missing evidence", "wrong base", "pass"):
            worker = self.simulated_worker(mode)
            args = [sys.executable, "-IS", SCRIPT, "protected", "--source", self.source,
                    "--pin", self.pin, "--identity", "fixture", "--evidence", self.root / "events",
                    "--registered-roots", self.repo, self.repo, "--git-policy", policy, "--worker", worker]
            for action in ([], ["--base-sha", self.base]):
                proc = subprocess.run([*args, *action, "isolated-checks", "review"], cwd=self.repo,
                                      capture_output=True, text=True)
                if mode == "pass" and action:
                    self.assertEqual(proc.returncode, 0, proc.stderr)
                    q = json.loads((self.root / "request").read_text())
                    self.assertEqual(q["validator"], SCRIPT.with_name("check-starter.sh").read_text())
                    self.assertEqual(q["evidence"]["pin"], self.pin)
                else:
                    self.assertNotEqual(proc.returncode, 0)
                    self.assertIn("base" if not action else "evidence", proc.stderr)

    def test_missing_isolation_stops_before_setup(self):
        """009-AC9: no fallback to a candidate command."""
        marker = self.root / "ran"
        self.check.write_text(f"#!/bin/sh\ntouch '{marker}'\n")
        commit(self.repo)
        for args in ((), ("--worker", self.root / "missing"), ("--worker", self.check)):
            with self.subTest(args=args):
                proc = self.invoke("isolated-checks", "review", *args)
                self.assertNotEqual(proc.returncode, 0)
                self.assertIn("isolation unavailable", proc.stderr)
                self.assertIn("retry", proc.stderr)
                self.assertFalse(marker.exists())

    def test_worker_failure_cannot_report_success(self):
        """009-AC9: a successful message cannot override a failed process."""
        for mode in ("nonzero", "missing", "interrupted", "not isolated", "failed", "wrong operation"):
            with self.subTest(mode=mode):
                proc, _ = self.worker_run(mode)
                self.assertNotEqual(proc.returncode, 0)
                self.assertIn("retry", proc.stderr)
                self.assertEqual(proc.stdout, "")

    def test_worker_result_matches_this_run_in_both_layouts(self):
        """009-AC5, AC7: require clean matching revisions for each fresh run."""
        self.record()
        for companion in (False, True):
            if companion:
                team = self.root / "team"
                init(team)
                (team / "app").write_text("ready")
                commit(team)
                (self.repo / "docs").mkdir()
                (self.repo / "docs/adopted-repo.md").write_text("- Code repo: ../team\n")
                commit(self.repo)
            else:
                team = self.repo
            proc, request = self.worker_run("pass", "review")
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertEqual(request["project"] != request["code"], companion)
            self.assertEqual(request["project_commit"], git(self.repo, "rev-parse", "HEAD"))
            self.assertEqual(request["code_commit"], git(team, "rev-parse", "HEAD"))
            (self.root / "previous").write_text(request["run_id"])
            for mode in ("stale", "dirty", "moved", "reported dirty", "wrong code"):
                with self.subTest(companion=companion, mode=mode):
                    proc, _ = self.worker_run(mode, "review")
                    self.assertNotEqual(proc.returncode, 0)
                    self.assertIn("retry", proc.stderr)
            if companion:
                (self.root / "old-project").write_text(request["project_commit"])
                (self.repo / "proof").write_text("new proof")
                commit(self.repo)
                proc, current = self.worker_run("wrong project")
                self.assertEqual(request["code_commit"], current["code_commit"])
                self.assertNotEqual(proc.returncode, 0)
                self.assertIn("retry", proc.stderr)
            proc, fresh = self.worker_run("pass")
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertNotEqual(fresh["run_id"], request["run_id"])
            self.assertEqual(json.loads(proc.stdout), {
                "project_commit": git(self.repo, "rev-parse", "HEAD"),
                "code_commit": git(team, "rev-parse", "HEAD")})

    def test_snapshot_keeps_the_git_hook_setting(self):
        git(self.repo, "config", "core.hooksPath", ".githooks")
        proc = self.invoke("snapshot", str(self.root / "trial"))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        clean = Path(json.loads(proc.stdout)["project"])
        setting = subprocess.run(["git", "-C", str(clean), "config", "core.hooksPath"],
                                 text=True, capture_output=True).stdout.strip()
        self.assertEqual(setting, ".githooks")

    def base_layouts(self):
        yield "standalone", self.repo
        team = self.root / "team"
        init(team)
        (team / "app").write_text("ready\n")
        commit(team)
        (self.repo / "docs").mkdir()
        (self.repo / "docs/adopted-repo.md").write_text("- Code repo: ../team\n")
        commit(self.repo)
        yield "companion", team

    def advanced_base(self, team):
        """The default branch advanced. Only the remote-tracking ref names its tip."""
        git(team, "checkout", "-q", "-b", "upstream")
        (team / "upstream").write_text("advanced\n")
        base = commit(team)
        git(team, "checkout", "-q", "-")
        git(team, "update-ref", "refs/remotes/origin/main", base)
        git(team, "branch", "-qD", "upstream")
        (team / "feature").write_text("candidate\n")
        return base, commit(team)

    def session_base(self, base):
        """The trusted controller records the merge check's base in its session."""
        session = Path(tempfile.mkdtemp(dir=self.root, prefix="session-"))
        (session / "base").write_text(base)
        return patch.dict(os.environ, ANCHOR_SESSION=str(session))

    def test_relocated_paths_survive_git_quoting(self):
        team = self.root / "team"
        init(team)
        (team / "app").write_text("ready")
        base = commit(team)
        (self.repo / "docs").mkdir()
        (self.repo / "docs/adopted-repo.md").write_text("- Code repo: ../team\n")
        (self.repo / ".claude").mkdir()
        (self.repo / ".claude/settings.json").write_text(json.dumps({"permissions":{"ask":["Edit(tests/**)"]}}))
        (self.repo / "CLAUDE.md").write_text("- Test paths: tests/**\n@docs/adopted-repo.md\n")
        (self.feature / "spec.md").write_text("Status: approved\nApproval: user\n## Acceptance criteria\n- AC1: Guide\n")
        self.tasks.write_text("Status: approved\n## T1: Guide\n- Criteria: AC1\n- Done: no\n")
        git(self.repo, "add", ".")
        git(self.repo, "commit", "-qm", "Scope\n\nApproval: user")
        workflow = git(self.repo, "rev-parse", "HEAD")
        history = [dict(workflow=workflow, code=base, paths=["tests/**"])]
        for folder, expected in (("tests", 1), ("docs", 0)):
            git(team, "reset", "--hard", base)
            git(self.repo, "reset", "--hard", workflow)
            (team / folder).mkdir(exist_ok=True)
            (team / folder / 'é "guide".md').write_text("guide")
            change = commit(team)
            self.tasks.write_text(self.tasks.read_text().replace("Done: no", "Done: yes"))
            git(self.repo, "commit", "-qam", "Document\n\nProof 001 T1: documentation | Location: guide | "
                "Old: missing | Correction: guide | Verified: read | Diff: unchanged | Checks: pass | Commits: " + change)
            with self.session_base(base):
                pair = verifier.snapshot(self.repo, team, self.root / folder)
            result = subprocess.run([SCRIPT.with_name("check-starter.sh"), "--protected-evidence", base,
                                     pair["code"]], cwd=pair["project"], text=True, capture_output=True,
                                    env=dict(os.environ, ANCHOR_PATH_HISTORY=json.dumps(history)))
            self.assertEqual(result.returncode, expected, result.stdout + result.stderr)
            self.assertIn("changes a test path" if expected else "Workflow evidence verified", result.stdout)

    def test_snapshot_preserves_historical_path_boundaries(self):
        team = self.root / "team"
        init(team)
        (team / "app").write_text("ready")
        base = commit(team)
        (team / "guide.md").write_text("guide")
        change = commit(team)
        (self.repo / "docs").mkdir()
        (self.repo / "docs/adopted-repo.md").write_text("- Code repo: ../team\n")
        (self.repo / ".claude").mkdir()
        (self.repo / ".claude/settings.json").write_text(json.dumps({"permissions":{"ask":["Edit(tests/**)"]}}))
        (self.repo / "CLAUDE.md").write_text("- Test paths: tests/**\n@docs/adopted-repo.md\n")
        (self.feature / "spec.md").write_text("Status: approved\nApproval: user\n## Acceptance criteria\n- AC1: Guide\n")
        self.tasks.write_text("Status: approved\n## T1: Guide\n- Criteria: AC1\n- Done: no\n")
        git(self.repo, "add", ".")
        git(self.repo, "commit", "-qm", "Scope\n\nApproval: user")
        workflow = git(self.repo, "rev-parse", "HEAD")
        self.tasks.write_text(self.tasks.read_text().replace("Done: no", "Done: yes"))
        git(self.repo, "commit", "-qam", "Document\n\nProof 001 T1: documentation | Location: guide.md | "
            "Old: missing | Correction: add | Verified: read | Diff: unchanged behavior | Checks: none available | "
            "Commits: " + change)
        with self.session_base(base):
            copies = verifier.snapshot(self.repo, team, self.root / "relocated")
        for boundary, expected in [(change, 1), (base, 0)]:
            history = [dict(workflow=workflow, code=boundary, paths=["tests/**"])]
            result = subprocess.run([SCRIPT.with_name("check-starter.sh"), "--protected-evidence", base,
                                     copies["code"]], cwd=copies["project"], text=True, capture_output=True,
                                    env=dict(os.environ, ANCHOR_PATH_HISTORY=json.dumps(history)))
            self.assertEqual(result.returncode, expected, result.stdout + result.stderr)
            self.assertIn("FAIL test path approval" if expected else "Workflow evidence verified", result.stdout)
            if expected:
                self.assertNotIn("COVERED ", result.stdout)

    def test_scope_at_implementation(self):
        team, base, workflow = self.companion_base()
        (team / "app").write_text("implementation")
        tip = commit(team)
        scope = dict(workflow=workflow, code=base, implementation=tip)
        for key, bad in (("code", tip), ("workflow", tip), ("implementation", workflow)):
            entry = dict(test="count", command="count", also=[], scope=dict(scope, **{key: bad}))
            plan = dict(roots=[str(self.repo), str(team)], tasks={"001 T1":entry})
            with patch.dict(os.environ, ANCHOR_REQUIRED_CHECKS=json.dumps(plan)):
                with self.assertRaisesRegex(ValueError, "scope"):
                    v.required_checks(self.repo, team)
        entry["scope"] = scope
        with patch.dict(os.environ, ANCHOR_REQUIRED_CHECKS=json.dumps(plan)):
            self.assertEqual(v.required_checks(self.repo, team), plan["tasks"])

    def test_red_result_accepts_any_description(self):
        selection = dict(test="count", command="check")
        for text in ("AssertionError: SyntaxError not raised", "missing dependency is not reported",
                     "0 failures and skipped rows"):
            result = dict(selection, revision=self.base, status=1, count=1, expected=text, failure=text)
            self.assertEqual(red_result(selection, result, self.base), result)
            for bad in (dict(status=0), dict(count=0), dict(failure="other"), dict(expected=" ", failure=" ")):
                with self.subTest(bad=bad), self.assertRaisesRegex(ValueError, "expected failure"):
                    red_result(selection, dict(result, **bad), self.base)

    def test_delivered_task_needs_no_private_selection(self):
        team, base, workflow = self.companion_base()
        (team / "app").write_text("shipped")
        kept = commit(team)
        lost = git(team, "commit-tree", "HEAD^{tree}", "-p", base, "-m", "Count").strip()
        primary = dict(test="count", command="count", revision=lost, status=0, count=1)
        scope = dict(workflow=workflow, code=base, implementation=lost)
        entry = dict(test="count", command="count", also=[], scope=scope)
        def read(project, tasks):
            data = dict(roots=[str(project), str(team if project != self.root / "solo" else project)], tasks=tasks)
            with patch.dict(os.environ, ANCHOR_REQUIRED_CHECKS=json.dumps(data)):
                return v.required_checks(project, Path(data["roots"][1]))
        with self.assertRaisesRegex(ValueError, "scope"):
            read(self.repo, {"001 T1": entry})
        git(self.repo, "commit", "-q", "--allow-empty", "-m",
            f"Finish\n\nGreen 001 T1: Test: count | Implementation: {lost} | Result: pass")
        current = dict(test="count", command="count", also=[], scope=dict(scope, implementation=kept))
        self.assertEqual(read(self.repo, {"001 T1": entry, "001 T2": current}), {"001 T2": current})

        solo = self.root / "solo"
        init(solo)
        tasks = solo / "specs/001-example/tasks.md"
        tasks.parent.mkdir(parents=True)
        decision = dict(task="001 T1", revision=lost, accepted=True, reason="shared")
        run = dict(test="count", command="count", revision=lost, status=0, count=1)
        entry = dict(test="count", command="count", primary=primary, recovery=dict(
            before=dict(run, status=1, failure="missing"), after=run, expected="missing", decision=decision))
        for state in ("no", "yes"):
            tasks.write_text(f"## T1: Count\n- Done: {state}\n")
            commit(solo)
            if state == "no":
                with self.assertRaisesRegex(ValueError, "recovery"):
                    read(solo, {"001 T1": entry})
        self.assertEqual(read(solo, {"001 T1": entry}), {})

    def test_cutoff_matches_the_approved_upgrade(self):
        marker = self.repo / ".anchor/starter.json"
        marker.parent.mkdir()
        marker.write_text(json.dumps(dict(source="starter", commit=self.base)))
        base = commit(self.repo)
        git(self.repo, "checkout", "-qb", "side")
        marker.write_text(json.dumps(dict(source="starter", commit=base)))
        upgrade = commit(self.repo)
        preview = dict(source="starter", baseline=self.base, target=base, start=base,
                       tree=git(self.repo, "rev-parse", "HEAD^{tree}"))
        git(self.repo, "checkout", "-q", "-")
        git(self.repo, "merge", "-q", "--no-ff", "-m", "Merge", "side")
        with patch.dict(os.environ, ANCHOR_UPGRADE_PREVIEW=json.dumps(preview)):
            with self.assertRaisesRegex(ValueError, "upgrade"):
                v.approved_upgrade(self.repo, self.repo, git(self.repo, "rev-parse", "HEAD"), base)
            self.assertEqual(v.approved_upgrade(self.repo, self.repo, upgrade, base), upgrade)

    def test_snapshot_names_the_trusted_base(self):
        for layout, team in self.base_layouts():
            base, feature = self.advanced_base(team)
            git(team, "update-ref", "refs/anchor/base", feature)  # A candidate ref with the same name.
            with self.subTest(layout=layout), self.session_base(base):
                proc = self.invoke("snapshot", str(self.root / ("trial-" + layout)))
                self.assertEqual(proc.returncode, 0, proc.stderr)
                copies = json.loads(proc.stdout)
                refs = git(copies["code"], "for-each-ref", "--format=%(refname) %(objectname)",
                           "refs/anchor", "refs/remotes")
                self.assertEqual(refs, "refs/anchor/base " + base)
                self.assertEqual(git(copies["code"], "remote"), "")
                self.assertNotIn(str(self.root), git(copies["code"], "config", "--local", "--list"))
                if layout == "companion":
                    self.assertEqual(git(copies["project"], "for-each-ref", "refs/anchor"), "")

    def test_snapshot_base_when_the_default_branch_advanced(self):
        for layout, team in self.base_layouts():
            base, feature = self.advanced_base(team)
            expected = {feature}
            for state in ("advanced", "merged"):
                if state == "merged":
                    git(team, "-c", "commit.gpgsign=false", "merge", "-q", "--no-ff", "-m", "merge", base)
                    expected.add(git(team, "rev-parse", "HEAD"))
                with self.subTest(layout=layout, state=state), self.session_base(base):
                    proc = self.invoke("snapshot", str(self.root / f"trial-{layout}-{state}"))
                    self.assertEqual(proc.returncode, 0, proc.stderr)
                    code = json.loads(proc.stdout)["code"]
                    self.assertEqual(git(code, "rev-parse", "--verify", "-q", "refs/anchor/base"), base)
                    examined = git(code, "log", "--format=%H", "refs/anchor/base..HEAD").split()
                    self.assertEqual(set(examined), expected)

    def test_snapshot_refuses_a_missing_base_object(self):
        worker = self.simulated_worker("pass")
        log = self.root / "request"
        for layout, team in self.base_layouts():
            base, _ = self.advanced_base(team)
            for value in ("1" * 40, "main"):
                with self.subTest(layout=layout, base=value), self.session_base(value):
                    proc = self.invoke("isolated-checks", "review", "--worker", worker)
                    self.assertNotEqual(proc.returncode, 0)
                    self.assertIn("retry", proc.stderr)
                    self.assertFalse(log.exists(), "a check ran without its base")
            with self.subTest(layout=layout, base="available"), self.session_base(base):
                proc = self.invoke("isolated-checks", "review", "--worker", worker)
                self.assertEqual(proc.returncode, 0, proc.stderr)
                self.assertTrue(log.exists())
                log.unlink()

    def test_dirty_log_excluded_from_snapshot(self):
        head = self.record()
        (self.repo / "lesson.txt").write_text("Local note")
        proc = self.invoke("snapshot", str(self.root / "trial"))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        clean = Path(json.loads(proc.stdout)["project"])
        self.assertFalse((clean / "lesson.txt").exists())
        self.assertIn(head, self.verify(True, clean).stdout)

    def test_candidate_suite_alone_counts(self):
        # 019-AC3, AC9: the same label can run either copy of the suite.
        adopt = SCRIPT.parents[1] / ".claude/skills/anchor/actions/adopt.md"
        [command] = [line.strip() for line in adopt.read_text().splitlines()
                     if line.strip().startswith("check starter-controller ")]
        checker = self.check.with_name("check-starter.sh")
        checker.write_text('#!/bin/sh\n[ "$1" = --portable ] || exit 2\necho portable\n')
        checker.chmod(0o755)
        self.check.with_name("test_anchor_local.py").write_text("print('installed suite')\n")

        def stock_only(result):
            self.assertIn("installed suite", result.stdout.splitlines())
            self.assertIn("== starter-controller exit code: 0", result.stdout)
            self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
            self.assertIn("Verification incomplete", result.stderr)
            self.assertNotIn("All checks passed", result.stdout)

        stock_only(self.run_single_check(command))
        team = self.root / "team repo"
        init(team)
        scripts = team / "scripts"
        scripts.mkdir()
        (scripts / "anchor_local.py").touch()
        (scripts / "test_anchor_local.py").write_text(
            "from pathlib import Path\nimport anchor_local\n"
            "print('suite', Path(__file__).resolve())\n"
            "print('control', Path(anchor_local.__file__).resolve())\n")
        self.base = commit(team)
        (self.repo / "docs").mkdir()
        (self.repo / "docs/adopted-repo.md").write_text("- Code repo: ../team repo\n")
        runner = self.check.read_text().replace('cd "$(dirname "$0")/.."', 'cd "$(dirname "$0")/../../team repo"')
        installed = """check starter-controller 'python3 -B "$ANCHOR_SCRIPTS/test_anchor_local.py"'"""
        self.check.write_text(runner.replace(command, installed))
        stock_only(subprocess.run([self.check], cwd=self.repo, text=True, capture_output=True))

        self.check.write_text(runner)
        self.record(companion=", companion " + commit(self.repo))
        snapshot = self.invoke("snapshot", str(self.root / "trial"))
        self.assertEqual(snapshot.returncode, 0, snapshot.stderr)
        copies = json.loads(snapshot.stdout)
        candidate = Path(copies["code"]).resolve() / "scripts"
        result = self.verify(True, Path(copies["project"]))
        lines = result.stdout.splitlines()
        self.assertLess(lines.index("portable"), lines.index(f"suite {candidate / 'test_anchor_local.py'}"))
        self.assertIn(f"control {candidate / 'anchor_local.py'}", lines)
        self.assertNotIn("installed suite", lines)
        self.assertIn("All checks passed", lines)

    def test_companion_cannot_mask_candidate_controller_failures(self):
        team = self.root / "starter"
        init(team)
        scripts = team / "scripts"
        scripts.mkdir()
        (self.repo / "docs").mkdir()
        (self.repo / "docs/adopted-repo.md").write_text("- Code repo: ../starter\n")
        installed = self.check.parent
        (installed / "anchor_local.py").write_text("ok = True\n")
        (installed / "test_anchor_local.py").write_text("import anchor_local\nassert anchor_local.ok\n")
        checker = installed / "check-starter.sh"
        checker.write_text("#!/bin/sh\nexit 0\n")
        checker.chmod(0o755)
        # Exercise the actual command supplied during adoption, including its working directory.
        adopt = SCRIPT.parents[1] / ".claude/skills/anchor/actions/adopt.md"
        commands = [line.strip() for line in adopt.read_text().splitlines()
                    if line.strip().startswith("check starter-controller ")]
        runner = SCRIPT.with_name("run-checks.sh").read_text()
        runner = runner.replace('cd "$(dirname "$0")/.."', 'cd "$(dirname "$0")/../../starter"')
        runner = runner.replace("check test '{{TEST_COMMAND}}'", "\n".join(["check test 'echo project'", *commands]))
        self.check.write_text("".join(line for line in runner.splitlines(True) if "{{" not in line))
        empty_history = self.tasks.read_text()
        for fault in ("test", "import", None):
            with self.subTest(fault=fault):
                (scripts / "anchor_local.py").write_text(f"ok = {fault != 'import'}\n")
                (scripts / "test_anchor_local.py").write_text(
                    "from pathlib import Path\nimport anchor_local\n"
                    "print('suite', Path(__file__).resolve())\n"
                    "print('control', Path(anchor_local.__file__).resolve())\n"
                    "if not anchor_local.ok: raise SystemExit('candidate import failed')\n"
                    + ("raise SystemExit('candidate test failed')\n" if fault == "test" else ""))
                self.base = commit(team)
                self.tasks.write_text(empty_history)
                self.record(companion=", companion " + commit(self.repo))
                snapshot = self.invoke("snapshot", str(self.root / f"snapshot-{fault}"))
                self.assertEqual(snapshot.returncode, 0, snapshot.stderr)
                copies = json.loads(snapshot.stdout)
                result = self.verify(fault is None, Path(copies["project"]))
                candidate = Path(copies["code"]).resolve() / "scripts"
                self.assertIn(f"suite {candidate / 'test_anchor_local.py'}", result.stdout.splitlines())
                self.assertIn(f"control {candidate / 'anchor_local.py'}", result.stdout.splitlines())
                if fault:
                    self.assertIn(f"candidate {fault} failed", result.stderr)

    def test_companion_checks_committed_code(self):
        team = self.root / "team repo"
        init(team)
        (team / "status").write_text("bad\n")
        self.base = commit(team)
        (self.repo / "docs").mkdir()
        (self.repo / "docs/adopted-repo.md").write_text("- Code repo: `../team repo`\n")
        self.check.write_text('#!/bin/sh\ncd "$(dirname "$0")/../../team repo" || exit 2\ngrep -qx good status\n')
        companion = commit(self.repo)
        self.record(companion=", companion " + companion)
        (team / "status").write_text("good\n")
        proc = self.invoke("snapshot", str(self.root / "trial"))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        clean = Path(json.loads(proc.stdout)["project"])
        self.assertEqual((clean.parent / "team repo/status").read_text(), "bad\n")
        self.assertIn("run-checks.sh", self.verify(False, clean).stderr)
        self.assertEqual((team / "status").read_text(), "good\n")


if __name__ == "__main__":
    unittest.main()
