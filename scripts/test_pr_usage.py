#!/usr/bin/env python3
"""Tests scripts/pr_usage.py. Each case runs the script in a temporary project
with made-up Claude Code logs and a fake gh. Run: python3 scripts/test_pr_usage.py
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent
URL = "https://github.com/example/project/pull/"

# Answers `gh pr view [NUMBER] ...` from pr-NUMBER.json or pr-current.json.
FAKE_GH = """#!/bin/sh
[ "$1 $2" = "pr view" ] || { echo "unexpected: gh $*" >&2; exit 2; }
case ${3:-} in
  '' | -*) name=current ;;
  *) name=$3 ;;
esac
cat "$(dirname "$0")/pr-$name.json" 2>/dev/null && exit 0
echo "no pull requests found" >&2
exit 1
"""


def response(id, branch, uncached=1, write=10, read=100, output=1000, **message):
    """One logged response. The text must never reach pr-usage.md."""
    return {
        "type": "assistant",
        "gitBranch": branch,
        "message": {
            "id": id,
            "model": "claude-test",
            "content": [{"type": "text", "text": "PRIVATE TEXT"}],
            "usage": {
                "input_tokens": uncached,
                "cache_creation_input_tokens": write,
                "cache_read_input_tokens": read,
                "output_tokens": output,
            },
            **message,
        },
    }


def link(number, url=None):
    return {"type": "pr-link", "prNumber": number, "prUrl": url or f"{URL}{number}"}


class PrUsageTest(unittest.TestCase):
    before_run = None  # Called in the script's process just before it starts.

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name).resolve()
        self.project = base / "project"
        (self.project / "scripts").mkdir(parents=True)
        shutil.copy(SCRIPTS / "pr_usage.py", self.project / "scripts")
        self.saved = self.project / "pr-usage.md"
        self.config = base / "claude"
        folder = re.sub("[^A-Za-z0-9]", "-", str(self.project))
        self.logs = self.config / "projects" / folder
        self.logs.mkdir(parents=True)
        self.bin = base / "bin"
        self.bin.mkdir()
        (self.bin / "gh").write_text(FAKE_GH)
        (self.bin / "gh").chmod(0o755)
        self.pr("current", 6, "feature")
        self.pr(6, 6, "feature")
        self.pr(7, 7, "other")

    def pr(self, name, number, branch):
        (self.bin / f"pr-{name}.json").write_text(
            json.dumps({"number": number, "headRefName": branch, "url": f"{URL}{number}"})
        )

    def log(self, name, *entries):
        path = self.logs / f"{name}.jsonl"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("".join(json.dumps(e) + "\n" for e in entries))
        return path

    def run_script(self, *args):
        env = dict(
            os.environ,
            CLAUDE_CONFIG_DIR=str(self.config),
            PATH=f"{self.bin}{os.pathsep}{os.environ['PATH']}",
        )
        return subprocess.run(
            [sys.executable, str(self.project / "scripts" / "pr_usage.py"), *args],
            env=env, capture_output=True, text=True, preexec_fn=self.before_run,
        )

    def succeed(self, *args):
        result = self.run_script(*args)
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout

    def refuse(self, message, *args):
        """The script explains the problem and leaves pr-usage.md as it was."""
        before = self.saved.read_text() if self.saved.exists() else None
        result = self.run_script(*args)
        self.assertIn(message, result.stderr)
        self.assertNotIn("Traceback", result.stderr)
        self.assertNotEqual(result.returncode, 0)
        after = self.saved.read_text() if self.saved.exists() else None
        self.assertEqual(after, before)

    def row(self, number):
        """The PR's cells after the date: responses, then the four counts."""
        rows = [
            [cell.strip() for cell in line.strip("|").split("|")]
            for line in self.saved.read_text().splitlines()
            if line.startswith(f"| #{number} |")
        ]
        self.assertEqual(len(rows), 1, f"rows for #{number}")
        self.assertRegex(rows[0][2], r"^\d{4}-\d\d-\d\d$")
        return rows[0][1], rows[0][3:]

    # 1. What counts

    def test_counts_the_branch_and_keeps_the_four_counts_separate(self):
        self.log("a", response("m1", "feature"), response("m2", "feature", 2, 20, 200, 2000))
        self.log("b", response("m3", "feature"))
        self.succeed()
        self.assertEqual(self.row(6), ("feature", ["3", "4", "40", "400", "4.0K"]))

    def test_shortens_token_counts_but_not_responses(self):
        self.log("a", response("m1", "feature", 999, 53_842, 999_960, 11_673_471),
                 *(response(f"n{n}", "feature", 0, 0, 0, 0) for n in range(1200)))
        self.succeed()
        self.assertEqual(self.row(6)[1], ["1,201", "999", "53.8K", "1.0M", "11.7M"])

    def test_counts_head_and_main_only_in_linked_sessions(self):
        self.log("linked", response("m1", "HEAD"), response("m2", "main"), link(6))
        self.log("unlinked", response("m3", "HEAD"), response("m4", "main"))
        self.succeed()
        self.assertEqual(self.row(6)[1][0], "2")

    def test_leaves_out_other_branches_in_a_linked_session(self):
        self.log("a", link(6), response("m1", "feature"), response("m2", "other"))
        self.succeed()
        self.assertEqual(self.row(6)[1][0], "1")

    def test_a_link_to_another_pr_or_repository_does_not_count(self):
        self.log("a", link(7), response("m1", "main"))
        self.log("b", link(6, "https://github.com/example/else/pull/6"), response("m2", "main"))
        self.log("c", response("m3", "feature"))
        self.succeed()
        self.assertEqual(self.row(6)[1][0], "1")

    def test_counts_subagents_of_a_linked_session(self):
        self.log("a", link(6))
        self.log("a/subagents/agent-1", response("m1", "HEAD"))
        self.log("b/subagents/agent-2", response("m2", "HEAD"))
        self.succeed()
        self.assertEqual(self.row(6)[1][0], "1")

    def test_leaves_out_messages_claude_code_wrote_itself(self):
        self.log("a", response("m1", "feature"),
                 response("m2", "feature", 0, 0, 0, 0, model="<synthetic>"))
        self.succeed()
        self.assertEqual(self.row(6)[1][0], "1")

    def test_takes_a_pr_number(self):
        self.log("a", response("m1", "feature"), response("m2", "other"), response("m3", "other"))
        self.succeed("7")
        self.assertEqual(self.row(7)[0], "other")
        self.assertEqual(self.row(7)[1][0], "2")

    # 2. No double counting

    def test_counts_a_repeated_response_once(self):
        self.log("a", response("m1", "feature"), response("m1", "feature"))
        self.log("b", response("m1", "feature"))
        self.succeed()
        self.assertEqual(self.row(6)[1], ["1", "1", "10", "100", "1.0K"])

    # 3. Rerunning

    def test_rerunning_updates_only_that_pr(self):
        self.log("a", response("m1", "feature"), response("m2", "other"))
        self.succeed("6")
        self.succeed("7")
        other = self.row(7)
        self.log("b", response("m3", "feature"))
        self.succeed("6")
        self.assertEqual(self.row(6)[1][0], "2")
        self.assertEqual(self.row(7), other)

    def test_keeps_the_saved_row_when_old_logs_are_gone(self):
        self.log("a", *(response(f"m{n}", "feature") for n in range(1200)))
        self.succeed()
        before = self.saved.read_text()
        self.log("a", *(response(f"m{n}", "feature") for n in range(3)))
        self.assertIn("Kept the saved row for PR #6", self.succeed())
        self.assertEqual(self.saved.read_text(), before)

    # 4. Missing data

    def test_no_usage_found_is_not_saved_as_zero(self):
        self.log("a", response("m1", "other"))
        self.assertIn("No usage found for PR #6", self.succeed())
        self.assertFalse(self.saved.exists())

    def test_no_usage_found_keeps_a_saved_row(self):
        self.log("a", response("m1", "feature"))
        self.succeed()
        before = self.saved.read_text()
        self.log("a", response("m2", "other"))
        self.assertIn("Kept the saved row for PR #6", self.succeed())
        self.assertEqual(self.saved.read_text(), before)

    def test_explains_that_there_is_no_pr(self):
        self.log("a", response("m1", "feature"))
        self.succeed()
        self.refuse("Can't find the PR", "99")

    def test_explains_that_gh_is_missing(self):
        self.log("a", response("m1", "feature"))
        (self.bin / "gh").unlink()
        os_path = os.environ["PATH"]
        self.addCleanup(os.environ.__setitem__, "PATH", os_path)
        os.environ["PATH"] = str(self.bin)
        self.refuse("Can't run gh")

    def test_explains_that_there_are_no_logs(self):
        shutil.rmtree(self.logs)
        self.refuse("Can't read the Claude Code logs")

    def test_explains_that_the_log_format_changed(self):
        self.log("a", response("m1", "feature"))
        self.succeed()
        changed = response("m2", "feature")
        changed["message"]["usage"] = {"tokens": 5}
        self.log("b", changed)
        self.refuse("Can't read the Claude Code logs")

    def test_skips_a_line_that_is_still_being_written(self):
        path = self.log("a", response("m1", "feature"))
        with path.open("a") as f:
            f.write('{"type": "assis')
        self.succeed()
        self.assertEqual(self.row(6)[1][0], "1")

    def test_skips_a_line_cut_inside_a_character(self):
        path = self.log("a", response("m1", "feature"))
        with path.open("ab") as f:
            f.write(b'{"type": "assistant", "text": "caf\xc3\n')
            f.write(json.dumps(response("m2", "feature")).encode() + b"\n")
        self.succeed()
        self.assertEqual(self.row(6)[1][0], "2")

    def test_pr_0_is_not_the_current_pr(self):
        self.log("a", response("m1", "feature"))
        self.refuse("Can't find the PR", "0")

    # Saving

    def test_a_failed_save_keeps_every_row(self):
        self.log("a", response("m1", "feature"), response("m2", "other"))
        self.succeed("6")

        def limit_file_size():
            import resource
            resource.setrlimit(resource.RLIMIT_FSIZE, (50, 50))

        self.before_run = limit_file_size
        self.refuse("Can't save pr-usage.md", "7")
        self.assertEqual({p.name for p in self.project.iterdir()}, {"scripts", "pr-usage.md"})

    def test_git_ignores_the_temporary_file(self):
        lines = (SCRIPTS.parent / ".gitignore").read_text().splitlines()
        self.assertIn("/pr-usage.md.tmp", lines)

    def test_an_empty_file_gets_the_table_header(self):
        self.log("a", response("m1", "feature"))
        self.saved.write_text("")
        self.succeed()
        self.assertIn("| PR | Branch |", self.saved.read_text())

    def test_explains_that_a_saved_row_was_edited(self):
        self.log("a", response("m1", "feature"))
        for name, row in {
            "responses in K": "| #6 | feature | 2026-12-07 | 1.2K | 1 | 10 | 100 | 1.0K |",
            "extra column": "| #6 | feature | 2026-12-07 | 1 | 1 | 10 | 100 | 1.0K | my note |",
            "cut short": "| #6 | feature | 2026",
        }.items():
            with self.subTest(name):
                self.saved.write_text(row + "\n")
                self.refuse("Can't read the row for PR #6 in pr-usage.md")

    # 5. Privacy

    def test_saves_only_the_table(self):
        self.log("a", response("m1", "feature"))
        self.succeed()
        text = self.saved.read_text()
        self.assertIn(
            "| PR | Branch | Updated | Responses | Uncached input"
            " | Cache write | Cache read | Output |", text)
        self.assertNotIn("PRIVATE", text)

    def test_git_ignores_the_file(self):
        lines = (SCRIPTS.parent / ".gitignore").read_text().splitlines()
        self.assertIn("/pr-usage.md", lines)


if __name__ == "__main__":
    unittest.main()
