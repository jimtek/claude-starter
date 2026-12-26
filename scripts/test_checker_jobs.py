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


if __name__ == "__main__":
    unittest.main()
