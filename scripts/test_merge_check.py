"""Test the merge check against disposable repos and a bare remote.
Run: python3 scripts/test_merge_check.py
"""
import json
import os
from pathlib import Path
import shutil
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
        # The script commits with the repo's identity. A CI runner has none.
        git(self.work, "config", "user.name", "Test")
        git(self.work, "config", "user.email", "test@example.invalid")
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

    def test_registered_roots_protect_merge_discovery(self):
        host = self.work.parent / "host"
        host.mkdir()
        git(host, "init", "-q")
        marker = self.work.parent / "dispatch"
        policy = host / "policy"
        policy.write_text('#!/bin/sh\necho called >> "' + str(marker) + '"\nexec git "$@"\n')
        policy.chmod(0o700)
        roots = ["--registered-roots", str(self.other), str(self.work),
                 "--expected-head", git(self.work, "rev-parse", "HEAD")]
        for repo in (self.work, self.other):
            inside = repo / "policy"
            inside.write_bytes(policy.read_bytes())
            inside.chmod(0o700)
            run = self.check(*roots, "--git-policy", str(inside))
            self.assertNotEqual(run.returncode, 0)
            self.assertFalse(marker.exists())
            inside.unlink()
        run = self.check(*roots, "--git-policy", str(policy))
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertTrue(marker.exists())

    def test_no_policy_calls_from_checkout_before_merge(self):
        base = self.current_work_conflict()
        marker = self.work.parent / "called"
        tool = self.work / "policy"
        tool.write_text('#!/bin/sh\ntouch "' + str(marker) + '"\nexit 1\n')
        tool.chmod(0o700)
        alias = self.work.with_name(self.work.name.upper())
        if not alias.exists():
            alias.symlink_to(self.work, target_is_directory=True)
        run = self.merge(base, "--git-policy", str(alias / "policy"),
                         "--expected-head", git(self.work, "rev-parse", "HEAD"))
        self.assertNotEqual(run.returncode, 0)
        self.assertFalse(marker.exists())
        self.assertIn("trusted Git policy", run.stderr)

    def test_base_did_not_move(self):
        self.feature({"src/feature": "x\n"})
        before = self.state()
        found = self.result()
        self.assertEqual(found["status"], "clean")
        self.assertEqual(found["paths"], [])
        self.assertEqual(self.state(), before)

    def test_base_moved_without_conflict(self):
        self.feature({"src/feature": "x\n"})
        base = self.advance_base({"docs/other": "y\n"})
        before = self.state()
        found = self.result("--current-work")
        self.assertEqual(found["status"], "clean")
        self.assertEqual(found["base_sha"], base)
        self.assertEqual(self.state(), before)

    def test_check_keeps_uncommitted_work(self):
        self.feature({"src/feature": "x\n"})
        write(self.work, "docs/lesson.md", "lesson\n")
        before = self.state()
        self.assertEqual(self.result()["status"], "clean")
        self.assertEqual(self.state(), before)
        self.assertEqual((self.work / "docs/lesson.md").read_text(), "lesson\n")

    def test_concurrent_fetch_keeps_the_requested_base(self):
        # Complete the other fetch inside the first call, before it returns.
        head = self.feature({"topic": "feature"})
        expected = self.advance_base({"later": "base"})
        shim = self.work.parent / "git"
        real = shutil.which("git")
        marker = self.work.parent / "second"
        shim.write_text(f"""#!/bin/sh
set -e
"{real}" "$@"
if [ "$1" = fetch ]; then
  "{real}" fetch -q . HEAD
  "{real}" rev-parse FETCH_HEAD > "{marker}"
fi
""")
        shim.chmod(0o755)
        before = self.state()
        run = self.check(env=dict(os.environ, PATH=str(shim.parent) + os.pathsep + os.environ["PATH"]))
        self.assertEqual(marker.read_text().strip(), head)
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertEqual(json.loads(run.stdout)["base_sha"], expected)
        self.assertEqual(self.state(), before)
        git(self.other, "tag", "main", "HEAD^")
        git(self.other, "push", "origin", "refs/tags/main")
        self.assertEqual(self.result()["base_sha"], expected)

    def test_fetch_fails(self):
        self.feature({"src/feature": "x\n"})
        git(self.work, "remote", "set-url", "origin", str(self.remote) + "-missing")
        run = self.check()
        self.assertNotEqual(run.returncode, 0)
        self.assertIn("fetch", run.stderr.lower())
        self.assertEqual(run.stdout, "")

    def test_git_older_than_2_38(self):
        self.feature({"src/feature": "x\n"})
        run = self.check(env={"MERGE_CHECK_GIT_VERSION": "2.37.1"})
        self.assertNotEqual(run.returncode, 0)
        self.assertIn("2.38", run.stderr)
        self.assertIn("2.37.1", run.stderr)
        self.assertEqual(run.stdout, "")

    def test_half_done_merge_stops(self):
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

    def test_current_work_only(self):
        self.feature({"CLAUDE.md": CLAUDE.replace("- Task: T1", "- Task: T3")
                      .replace("build T1", "review")})
        self.advance_base({"CLAUDE.md": CLAUDE.replace("- Task: T1", "- Task: T2")})
        before = self.state()
        found = self.result("--current-work")
        self.assertEqual(found["status"], "current-work")
        self.assertEqual(found["paths"], ["CLAUDE.md"])
        self.assertEqual(self.state(), before)

    def test_handoff_conflicts(self):
        self.feature({"docs/handoff.md": "feature\n"})
        self.advance_base({"docs/handoff.md": "base\n"})
        before = self.state()
        found = self.result("--current-work")
        self.assertEqual(found["status"], "other")
        self.assertEqual(found["paths"], ["docs/handoff.md"])
        self.assertEqual(self.state(), before)

    def test_claude_line_outside_current_work(self):
        self.feature({"CLAUDE.md": CLAUDE.replace("Keep it small.", "Keep it tidy.")})
        self.advance_base({"CLAUDE.md": CLAUDE.replace("Keep it small.", "Keep it fast.")})
        found = self.result("--current-work")
        self.assertEqual(found["status"], "other")
        self.assertEqual(found["paths"], ["CLAUDE.md"])

    def test_current_work_and_another_file(self):
        self.feature({"CLAUDE.md": CLAUDE.replace("- Task: T1", "- Task: T3"),
                     "docs/handoff.md": "feature\n"})
        self.advance_base({"CLAUDE.md": CLAUDE.replace("- Task: T1", "- Task: T2"),
                          "docs/handoff.md": "base\n"})
        found = self.result("--current-work")
        self.assertEqual(found["status"], "other")
        self.assertEqual(found["paths"], ["CLAUDE.md", "docs/handoff.md"])

    def test_team_repo_source_conflict(self):
        self.feature({"src/app.py": "print('feature')\n"})
        self.advance_base({"src/app.py": "print('base')\n"})
        before = self.state()
        found = self.result()
        self.assertEqual(found["status"], "other")
        self.assertEqual(found["paths"], ["src/app.py"])
        self.assertEqual(self.state(), before)

    def test_without_the_flag_current_work_is_another_conflict(self):
        self.feature({"CLAUDE.md": CLAUDE.replace("- Task: T1", "- Task: T3")})
        self.advance_base({"CLAUDE.md": CLAUDE.replace("- Task: T1", "- Task: T2")})
        found = self.result()
        self.assertEqual(found["status"], "other")
        self.assertEqual(found["paths"], ["CLAUDE.md"])


    # merge: T2

    OURS = CLAUDE.replace("- Task: T1", "- Task: T3").replace("build T1", "build T3")
    THEIRS = CLAUDE.replace("- Task: T1", "- Task: T2").replace("build T1", "build T2")

    def merge(self, base_sha, *extra, env=None):
        return subprocess.run(
            [sys.executable, str(SCRIPT), "merge", "--base-sha", base_sha, *extra],
            cwd=self.work, text=True, capture_output=True,
            env={**os.environ, **(env or {})})

    def current_work_conflict(self, **base_files):
        """A Current work conflict, checked. Returns the tested base hash."""
        self.feature({"src/feature": "x\n", "CLAUDE.md": self.OURS})
        self.advance_base({"CLAUDE.md": self.THEIRS, **base_files})
        found = self.result("--current-work")
        self.assertEqual(found["status"], "current-work")
        return found["base_sha"]

    def merged(self, base_sha, *extra):
        run = self.merge(base_sha, *extra)
        self.assertEqual(run.returncode, 0, run.stderr)
        return json.loads(run.stdout)

    def assert_unchanged(self, before):
        self.assertEqual(self.state(), before)
        self.assertFalse((self.work / ".git/MERGE_HEAD").exists())

    def test_only_the_allowed_current_work_resolution_qualifies(self):
        import re
        starter = SCRIPT.parents[1]
        for item in ("scripts", ".claude/skills", "docs", "specs/_template", ".githooks", ".anchor"):
            shutil.copytree(starter / item, self.other / item, dirs_exist_ok=True)
        for item in (".claude/settings.json", "tests/README.md", ".gitignore", "README.md"):
            (self.other / item).parent.mkdir(exist_ok=True)
            shutil.copy2(starter / item, self.other / item)
        files = {item: re.sub(r"\{\{[A-Z_]+\}\}", "filled", (starter / item).read_text())
                 for item in ("SPEC.md", "CLAUDE.md", "REVIEW.md", "scripts/run-checks.sh")}
        files["SPEC.md"] = "Status: approved\n"
        self.advance_base(files)
        git(self.work, "pull", "--ff-only", "origin", "main")
        rules = files["CLAUDE.md"]
        self.feature({"CLAUDE.md": rules.replace("- Task: none", "- Task: T3")})
        base = self.advance_base({"CLAUDE.md": rules.replace("- Task: none", "- Task: T2")})
        self.result("--current-work")
        merged = self.merged(base, "--next", "/anchor review")["merge_sha"]

        def check(ok):
            before = (self.state(), git(self.work, "show-ref"), (self.work / ".git/index").read_bytes())
            run = subprocess.run(["scripts/check-starter.sh", "--portable"], cwd=self.work,
                                 capture_output=True, text=True, env=dict(os.environ, GIT_OPTIONAL_LOCKS="0"))
            self.assertEqual(run.returncode, 0 if ok else 1, run.stdout + run.stderr)
            self.assertIn("Workflow evidence verified" if ok else "is uncovered", run.stdout)
            self.assertEqual(before, (self.state(), git(self.work, "show-ref"), (self.work / ".git/index").read_bytes()))

        for change in ("- Task: T7", "- Task: T3\n- New instruction"):
            path = self.work / "CLAUDE.md"
            path.write_text(path.read_text().replace("- Task: T3", change))
            git(self.work, "commit", "-qam", "Alter resolution", "--amend")
            check(False)
            git(self.work, "reset", "-q", "--hard", merged)
            check(True)

    def test_merge_keeps_current_work_lines(self):
        base = self.current_work_conflict(**{"docs/other": "from base\n"})
        head = git(self.work, "rev-parse", "HEAD")
        found = self.merged(base)
        self.assertTrue(found["merged"])
        self.assertEqual(found["merge_sha"], git(self.work, "rev-parse", "HEAD"))
        self.assertEqual(git(self.work, "rev-parse", "HEAD^1", "HEAD^2").split(), [head, base])
        self.assertEqual((self.work / "CLAUDE.md").read_text(), self.OURS)
        self.assertEqual((self.work / "docs/other").read_text(), "from base\n")
        self.assertEqual(found["kept"], ["- Spec: specs/001-demo", "- Task: T3",
                                         "- Next: /anchor build T3"])
        self.assertEqual(git(self.work, "status", "--porcelain"), "")

    def test_merge_uses_the_tested_base_commit(self):
        base = self.current_work_conflict()
        self.advance_base({"docs/later": "later\n"})
        self.merged(base)
        self.assertEqual(git(self.work, "rev-parse", "HEAD^2"), base)
        self.assertFalse((self.work / "docs/later").exists())

    def test_another_conflict_in_the_real_merge_is_aborted(self):
        self.feature({"CLAUDE.md": self.OURS, "docs/handoff.md": "feature\n"})
        base = self.advance_base({"CLAUDE.md": self.THEIRS, "docs/handoff.md": "base\n"})
        git(self.work, "fetch", "-q", "origin")
        before = self.state()
        run = self.merge(base)
        self.assertNotEqual(run.returncode, 0)
        self.assertIn("CLAUDE.md", run.stderr)
        self.assertIn("docs/handoff.md", run.stderr)
        self.assertEqual(run.stdout, "")
        self.assert_unchanged(before)

    def test_merge_preserves_required_hook_refusal(self):
        base = self.current_work_conflict()
        policy = self.work.parent / "policy"
        policy.write_text('#!/bin/sh\nif [ "$1" = commit ]; then echo "policy refused" >&2; exit 1; fi\nexec git "$@"\n')
        policy.chmod(0o700)
        before = self.state()
        run = self.merge(base, "--git-policy", str(policy), "--expected-head",
                         git(self.work, "rev-parse", "HEAD"))
        self.assertNotEqual(run.returncode, 0)
        self.assertIn("policy refused", run.stderr)
        self.assertIn("aborted", run.stderr)
        self.assert_unchanged(before)

    def test_changed_git_inputs_stop_writes(self):
        base = self.current_work_conflict()
        before = self.state()
        policy = self.work.parent / "policy"
        policy.write_text('#!/bin/sh\nexec git "$@"\n')
        policy.chmod(0o700)
        run = self.merge(base, "--git-policy", str(policy), "--expected-head", "0" * 40)
        self.assertNotEqual(run.returncode, 0)
        self.assertIn("head changed", run.stderr)
        self.assert_unchanged(before)

    def test_hook_blocks_the_merge_commit(self):
        base = self.current_work_conflict()
        hook = self.work / ".git/hooks/pre-commit"
        hook.write_text("#!/bin/sh\necho 'blocked by the hook' >&2\nexit 1\n")
        hook.chmod(0o755)
        before = self.state()
        claude = (self.work / "CLAUDE.md").read_text()
        run = self.merge(base)
        self.assertNotEqual(run.returncode, 0)
        self.assertIn("blocked by the hook", run.stderr)
        self.assertEqual(run.stdout, "")
        self.assert_unchanged(before)
        self.assertEqual((self.work / "CLAUDE.md").read_text(), claude)

    def test_uncommitted_feature_work_stops(self):
        base = self.current_work_conflict()
        write(self.work, "src/feature", "unfinished\n")
        before = self.state()
        run = self.merge(base)
        self.assertNotEqual(run.returncode, 0)
        self.assertIn("src/feature", run.stderr)
        self.assertEqual(run.stdout, "")
        self.assert_unchanged(before)
        self.assertEqual((self.work / "src/feature").read_text(), "unfinished\n")

    def test_unrelated_uncommitted_file_stays(self):
        base = self.current_work_conflict()
        write(self.work, "docs/handoff.md", "a lesson\n")
        self.assertTrue(self.merged(base)["merged"])
        self.assertEqual((self.work / "docs/handoff.md").read_text(), "a lesson\n")
        self.assertEqual(git(self.work, "status", "--porcelain"), "M docs/handoff.md")

    def test_unrelated_uncommitted_file_the_merge_would_change(self):
        base = self.current_work_conflict(**{"docs/handoff.md": "from base\n"})
        write(self.work, "docs/handoff.md", "a lesson\n")
        before = self.state()
        run = self.merge(base)
        self.assertNotEqual(run.returncode, 0)
        self.assertIn("docs/handoff.md", run.stderr)
        self.assertEqual(run.stdout, "")
        self.assert_unchanged(before)
        self.assertEqual((self.work / "docs/handoff.md").read_text(), "a lesson\n")

    def test_half_done_merge_stops_the_merge(self):
        base = self.current_work_conflict()
        subprocess.run(["git", "-C", str(self.work), "merge", "--no-commit", base],
                       capture_output=True)
        self.assertTrue((self.work / ".git/MERGE_HEAD").exists())
        run = self.merge(base)
        self.assertNotEqual(run.returncode, 0)
        self.assertIn("in progress", run.stderr)
        self.assertEqual(run.stdout, "")

    def test_git_older_than_2_38_stops_the_merge(self):
        base = self.current_work_conflict()
        before = self.state()
        run = self.merge(base, env={"MERGE_CHECK_GIT_VERSION": "2.37.1"})
        self.assertNotEqual(run.returncode, 0)
        self.assertIn("2.38", run.stderr)
        self.assertIn("2.37.1", run.stderr)
        self.assert_unchanged(before)

    def test_second_run_does_not_merge_again(self):
        base = self.current_work_conflict()
        self.merged(base)
        before = self.state()
        found = self.merged(base)
        self.assertFalse(found["merged"])
        self.assert_unchanged(before)

    def test_merge_sets_next(self):
        base = self.current_work_conflict()
        self.merged(base, "--next", "/anchor review")
        committed = git(self.work, "show", "HEAD:CLAUDE.md")
        self.assertIn("- Spec: specs/001-demo\n- Task: T3\n- Next: /anchor review\n", committed)
        self.assertNotIn("build T", committed)
        self.assertEqual(git(self.work, "status", "--porcelain"), "")

    def test_merge_keeps_crlf_line_endings(self):
        crlf = {"base": CLAUDE.replace("\n", "\r\n").encode(),
                "ours": self.OURS.replace("\n", "\r\n").encode(),
                "theirs": self.THEIRS.replace("\n", "\r\n").encode()}
        (self.other / "CLAUDE.md").write_bytes(crlf["base"])
        commit(self.other, "base stores CRLF")
        git(self.other, "push", "-q", "origin", "main")
        git(self.work, "pull", "-q", "--ff-only", "origin", "main")
        (self.work / "CLAUDE.md").write_bytes(crlf["ours"])
        commit(self.work, "feature")
        (self.other / "CLAUDE.md").write_bytes(crlf["theirs"])
        commit(self.other, "base")
        git(self.other, "push", "-q", "origin", "main")
        found = self.result("--current-work")
        self.assertEqual(found["status"], "current-work")
        self.merged(found["base_sha"], "--next", "/anchor review")
        merged = subprocess.check_output(["git", "-C", str(self.work), "show", "HEAD:CLAUDE.md"])
        self.assertEqual(merged, crlf["ours"].replace(b"/anchor build T3", b"/anchor review"))

    def not_utf8_conflict(self):
        """A Current work conflict, and a CLAUDE.md line that isn't valid UTF-8."""
        (self.work / "CLAUDE.md").write_bytes(self.OURS.encode() + b"- Note: caf\xff\n")
        commit(self.work, "feature")
        return self.advance_base({"CLAUDE.md": self.THEIRS})

    def test_check_reports_a_claude_md_that_is_not_utf8(self):
        self.not_utf8_conflict()
        run = self.check("--current-work")
        self.assertNotEqual(run.returncode, 0)
        self.assertTrue(run.stderr.startswith("merge_check: "), run.stderr)
        self.assertNotIn("Traceback", run.stderr)
        self.assertEqual(run.stdout, "")

    def test_merge_aborts_on_an_error_after_it_starts(self):
        base = self.not_utf8_conflict()
        git(self.work, "fetch", "-q", "origin")
        before = self.state()
        run = self.merge(base)
        self.assertNotEqual(run.returncode, 0)
        self.assertTrue(run.stderr.startswith("merge_check: "), run.stderr)
        self.assertNotIn("Traceback", run.stderr)
        self.assertEqual(run.stdout, "")
        self.assert_unchanged(before)

    NOTES = CLAUDE + "\n## Notes\n- Next: ask about the logo\n"

    def start_from(self, text):
        """Make text the CLAUDE.md on main and in this branch."""
        self.advance_base({"CLAUDE.md": text})
        git(self.work, "pull", "-q", "--ff-only", "origin", "main")

    def test_next_line_outside_current_work(self):
        self.start_from(self.NOTES)
        self.feature({"CLAUDE.md": self.NOTES.replace("the logo", "the font")})
        self.advance_base({"CLAUDE.md": self.NOTES.replace("the logo", "the colors")})
        found = self.result("--current-work")
        self.assertEqual(found["status"], "other")
        self.assertEqual(found["paths"], ["CLAUDE.md"])

    def test_next_without_a_next_line_in_current_work(self):
        text = self.NOTES.replace("- Next: /anchor build T1\n", "")
        self.start_from(text)
        self.feature({"src/feature": "x\n", "CLAUDE.md": text.replace("- Task: T1", "- Task: T3")})
        self.advance_base({"CLAUDE.md": text.replace("- Task: T1", "- Task: T2")})
        found = self.result("--current-work")
        self.assertEqual(found["status"], "current-work")
        before = self.state()
        run = self.merge(found["base_sha"], "--next", "/anchor review")
        self.assertNotEqual(run.returncode, 0)
        self.assertTrue(run.stderr.startswith("merge_check: "), run.stderr)
        self.assertIn("Next", run.stderr)
        self.assertEqual(run.stdout, "")
        self.assert_unchanged(before)

    def test_next_changes_only_the_current_work_line(self):
        # Notes comes first, so the first Next line in the file isn't the Current work one.
        text = CLAUDE.replace("# Project\n", "# Project\n\n## Notes\n- Next: ask about the logo\n")
        self.start_from(text)
        self.feature({"src/feature": "x\n", "CLAUDE.md": text.replace("T1", "T3")})
        self.advance_base({"CLAUDE.md": text.replace("T1", "T2")})
        found = self.result("--current-work")
        self.assertEqual(found["status"], "current-work")
        self.merged(found["base_sha"], "--next", "/anchor review")
        merged = (self.work / "CLAUDE.md").read_text()
        self.assertIn("\n- Next: ask about the logo\n", merged)
        self.assertIn("\n- Task: T3\n- Next: /anchor review\n", merged)

    def test_merge_keeps_feature_lines_outside_the_conflict(self):
        # Git merges the base's Spec line on its own: only Next conflicts.
        ours = CLAUDE.replace("build T1", "build T3")
        self.feature({"src/feature": "x\n", "CLAUDE.md": ours})
        self.advance_base({"CLAUDE.md": CLAUDE.replace("specs/001-demo", "specs/009-fix")
                           .replace("build T1", "build T2")})
        found = self.result("--current-work")
        self.assertEqual(found["status"], "current-work")
        kept = self.merged(found["base_sha"], "--next", "/anchor review")["kept"]
        self.assertEqual(kept, ["- Spec: specs/001-demo", "- Task: T1",
                                "- Next: /anchor review"])
        self.assertEqual(git(self.work, "show", "HEAD:CLAUDE.md") + "\n",
                         ours.replace("/anchor build T3", "/anchor review"))

    def test_merge_without_shared_history_stops_with_a_message(self):
        git(self.other, "checkout", "-q", "--orphan", "unrelated")
        write(self.other, "CLAUDE.md", self.THEIRS)
        unrelated = commit(self.other, "no shared history")
        git(self.other, "push", "-q", "origin", "unrelated")
        self.feature({"src/feature": "x\n", "CLAUDE.md": self.OURS})
        git(self.work, "fetch", "-q", "origin")
        before = self.state()
        run = self.merge(unrelated)
        self.assertNotEqual(run.returncode, 0)
        self.assertTrue(run.stderr.startswith("merge_check: "), run.stderr)
        self.assertNotIn("Traceback", run.stderr)
        self.assertEqual(run.stdout, "")
        self.assert_unchanged(before)

    def test_failed_abort_says_to_check_the_checkout(self):
        base = self.current_work_conflict()
        hook = self.work / ".git/hooks/pre-commit"
        hook.write_text("#!/bin/sh\nexit 1\n")
        hook.chmod(0o755)
        stand_in = self.work.parent / "bin"
        stand_in.mkdir()
        (stand_in / "git").write_text(
            "#!/bin/sh\n"
            'if [ "$1" = merge ] && [ "$2" = --abort ]; then\n'
            "  echo 'abort refused' >&2\n  exit 1\nfi\n"
            f'exec "{shutil.which("git")}" "$@"\n')
        (stand_in / "git").chmod(0o755)
        run = self.merge(base, env={"PATH": f"{stand_in}{os.pathsep}{os.environ['PATH']}"})
        self.assertNotEqual(run.returncode, 0)
        self.assertTrue(run.stderr.startswith("merge_check: "), run.stderr)
        self.assertIn("merge --abort failed", run.stderr)
        self.assertIn("Check the checkout", run.stderr)
        self.assertNotIn("The merge was aborted", run.stderr)
        self.assertEqual(run.stdout, "")

    def test_merge_stops_before_overwriting_ignored_file(self):
        paths = ("secret.txt", "local-link", "local-dir")
        self.advance_base({".gitignore": "\n".join(paths) + "\n"})
        git(self.work, "pull", "--ff-only", "origin", "main")
        for path in paths:
            write(self.other, path, "tracked\n")
        git(self.other, "add", "-f", "--", *paths)
        base = self.current_work_conflict()

        secret = self.work / "secret.txt"
        secret.write_bytes(b"MY LOCAL SECRET\n")
        link = self.work / "local-link"
        link.symlink_to("missing-target")
        write(self.work, "local-dir/notes", "local notes\n")
        before = self.state()
        index = git(self.work, "write-tree")

        # Detect any attempt to start the merge before it can write files.
        stand_in = self.work.parent / "bin"
        stand_in.mkdir()
        wrapper = stand_in / "git"
        wrapper.write_text(
            "#!/bin/sh\n"
            'if [ "$1" = merge ]; then echo "unexpected merge" >&2; exit 1; fi\n'
            f'exec "{shutil.which("git")}" "$@"\n')
        wrapper.chmod(0o755)
        env = {"PATH": f"{stand_in}{os.pathsep}{os.environ['PATH']}"}
        for extra in ((), ("--next", "/anchor review")):
            with self.subTest(extra=extra):
                run = self.merge(base, *extra, env=env)
                self.assertNotEqual(run.returncode, 0)
                self.assertNotIn("unexpected merge", run.stderr)
                for path in paths:
                    self.assertIn(path, run.stderr)
                self.assertEqual(run.stdout, "")
                self.assert_unchanged(before)
                self.assertEqual(git(self.work, "write-tree"), index)
                self.assertEqual(secret.read_bytes(), b"MY LOCAL SECRET\n")
                self.assertEqual(os.readlink(link), "missing-target")
                self.assertEqual((self.work / "local-dir/notes").read_bytes(), b"local notes\n")

    def test_merge_refused_before_it_starts_says_nothing_was_merged(self):
        base = self.current_work_conflict()
        (self.work / ".git/index.lock").touch()
        before = self.state()
        run = self.merge(base)
        self.assertNotEqual(run.returncode, 0)
        self.assertTrue(run.stderr.startswith("merge_check: "), run.stderr)
        self.assertIn("Git refused the merge", run.stderr)
        self.assertIn("Nothing was merged.", run.stderr)
        self.assertNotIn("merge --abort failed", run.stderr)
        self.assertEqual(run.stdout, "")
        self.assert_unchanged(before)
        self.assertTrue((self.work / ".git/index.lock").exists())


if __name__ == "__main__":
    unittest.main()
