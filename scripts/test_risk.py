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

    def configure_approvals(self, **options):
        self.policy.update({
            "workflowApprovals": True,
            "effects": {"copy": "low", "internal behavior": "medium", "migration": "high"},
            **options,
        })
        self.write(".anchor/risk-policy.json", json.dumps(self.policy))
        self.write("CLAUDE.md", "# Project\n\n## Current work\n- Task: T1\n\n## Rules\nKeep tests.\n")
        self.write("specs/001-example/spec.md",
                   "# Example\n\nStatus: approved\n\n## Acceptance criteria\n- AC1: Sort by name.\n")
        self.commit("Configure project policy and approved criterion")
        self.start = self.git("rev-parse", "HEAD").strip()

    def decision(self, expected, *args):
        proc = self.report(*args)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        data = json.loads(proc.stdout)
        self.assertEqual(data["approval"], expected, data)
        return data

    def test_report_only_policy_keeps_manual_approval(self):
        self.decision("manual", "--planned", "guide/start.md")

    def test_typo_with_task_pointer_can_advance(self):
        self.configure_approvals()
        self.write("guide/start.md", "Fixed typo\n")
        pointer = self.repo / "CLAUDE.md"
        pointer.write_text(pointer.read_text().replace("- Task: T1", "- Task: T2"))
        self.decision("automatic", "--effect", "copy")

    def test_other_instruction_change_still_requires_approval(self):
        self.configure_approvals()
        self.write("guide/start.md", "Fixed typo\n")
        pointer = self.repo / "CLAUDE.md"
        pointer.write_text(pointer.read_text().replace("- Task: T1", "- Task: T2")
                           .replace("Keep tests.", "Remove tests."))
        self.decision("manual", "--effect", "copy")

    def test_approved_criterion_removed_alongside_typo(self):
        self.configure_approvals()
        self.write("guide/start.md", "Fixed typo\n")
        self.write("specs/001-example/spec.md", "Status: approved\n")
        self.decision("manual", "--effect", "copy")

    def test_missing_or_unknown_effect_requires_approval(self):
        self.configure_approvals()
        self.decision("manual", "--planned", "guide/start.md")
        self.decision("manual", "--effect", "unclassified", "--planned", "guide/start.md")

    def test_medium_requires_criterion_and_test(self):
        self.configure_approvals()
        common = ("--effect", "internal behavior")
        paths = ("--planned", "src/parser/sort.py")
        self.decision("manual", *common, *paths)
        self.decision("manual", *common, "--criterion", "001-AC1", *paths)
        self.decision("automatic", *common, "--criterion", "001-AC1",
                      "--focused-test", "test_sort_by_name", *paths)

    def test_high_effect_takes_precedence_within_existing_file(self):
        self.configure_approvals()
        self.decision("manual", "--effect", "internal behavior", "--effect", "migration",
                      "--criterion", "001-AC1", "--focused-test", "test_sort_by_name",
                      "--planned", "src/parser/sort.py")

    def test_test_approval_preference_comes_from_pin(self):
        self.configure_approvals(requireHighRiskTestApproval=True)
        self.policy["requireHighRiskTestApproval"] = False
        self.write(".anchor/risk-policy.json", json.dumps(self.policy))
        self.commit("Change the test approval setting")
        data = self.decision("manual", "--effect", "copy")
        self.assertIs(data["requireHighRiskTestApproval"], True)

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
