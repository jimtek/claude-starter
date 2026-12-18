"""Exercise task coordination with disposable project and companion roots."""

import itertools
import json
import re
import shutil
from pathlib import Path
import subprocess
import tempfile
import unittest

from anchor_parallel import discover


def git(root, *args):
    return subprocess.check_output(["git", "-C", root, *args], text=True).strip()


class ProtectionTests(unittest.TestCase):
    root = Path(__file__).resolve().parents[1]
    scripts = ("scripts/anchor_parallel.py", "scripts/test_parallel.py")

    def copy_starter(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        copy = Path(temp.name)
        for name in ("README.md", "CLAUDE.md", "SPEC.md", "REVIEW.md", ".gitignore",
                     ".claude/settings.json", ".claude/skills", ".githooks", "tests/README.md",
                     "specs/_template", "docs", ".anchor/risk-policy.json", "scripts"):
            src = self.root / name
            dest = copy / name
            dest.parent.mkdir(parents=True, exist_ok=True)
            if src.is_dir():
                shutil.copytree(src, dest, symlinks=True)
            else:
                shutil.copy2(src, dest)
        return copy

    def check(self, copy, failure=None):
        result = subprocess.run(["scripts/check-starter.sh"], cwd=copy, text=True,
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        self.assertEqual(result.returncode, int(bool(failure)), result.stdout)
        if failure:
            self.assertIn(failure, result.stdout)

    def test_checker_requires_parallel_scripts(self):
        copy = self.copy_starter()
        for name in self.scripts:
            with self.subTest(name=name):
                path = copy / name
                saved = path.rename(path.with_suffix(".saved"))
                try:
                    self.check(copy, "missing file: " + name)
                finally:
                    saved.rename(path)
                self.check(copy)

    def test_checker_requires_parallel_script_edit_protections(self):
        copy = self.copy_starter()
        path = copy / ".claude/settings.json"
        original = path.read_text()
        for name in self.scripts:
            with self.subTest(name=name):
                rule = f"Edit(/{name})"
                settings = json.loads(original)
                ask = settings["permissions"]["ask"]
                self.assertIn(rule, ask)
                ask.remove(rule)
                path.write_text(json.dumps(settings))
                try:
                    self.check(copy, f"protected path: {rule} has no ask or deny rule")
                finally:
                    path.write_text(original)
                self.check(copy)

    def test_verification_runs_parallel_suite(self):
        workflow = (self.root / ".github/workflows/starter-checks.yml").read_text()
        jobs = dict(re.findall(r"^  (\w+):\n(.*?)(?=^  \w+:|\Z)", workflow, re.M | re.S))
        self.assertIn("        run: python3 scripts/test_parallel.py", jobs["verification"].splitlines())


class SelectionTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        base = Path(temp.name)
        self.project = base / "project"
        self.team = base / "team"
        for root in self.project, self.team:
            root.mkdir()
            git(root, "init", "-q")
        (self.project / "CLAUDE.md").write_text(
            "## Current work\n- Spec: specs/001-example\n- Task: T2\n")
        self.feature = self.project / "specs/001-example"
        self.feature.mkdir(parents=True)
        self.header = "# Example\n\nStatus: approved\nApproval: user\n\n"
        for name in "spec.md", "plan.md":
            (self.feature / name).write_text(self.header)
        self.tasks = self.feature / "tasks.md"
        self.write_tasks({"T1": "none", "T2": "T1", "T3": "T1", "T8": "T1", "T9": "T8"})

    def write_tasks(self, requirements, done=("T1",), files=None):
        lines = [self.header]
        for task, needs in requirements.items():
            lines.append(f"## {task}: Example")
            if needs is not None:
                lines.append(f"- Requires: {needs}")
            if files:
                lines.append(f"- Files: {files[task]}")
            lines.append("- Done: " + ("yes" if task in done else "no"))
        lines.extend(["## Reviews", "## Later", "## T99: Old idea", "- Done: no"])
        self.tasks.write_text("\n".join(lines) + "\n")
        self.assessments = {key: {} for key in requirements if key not in done}
        self.pairs = {pair: (True, "independent callers and checks")
                      for pair in itertools.combinations(self.assessments, 2)}

    def select(self, **options):
        inputs = dict(available=4, owners={}, assessments=self.assessments, pairs=self.pairs)
        inputs.update(options)
        return discover(self.project, **inputs)

    def test_discovery_in_both_layouts_preserves_files_and_refs(self):
        def snapshot():
            files = {p: p.read_bytes() if p.is_file() else None
                     for p in self.project.parent.rglob("*") if ".git" not in p.parts}
            return files, [git(r, "for-each-ref") for r in (self.project, self.team)]

        for companion in (False, True):
            with self.subTest(companion=companion):
                if companion:
                    (self.project / "docs").mkdir()
                    (self.project / "docs/adopted-repo.md").write_text("- Code repo: ../team\n")
                before = snapshot()
                result = self.select()
                self.assertEqual(before, snapshot())
                self.assertEqual(result["recommended"], ["T2", "T3", "T8"])
                self.assertIn("/anchor parallel start T2 T3 T8", result["commands"])
                self.assertIn("T8", str(result["blockers"]["T9"]))
                self.assertNotIn("T99", str(result))
                self.assertIn("independent callers", str(result["reasons"]))

    def test_capacity_and_limit_prioritize_downstream_work_then_task_order(self):
        self.write_tasks({"T2": "none", "T3": "none", "T7": "none", "T8": "none",
                          "T9": "T8", "T10": "T9"})
        self.assertEqual(self.select()["recommended"], ["T2", "T3", "T8"])
        for args in (dict(limit=2), dict(available=2), dict(available=2, limit=4)):
            with self.subTest(args=args):
                result = self.select(**args)
                self.assertEqual(result["recommended"], ["T2", "T8"])
                self.assertTrue(all(len(cmd.split()) <= 5 for cmd in result["commands"]))
        self.assertEqual(self.select(limit=4)["recommended"], ["T2", "T3", "T7", "T8"])

    def test_insufficient_workers_offer_a_real_single_build(self):
        for capacity in (0, 1):
            with self.subTest(capacity=capacity):
                result = self.select(available=capacity)
                self.assertEqual(result["recommended"], [])
                self.assertEqual(result["commands"], ["/anchor build T8"])
                self.assertIn("worker", str(result["blockers"]).lower())

    def test_older_tasks_respect_assessed_dependencies_decisions_and_ownership(self):
        self.write_tasks({"T2": None, "T3": None, "T8": None, "T9": None})
        self.assessments["T9"]["requires"] = ["T8"]
        self.assessments["T2"]["blockers"] = ["awaiting test approval"]
        result = self.select(owners={"T3": "worker A"})
        self.assertEqual(result["commands"], ["/anchor build T8"])
        for task, reason in [("T2", "test approval"), ("T3", "worker A"), ("T9", "T8")]:
            self.assertIn(reason, str(result["blockers"][task]))

    def test_shared_file_requires_verified_independence(self):
        self.write_tasks({"T5": "none", "T6": "T5", "T7": "T5"}, done=("T5",),
                         files={"T5": "base", "T6": "help.md", "T7": "help.md"})
        self.assertEqual(self.select(pairs={})["recommended"], [])
        self.assertEqual(self.select(pairs={("T6", "T7"): (True, "")})["recommended"], [])
        evidence = {("T7", "T6"): (True, "separate sections with individual and joint checks")}
        result = self.select(pairs=evidence)
        self.assertEqual(result["recommended"], ["T6", "T7"])
        self.assertIn("separate sections", str(result["reasons"]))

    def test_conflicting_contract_or_exclusive_test_resource_excludes_the_pair(self):
        self.write_tasks({"T2": "none", "T3": "none", "T8": "none"},
                         files={"T2": "api.py", "T3": "caller.py", "T8": "ui.py"})
        self.pairs["T2", "T3"] = False, "incompatible return contract"
        for task in ("T3", "T8"):
            self.assessments[task]["resources"] = ["test database"]
        result = self.select()
        self.assertEqual(result["commands"], ["/anchor parallel start T2 T8"])
        self.assertIn("return contract", str(result["blockers"]))
        self.assertIn("test database", str(result["blockers"]))

    def test_all_prerequisites_must_be_done_and_unknown_work_is_never_offered(self):
        self.write_tasks({"T1": "none", "T2": "T1", "T3": "T1, T2", "T4": "T90",
                          "T5": "none"})
        del self.assessments["T5"]
        result = self.select()
        self.assertEqual(result["commands"], ["/anchor build T2"])
        self.assertIn("T2", str(result["blockers"]["T3"]))
        self.assertIn("T90", str(result["blockers"]["T4"]))
        self.assertIn("T5", result["blockers"])
        self.assertEqual(self.select(owners={"T2": "worker B"})["commands"], [])

    def test_draft_approvals_and_ambiguous_task_records_stop_discovery(self):
        for name in ("spec.md", "plan.md", "tasks.md"):
            with self.subTest(name=name):
                path = self.feature / name
                text = path.read_text()
                path.write_text(text.replace("Status: approved", "Status: draft"))
                with self.assertRaises(ValueError):
                    self.select()
                path.write_text(text)
        self.tasks.write_text(self.tasks.read_text().replace("## T3:", "## T2:"))
        with self.assertRaises(ValueError):
            self.select()


if __name__ == "__main__":
    unittest.main()
