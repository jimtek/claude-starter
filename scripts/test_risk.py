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

    def test_shipped_policy_has_workflow_approvals_off(self):
        # A new project starts with manual approvals. Only the developer turns them on.
        shipped = SCRIPTS.parent / ".anchor/risk-policy.json"
        self.assertIs(json.loads(shipped.read_text())["workflowApprovals"], False)
        result = subprocess.run(["sh", str(SCRIPTS / "check-risk.sh"), "--validate", str(shipped)],
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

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

    def test_explicit_high_rule_protects_pointer(self):
        self.policy["rules"].append({"name": "always-ask", "repo": "project",
                                     "risk": "high", "paths": ["CLAUDE.md"]})
        self.configure_approvals()
        pointer = self.repo / "CLAUDE.md"
        pointer.write_text(pointer.read_text().replace("Task: T1", "Task: T2"))
        self.decision("manual", "--effect", "copy")

    def test_medium_requires_real_approved_criterion(self):
        self.configure_approvals()
        self.decision("manual", "--effect", "internal behavior", "--criterion", "001-AC10",
                      "--focused-test", "test_sort", "--planned", "src/parser/sort.py")

    def test_rewriting_existing_test_hash_requires_approval(self):
        self.configure_approvals()
        tasks = "specs/001-example/tasks.md"
        original = "Status: approved\n\n## T1: Sort\n- Test commit: 1234567\n- Done: no\n"
        self.write(tasks, original)
        self.commit("Record a test commit")
        self.start = self.git("rev-parse", "HEAD").strip()
        self.write(tasks, original.replace("1234567", "7654321"))
        self.decision("manual", "--feature", "specs/001-example", "--task", "T1",
                      "--effect", "copy")

    def test_missing_workflow_setting_preserves_manual_stages(self):
        self.policy["effects"] = {"copy": "low"}
        self.write(".anchor/risk-policy.json", json.dumps(self.policy))
        self.commit("Legacy policy")
        self.start = self.git("rev-parse", "HEAD").strip()
        self.decision("manual", "--planned", "guide/start.md", "--effect", "copy")

    def test_only_exact_review_append_can_advance(self):
        self.configure_approvals()
        path = "specs/001-example/tasks.md"
        prior = "- 2026-01-01, T1, round 1, at 1234567: 1 important"
        line = "- 2026-01-02, T1, round 2, at abcdef0: nothing to fix"
        previous = "# Tasks\nStatus: approved\n\n## Reviews\n" + prior + "\n\n## Later\n"
        self.write(path, previous)
        self.commit("Save previous review")
        self.start = self.git("rev-parse", "HEAD").strip()
        args = ("--effect", "copy", "--feature", "specs/001-example", "--review-line", line)
        updated = previous.replace(prior, prior + "\n" + line)
        self.write(path, updated)
        self.decision("automatic", *args)
        self.write(path, updated.replace("1 important", "nothing to fix"))
        self.decision("manual", *args)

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
