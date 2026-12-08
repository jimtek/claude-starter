"""Exercise the report-only classifier in disposable Git repositories."""

import json
import subprocess
import tempfile
import unittest
from pathlib import Path


SCRIPTS = Path(__file__).resolve().parent


class RiskReportTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.repo = Path(temp.name)
        self.git("init", "-q")
        self.git("config", "user.name", "Test")
        self.git("config", "user.email", "test@example.invalid")
        self.policy = {
            "version": 1,
            "rules": [
                {"name": "guide", "repo": "project", "paths": ["guide/**"], "risk": "low"},
                {"name": "parser", "repo": "project", "paths": ["src/parser/**"], "risk": "medium"},
                {"name": "restricted", "repo": "project", "paths": ["guide/private/**"], "risk": "high"},
                {"name": "team-copy", "repo": "team", "paths": ["labels/**"], "risk": "low"},
            ],
        }
        self.write(".anchor/risk-policy.json", json.dumps(self.policy))
        self.write("scripts/check-risk.sh", (SCRIPTS / "check-risk.sh").read_text())
        self.write("guide/start.md", "Original text\n")
        self.write("guide/private/internal.md", "Internal\n")
        self.write("CLAUDE.md", "# Instructions\n")
        self.commit("Baseline")
        self.start = self.git("rev-parse", "HEAD").strip()

    def git(self, *args):
        return subprocess.check_output(["git", *args], cwd=self.repo, text=True)

    def write(self, name, content):
        path = self.repo / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content)

    def commit(self, message):
        self.git("add", "-A")
        self.git("-c", "commit.gpgsign=false", "commit", "-qm", message)

    def report(self, *args, pin=None, role="project", target=None):
        # This is the documented invocation: run the evaluator from the pin.
        revision = pin or self.start
        source = self.git("show", revision + ":scripts/check-risk.sh")
        return subprocess.run(
            ["sh", "-s", "--", "--policy-repo", str(self.repo), "--pin", revision,
             "--repo", str(target or self.repo), "--role", role,
             "--start", self.start, *args],
            input=source, capture_output=True, text=True, check=False,
        )

    def check_report(self, expected, *args, **kwargs):
        proc = self.report(*args, **kwargs)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        report = json.loads(proc.stdout)
        self.assertEqual(report["risk"], expected, report)
        return report

    def test_preview_new_paths_preserves_index(self):
        self.write("guide/staged.md", "Staged\n")
        self.git("add", "guide/staged.md")
        index = self.git("ls-files", "--stage")
        report = self.check_report("medium", "--planned", "guide/a b.md", "src/parser/new.py")
        self.assertIn("parser", report["matched_rules"])
        self.assertEqual(self.git("ls-files", "--stage"), index)
        self.assertFalse((self.repo / "src/parser/new.py").exists())

    def test_high_rule_wins_over_overlapping_low_rule(self):
        self.check_report("high", "--planned", "guide/private/internal.md")

    def test_untracked_and_edits_committed_since_task_start(self):
        self.write("guide/start.md", "Corrected\n")
        self.commit("Correct text")
        self.check_report("low")
        self.write("new-work.txt", "Untracked\n")
        self.check_report("high")

    def test_staged_move_checks_both_names(self):
        self.git("mv", "guide/private/internal.md", "guide/public.md")
        self.check_report("high")

    def test_staged_change_with_worktree_restored_still_counts(self):
        self.write("CLAUDE.md", "Changed instructions\n")
        self.git("add", "CLAUDE.md")
        self.write("CLAUDE.md", "# Instructions\n")
        self.check_report("high")

    def test_committed_policy_and_evaluator_edit_cannot_downgrade_report(self):
        self.policy["rules"].append({"name": "anything", "repo": "project",
                                     "paths": ["**"], "risk": "low"})
        self.write(".anchor/risk-policy.json", json.dumps(self.policy))
        self.write("scripts/check-risk.sh", """echo '{"risk":"low"}'\n""")
        self.commit("Change the classifier")
        self.check_report("high")

    def test_invalid_pinned_policy_requires_manual_review(self):
        self.write(".anchor/risk-policy.json", "{}")
        self.commit("Invalid policy")
        proc = self.report("--planned", "guide/start.md", pin=self.git("rev-parse", "HEAD").strip())
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("policy", proc.stderr.lower())

    def test_companion_uses_policy_from_companion_for_team_paths(self):
        with tempfile.TemporaryDirectory() as team:
            subprocess.run(["git", "clone", "-q", str(self.repo), team], check=True)
            self.check_report("low", "--planned", "labels/en.txt", role="team", target=team)
            self.check_report("high", "--planned", "guide/start.md", role="team", target=team)


if __name__ == "__main__":
    unittest.main()
