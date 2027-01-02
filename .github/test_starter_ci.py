"""Check the starter workflow without contacting GitHub."""
from collections import Counter
from fnmatch import fnmatchcase
from pathlib import Path
import json
import os
import re
import subprocess
import sys
import textwrap
import unittest

HERE = Path(__file__).resolve().parent
WORKFLOW = (HERE / "workflows/starter-checks.yml").read_text()
JOBS = dict(re.findall(r"^  (\w+):\n(.*?)(?=^  \w+:|\Z)", WORKFLOW.split("jobs:\n")[1], re.M | re.S))
CONTROLLERS = [f"controller_{i}" for i in range(1, 7)]
CHECKERS = [f"checker_{i}" for i in range(2, 7)]
REQUIRED = ["starter", *CHECKERS, "verification", "parallel", "lint", *CONTROLLERS]
GUARD = "github.repository == 'jimtek/claude-starter'"


class StarterCI(unittest.TestCase):
    def test_controller_partition(self):
        self.assertTrue((HERE / "controller_groups.py").is_file(), "missing controller groups")
        import controller_groups as ci
        import test_anchor_local
        suite = unittest.defaultTestLoader.loadTestsFromModule(test_anchor_local)
        expected = [test.id() for case in suite for test in case]
        self.assertEqual(len(ci.GROUPS), len(CONTROLLERS))
        actual = []
        for index, job in enumerate(CONTROLLERS, 1):
            self.assertIn(f"run: python3 .github/controller_groups.py {index}\n", JOBS[job])
            selected = list(ci.select(index, ci.GROUPS))
            self.assertTrue(selected)
            actual.extend(test.id() for test in selected)
        self.assertEqual(Counter(actual), Counter(expected))
        self.assertEqual(len(set(actual)), len(actual))
        first, *rest = ci.GROUPS
        for bad in (rest, [[], *rest], [first[1:], *rest], [first + first[:1], *rest]):
            with self.subTest(size=len(bad)), self.assertRaises(ValueError):
                ci.select(1, bad)

    def test_image_replacement_asks_in_each_form_of_the_command(self):
        rules = json.loads((HERE.parent / ".claude/settings.json").read_text())["permissions"]["ask"]
        rules = [rule[5:-1] for rule in rules if rule.startswith("Bash(")]
        image = "--replace-image sha256:" + "b" * 64
        for command in (f"python3 -IS /x/anchor_local.py upgrade h p t {image}",
                        f'python3 -IS "$source/scripts/anchor_local.py" upgrade h p t {image}',
                        f'echo "{{}}" | python3 "/x/anchor_local.py" upgrade h p t {image.replace(" ", "=")}',
                        f"python3 /x/anchor_local.py {image} upgrade h p t",
                        f'"$controller" upgrade h p t {image}'):
            with self.subTest(command=command):
                self.assertTrue(any(fnmatchcase(command, rule) for rule in rules))
        plain = 'python3 -IS "$source/scripts/anchor_local.py" upgrade h p t --source s --pin p'
        self.assertFalse(any(fnmatchcase(plain, rule) for rule in rules))

    def test_decisions_and_pull_requests_ask_in_each_form_of_the_command(self):
        rules = json.loads((HERE.parent / ".claude/settings.json").read_text())["permissions"]["ask"]
        rules = [rule[5:-1] for rule in rules if rule.startswith("Bash(")]
        controllers = ("/x/anchor_local.py", '"/x y/anchor_local.py"', '"$source/scripts/anchor_local.py"',
                       '"$controller"', "$controller", '"${controller}"')
        for controller in controllers:
            for action in ("decide", "pr"):
                for command in (f'python3 -IS {controller} {action} "$home" p t --base main',
                                f'python3 -IS {controller} --base main {action} "$home" p t',
                                f"echo '[]' | python3 {controller} {action} h p t --base main"):
                    with self.subTest(command=command):
                        self.assertTrue(any(fnmatchcase(command, rule) for rule in rules))
            for action in ("status", "review", "prove", "readiness", "upgrade"):
                command = f'python3 -IS {controller} {action} "$home" p t --base main'
                with self.subTest(command=command):
                    self.assertFalse(any(fnmatchcase(command, rule) for rule in rules))
        for command in ("gh pr view 5", "python3 scripts/test_pr_candidate.py", "git diff scripts/anchor_local.py",
                        "grep -n decide scripts/anchor_local.py", "python3 .github/controller_groups.py 1",
                        'git commit -m "Let the controller decide on a pr of the owner"'):
            with self.subTest(command=command):
                self.assertFalse(any(fnmatchcase(command, rule) for rule in rules))

    def test_documented_decision_and_pull_request_row_share_no_sentence(self):
        import controller_groups  # It adds the scripts folder to the path.
        import anchor_local
        rules = (HERE.parent / "docs/workflow.md").read_text().split("\n## The owner decides\n")[1].split("\n## ")[0]
        rows = re.findall(r"^ +(\| <what can happen> \|.*)$",
                          (HERE.parent / ".claude/skills/anchor/actions/pr.md").read_text(), re.M)
        self.assertEqual(len(rows), 2)
        form = re.search(r"`(parked <date>[^`]*)`", rules)
        self.assertIsNotNone(form, "rule 4 shows no form of a saved decision")
        words = {"<date>": "2026-12-31", "<what can happen>": "Two rows are lost", "<basis>": "one report",
                 "<estimate and basis>": "about 1% in 100 exports from one report",
                 "<why there is no estimate>": "nobody reported it", "<reason>": "few people export"}

        def fill(text):
            return re.sub("<[^>]+>", lambda match: words[match[0]], text)

        def refused(reason):
            record = f"- Accepted {'f' * 40} round 1 I1: {reason}"
            return [anchor_local.copies_private_record(HERE, "HEAD", fill(row), set(), set(), [record]) for row in rows]

        self.assertEqual(refused(fill(form[1])), [False, False])
        # The check still refuses a repeated sentence.
        self.assertEqual(refused("parked 2026-12-31. About 1% in 100 exports. Few people export."), [True, True])

    def test_suite_inventory_and_protections(self):
        self.assertEqual(set(JOBS), {*REQUIRED, "checks"})
        self.assertIn("on: pull_request\n", WORKFLOW)
        self.assertIn("permissions:\n  contents: read\n\n", WORKFLOW)
        for job in REQUIRED:
            steps = JOBS[job]
            self.assertIn(f"    if: {GUARD}\n", steps)
            self.assertNotIn("needs:", steps)
            self.assertIn("uses: actions/checkout@v7\n        with:\n          persist-credentials: false", steps)
        for job, commands in {
            "starter": ["git config core.hooksPath .githooks", "scripts/check-starter.sh",
                        "scripts/test-check-starter.sh", "python3 .github/test_starter_ci.py"],
            "parallel": ["run: python3 scripts/test_parallel.py"],
            "verification": ["python3 scripts/test_pr_candidate.py", "python3 scripts/test_risk.py",
                             "python3 scripts/test_merge_check.py", "CURRENT_REVIEW_INTRODUCTION",
                             "Keep the audit owner", "LocalTests.test_public_review_instructions_in_companion_drafts"],
            "lint": ["shellcheck scripts/*.sh .githooks/*", "VERSION: 1.7.12",
                     "SHA256: 8aca8db96f1b94770f1b0d72b6dddcb1ebb8123cb3712530b08cc387b349a3d8",
                     "sha256sum -c -", '"$RUNNER_TEMP/actionlint"'],
        }.items():
            for command in commands:
                self.assertIn(command, JOBS[job])

    def test_required_result(self):
        job = JOBS["checks"]
        self.assertIn(f"    if: always() && {GUARD}\n", job)
        needs = re.search(r"^    needs: \[(.+)\]$", job, re.M)
        self.assertIsNotNone(needs)
        self.assertCountEqual(needs[1].split(", "), REQUIRED)
        self.assertIn("RESULTS: ${{ toJSON(needs) }}", job)
        script = textwrap.dedent(job.split("run: |\n")[1])
        def passes(results):
            return subprocess.run(["bash", "-ec", script], env=dict(os.environ, RESULTS=json.dumps(results)),
                                  capture_output=True).returncode == 0

        complete = {key: {"result": "success"} for key in REQUIRED}
        self.assertTrue(passes(complete))
        self.assertFalse(passes({}))
        for key in REQUIRED:
            partial = complete.copy()
            del partial[key]
            self.assertFalse(passes(partial))
            for result in ("failure", "skipped", "cancelled", ""):
                with self.subTest(job=key, result=result):
                    self.assertFalse(passes({**partial, key: {"result": result}}))


if __name__ == "__main__":
    unittest.main()
