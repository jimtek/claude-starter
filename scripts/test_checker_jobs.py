"""Run the checker test harness on a small set of real and synthetic cases."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
RUNNER = Path("scripts/test-check-starter.sh")


def executable(path, text):
    path.write_text(text)
    path.chmod(0o755)


class CheckerJobs(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name).resolve()
        scripts = self.root / "scripts"
        scripts.mkdir()
        driver = ROOT / "scripts/checker_jobs.py"
        if driver.exists():
            shutil.copy2(driver, scripts)
        executable(scripts / "check-starter.sh", "#!/bin/sh\nexit 0\n")
        (self.root / "README.md").write_text("fixture\n")
        shutil.copytree(ROOT / ".githooks", self.root / ".githooks")
        skill = self.root / ".claude/skills/anchor"
        skill.mkdir(parents=True)
        (skill / "SKILL.md").write_text("name: anchor\n")

        # Keep the actual reporting, hook and command checks. Limit only the
        # fixture's input cases so a serial control does not take hours.
        suite = (ROOT / RUNNER).read_text()
        header = suite[:suite.index('section "Existing checks"')]
        hook = suite[suite.index("hook_case() {"):suite.index('hook_case "a commit on a branch"')]
        command = suite[suite.index('section "The /anchor command"'):suite.index("for pair in setup/")]
        summary = suite[suite.index("total=$((passed + failed))"):]
        self.cases = header + """
section "Basic"
for value in "a" "a " "a"; do
  run_case "repeat $value" pass ':'
done
section "Git hook"
""" + hook + command + summary
        executable(self.root / RUNNER, self.cases)

    def invoke(self, *args, root=None, **env):
        return subprocess.run([str(RUNNER), *args], cwd=root or self.root,
                              capture_output=True, text=True, env=dict(os.environ, **env))

    def test_inventory_matches_serial_cases(self):
        serial = self.invoke()
        self.assertEqual(serial.returncode, 0, serial.stdout + serial.stderr)
        expected = []
        for line in serial.stdout.splitlines():
            if line.startswith("  PASS  "):
                expected.append([len(expected) + 1, section, line[8:]])
            elif line and not line.startswith("All "):
                section = line
        self.assertEqual(expected, [[1, "Basic", "repeat a"], [2, "Basic", "repeat a "],
                                    [3, "Basic", "repeat a"], [4, "Git hook", "a commit on main"],
                                    [5, "The /anchor command", "/anchor is the only command a user can type"]])

        # Detect even an attempted copy, hook or typed-command check.
        tools = self.root / "bin"
        tools.mkdir()
        marker = self.root / "started"
        for name in ("cp", "git", "grep"):
            executable(tools / name, '#!/bin/sh\necho "$0" >> "$MARKER"\nexit 1\n')
        for root in (self.root, ROOT):
            result = self.invoke("--list", root=root, PATH=str(tools) + os.pathsep + os.environ["PATH"],
                                 MARKER=str(marker))
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertFalse(marker.exists(), marker.read_text() if marker.exists() else "")
            rows = [json.loads(line) for line in result.stdout.splitlines()]
            if root == self.root:
                self.assertEqual(rows, expected)
            else:
                self.assertEqual([row[0] for row in rows], list(range(1, len(rows) + 1)))
                for section, name in (("Existing checks", "the unchanged starter"),
                                      ("Git hook", "a commit on main"),
                                      ("The /anchor command", "/anchor is the only command a user can type"),
                                      ("Hotfix commits", "no hotfix line: Hotfix:   ")):
                    self.assertIn([section, name], [row[1:] for row in rows])

    def test_shards_partition_the_inventory(self):
        extra = """
section "Additional"
run_case "worker settings" pass '[ -z "${ANCHOR_TEAM_TEST_PATHS-}${ANCHOR_PATH_HISTORY-}${ANCHOR_UPGRADE_COMMIT-}" ]'
run_case "nested" pass 'scripts/test-check-starter.sh --match "only command a user can type"'
run_case "failure" pass 'false'
run_case "new" pass ':'
"""
        executable(self.root / RUNNER, self.cases.replace("total=$((passed + failed))",
                                                        extra + "total=$((passed + failed))"))
        settings = dict(ANCHOR_TEAM_TEST_PATHS="external", ANCHOR_PATH_HISTORY="external",
                        ANCHOR_UPGRADE_COMMIT="external")
        serial = self.invoke(**settings)
        self.assertEqual(serial.returncode, 1, serial.stdout)
        verdicts = [l for l in serial.stdout.splitlines() if l.startswith(("  PASS  ", "  FAIL  "))]
        self.assertEqual(len(verdicts), 9)
        self.assertEqual([l for l in verdicts if l.startswith("  FAIL")], ["  FAIL  failure"])
        for count in (1, 2, 4, 6, 8):
            for i in range(1, count + 1):
                group = f"{i}/{count}"
                result = self.invoke("--shard", group, **settings)
                expected = [f"[{j}]{verdicts[j-1]}" for j in range(i, 10, count)]
                self.assertEqual(result.returncode, int(any("  FAIL  " in s for s in expected)),
                                 (group, result.stdout, result.stderr))
                self.assertEqual([s for s in result.stdout.splitlines() if s.startswith("[")], expected)
                if "[8]  FAIL  failure" in expected:
                    self.assertIn("this case's change to the copy works", result.stdout)
        for bad in ("0/2", "1/0", "3/2", "1", "1/x", "1/2/3", "-1/2", "10/10"):
            result = self.invoke("--shard", bad)
            self.assertEqual(result.returncode, 2, bad)
            self.assertNotIn("  PASS  ", result.stdout)


if __name__ == "__main__":
    unittest.main()
