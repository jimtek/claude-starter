"""Test the merge check against disposable repos and a bare remote.
Run: python3 scripts/test_merge_check.py
"""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

SCRIPT = Path(__file__).with_name("merge_check.py").resolve()

CLAUDE = """# Project

## Current work
- Spec: specs/001-demo
- Task: T1
- Next: /anchor build T1

## Rules
- Keep it small.
"""


def git(repo, *args):
    return subprocess.check_output(
        ["git", "-C", str(repo), "-c", "user.name=Test",
         "-c", "user.email=test@example.invalid", "-c", "commit.gpgsign=false", *args],
        text=True, stderr=subprocess.STDOUT).strip()


def write(repo, path, text):
    file = Path(repo) / path
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(text)


def commit(repo, message="change"):
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", message)
    return git(repo, "rev-parse", "HEAD")


class MergeCheckTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.remote = root / "origin.git"
        subprocess.check_call(["git", "init", "-q", "--bare", "-b", "main", str(self.remote)])
        self.work = root / "work"
        self.other = root / "other"
        subprocess.check_call(["git", "clone", "-q", str(self.remote), str(self.work)],
                              stderr=subprocess.DEVNULL)
        git(self.work, "checkout", "-q", "-b", "main")
        write(self.work, "CLAUDE.md", CLAUDE)
        write(self.work, "docs/handoff.md", "Handoff\n")
        write(self.work, "src/app.py", "print('a')\n")
        commit(self.work, "base")
        git(self.work, "push", "-q", "origin", "main")
        subprocess.check_call(["git", "clone", "-q", str(self.remote), str(self.other)],
                              stderr=subprocess.DEVNULL)
        git(self.work, "checkout", "-q", "-b", "feat/demo")

    def advance_base(self, files):
        """Commit the files on main through the other clone and push."""
        for path, text in files.items():
            write(self.other, path, text)
        commit(self.other, "base moves")
        git(self.other, "push", "-q", "origin", "main")
        return git(self.other, "rev-parse", "HEAD")

    def feature(self, files):
        for path, text in files.items():
            write(self.work, path, text)
        return commit(self.work, "feature")

    def check(self, *extra, env=None):
        return subprocess.run(
            [sys.executable, str(SCRIPT), "check", "--base", "main", *extra],
            cwd=self.work, text=True, capture_output=True,
            env={**os.environ, **(env or {})})

    def result(self, *extra):
        run = self.check(*extra)
        self.assertEqual(run.returncode, 0, run.stderr)
        return json.loads(run.stdout)

    def state(self):
        return (git(self.work, "rev-parse", "HEAD"), git(self.work, "branch", "--show-current"),
                git(self.work, "status", "--porcelain"))

    def test_001_AC1_base_did_not_move(self):
        self.feature({"src/feature": "x\n"})
        before = self.state()
        found = self.result()
        self.assertEqual(found["status"], "clean")
        self.assertEqual(found["paths"], [])
        self.assertEqual(self.state(), before)

    def test_001_AC1_base_moved_without_conflict(self):
        self.feature({"src/feature": "x\n"})
        base = self.advance_base({"docs/other": "y\n"})
        before = self.state()
        found = self.result("--current-work")
        self.assertEqual(found["status"], "clean")
        self.assertEqual(found["base_sha"], base)
        self.assertEqual(self.state(), before)

    def test_001_AC1_check_keeps_uncommitted_work(self):
        self.feature({"src/feature": "x\n"})
        write(self.work, "docs/lesson.md", "lesson\n")
        before = self.state()
        self.assertEqual(self.result()["status"], "clean")
        self.assertEqual(self.state(), before)
        self.assertEqual((self.work / "docs/lesson.md").read_text(), "lesson\n")

    def test_001_AC1_fetch_fails(self):
        self.feature({"src/feature": "x\n"})
        git(self.work, "remote", "set-url", "origin", str(self.remote) + "-missing")
        run = self.check()
        self.assertNotEqual(run.returncode, 0)
        self.assertIn("fetch", run.stderr.lower())
        self.assertEqual(run.stdout, "")

    def test_001_AC1_git_older_than_2_38(self):
        self.feature({"src/feature": "x\n"})
        run = self.check(env={"MERGE_CHECK_GIT_VERSION": "2.37.1"})
        self.assertNotEqual(run.returncode, 0)
        self.assertIn("2.38", run.stderr)
        self.assertIn("2.37.1", run.stderr)
        self.assertEqual(run.stdout, "")

    def test_001_AC2_half_done_merge_stops(self):
        self.feature({"src/app.py": "print('feature')\n"})
        self.advance_base({"src/app.py": "print('base')\n"})
        git(self.work, "fetch", "-q", "origin")
        subprocess.run(["git", "-C", str(self.work), "merge", "--no-commit", "origin/main"],
                       capture_output=True)
        self.assertTrue((self.work / ".git/MERGE_HEAD").exists())
        run = self.check()
        self.assertNotEqual(run.returncode, 0)
        self.assertIn("in progress", run.stderr)
        self.assertEqual(run.stdout, "")

    def test_001_AC4_current_work_only(self):
        self.feature({"CLAUDE.md": CLAUDE.replace("- Task: T1", "- Task: T3")
                      .replace("build T1", "review")})
        self.advance_base({"CLAUDE.md": CLAUDE.replace("- Task: T1", "- Task: T2")})
        before = self.state()
        found = self.result("--current-work")
        self.assertEqual(found["status"], "current-work")
        self.assertEqual(found["paths"], ["CLAUDE.md"])
        self.assertEqual(self.state(), before)

    def test_001_AC4_handoff_conflicts(self):
        self.feature({"docs/handoff.md": "feature\n"})
        self.advance_base({"docs/handoff.md": "base\n"})
        before = self.state()
        found = self.result("--current-work")
        self.assertEqual(found["status"], "other")
        self.assertEqual(found["paths"], ["docs/handoff.md"])
        self.assertEqual(self.state(), before)

    def test_001_AC4_claude_line_outside_current_work(self):
        self.feature({"CLAUDE.md": CLAUDE.replace("Keep it small.", "Keep it tidy.")})
        self.advance_base({"CLAUDE.md": CLAUDE.replace("Keep it small.", "Keep it fast.")})
        found = self.result("--current-work")
        self.assertEqual(found["status"], "other")
        self.assertEqual(found["paths"], ["CLAUDE.md"])

    def test_001_AC4_current_work_and_another_file(self):
        self.feature({"CLAUDE.md": CLAUDE.replace("- Task: T1", "- Task: T3"),
                     "docs/handoff.md": "feature\n"})
        self.advance_base({"CLAUDE.md": CLAUDE.replace("- Task: T1", "- Task: T2"),
                          "docs/handoff.md": "base\n"})
        found = self.result("--current-work")
        self.assertEqual(found["status"], "other")
        self.assertEqual(found["paths"], ["CLAUDE.md", "docs/handoff.md"])

    def test_001_AC5_team_repo_source_conflict(self):
        self.feature({"src/app.py": "print('feature')\n"})
        self.advance_base({"src/app.py": "print('base')\n"})
        before = self.state()
        found = self.result()
        self.assertEqual(found["status"], "other")
        self.assertEqual(found["paths"], ["src/app.py"])
        self.assertEqual(self.state(), before)

    def test_001_AC5_without_the_flag_current_work_is_another_conflict(self):
        self.feature({"CLAUDE.md": CLAUDE.replace("- Task: T1", "- Task: T3")})
        self.advance_base({"CLAUDE.md": CLAUDE.replace("- Task: T1", "- Task: T2")})
        found = self.result()
        self.assertEqual(found["status"], "other")
        self.assertEqual(found["paths"], ["CLAUDE.md"])


if __name__ == "__main__":
    unittest.main()
