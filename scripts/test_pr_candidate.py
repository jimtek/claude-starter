"""Verify publication against disposable project and companion commits."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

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


class CandidateTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.repo = self.root / "companion"
        init(self.repo)
        self.feature = self.repo / FEATURE
        self.feature.mkdir(parents=True)
        for name in ("spec", "plan"):
            (self.feature / (name + ".md")).write_text("Status: approved\n")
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

    def test_review_line_and_pointer_allowed_and_repeatable(self):
        self.record()
        p = self.repo / "CLAUDE.md"
        p.write_text(p.read_text().replace("/anchor review", "/anchor pr"))
        head = commit(self.repo)
        for _ in range(2):
            self.assertIn(head, self.verify(True).stdout)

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

    def test_changed_test_requires_review(self):
        self.record()
        (self.repo / "test_demo.py").write_text("def test_demo(): pass\n")
        commit(self.repo)
        self.assertIn("changed since review: test_demo.py", self.verify(False).stderr)

    def test_dirty_log_excluded_from_snapshot(self):
        head = self.record()
        (self.repo / "lesson.txt").write_text("Local note")
        proc = self.invoke("snapshot", str(self.root / "trial"))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        clean = Path(json.loads(proc.stdout)["project"])
        self.assertFalse((clean / "lesson.txt").exists())
        self.assertIn(head, self.verify(True, clean).stdout)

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
