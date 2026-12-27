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

    def test_worker_results_and_cleanup(self):
        import time

        scratch = self.root / "scratch"
        scratch.mkdir()
        env = dict(TMPDIR=str(scratch))
        for count in ("1", "2"):
            done = self.invoke("--jobs", count, **env)
            self.assertEqual(done.returncode, 0, done.stderr)
            self.assertEqual(sorted(int(l[1:l.index("]")]) for l in done.stdout.splitlines()
                                    if l.startswith("[")), [1, 2, 3, 4, 5])
            self.assertIn("5 cases", done.stdout)
            self.assertIn("Slowest", done.stdout)
            self.assertIn("elapsed", done.stdout)
            self.assertEqual(list(scratch.iterdir()), [])
        for count in ("0", "-1", "many", "6"):
            self.assertEqual(self.invoke("--jobs", count, **env).returncode, 2)

        def pair(first):
            before, rest = self.cases.split('section "Basic"', 1)
            summary = rest[rest.index("total=$((passed + failed))"):]
            executable(self.root / RUNNER, before + 'section "Basic"\n' + first +
                       '\nrun_case "other" pass \':\'\n' + summary)

        pair("""run_case "first" pass 'false'""")
        bad = self.invoke("--jobs", "2", **env)
        self.assertEqual(bad.returncode, 1)
        self.assertIn("[1]  FAIL  first", bad.stdout)
        self.assertIn("Group 1/2", bad.stdout + bad.stderr)
        for body in ("exit 7", ":", 'pass_case first; pass_case first'):
            pair('if selected first; then ' + body + '; fi')
            bad = self.invoke("--jobs", "2", **env)
            self.assertNotEqual(bad.returncode, 0)
            self.assertIn("Group 1/2", bad.stdout + bad.stderr)
            self.assertEqual(list(scratch.iterdir()), [])

        # Keep a case open until the second run has finished. A timing-only
        # overlap would also pass if its process never started.
        marker = self.root / "pid"
        pair('''run_case "first" pass 'if [ -n "$HOLD" ]; then
            sh -c "echo \\$\\$ > \\"$HOLD\\"; exec sleep 60"
        fi' ''')
        with subprocess.Popen([str(RUNNER), "--jobs", "2"], cwd=self.root, text=True,
                              env=dict(os.environ, HOLD=str(marker), **env),
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT) as live:
            try:
                deadline = time.monotonic() + 10
                while not marker.exists() and live.poll() is None and time.monotonic() < deadline:
                    time.sleep(0.02)
                self.assertTrue(marker.exists())
                pid = int(marker.read_text())
                other = self.invoke("--jobs", "2", HOLD="", **env)
                self.assertEqual(other.returncode, 0, other.stderr)
                os.kill(pid, 0)
            finally:
                live.terminate()
                output, _ = live.communicate(timeout=10)
        self.assertNotEqual(live.returncode, 0, output)
        self.assertIn("Group 1/2", output)
        with self.assertRaises(ProcessLookupError):
            os.kill(pid, 0)
        self.assertEqual(list(scratch.iterdir()), [])
        self.assertEqual(self.invoke("--jobs", "2", HOLD="", **env).returncode, 0)

    def evidence_project(self):
        from test_pr_candidate import init, git, path_history_fixture
        repo = self.root / "project"
        init(repo)
        path_history_fixture(repo, repo)
        git(repo, "update-ref", "refs/remotes/origin/main", "HEAD")
        tools = self.root / "tools"
        tools.mkdir()
        for program in ("python3", "git", "awk"):
            executable(tools / program,
                       f'#!/bin/sh\necho {program} >> "$PROBE"\nexec "{shutil.which(program)}" "$@"\n')
        return repo, tools

    def evidence_calls(self, repo, tools):
        probe = self.root / "calls"
        probe.write_text("")
        env = dict(os.environ, PROBE=str(probe), PATH=str(tools) + os.pathsep + os.environ["PATH"])
        for key in ("ANCHOR_TEAM_TEST_PATHS", "ANCHOR_PATH_HISTORY", "ANCHOR_UPGRADE_COMMIT",
                    "ANCHOR_TEST_APPROVAL", "ANCHOR_CHECK_PLAN"):
            env.pop(key, None)
        result = subprocess.run(["scripts/check-starter.sh", "--portable"], cwd=repo,
                                env=env, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("Workflow evidence verified", result.stdout)
        return probe.read_text().splitlines(), result.stdout.splitlines()

    def test_batched_commit_paths(self):
        from test_pr_candidate import git
        repo, tools = self.evidence_project()
        expected = []
        counts = []
        name = 'é "two words".txt'
        for index in range(1, 56):
            if index == 2:
                git(repo, "mv", name, "renamed")
                paths = "renamed " + json.dumps(name, ensure_ascii=False)
            elif index == 3:
                git(repo, "rm", "-q", "renamed")
                paths = "renamed"
            else:
                (repo / name).write_text(str(index))
                git(repo, "add", name)
                paths = json.dumps(name, ensure_ascii=False)
            git(repo, "-c", "commit.gpgsign=false", "commit", "-qm", "Hotfix: path fixture")
            short = git(repo, "rev-parse", "--short", "HEAD")
            expected.insert(0, f"HOTFIX {short}, not verified, review it: {paths}")
            if index in (1, 10, 55):
                calls, lines = self.evidence_calls(repo, tools)
                self.assertEqual([line for line in lines if line.startswith("HOTFIX ")], expected)
                counts.append(calls.count("python3"))
        self.assertLess(counts[-1] - counts[0], 54, counts)

    def test_batched_task_evidence(self):
        from test_pr_candidate import git
        repo, tools = self.evidence_project()
        feature = repo / "specs/999-example"
        feature.mkdir()
        git(repo, "config", "commit.gpgsign", "false")
        approval = "Status: approved\nApproval: user\n"
        (feature / "spec.md").write_text(approval + "\n## Acceptance criteria\n- AC1: Count words.\n")
        (feature / "plan.md").write_text(approval)
        tasks = feature / "tasks.md"
        tests = repo / "new-tests"
        tests.mkdir()
        counts = []
        for n in range(1, 7):
            with tasks.open("a") as stream:
                if n == 1:
                    stream.write(approval)
                stream.write(f"\n## T{n}: Count\n- Criteria: AC1\n- Test commit: none\n- Done: no\n")
            git(repo, "add", "specs")
            git(repo, "commit", "-qm", "Approve work\n\nApproval: user")
            name = f"test_words_{n}"
            record = f"Test: {name} | Command: python3 new-tests/{name}.py"
            (tests / f"{name}.py").write_text(f"def {name}(): pass\n")
            git(repo, "add", "new-tests")
            git(repo, "commit", "-qm", f"Test words\n\nRed 999 T{n}: Criterion: AC1 | {record} | "
                "Revision: working tree | Expected: no count | Observed: 1 failure")
            tested = git(repo, "rev-parse", "HEAD")
            tasks.write_text(tasks.read_text().replace("Test commit: none", "Test commit: " + tested)
                             .replace("Done: no", "Done: yes"))
            (repo / "words").write_text(str(n))
            git(repo, "add", "specs", "words")
            git(repo, "commit", "-qm", f"Count words\n\nGreen 999 T{n}: {record} | Result: pass")
            if n in (1, 6):
                calls, lines = self.evidence_calls(repo, tools)
                self.assertEqual(len([line for line in lines if line.startswith("COVERED ")]), 2 * n)
                counts.append(calls.count("python3"))
        self.assertLess(counts[1] - counts[0], 5, counts)

    def test_batched_workflow_inputs(self):
        from test_pr_candidate import git
        repo, tools = self.evidence_project()
        guide = repo / "CLAUDE.md"
        original = guide.read_text()
        counts, notices = [], []
        for n in range(1, 11):
            folder = repo / "specs" / f"{n:03d}-example"
            folder.mkdir()
            for name in ("spec", "plan", "tasks"):
                (folder / (name + ".md")).write_text(f"# Example {n}\n\nStatus: draft\n")
            # Only two revisions change instructions. The rest change progress.
            text = original.replace("- Task: none", f"- Task: T{n}")
            if n == 4:
                text += "\nRead the guide.\n"
            guide.write_text(text)
            git(repo, "add", "specs", "CLAUDE.md")
            git(repo, "-c", "commit.gpgsign=false", "commit", "-qm", "Hotfix: update project")
            if n in (4, 5):
                short = git(repo, "rev-parse", "--short", "HEAD")
                notices.append(f"REVIEW {short}: loaded instructions: CLAUDE.md")
            if n in (1, 10):
                calls, lines = self.evidence_calls(repo, tools)
                observed = [line for line in lines if line.endswith("loaded instructions: CLAUDE.md")]
                self.assertEqual(observed, sorted(notices))
                counts.append((calls.count("git"), calls.count("awk")))
        # No separate Git process per document and another per parent and import.
        self.assertLess(counts[1][0] - counts[0][0], 9 * 10, counts)
        self.assertLess(counts[1][1] - counts[0][1], 9 * 8, counts)

    def workflow_pair(self, companion):
        from test_pr_candidate import commit, git, init, path_history_fixture

        folder = self.root / ("pair" if companion else "single")
        folder.mkdir()
        project = folder / "workflow"
        init(project)
        git(project, "symbolic-ref", "HEAD", "refs/heads/work")
        team = folder / "team" if companion else project
        if companion:
            init(team)
            (team / "app").write_text("original\n")
            commit(team)
        history = path_history_fixture(project, team)["versions"][-1]
        git(project, "config", "core.hooksPath", ".githooks")
        git(team, "update-ref", "refs/remotes/origin/main", history["code"])
        git(team, "update-ref", "refs/anchor/base", history["code"])
        env = {k: v for k, v in os.environ.items() if not k.startswith("ANCHOR_")}
        env.update(ANCHOR_PATH_HISTORY=json.dumps([history]), ANCHOR_TEAM_TEST_PATHS="new-tests/**",
                   ANCHOR_WORKFLOW_REVISION=history["workflow"])
        return project, team, history, env

    def test_recovery_requires_successful_path_check(self):
        from test_pr_candidate import commit, git

        tools = self.root / "fault"
        tools.mkdir()
        executable(tools / "git", """#!/bin/sh
case " $* " in
  *" diff-tree "*" $TESTED "*)
    case $FAULT in
      empty) exit 128 ;;
      partial) printf 'new-tests/one.py\\000'; exit 128 ;;
    esac ;;
  *" merge-base --is-ancestor $BOUNDARY $TESTED "*)
    if [ "$FAULT" = ancestry ]; then exit 128; fi ;;
esac
exec "$REAL_GIT" "$@"
""")
        for companion in (False, True):
            project, team, history, env = self.workflow_pair(companion)
            feature = project / "specs/999-example"
            feature.mkdir()
            header = "Status: approved\nApproval: user\n"
            (feature / "plan.md").write_text(header)
            (feature / "spec.md").write_text(header + "\n## Criteria\n- AC1: Count words.\n")
            tasks = feature / "tasks.md"
            tasks.write_text(header + "\n## T1: Count\n- Criteria: AC1\n- Test commit: none\n- Done: no\n")
            git(project, "add", "specs")
            git(project, "-c", "commit.gpgsign=false", "commit", "-qm", "Approve\n\nApproval: user")
            approval = git(project, "rev-parse", "HEAD")
            (team / "new-tests").mkdir()
            (team / "new-tests/one.py").write_text("def test_words(): pass\n")
            tested = commit(team)
            (team / "words").write_text("count")
            built = commit(team)
            tasks.write_text(tasks.read_text().replace("none", tested).replace("Done: no", "Done: yes"))
            test, command, reason = "test_words", "python3 new-tests/one.py", "published work"
            key = "999 T1"
            git(project, "add", "specs")
            git(project, "-c", "commit.gpgsign=false", "commit", "-qm",
                f"Recover\n\nRecovered {key}: Test: {test} | Command: {command} | Earlier: {tested} | "
                f"Failure: 1 failure | Later: {built} | Result: pass | Decision: accepted, {reason}")
            entry = dict(test=test, command=command)
            recovery = dict(before=dict(entry, revision=tested, status=1, count=1, failure="count"),
                            after=dict(entry, revision=built, status=0, count=1), expected="count",
                            decision=dict(accepted=True, task=key, revision=built, reason=reason))
            scope = dict(workflow=approval, code=history["code"], implementation=built)
            env.update(ANCHOR_CHECK_PLAN=json.dumps({key: dict(entry, recovery=recovery, scope=scope)}),
                       REAL_GIT=shutil.which("git"), PATH=str(tools) + os.pathsep + env["PATH"],
                       TESTED=tested, BOUNDARY=history["code"])
            covered = "COVERED " + git(team, "rev-parse", "--short", tested)
            protected = ("--protected-evidence", history["code"], os.path.relpath(team, project))
            cases = [((), "empty"), (("--portable",), "partial"), (protected, "ancestry")]
            if companion:
                cases.append((("--portable",), "late"))
            for args, fault in cases:
                with self.subTest(companion=companion, fault=fault):
                    for problem in (fault, ""):
                        settings = dict(env, FAULT=problem)
                        if problem == "late":
                            settings["ANCHOR_PATH_HISTORY"] = json.dumps([dict(history, code=tested)])
                        result = subprocess.run(["scripts/check-starter.sh", *args], cwd=project,
                                                env=settings, text=True, capture_output=True)
                        output = result.stdout
                        self.assertEqual(result.returncode, int(bool(problem)), output + result.stderr)
                        self.assertEqual(covered in output, not problem, output)
                        self.assertEqual("Workflow evidence verified" in output, not problem, output)
                        self.assertEqual("anchor-evidence-v2" in output,
                                         not problem and "--protected-evidence" in args, output)
                        if problem:
                            self.assertIn("  Correct: ", output)
                            self.assertIn("  Next: ", output)

    def test_permission_entries_keep_json_boundaries(self):
        project, _, _, env = self.workflow_pair(False)
        plain = self.root / "plain"
        shutil.copytree(project, plain, symlinks=True, ignore=shutil.ignore_patterns(".git"))
        settings = plain / ".claude/settings.json"
        original = settings.read_text()
        tools = self.root / "tools"
        tools.mkdir()
        for program in "sh python3 git dirname awk grep wc find sed sort tr cut head tail cat".split():
            (tools / program).symlink_to(shutil.which(program))

        def run(rules, *args):
            data = json.loads(original)
            data["permissions"] = rules
            settings.write_text(json.dumps(data))
            result = subprocess.run(["scripts/run-checks.sh", *args], cwd=plain, env=env,
                                    text=True, capture_output=True)
            self.assertNotIn("private-marker", result.stdout + result.stderr)
            return result.returncode, result.stdout.splitlines().count("project-ran")

        for parser in ("python", "jq"):
            if parser == "jq" and not shutil.which("jq"):
                continue
            env["PATH"] = str(tools) if parser == "python" else os.environ["PATH"]
            for group, rule in (("deny", "Read(.env)"), ("deny", "Bash(gh pr merge *)"),
                                ("ask", "Bash(git push *)"), ("ask", "Edit(/scripts/check-starter.sh)")):
                with self.subTest(parser=parser, rule=rule):
                    rules = json.loads(original)["permissions"]
                    rules[group].remove(rule)
                    rules[group].append("private-marker\n" + group + " " + rule)
                    self.assertEqual(run(rules, "--readiness"), (1, 0))
                    rules[group].pop()
                    self.assertEqual(run(rules), (1, 0))
                    rules[group].append(rule)
                    self.assertEqual(run(rules, "--readiness"), (0, 1))
            for invalid in ("private-marker", [None], ["Bash(ls *)"]):
                with self.subTest(parser=parser, invalid=invalid):
                    rules = json.loads(original)["permissions"]
                    rules["allow"] = invalid
                    self.assertEqual(run(rules), (1, 0))
            rules = json.loads(original)["permissions"]
            rules["deny"].remove("Read(.env)")
            rules["ask"].append("Read(.env)")
            self.assertEqual(run(rules), (1, 0))
            rules["deny"].append("Read(.env)")
            edit = "Edit(/scripts/check-starter.sh)"
            rules["ask"].remove(edit)
            rules["deny"].extend([edit, "Read(private notes/**)"])
            self.assertEqual(run(rules), (0, 2))

    def test_temporary_import_history(self):
        from test_pr_candidate import commit, git

        tools = self.root / "history"
        tools.mkdir()
        executable(tools / "git", """#!/bin/sh
case " $* " in *" log "*" -- $UNREADABLE "*) exit 128 ;; esac
exec "$REAL_GIT" "$@"
""")
        for companion in (False, True):
            project, team, history, env = self.workflow_pair(companion)
            note = "docs/decisions/guide.md"
            child = "docs/decisions/child.md"
            (project / "docs/handoff.md").write_text(
                "@decisions/guide.md\n@docs/decisions/guide.md\n@absent.md\n")
            commit(project)
            (project / note).write_text("@child.md\n@docs/handoff.md\n")
            added = commit(project)
            (project / child).write_text("private-marker\n")
            first = commit(project)
            (project / child).write_text("changed\n")
            second = commit(project)
            (project / child).write_text("private-marker\n")
            third = commit(project)
            (project / child).unlink()
            deleted = commit(project)
            (project / note).unlink()
            removed = commit(project)
            expected = [f"REVIEW {git(project, 'rev-parse', '--short', rev)}: loaded instructions: {path}"
                        for path, changes in [(note, [added, removed]), (child, [first, second, third, deleted])]
                        for rev in sorted(changes)]

            def check(*args, **overrides):
                result = subprocess.run(["scripts/check-starter.sh", *args], cwd=project, text=True,
                                        capture_output=True, env=dict(env, **overrides))
                self.assertNotIn("private-marker", result.stdout + result.stderr)
                return result

            protected = ("--protected-evidence", history["code"], os.path.relpath(team, project))
            broken = check(*protected, PATH=str(tools) + os.pathsep + env["PATH"],
                           REAL_GIT=shutil.which("git"), UNREADABLE=child)
            with self.subTest(companion=companion, mode="failed history"):
                self.assertEqual(broken.returncode, 1, broken.stdout)
                self.assertIn("cannot read loaded instructions", broken.stdout)
                self.assertNotIn("anchor-evidence-v2", broken.stdout)
            for args in [(), ("--portable",), protected]:
                with self.subTest(companion=companion, mode=args[:1]):
                    result = check(*args)
                    self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                    self.assertIn("Workflow evidence verified", result.stdout)
                    lines = [line for line in result.stdout.splitlines()
                             if "loaded instructions: docs/decisions/" in line]
                    self.assertEqual(lines, expected)
                    self.assertNotIn("loaded instructions: absent.md", result.stdout)
                    self.assertEqual("anchor-evidence-v2" in result.stdout, args == protected)

    def test_document_batch_memory(self):
        from test_pr_candidate import commit

        project, _, history, _ = self.workflow_pair(False)
        # Profile just the checker's document process, independent of Git and the test driver.
        source = (project / "scripts/check-starter.sh").read_text()
        reader = source.split("documents() {", 1)[1].split("<<'PY'\n", 1)[1].split("\nPY\n", 1)[0]
        program = ("import tracemalloc, subprocess, pathlib, re, sys\ntracemalloc.start()\n"
                   + reader + "\nprint(tracemalloc.get_traced_memory()[1])")

        def measure(*args):
            result = subprocess.check_output(["python3", "-I", "-c", program, *args],
                                             cwd=project, text=True)
            return int(result.splitlines()[-1])

        size = 16384
        guide = project / "CLAUDE.md"
        base = guide.read_text()
        peaks = {"snapshot": [], "history": []}
        for i in range(1, 65):
            content = f"{i} " + "x" * size + "\n"
            folder = project / f"specs/{i:03d}-sample"
            folder.mkdir()
            (folder / "spec.md").write_text("Status: draft\n" + content)
            (folder / "plan.md").write_text("Status: draft\n" + "y" * size)
            guide.write_text(base + content)
            (project / "docs/handoff.md").write_text(content)
            tip = commit(project)
            if i in (8, 64):
                dest = self.root / f"snapshot-{i}"
                peaks["snapshot"].append(measure("snapshot", dest, tip, "yes"))
                peaks["history"].append(measure(history["workflow"], tip))
                files = list((dest / "specs").glob("*/*.md"))
                self.assertEqual(len(files), 2 * i)
                for copy in files:
                    self.assertEqual(copy.read_bytes(), (project / copy.relative_to(dest)).read_bytes())
        for mode, (small, large) in peaks.items():
            with self.subTest(mode=mode):
                # Allow metadata growth, but not a copy of all 56 additional distinct documents.
                self.assertLess(large - small, 56 * size // 2, (small, large))

    def test_upgrade_includes_checker_driver(self):
        # Exercise the real upgrade fixture without changing the serial suite.
        checker = ROOT / "scripts/check-starter.sh"
        self.assertLessEqual(checker.stat().st_size, 130497)
        source = (ROOT / RUNNER).read_text()
        boundary = 'section "Upgrade coverage boundary"'
        case = """
section "Checker driver upgrade"
run_case "validate both checker files and reject a lookalike" pass '
    project && base=$(git rev-parse HEAD) &&
    upgrade scripts/checker_jobs.py scripts/test_checker_jobs.py && verified &&
    git update-ref refs/anchor/base "$base" &&
    validator=$(git show "$base:scripts/check-starter.sh") &&
    ! sh -c "$validator" checker --protected-evidence "$base" . > "$tmp/refusal" &&
    grep -Fq "is uncovered" "$tmp/refusal" &&
    ANCHOR_UPGRADE_COMMIT=$(git rev-parse HEAD) sh -c "$validator" checker --protected-evidence "$base" . &&
    git update-ref -d refs/anchor/base &&
    git reset -q --hard "$base" &&
    upgrade scripts/checker_jobs.py scripts/test_checker_jobs.py scripts/checker_jobs_local.py &&
    refused "commit coverage: $(short) is uncovered: scripts/checker_jobs_local.py" &&
    git reset -q --hard "$base" && upgrade scripts/checker_jobs.py scripts/test_checker_jobs.py &&
    verified'
"""
        suite = self.root / "upgrade.sh"
        suite.write_text(source.replace(boundary, case + boundary, 1))
        result = subprocess.run(["sh", "-c", '. "$SUITE"', str(RUNNER), "--match",
                                 "Checker driver upgrade"], cwd=ROOT, capture_output=True,
                                text=True, env=dict(os.environ, SUITE=str(suite)))
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("All 1 cases passed", result.stdout)

    def test_required_checker_assignments(self):
        import re
        import runpy
        import checker_jobs

        ci = runpy.run_path(str(ROOT / ".github/test_starter_ci.py"))
        jobs = ci["JOBS"]
        groups = ["starter"] + [f"checker_{i}" for i in range(2, 7)]
        expected = {name: [f"--shard {i}/6"] for i, name in enumerate(groups, 1)}
        actual = {}
        for name, steps in jobs.items():
            calls = re.findall(r"(?m)^\s*(?:- )?run: scripts/test-check-starter\.sh(.*)$", steps)
            if calls:
                actual[name] = [args.strip() for args in calls]
                self.assertNotIn("continue-on-error", steps)
        self.assertEqual(actual, expected)
        self.assertIn("python3 -B scripts/test_checker_jobs.py", jobs["starter"])
        self.assertEqual(ci["CONTROLLERS"], [f"controller_{i}" for i in range(1, 7)])
        required = groups + ci["CONTROLLERS"] + ["verification", "parallel", "lint"]
        self.assertCountEqual(ci["REQUIRED"], required)
        self.assertEqual(set(jobs), {*required, "checks"})

        rows = checker_jobs.inventory()
        selected = []
        for calls in actual.values():
            i, count = map(int, calls[0].split()[1].split("/"))
            selected.extend(checker_jobs.positions(rows, i, count))
        self.assertEqual(sorted(selected), rows)

    def test_python_worker_interruption(self):
        import contextlib
        import signal
        import sys
        import time

        helper = self.root / "helper.py"
        helper.write_text("""from pathlib import Path
import sys
sys.path.insert(0, str(Path.cwd() / "scripts"))
from checker_jobs import run_python_suite
if __name__ == "__main__":
    sys.exit(run_python_suite(Path(sys.argv[1]), int(sys.argv[2])))
""")
        suite = self.root / "scripts/test_hold.py"
        suite.write_text("""import os, subprocess, tempfile, time, unittest
from pathlib import Path

class Hold(unittest.TestCase):
    def hold(self):
        key = os.environ['TRIAL']
        if key == 'retry':
            return
        repo = tempfile.mkdtemp()
        subprocess.run(['git', 'init', '-q', repo], check=True)
        child = subprocess.Popen(['sleep', '40'])
        pid = os.getpid()
        marker = Path(f'{key}-{pid}.tmp')
        marker.write_text(f'{pid} {child.pid} {repo}')
        marker.rename(marker.with_suffix('.ready'))
        try:
            while not Path(key + '.release').exists():
                time.sleep(0.01)
            Path(key + '.completed').touch()
        finally:
            child.terminate()
            child.wait()

    def test_one(self):
        self.hold()

    def test_two(self):
        if int(os.environ['COUNT']) > 1:
            self.hold()
""")
        def start(key, count):
            return subprocess.Popen([sys.executable, "-B", helper, suite, str(count)], cwd=self.root,
                                    env=dict(os.environ, TRIAL=key, COUNT=str(count)),
                                    start_new_session=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

        def ready(key, count):
            deadline = time.monotonic() + 10
            while time.monotonic() < deadline:
                files = list(self.root.glob(f"{key}-*.ready"))
                if len(files) == count:
                    return [p.read_text().split(" ", 2) for p in files]
                time.sleep(0.02)
            self.fail("missing held workers")

        for count in (1, 2):
            for sig in (signal.SIGTERM, signal.SIGINT):
                key = f"held-{count}-{sig}"
                other = "other-" + key
                processes = []
                try:
                    target = start(key, count)
                    processes.append(target)
                    held = ready(key, count)
                    independent = start(other, 1)
                    processes.append(independent)
                    survivor = ready(other, 1)[0]
                    for pid, child, repo in held:
                        self.assertTrue((Path(repo) / ".git").is_dir())
                    target.send_signal(sig)
                    self.assertNotEqual(target.wait(timeout=10), 0)
                    for pid, child, repo in held:
                        for owned in (pid, child):
                            with self.assertRaises(ProcessLookupError):
                                os.kill(int(owned), 0)
                        self.assertFalse(Path(repo).exists())
                    self.assertFalse((self.root / (key + ".completed")).exists())
                    os.kill(int(survivor[0]), 0)
                    (self.root / (other + ".release")).touch()
                    self.assertEqual(independent.wait(timeout=10), 0)
                    self.assertTrue((self.root / (other + ".completed")).exists())
                    self.assertEqual(start("retry", count).wait(timeout=10), 0)
                finally:
                    for proc in processes:
                        with contextlib.suppress(ProcessLookupError):
                            os.killpg(proc.pid, signal.SIGKILL)
                        proc.wait(timeout=5)
                    for name in (key, other):
                        for marker in self.root.glob(name + "-*.ready"):
                            repo = Path(marker.read_text().split(" ", 2)[2])
                            if repo.is_dir() and repo.parent.resolve() == Path(tempfile.gettempdir()).resolve():
                                shutil.rmtree(repo)

    def test_candidate_suite_and_budget(self):
        import sys

        # Launch outside the candidate script directory, like a separate runner.
        scripts = self.root / "scripts"
        suite = scripts / "test_sample.py"
        (scripts / "control.py").write_text("source = 'candidate'\n")
        other = self.root / "other"
        other.mkdir()
        (other / "control.py").write_text("source = 'installed'\n")
        runner = other / "runner.py"
        runner.write_text("""from pathlib import Path
import sys
sys.path.insert(0, str(Path.cwd() / 'scripts'))
from checker_jobs import run_python_suite
if __name__ == '__main__':
    sys.exit(run_python_suite(Path(sys.argv[1]), int(sys.argv[2])))
""")
        events = self.root / "events"
        source = """from pathlib import Path
import os, unittest, control

def record(label):
    with Path("events").open("a") as sink:
        print(os.getpid(), label, file=sink)

class Shared(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        record('start')
    @classmethod
    def tearDownClass(cls):
        record('end')
    def test_one(self):
        record(self.id())
        self.assertEqual(control.source, 'candidate')
    def test_two(self):
        record(self.id())

class Independent(unittest.TestCase):
    def test_three(self):
        record(self.id())
    def test_four(self):
        record(self.id())
"""
        expected = ["test_sample.Shared.test_one", "test_sample.Shared.test_two",
                    "test_sample.Independent.test_three", "test_sample.Independent.test_four"]

        def run(count, path=suite):
            events.write_text("")
            return subprocess.run([sys.executable, "-B", runner, path, str(count)], cwd=self.root,
                                  text=True, capture_output=True)

        for module in ("", "\ndef setUpModule(): record('module')\n"):
            suite.write_text(source + module)
            for workers in (1, 2):
                result = run(workers)
                self.assertEqual(result.returncode, 0, result.stderr)
                seen = [line.split() for line in events.read_text().splitlines()]
                self.assertCountEqual([name for _, name in seen],
                                      expected + ["start", "end"] + (["module"] if module else []))
                self.assertLessEqual(len({pid for pid, _ in seen}), 1 if module else workers)
                shared = [(pid, name) for pid, name in seen if "Independent" not in name and name != "module"]
                self.assertEqual(len(set(pid for pid, _ in shared)), 1)
                self.assertEqual([name for _, name in shared], ["start", *expected[:2], "end"])
                self.assertIn("4 tests, 0 failed", result.stdout)

        suite.write_text(source.replace("record(self.id())", "self.fail('candidate failure')", 1))
        failed = run(2)
        self.assertNotEqual(failed.returncode, 0)
        self.assertIn("candidate failure", failed.stdout + failed.stderr)
        self.assertIn("Traceback", failed.stdout + failed.stderr)
        (other / suite.name).write_text(source)
        self.assertNotEqual(run(1, other / suite.name).returncode, 0)
        self.assertEqual(events.read_text(), "")
        suite.write_text("")
        self.assertNotEqual(run(1).returncode, 0)


if __name__ == "__main__":
    unittest.main()
