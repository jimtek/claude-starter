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

    def test_parallel_job_runs_parallel_suite(self):
        workflow = (self.root / ".github/workflows/starter-checks.yml").read_text()
        jobs = dict(re.findall(r"^  (\w+):\n(.*?)(?=^  \w+:|\Z)", workflow, re.M | re.S))
        command = "        run: python3 scripts/test_parallel.py"
        self.assertIn(command, jobs.get("parallel", "").splitlines())
        self.assertNotIn(command, jobs["verification"].splitlines())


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


class RecoveryRecordTests(unittest.TestCase):
    def setUp(self):
        from anchor_parallel import Recovery
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.home = self.root / "records"
        self.repo = self.root / "project"
        self.repo.mkdir()
        git(self.repo, "init", "-q")
        git(self.repo, "-c", "user.name=Test", "-c", "user.email=test@example.invalid",
            "commit", "-qm", "Initial", "--allow-empty")
        head = git(self.repo, "rev-parse", "HEAD")
        self.binding = dict(feature="specs/001-example", target="feat/example",
                            policy=head, project_commit=head, code_commit=head, mode="manual")
        self.store = Recovery(self.home, self.repo, self.repo)

    def test_one_writer_wins_and_stale_retry_preserves_the_winner(self):
        from concurrent.futures import ThreadPoolExecutor
        from threading import Barrier
        barrier = Barrier(2)

        def compete(task):
            barrier.wait()
            try:
                return self.store.save(None, self.binding, {"owner": task})
            except ValueError:
                return None

        with ThreadPoolExecutor(2) as pool:
            results = list(pool.map(compete, ("A", "B")))
        self.assertEqual(results.count(None), 1)
        winner = self.store.read()
        self.assertIn(winner, results)
        self.assertEqual(winner["binding"], self.binding)
        newer = self.store.save(winner, self.binding, {"owner": "C"})
        with self.assertRaises(ValueError):
            self.store.save(winner, self.binding, {})
        self.assertEqual(self.store.read(), newer)

    def test_reads_are_inert_and_linked_worktrees_share_identity(self):
        from anchor_parallel import Recovery
        self.assertIsNone(self.store.read())
        self.assertFalse(self.home.exists())
        linked = self.root / "linked"
        git(self.repo, "worktree", "add", "-q", "--detach", str(linked))
        other = Recovery(self.home, linked, linked)
        marker = self.root / "ran"
        data = {"command": f"touch {marker}"}
        saved = self.store.save(None, self.binding, data)
        self.assertEqual(other.read()["state"], data)
        self.assertFalse(marker.exists())
        self.assertEqual(saved["version"], 1)
        team = self.root / "team"
        team.mkdir()
        git(team, "init", "-q")
        self.assertIsNone(Recovery(self.home, self.repo, team).read())
        with self.assertRaises(ValueError):
            Recovery(team / "records", self.repo, team)

    def test_interrupted_replace_keeps_previous_record(self):
        from unittest.mock import patch
        old = self.store.save(None, self.binding, {"owner": "A"})
        with patch("os.replace", side_effect=OSError("interrupted")):
            with self.assertRaises(OSError):
                self.store.save(old, self.binding, {"owner": "B"})
        self.assertEqual(self.store.read(), old)
        self.store.save(old, self.binding, {"owner": "B"})
        self.assertEqual(self.store.read()["state"]["owner"], "B")

    def test_refuse_damaged_unsupported_and_redirected_records(self):
        import json
        saved = self.store.save(None, self.binding, {})
        path = self.store.path
        for text in ("{", json.dumps(dict(saved, version=99)), json.dumps(dict(saved, state={"x": 2}))):
            path.write_text(text)
            with self.assertRaises(ValueError):
                self.store.read()
            with self.assertRaises(ValueError):
                self.store.save(saved, self.binding, {})
            self.assertEqual(path.read_text(), text)
        path.unlink()
        target = self.root / "other"
        target.write_text("keep")
        path.symlink_to(target)
        with self.assertRaises(ValueError):
            self.store.read()
        with self.assertRaises(ValueError):
            self.store.save(None, self.binding, {})
        self.assertEqual(target.read_text(), "keep")


class BatchFixture(unittest.TestCase):
    def setUp(self):
        from unittest.mock import patch
        # Supply only the host observation. Exercise production validation.
        def observed(project, team, record, task, revision):
            entry = record["binding"]["required_checks"][task]
            return dict(test=entry["test"], command=entry["command"], revision=revision, status=0, count=1)
        def failed_run(project, team, record, task, revision):
            entry = record["binding"]["required_checks"][task]
            expected = "absent" if entry["test"].startswith("test_item_") else "the check is missing"
            return dict(test=entry["test"], command=entry["command"], revision=revision,
                        expected=expected, failure=expected, count=1, status=1)
        self.host_red = patch("anchor_parallel._read_red", side_effect=failed_run, create=True)
        self.host_red.start()
        self.addCleanup(self.host_red.stop)
        self.host_results = patch("anchor_parallel._read_primary", side_effect=observed, create=True)
        self.host_results.start()
        self.addCleanup(self.host_results.stop)
        if not getattr(self, "real_progress", False):
            # These unit repositories omit the project history and checker.
            from unittest.mock import patch
            guard = patch("anchor_parallel._verify_progress", create=True, return_value=None)
            guard.start()
            self.addCleanup(guard.stop)
        from anchor_parallel import Recovery
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.repo = self.root / "project"
        self.repo.mkdir()
        git(self.repo, "init", "-q", "-b", "feat/sample")
        git(self.repo, "config", "user.name", "Test")
        git(self.repo, "config", "user.email", "test@example.invalid")
        self.feature = "specs/001-example"
        (self.repo / "CLAUDE.md").write_text("## Current work\n- Spec: " + self.feature + "\n")
        folder = self.repo / self.feature
        folder.mkdir(parents=True)
        for name in ("spec.md", "plan.md", "tasks.md"):
            (folder / name).write_text("Status: approved\nApproval: user\n")
        with (folder / "tasks.md").open("a") as f:
            for key in ("T2", "T3", "T8", "T9"):
                f.write(f"## {key}: Work\n- Done: no\n")
                if key == "T9":
                    f.write("- Requires: T8\n")
        git(self.repo, "add", ".")
        git(self.repo, "commit", "-qm", "Fixture\n\nApproval: user")
        head = git(self.repo, "rev-parse", "HEAD")
        self.home = self.root / "private"
        self.store = Recovery(self.home, self.repo, self.repo)
        self.binding = dict(feature=self.feature, target="feat/sample", mode="auto",
                            policy=head, project_commit=head, code_commit=head)
        self.binding["required_checks"] = {
            key: dict(test="test_" + key, command="run tests", also=[]) for key in ("T2","T3","T8","T9")}
        self.analysis = dict(available=3, owners={}, assessments={t: {} for t in ("T2","T3","T8","T9")},
                             pairs={pair: (True, "different callers") for pair in
                                    itertools.combinations(("T2", "T3", "T8"), 2)})

    def reserve(self, ids=("T8", "T3"), request="first", **options):
        from anchor_parallel import reserve
        return reserve(self.store, self.repo, self.binding, request, ids,
                       **{**self.analysis, **options})


class ReservationTests(BatchFixture):
    def test_named_start_is_all_or_none_and_retries_do_not_reassign(self):
        refs = git(self.repo, "for-each-ref")
        with self.assertRaisesRegex(ValueError, "/anchor parallel start T3 T8"):
            self.reserve(("T8", "T9"))
        with self.assertRaises(ValueError):
            self.reserve(available=1)
        self.assertIsNone(self.store.read())
        self.assertEqual(refs, git(self.repo, "for-each-ref"))
        record = self.reserve()
        self.assertEqual(set(record["state"]["owners"]), {"T8","T3"})
        self.assertEqual(self.reserve(), record)
        with self.assertRaises(ValueError):
            self.reserve(("T2","T8"))
        self.assertEqual(record, self.store.read())

    def test_recheck_approval_and_owner_before_automatic_start(self):
        path = self.repo / self.feature / "plan.md"
        text = path.read_text()
        path.write_text("Status: draft\n")
        with self.assertRaises(ValueError):
            self.reserve(())
        path.write_text(text)
        record = self.reserve((), owners={"T2": "external"})
        self.assertEqual(set(record["state"]["owners"]), {"T3","T8"})

    def test_direct_build_and_parallel_starts_race_across_linked_checkouts(self):
        from anchor_parallel import Recovery, reserve, release
        from concurrent.futures import ThreadPoolExecutor
        from threading import Barrier
        linked = self.root / "linked"
        git(self.repo, "worktree", "add", "-q", "--detach", str(linked))
        barrier = Barrier(3)
        other = Recovery(self.home, linked, linked)

        def compete(i):
            barrier.wait()
            try:
                return reserve(other if i else self.store, linked if i else self.repo,
                               self.binding, str(i), ("T8",) if not i else ("T3","T8"),
                               direct=not i, **self.analysis)
            except ValueError:
                return None

        with ThreadPoolExecutor(3) as pool:
            results = list(pool.map(compete, range(3)))
        self.assertEqual(results.count(None), 2)
        saved = other.read()
        self.assertIn(saved, results)
        with self.assertRaises(ValueError):
            release(self.store, saved, "T8", inactive=False)
        release(self.store, saved, "T8", inactive=True)
        self.assertNotIn("T8", other.read()["state"]["owners"])


class CheckoutTests(BatchFixture):
    def test_task_branches_are_separate_and_check_actual_root_revision_and_protections(self):
        from anchor_parallel import prepare_checkout, verify_checkout
        saved = self.reserve()
        head = self.binding["code_commit"]
        a, b = [prepare_checkout(self.store, saved, task, self.repo, self.repo,
                                 self.root / task) for task in ("T3", "T8")]
        self.assertNotEqual(a["branch"], b["branch"])
        self.assertNotEqual(a["code"], b["code"])
        path = Path(a["code"])
        self.assertEqual(path, Path(a["project"]))
        (path / "edit").write_text("keep")
        self.assertFalse((Path(b["code"]) / "edit").exists())
        for cwd, rev, protected in [(self.repo, head, True), (path, "0"*40, True), (path, head, False)]:
            with self.subTest(cwd=cwd, rev=rev, protected=protected):
                with self.assertRaises(ValueError) as error:
                    verify_checkout(a, cwd, rev, protected)
                for detail in (str(cwd), str(path), rev):
                    self.assertIn(detail, str(error.exception))
        verify_checkout(a, path, head, True)
        self.assertEqual((path / "edit").read_text(), "keep")
        with self.assertRaises(ValueError):
            prepare_checkout(self.store, saved, "T9", self.repo, self.repo, self.root / "bad")
        self.assertFalse((self.root / "bad").exists())

    def test_companion_runner_resolves_only_the_worker_team_copy(self):
        from anchor_parallel import Recovery, prepare_checkout, verify_checkout
        team = self.root / "team"
        team.mkdir()
        git(team, "init", "-q", "-b", "feat/sample")
        git(team, "-c", "user.name=Test", "-c", "user.email=test@example.invalid",
            "commit", "-qm", "Code", "--allow-empty")
        (self.repo / "docs").mkdir()
        (self.repo / "docs/adopted-repo.md").write_text("- Code repo: ../team\n")
        git(self.repo, "add", "docs")
        git(self.repo, "commit", "-qm", "Adopt")
        self.binding.update(project_commit=git(self.repo, "rev-parse", "HEAD"),
                            code_commit=git(team, "rev-parse", "HEAD"))
        self.store = Recovery(self.home, self.repo, team)
        saved = self.reserve()
        info = prepare_checkout(self.store, saved, "T3", self.repo, team, self.root / "isolated")
        actual = (Path(info["project"]) / "../team").resolve()
        self.assertEqual(actual, Path(info["code"]))
        self.assertNotEqual(actual, team)
        self.assertFalse((actual / "specs").exists())
        verify_checkout(info, actual, self.binding["code_commit"], True)
        with self.assertRaises(ValueError):
            verify_checkout(info, team, self.binding["code_commit"], True)
        (actual / "local").write_text("keep")
        with self.assertRaises(ValueError):
            prepare_checkout(self.store, saved, "T3", self.repo, team, self.root / "isolated")
        self.assertEqual((actual / "local").read_text(), "keep")


class DispatchTests(BatchFixture):
    def start(self, **capabilities):
        from anchor_parallel import start_batch
        required = dict(isolated=True, communication=True, ownership=True, protected=True)
        return start_batch(self.store, self.repo, self.binding, "start", (),
                           dict(required, **capabilities), **self.analysis)

    def stage(self, record, task):
        from anchor_parallel import prepare_checkout, stage_launch
        info = prepare_checkout(self.store, record, task, self.repo, self.repo, self.root / task)
        return stage_launch(self.store, record, task, info, True)

    def test_missing_capability_offers_sequential_command_before_reservation(self):
        for name in ("isolated", "communication", "ownership", "protected"):
            with self.assertRaisesRegex(ValueError, "/anchor build T8"):
                self.start(**{name: False})
            self.assertIsNone(self.store.read())

    def test_three_workers_overlap_and_replayed_start_never_adds_a_worker(self):
        from anchor_parallel import confirm_launch
        from concurrent.futures import ThreadPoolExecutor
        from threading import Barrier
        gate = Barrier(3, timeout=15)
        record = self.start()
        futures = []
        with ThreadPoolExecutor(3) as pool:
            for task in ("T2", "T3", "T8"):
                pending = self.stage(record, task)
                self.assertEqual(self.store.read()["state"]["pending"]["task"], task)
                futures.append(pool.submit(gate.wait))
                record = confirm_launch(self.store, pending, task, "host-" + task)
            self.assertEqual(sorted(f.result() for f in futures), [0, 1, 2])
        self.assertEqual(self.start(), record)
        self.assertEqual(set(record["state"]["workers"]), {"T2", "T3", "T8"})

    def test_failed_second_launch_holds_dispatch_and_preserves_first_edits(self):
        from anchor_parallel import confirm_launch, stage_launch
        one = confirm_launch(self.store, self.stage(self.start(), "T2"), "T2", "worker")
        path = Path(one["state"]["workers"]["T2"]["checkout"]["code"]) / "edit"
        path.write_text("keep")
        two = self.stage(one, "T3")
        held = confirm_launch(self.store, two, "T3", None)
        self.assertTrue(held["state"]["hold"])
        self.assertEqual(self.start(), held)
        with self.assertRaises(ValueError):
            stage_launch(self.store, held, "T8", {}, True)
        self.assertEqual(path.read_text(), "keep")
        self.assertEqual(held["state"]["owners"]["T2"], "worker")


class RunningFixture(BatchFixture):
    def launch(self, tasks=("T3", "T8")):
        from anchor_parallel import prepare_checkout, stage_launch, confirm_launch
        record = self.reserve(tasks)
        for task in tasks:
            info = prepare_checkout(self.store, record, task, self.repo, self.repo, self.root / task)
            record = confirm_launch(self.store, stage_launch(self.store, record, task, info, True),
                                    task, "host-" + task)
        return record

    import threading
    red_lock = threading.Lock()

    def save_red(self, record, task):
        """A companion worker saves its failing result after its test commit."""
        # Race tests prepare two proofs at once with one shared record.
        with self.red_lock:
            self._save_red(record, task)

    def _save_red(self, record, task):
        from anchor_parallel import save_red
        state = record["state"]
        worker = state["workers"][task]
        info = worker["checkout"]
        if info["project"] == info["code"] or worker.get("red") or worker["stage"] != "running":
            return
        tip = git(info["code"], "rev-parse", "HEAD")
        if tip == info["base"]:
            return
        fields = dict(Criterion="AC1", Test=record["binding"]["required_checks"][task]["test"], Command="run tests", Revision=tip,
                      Expected="the check is missing", Observed="1 failure", Behavior="the task",
                      Unchanged="pass", Defect="a broken copy", Failure="1 failure")
        saved = save_red(self.store, record, task, state["owners"][task], tip, fields)
        # Callers keep their record object, so it must show the saved state.
        record.clear()
        record.update(saved)

    def proof(self, record, task, change=None):
        root = Path(record["state"]["workers"][task]["checkout"]["code"])
        test = None
        if change:
            (root / ("test_" + task)).write_text(record["binding"]["required_checks"][task]["test"])
            git(root, "add", ".")
            git(root, "commit", "-qm", "Test")
            test = git(root, "rev-parse", "HEAD")
            self.save_red(record, task)
            (root / change).write_text(task)
            git(root, "add", ".")
            git(root, "commit", "-qm", "Implement")
        else:
            self.save_red(record, task)
        head = git(root, "rev-parse", "HEAD")
        return dict(task=task, cwd=str(root), revision=head, test=test,
                    sequence="sequenceDiagram\n    A->>B: Check", decisions=["approved"],
                    checks=[dict(command="run tests", revision=head, count=1, status=0)],
                    kind="build" if change else "verification")


class LaunchRecoveryTests(RunningFixture):
    def failed_second_launch(self, companion):
        from anchor_parallel import (Recovery, confirm_launch, prepare_checkout, stage_launch,
                                     start_batch)

        self.team = self.repo
        if companion:
            self.team = self.root / "team"
            git(self.repo, "clone", "-q", str(self.repo), str(self.team))
            git(self.team, "config", "user.name", "Test")
            git(self.team, "config", "user.email", "test@example.invalid")
            (self.repo / "docs").mkdir()
            (self.repo / "docs/adopted-repo.md").write_text("- Code repo: ../team\n")
            git(self.repo, "add", "docs")
            git(self.repo, "commit", "-qm", "Adopt team")
            self.binding["project_commit"] = git(self.repo, "rev-parse", "HEAD")
            self.store = Recovery(self.home, self.repo, self.team)
        self.ids = ["T2", "T3", "T8"] if companion else []
        self.capabilities = dict(isolated=True, communication=True, ownership=True, protected=True)
        record = start_batch(self.store, self.repo, self.binding, "batch", self.ids,
                             self.capabilities, **self.analysis)
        self.assignments = []
        for task in ("T2", "T3"):
            checkout = prepare_checkout(self.store, record, task, self.repo, self.team, self.root / task)
            record = stage_launch(self.store, record, task, checkout, True)
            if task == "T2":
                worker = self.assign(record["state"]["pending"])
                record = confirm_launch(self.store, record, task, worker)
                self.edit = Path(checkout["code"]) / "test_T2"
                self.edit.write_text("test")
        self.pending = record["state"]["pending"]
        self.second = Path(checkout["code"])
        self.branches = git(self.team, "branch", "--list")
        confirm_launch(self.store, record, "T3", None)
        self.store = Recovery(self.home, self.repo, self.team)
        self.held = self.store.read()

    def assign(self, pending):
        self.assignments.append(pending["task"])
        return "host-" + pending["task"]

    def recover(self, outcome, **options):
        from anchor_parallel import recover_launch
        return recover_launch(self.store, self.store.read(), "batch", self.pending,
                              outcome=outcome, **options)

    def check_finished(self, record):
        from anchor_parallel import collect, start_batch
        self.assertEqual(self.assignments, ["T2", "T3"])
        self.assertEqual(self.branches, git(self.team, "branch", "--list"))
        self.assertEqual(record["state"]["owners"], {"T2": "host-T2", "T3": "host-T3", "T8": "batch"})
        self.assertIsNone(record["state"]["pending"])
        self.assertFalse(record["state"].get("hold"))
        self.assertEqual(record["state"]["workers"]["T3"]["checkout"], self.pending["checkout"])
        self.assertEqual(self.edit.read_text(), "test")
        proof = self.proof(record, "T2", "T2.txt")
        done = collect(self.store, record, "T2", "host-T2", proof, approved=True)
        self.assertEqual(done["state"]["workers"]["T2"]["stage"], "ready")
        self.assertEqual(start_batch(self.store, self.repo, self.binding, "batch", self.ids,
                                     self.capabilities, **self.analysis), done)
        with self.assertRaises(ValueError):
            self.recover("absent", available=1, protected=True)
        self.assertEqual(self.store.read(), done)

    def test_ac1_attach_existing_worker_after_uncertain_reply(self):
        self.attach_existing_worker_after_uncertain_reply(False)

    def test_ac1_companion_attach_existing_worker_after_uncertain_reply(self):
        self.attach_existing_worker_after_uncertain_reply(True)

    def attach_existing_worker_after_uncertain_reply(self, companion):
        self.failed_second_launch(companion)
        worker = self.assign(self.pending)
        (self.second / "local").write_text("preserve")
        held = self.recover("unknown")
        self.assertTrue(held["state"]["hold"])
        self.assertEqual(held["state"]["pending"], self.pending)
        self.assertEqual(self.recover("existing", worker="host-T2", protected=True), held)
        recovered = self.recover("existing", worker=worker, protected=True)
        self.assertEqual((self.second / "local").read_text(), "preserve")
        self.check_finished(recovered)

    def test_ac2_retry_only_the_confirmed_missing_worker(self):
        self.retry_only_the_confirmed_missing_worker(False)

    def test_ac2_companion_retry_only_the_confirmed_missing_worker(self):
        self.retry_only_the_confirmed_missing_worker(True)

    def retry_only_the_confirmed_missing_worker(self, companion):
        from anchor_parallel import recover_launch
        self.failed_second_launch(companion)
        for request, pending in (("old", self.pending), ("batch", dict(self.pending, task="T8")),
                                 ("batch", dict(self.pending, checkout={}))):
            with self.assertRaises(ValueError):
                recover_launch(self.store, self.held, request, pending, outcome="absent",
                               available=1, protected=True)
        for available, protected in ((0, True), (1, False)):
            with self.assertRaises(ValueError):
                self.recover("absent", available=available, protected=protected)
        self.assertEqual(self.store.read(), self.held)
        retry = self.recover("absent", available=1, protected=True)
        fresh = retry["state"]["pending"]
        self.assertNotEqual(fresh, self.pending)
        self.assertEqual(fresh["checkout"], self.pending["checkout"])
        with self.assertRaises(ValueError):
            self.recover("existing", worker="old", protected=True)
        self.assertEqual(self.store.read(), retry)
        self.pending = fresh
        self.check_finished(self.recover("existing", worker=self.assign(fresh), protected=True))

    def test_ac5_refuse_changed_checkout_and_preserve_unrelated_hold(self):
        self.failed_second_launch(True)
        git(self.second, "switch", "-q", "--detach", "HEAD")
        with self.assertRaises(ValueError):
            self.recover("absent", available=1, protected=True)
        self.assertEqual(self.store.read(), self.held)
        self.assertEqual(self.edit.read_text(), "test")
        self.assertEqual(self.assignments, ["T2"])
        git(self.second, "switch", "-q", self.pending["checkout"]["branch"])
        held = self.store.save(self.held, self.binding, dict(self.held["state"], hold="Review scope"))
        with self.assertRaises(ValueError):
            self.recover("absent", available=1, protected=True)
        self.assertEqual(self.store.read(), held)
        self.assertEqual(self.branches, git(self.team, "branch", "--list"))


class LaunchStopTests(RunningFixture):
    failed_second_launch = LaunchRecoveryTests.failed_second_launch
    assign = LaunchRecoveryTests.assign
    recover = LaunchRecoveryTests.recover

    def check_order(self, companion, task, stop_first):
        from concurrent.futures import ThreadPoolExecutor
        from threading import Event
        from anchor_parallel import (Recovery, choose, confirm_launch, resume, status,
                                     stop, transfer)

        self.failed_second_launch(companion)
        worker = self.assign(self.pending)
        edit = self.second / "unfinished"
        edit.write_text("preserve")
        # Both operations see the same record. Delay one reply across the other write.
        waiting, release = Event(), Event()

        def delayed():
            waiting.set()
            self.assertTrue(release.wait(10))
            if stop_first:
                return confirm_launch(self.store, self.held, "T3", worker)
            return stop(self.store, self.held, task, inactive=set())

        with ThreadPoolExecutor(1) as pool:
            reply = pool.submit(delayed)
            self.assertTrue(waiting.wait(10))
            if stop_first:
                stop(self.store, self.held, task, inactive=set())
            else:
                confirm_launch(self.store, self.held, "T3", worker)
            release.set()
            with self.assertRaises(ValueError):
                reply.result()

        self.store = Recovery(self.home, self.repo, self.team)
        latest = self.store.read()
        if stop_first:
            self.recover("unknown")
            with self.assertRaises(ValueError):
                resume(self.store, self.store.read(), self.binding, {}, task, verified=True)
            if companion:
                record = self.recover("existing", worker=worker, protected=True)
            else:
                record = confirm_launch(self.store, self.store.read(), "T3", worker)
        else:
            record = stop(self.store, latest, task, inactive=set())

        self.assertEqual(status(self.store)["tasks"]["T3"]["stage"], "stopping")
        self.assertEqual(record["state"]["owners"]["T3"], worker)
        self.assertEqual(record["state"]["workers"]["T2"]["stage"], "running" if task else "stopping")
        self.assertTrue(record["state"]["hold"])
        self.assertEqual(self.assignments, ["T2", "T3"])
        with self.assertRaises(ValueError):
            confirm_launch(self.store, record, "T3", worker)
        with self.assertRaises(ValueError):
            resume(self.store, record, self.binding, {"T3": "fresh"}, "T3", verified=True)
        with self.assertRaises(ValueError):
            transfer(self.store, record, "T3", "developer", inactive=True)
        stopped = stop(self.store, record, "T3", inactive={"T3"})
        self.assertEqual(status(self.store)["tasks"]["T3"]["stage"], "stopped")
        self.assertEqual(choose(stopped, automatic=True, approved={"T2","T3","T8"})["selected"], [])
        resumed = resume(self.store, stopped, self.binding, {"T3": "fresh"}, "T3", verified=True)
        self.assertEqual(resumed["state"]["owners"], {"T2": "host-T2", "T3": "fresh", "T8": "batch"})
        self.assertEqual(resumed["state"]["workers"]["T3"]["stage"], "running")
        self.assertEqual(set(resumed["state"]["paused"]), set() if task else {"T2", "T8"})
        self.assertEqual(resume(self.store, resumed, self.binding, {}, "T3", verified=True), resumed)
        self.assertEqual(edit.read_text(), "preserve")
        self.assertEqual(self.edit.read_text(), "test")
        self.assertEqual(git(self.team, "branch", "--list"), self.branches)

    def test_ac5_named_stop_first(self):
        self.check_order(False, "T3", True)

    def test_ac5_batch_stop_first(self):
        self.check_order(False, None, True)

    def test_ac5_named_confirmation_first(self):
        self.check_order(False, "T3", False)

    def test_ac5_batch_confirmation_first(self):
        self.check_order(False, None, False)

    def test_ac5_companion_named_stop_first(self):
        self.check_order(True, "T3", True)

    def test_ac5_companion_batch_stop_first(self):
        self.check_order(True, None, True)

    def test_ac5_companion_named_confirmation_first(self):
        self.check_order(True, "T3", False)

    def test_ac5_companion_batch_confirmation_first(self):
        self.check_order(True, None, False)

    def check_absence(self, companion, task):
        from anchor_parallel import Recovery, confirm_launch, resume, stage_launch, status, stop

        self.failed_second_launch(companion)
        stop(self.store, self.held, task, inactive=set())
        self.recover("absent", protected=True)
        self.store = Recovery(self.home, self.repo, self.team)
        paused = self.store.read()
        self.assertIsNone(paused["state"]["pending"])
        self.assertEqual(status(self.store)["tasks"]["T3"]["stage"], "stopped")
        self.assertEqual(self.assignments, ["T2"])
        checkout = self.pending["checkout"]
        with self.assertRaises(ValueError):
            stage_launch(self.store, paused, "T3", checkout, True)
        with self.assertRaises(ValueError):
            confirm_launch(self.store, paused, "T3", "late")
        resumed = resume(self.store, paused, self.binding, {}, "T3", verified=True)
        with self.assertRaises(ValueError):
            stage_launch(self.store, resumed, "T3", checkout, True, available=0)
        retry = stage_launch(self.store, resumed, "T3", checkout, True, available=1)
        attempt = retry["state"]["pending"]
        self.assertNotEqual(attempt, self.pending)
        with self.assertRaises(ValueError):
            confirm_launch(self.store, retry, "T3", "late")
        confirmed = confirm_launch(self.store, retry, "T3", self.assign(attempt), attempt=attempt["attempt"])
        self.assertEqual(self.assignments, ["T2", "T3"])
        self.assertEqual(confirmed["state"]["owners"]["T3"], "host-T3")
        self.assertEqual(bool(confirmed["state"]["hold"]), task is None)
        self.assertEqual(self.edit.read_text(), "test")

    def test_ac3_named_stop_with_no_worker(self):
        self.check_absence(False, "T3")

    def test_ac3_batch_stop_with_no_worker(self):
        self.check_absence(True, None)

    def test_ac6_preserve_an_independent_hold_through_stop_and_resume(self):
        from anchor_parallel import choose, resume, stop
        record = ReadyFixture.ready(self)
        held = self.store.save(record, self.binding, dict(record["state"], hold="Recheck scope"))
        stopped = stop(self.store, held, "T3", inactive={"T3"})
        self.assertEqual(choose(stopped, automatic=True, approved={"T3","T8"})["selected"], [])
        resumed = resume(self.store, stopped, self.binding, {}, "T3", verified=True)
        self.assertEqual(resumed["state"]["hold"], "Recheck scope")
        self.assertEqual(choose(resumed, automatic=True, approved={"T3","T8"})["selected"], [])


class WorkerResultTests(RunningFixture):
    def test_ready_does_not_integrate_or_change_shared_progress(self):
        from anchor_parallel import collect
        record = self.launch()
        before = git(self.repo, "rev-parse", "HEAD")
        for task, change in [("T3", "change"), ("T8", None)]:
            proof = self.proof(record, task, change)
            record = collect(self.store, record, task, "host-" + task, proof, approved=True)
            worker = record["state"]["workers"][task]
            self.assertEqual(worker["stage"], "ready")
            self.assertEqual(worker["proof"]["test"], proof["test"])
            if change:
                self.assertIn(change, worker["changes"])
                self.assertNotEqual(proof["test"], proof["revision"])
        self.assertEqual(git(self.repo, "rev-parse", "HEAD"), before)
        self.assertEqual(git(self.repo, "status", "--porcelain"), "")

    def test_wrong_or_incomplete_proof_never_marks_ready(self):
        from anchor_parallel import collect
        record = self.launch()
        proof = self.proof(record, "T8", "module")
        check = proof["checks"][0]
        for invalid in [dict(task="T3"), dict(cwd=str(self.repo)), dict(test=proof["revision"]),
                        dict(kind="verification"), dict(checks=[]), dict(decisions=[]),
                        dict(checks=[dict(check, revision=proof["test"])]),
                        dict(checks=[dict(check, count=0)]), dict(checks=[dict(check, status=1)])]:
            with self.assertRaises(ValueError):
                collect(self.store, record, "T8", "host-T8", dict(proof, **invalid), approved=True)
        for owner, approved in [("wrong", True), ("host-T8", False)]:
            with self.assertRaises(ValueError):
                collect(self.store, record, "T8", owner, proof, approved=approved)
        self.assertEqual(self.store.read(), record)


class WorkflowFixture(RunningFixture):
    def layout(self, companion):
        from anchor_parallel import Recovery
        self.team = self.repo
        if companion:
            self.team = self.root / "team"
            # Copy the fixture files without the workflow approval history.
            shutil.copytree(self.repo, self.team, ignore=shutil.ignore_patterns(".git"))
            git(self.team, "init", "-q", "-b", self.binding["target"])
            git(self.team, "config", "user.name", "Test")
            git(self.team, "config", "user.email", "test@example.invalid")
            git(self.team, "add", ".")
            git(self.team, "commit", "-qm", "Fixture")
            self.binding["code_commit"] = git(self.team, "rev-parse", "HEAD")
            git(self.repo, "switch", "-qc", "main")
            (self.repo / "docs").mkdir()
            (self.repo / "docs/adopted-repo.md").write_text("- Code repo: ../team\n")
            git(self.repo, "add", "docs")
            git(self.repo, "commit", "-qm", "Adopt team")
            self.binding["project_commit"] = git(self.repo, "rev-parse", "HEAD")
            self.store = Recovery(self.home, self.repo, self.team)

    def restart(self):
        from anchor_parallel import Recovery
        self.store = Recovery(self.home, self.repo, self.team)
        return self.store.read()

    def stage(self, record, task):
        from anchor_parallel import prepare_checkout, stage_launch
        checkout = prepare_checkout(self.store, record, task, self.repo, self.team, self.root / task)
        return stage_launch(self.store, record, task, checkout, True)

    def ready_tasks(self, companion, tasks):
        from anchor_parallel import confirm_launch, collect
        self.layout(companion)
        record = self.reserve(tasks)
        for task in tasks:
            owner = "host-" + task
            record = confirm_launch(self.store, self.stage(record, task), task, owner)
            proof = self.proof(record, task, task + ".txt")
            record = collect(self.store, record, task, owner, proof, approved=True)
        return record


class CheckoutOwnershipTests(WorkflowFixture):
    def pair(self, companion):
        from anchor_parallel import prepare_checkout
        self.layout(companion)
        record = self.reserve(["T3", "T8"])
        def prepare(task):
            return prepare_checkout(self.store, record, task, self.repo, self.team, self.root / task)
        return record, prepare("T3"), prepare("T8")

    def refused(self, action, *args, **kwargs):
        before = self.store.path.read_bytes(), git(self.team, "show-ref")
        with self.assertRaises(ValueError):
            action(*args, **kwargs)
        self.assertEqual((self.store.path.read_bytes(), git(self.team, "show-ref")), before)

    def test_only_the_reserved_checkout_can_start_and_confirm(self):
        from anchor_parallel import stage_launch, confirm_launch, recover_launch
        record, first, second = self.pair(False)
        alias = self.root / "alias"
        alias.symlink_to(first["code"], target_is_directory=True)
        primary = dict(first, code=str(self.repo), project=str(self.repo), branch=self.binding["target"])
        for wrong in (dict(first, project=str(alias), code=str(alias)), primary, second):
            self.refused(stage_launch, self.store, record, "T3", wrong, True)
        staged = stage_launch(self.store, record, "T3", first, True)
        self.refused(stage_launch, self.store, staged, "T8", first, True)
        git(first["code"], "switch", "-q", "--detach")
        self.refused(confirm_launch, self.store, staged, "T3", "late")
        git(first["code"], "switch", "-q", first["branch"])
        pending = staged["state"]["pending"]
        retry = recover_launch(self.store, self.restart(), "first", pending,
                               outcome="absent", protected=True, available=1)
        self.refused(confirm_launch, self.store, retry, "T3", "old")
        active = confirm_launch(self.store, retry, "T3", "worker", attempt=retry["state"]["pending"]["attempt"])
        self.assertEqual(active["state"]["owners"]["T3"], "worker")
        self.assertEqual(active["state"]["workers"]["T3"]["checkout"], first)

    def test_paused_and_deferred_checkouts_stay_exclusive(self):
        from anchor_parallel import stage_launch, confirm_launch, recover_launch, stop, resume, transfer
        record, first, second = self.pair(True)
        pending = stage_launch(self.store, record, "T3", first, True)
        stopped = stop(self.store, pending, "T3", inactive=set())
        deferred = recover_launch(self.store, stopped, "first", pending["state"]["pending"],
                                  outcome="absent", protected=True)
        self.refused(stage_launch, self.store, deferred, "T8", first, True)
        self.refused(stage_launch, self.store, deferred, "T8", dict(second, project=first["project"]), True)
        resumed = resume(self.store, self.restart(), self.binding, {}, "T3", verified=True)
        retry = stage_launch(self.store, resumed, "T3", first, True, available=1)
        active = confirm_launch(self.store, retry, "T3", "one", attempt=retry["state"]["pending"]["attempt"])
        stopped = stop(self.store, active, "T3", inactive={"T3"})
        self.refused(stage_launch, self.store, stopped, "T8", first, True)
        other = confirm_launch(self.store, stage_launch(self.store, stopped, "T8", second, True), "T8", "two")
        resumed = resume(self.store, other, self.binding, {"T3": "fresh"}, "T3", verified=True)
        held = transfer(self.store, resumed, "T3", "developer", inactive=False)
        self.assertEqual(held["state"]["owners"]["T3"], "fresh")
        taken = transfer(self.store, held, "T3", "developer", inactive=True)
        self.assertEqual(taken["state"]["owners"], {"T3": "developer", "T8": "two"})

    def swap_projects(self, first, second):
        parked = self.root / "parked"
        for source, destination in ((first["project"], parked), (second["project"], first["project"]),
                                    (parked, second["project"])):
            git(self.repo, "worktree", "move", source, destination)

    def test_confirmation_and_recovery_recheck_the_actual_companion_copy(self):
        from anchor_parallel import confirm_launch, recover_launch, stage_launch
        record, first, second = self.pair(True)
        staged = stage_launch(self.store, record, "T3", first, True)
        self.swap_projects(first, second)
        self.refused(confirm_launch, self.store, staged, "T3", "one")
        for outcome in ("existing", "absent"):
            self.refused(recover_launch, self.store, self.restart(), "first", staged["state"]["pending"],
                         outcome=outcome, worker="one" if outcome == "existing" else None,
                         protected=True, available=1)
        self.swap_projects(first, second)
        active = recover_launch(self.store, self.restart(), "first", staged["state"]["pending"],
                                outcome="existing", worker="one", protected=True)
        self.assertEqual(active["state"]["owners"]["T3"], "one")

    def test_transfer_and_resume_refuse_swapped_companions_without_losing_edits(self):
        from anchor_parallel import confirm_launch, stage_launch, transfer, stop, resume
        record, first, second = self.pair(True)
        for task, checkout in (("T3", first), ("T8", second)):
            staged = stage_launch(self.store, record, task, checkout, True)
            record = confirm_launch(self.store, staged, task, task)
        edit = Path(first["code"]) / "local"
        edit.write_text("keep")
        self.swap_projects(first, second)
        self.refused(transfer, self.store, record, "T3", "developer", inactive=True)
        stopped = stop(self.store, record, "T3", inactive={"T3"})
        self.refused(resume, self.store, self.restart(), self.binding, {"T3": "fresh"}, "T3", verified=True)
        self.swap_projects(first, second)
        resumed = resume(self.store, stopped, self.binding, {"T3": "fresh"}, "T3", verified=True)
        self.assertEqual(resumed["state"]["owners"], {"T3": "fresh", "T8": "T8"})
        self.assertEqual(edit.read_text(), "keep")

    def test_replacement_worktree_on_the_same_branch_is_not_the_original(self):
        from anchor_parallel import stage_launch
        record, first, _ = self.pair(False)
        git(first["code"], "switch", "-q", "--detach")
        git(self.team, "worktree", "move", first["code"], self.root / "parked")
        git(self.team, "worktree", "add", "-q", first["code"], first["branch"])
        self.refused(stage_launch, self.store, record, "T3", first, True)

    def race(self, companion):
        from concurrent.futures import ThreadPoolExecutor
        from threading import Barrier
        from anchor_parallel import confirm_launch, reserve, stage_launch
        record, first, second = self.pair(companion)
        active = confirm_launch(self.store, stage_launch(self.store, record, "T3", first, True), "T3", "one")
        def compete(direct):
            gate.wait()
            try:
                if direct:
                    return reserve(self.store, self.repo, self.binding, "direct", ["T3"], direct=True,
                                   **self.analysis)
                return stage_launch(self.store, active, "T8", first, True)
            except ValueError:
                return None
        with ThreadPoolExecutor(2) as pool:
            for _ in range(20):
                gate = Barrier(2, timeout=15)
                self.assertEqual(list(pool.map(compete, (False, True))), [None, None])
                self.assertEqual(self.store.read(), active)
        both = confirm_launch(self.store, stage_launch(self.store, active, "T8", second, True), "T8", "two")
        self.assertEqual(both["state"]["owners"], {"T3": "one", "T8": "two"})

    def test_standalone_duplicate_assignment_and_direct_build(self):
        self.race(False)

    def test_paired_duplicate_assignment_and_direct_build(self):
        self.race(True)


class ReassessmentTests(WorkflowFixture):
    def exercise(self, companion):
        from anchor_parallel import answer, ask, choose, collect, reassess, resume, stop, transfer
        record = self.ready_tasks(companion, ["T2", "T3", "T8"])
        independent = record["state"]["workers"]["T3"]
        affected = ["T2", "T8"]
        record = ask(self.store, record, affected, "Change shared plan?", "old")
        record = answer(self.store, record, {"T2": ("old", "decline"), "T8": ("old", "revise")})
        record = self.store.save(record, record["binding"], dict(record["state"], hold="Other decision"))
        plan = self.repo / self.feature / "plan.md"
        plan.write_text(plan.read_text() + "Approved change\n")
        git(self.repo, "commit", "-qam", "Revise shared plan")
        revision = git(self.repo, "rev-parse", "HEAD")
        record = self.restart()
        def reopen(tasks, approved=True, commit=revision):
            return reassess(self.store, record, tasks, "old", "Approve new inputs?", "new",
                            project_commit=commit, approved=approved)

        with self.assertRaises(ValueError):
            reopen(affected, False)
        with self.assertRaises(ValueError):
            reopen(affected, commit=self.binding["project_commit"])
        with self.assertRaises(ValueError):
            reopen(affected)
        for task in affected:
            root = Path(record["state"]["workers"][task]["checkout"]["project"])
            if companion:
                git(root, "switch", "--quiet", "--detach", revision)
            else:
                git(root, "merge", "-q", "--no-edit", revision)
        with self.assertRaises(ValueError):
            reopen(["T8"])
        self.assertEqual(self.store.read(), record)
        waiting = reopen(affected)
        self.assertEqual(waiting["binding"]["project_commit"], revision)
        self.assertEqual(waiting["state"]["workers"]["T3"], independent)
        self.assertEqual(waiting["state"]["hold"], "Other decision")
        with self.assertRaises(ValueError):
            answer(self.store, self.restart(), {"T8": ("old", "approve")})
        choices = {key: ("new", "approve") for key in affected}
        active = answer(self.store, self.restart(), choices)
        self.assertEqual(answer(self.store, self.restart(), choices), active)
        self.assertEqual(choose(active, approved=set(affected + ["T3"]))["ready"], ["T3"])
        for task in affected:
            worker = active["state"]["workers"][task]
            self.assertNotIn("proof", worker)
            self.assertIn("old", worker["answers"])
            self.assertEqual(worker["answers"]["new"], "approve")
            previous = record["state"]["workers"][task]["proof"]
            with self.assertRaises(ValueError):
                collect(self.store, active, task, "host-" + task, previous, approved=True)

        stopped = stop(self.store, active, "T2", inactive={"T2"})
        active = resume(self.store, self.restart(), stopped["binding"], {"T2": "fresh"}, "T2", verified=True)
        active = transfer(self.store, active, "T8", "developer", inactive=True)
        active = transfer(self.store, active, "T8", "returned", inactive=True)
        for task, owner in (("T2", "fresh"), ("T8", "returned")):
            proof = record["state"]["workers"][task]["proof"]
            tip = git(proof["cwd"], "rev-parse", "HEAD")
            self.assertEqual((Path(proof["cwd"]) / (task + ".txt")).read_text(), task)
            checks = [dict(command=command, revision=tip, count=1, status=0)
                      for command in ("read task file", "run tests")]
            updated = dict(proof, revision=tip, checks=checks, scope="new", project_commit=revision)
            active = collect(self.store, active, task, owner, updated, approved=True)
        self.assertEqual(active["state"]["workers"]["T3"], independent)
        self.assertEqual(set(choose(active, approved={"T2","T3","T8"})["ready"]), {"T2","T3","T8"})
        self.assertEqual(active["state"]["hold"], "Other decision")

    def test_ac3_ac4_ac5_shared_revision(self):
        self.exercise(False)

    def test_ac3_ac4_ac5_shared_companion_revision(self):
        self.exercise(True)

    def test_ac3_replace_a_declined_question_without_changing_the_revision(self):
        from anchor_parallel import ask, answer, reassess
        record = ask(self.store, self.launch(), ["T3"], "Proceed?", "first")
        record = answer(self.store, record, {"T3": ("first", "decline")})
        record = reassess(self.store, record, ["T3"], "first", "Proceed now?", "second",
                          project_commit=self.binding["project_commit"], approved=True)
        result = answer(self.store, self.store.read(), {"T3": ("second", "approve")})
        self.assertEqual(result["state"]["workers"]["T3"]["stage"], "running")
        self.assertEqual(result["state"]["owners"], record["state"]["owners"])


class WorkerIndexFlagTests(WorkflowFixture):
    def exercise(self, companion, project, collecting):
        from anchor_parallel import choose, collect, confirm_launch, focus, resume, status, stop
        self.layout(companion)
        record = self.reserve(["T3", "T8"])
        for task in ("T3", "T8"):
            record = confirm_launch(self.store, self.stage(record, task), task, task)
            proof = self.proof(record, task, task + ".txt")
            if task == "T3" or not collecting:
                record = collect(self.store, record, task, task, proof, approved=True)
        checkout = record["state"]["workers"]["T8"]["checkout"]
        root = Path(checkout["project" if project else "code"])
        name = "docs/adopted-repo.md" if project else "T8.txt"
        path = root / name
        original = path.read_bytes()
        index = Path(git(root, "rev-parse", "--absolute-git-dir")) / "index"
        approved = {"T3", "T8"}

        def snapshot():
            return self.store.path.read_bytes(), index.read_bytes(), path.read_bytes(), git(root, "show-ref")

        def rejected():
            before = snapshot()
            if collecting:
                with self.assertRaises(ValueError):
                    collect(self.store, record, "T8", "T8", proof, approved=True)
            else:
                view = status(self.store)["tasks"]["T8"]
                self.assertTrue(view["stale"])
                self.assertIn(str(root), view["blocker"])
                self.assertIn("recheck", view["next_action"])
                self.assertEqual(focus(self.store, "T8")["tasks"]["T8"], view)
                with self.assertRaises(ValueError):
                    choose(record, ["T8"], approved=approved)
                self.assertEqual(choose(record, ["T3"], approved=approved)["selected"], ["T3"])
                self.assertEqual(choose(record, automatic=True, approved=approved)["selected"], [])
            self.assertEqual(snapshot(), before)

        for flags in (("assume-unchanged",), ("skip-worktree",), ("assume-unchanged", "skip-worktree")):
            for flag in flags:
                git(root, "update-index", "--" + flag, name)
            path.write_bytes(b"hidden edit")
            self.assertEqual(git(root, "--no-optional-locks", "status", "--porcelain"), "")
            rejected()
            path.write_bytes(original)
            rejected()
            for flag in flags:
                git(root, "update-index", "--no-" + flag, name)
        if collecting:
            record = collect(self.store, record, "T8", "T8", proof, approved=True)
        self.assertEqual(set(choose(record, approved=approved)["ready"]), approved)
        record = stop(self.store, record, "T8", inactive={"T8"})
        git(root, "update-index", "--skip-worktree", name)
        path.write_bytes(b"hidden edit")
        before = snapshot()
        with self.assertRaisesRegex(ValueError, "Recheck"):
            resume(self.store, record, self.binding, {}, verified=True)
        self.assertEqual(snapshot(), before)
        git(root, "update-index", "--no-skip-worktree", name)
        path.write_bytes(original)
        resume(self.store, record, self.binding, {}, verified=True)

    def test_collection_checks_standalone(self):
        self.exercise(False, False, True)

    def test_collection_checks_team(self):
        self.exercise(True, False, True)

    def test_collection_checks_companion(self):
        self.exercise(True, True, True)

    def test_reuse_checks_standalone(self):
        self.exercise(False, False, False)

    def test_reuse_checks_team(self):
        self.exercise(True, False, False)

    def test_reuse_checks_companion(self):
        self.exercise(True, True, False)

    def test_unreadable_or_incomplete_index_listing_blocks_reuse(self):
        from unittest.mock import patch
        from anchor_parallel import status
        self.ready_tasks(False, ["T3", "T8"])
        read = subprocess.check_output
        for result in (b"H truncated", b"H " + bytes(1), None):
            def inspect(command, *args, **kwargs):
                if "ls-files" in command:
                    if result is None:
                        raise OSError("unavailable")
                    return result
                return read(command, *args, **kwargs)
            with patch("subprocess.check_output", side_effect=inspect):
                self.assertTrue(status(self.store)["tasks"]["T8"]["stale"])


class EvidenceStatusTests(WorkflowFixture):
    def exercise(self, companion):
        from anchor_parallel import choose, focus, status
        record = self.ready_tasks(companion, ["T3", "T8"])
        checkout = record["state"]["workers"]["T8"]["checkout"]
        code, project = Path(checkout["code"]), Path(checkout["project"])
        tracked = code / "T8.txt"
        indexes = [Path(git(root, "rev-parse", "--absolute-git-dir")) / "index"
                   for root in {code, project, self.repo, self.team}]

        def snapshot():
            return (self.store.path.read_bytes(), [path.read_bytes() for path in indexes],
                    [git(root, "show-ref") for root in {self.repo, self.team}],
                    [git(root, "rev-parse", "HEAD") for root in {project, code} if root.exists()],
                    tracked.read_bytes() if tracked.exists() else None)

        def compare(reason=None):
            before = snapshot()
            view = status(self.store)["tasks"]["T8"]
            detail = focus(self.store, "T8")["tasks"]["T8"]
            picker = choose(record, approved={"T3", "T8"})
            self.assertEqual(snapshot(), before)
            self.assertEqual(detail, view)
            self.assertEqual(view["stale"], reason is not None)
            self.assertEqual("T8" in picker["ready"], reason is None)
            if reason:
                self.assertIn(reason, view["blocker"].lower())
                self.assertEqual(picker["blockers"]["T8"], view["blocker"])
                self.assertIn("recheck", view["next_action"])
            else:
                self.assertTrue(view["result"])
                self.assertEqual(choose(record, approved={"T3"})["blockers"]["T8"], "approval required")

        compare()
        tracked.write_text("modified after checks")
        compare("edit")
        tracked.write_text("T8")
        git(code, "switch", "-q", "--detach", "HEAD")
        compare("branch")
        git(code, "switch", "-q", checkout["branch"])
        moved = code.with_name("missing")
        code.rename(moved)
        compare("missing")
        moved.rename(code)
        if companion:
            git(project, "switch", "-q", "--detach", "HEAD^")
            compare("companion")
            git(project, "switch", "-q", "--detach", checkout["project_commit"])
            note = project / "local"
            note.write_text("keep")
            compare("companion")
            self.assertEqual(note.read_text(), "keep")
            note.unlink()
        compare()

    def test_ac3_standalone_status_and_selection_agree_without_writes(self):
        self.exercise(False)

    def test_ac5_companion_status_and_selection_agree_without_writes(self):
        self.exercise(True)


class IntegrationFixture(WorkflowFixture):
    def candidate(self, record, ids, folder, wrong_project=False):
        from anchor_parallel import combine
        from pr_candidate import team_repo

        def check(project, code, revision, selected):
            self.assertEqual(team_repo(project), code)
            self.assertNotEqual(project, self.repo)
            self.assertNotEqual(code, self.team)
            self.assertEqual(git(code, "rev-parse", "HEAD"), revision)
            self.assertEqual(project == code, self.repo == self.team)
            for task in selected:
                self.assertEqual((code / (task + ".txt")).read_text(), task)
            return dict(project_commit="0" * 40 if wrong_project else git(project, "rev-parse", "HEAD"),
                        checks=[dict(command="read combined files", revision=revision,
                                     count=len(selected), status=0),
                                dict(command="run tests", revision=revision, count=len(selected), status=0)])

        return combine(record, self.repo, self.team, self.root / folder, ids, check,
                       approved=set(ids), requires={}, integrated=())

    def save_landed(self, candidate):
        from anchor_parallel import reconcile, save_progress
        latest = self.store.read()
        actual = reconcile(self.store, latest, self.team)
        self.assertEqual(actual["revision"], candidate["revision"])
        self.assertCountEqual(actual["landed"], candidate["selected"])
        self.assertEqual(self.store.read(), latest)
        progress = reconcile(self.store, latest, self.team, continuing=True)["record"]
        self.assertEqual(progress["state"]["pending"]["operation"], "progress")
        saved = save_progress(self.store, progress, self.repo, self.team)
        self.assertEqual(saved, save_progress(self.store, saved, self.repo, self.team))
        parent = candidate["revision"] if self.repo == self.team else candidate["project_commit"]
        self.assertEqual(git(self.repo, "rev-parse", "HEAD^"), parent)
        if self.repo != self.team:
            self.assertEqual(git(self.team, "rev-parse", "HEAD"), candidate["revision"])
        for task in candidate["selected"]:
            self.assertEqual(saved["state"]["workers"][task]["stage"], "integrated")
            self.assertEqual(git(self.team, "log", "--format=%s", "--", task + ".txt"), "Implement")
        return saved


class CheckoutValidationTests(IntegrationFixture):
    from contextlib import contextmanager

    @contextmanager
    def hidden(self, root, flags, edit=True):
        root = Path(root)
        path = root / "CLAUDE.md"
        original = path.read_bytes()
        for flag in flags:
            git(root, "update-index", "--" + flag, path.name)
        if edit:
            path.write_bytes(b"hidden")
        self.assertEqual(git(root, "--no-optional-locks", "status", "--porcelain"), "")
        index = Path(git(root, "rev-parse", "--absolute-git-dir")) / "index"
        before = index.read_bytes(), path.read_bytes()
        try:
            yield
            self.assertEqual((index.read_bytes(), path.read_bytes()), before)
        finally:
            for flag in flags:
                git(root, "update-index", "--no-" + flag, path.name)
            path.write_bytes(original)

    flags = (("assume-unchanged",), ("skip-worktree",), ("assume-unchanged", "skip-worktree"))

    def launch_checks(self, paired):
        from anchor_parallel import prepare_checkout, stage_launch, recover_launch, resume, stop
        self.layout(paired)
        record = self.reserve()
        info = prepare_checkout(self.store, record, "T3", self.repo, self.team, self.root / "task")
        def stage():
            return stage_launch(self.store, record, "T3", info, True, available=1)
        def retry():
            return recover_launch(self.store, record, "first", record["state"]["pending"],
                                  outcome="absent", protected=True, available=1)
        def check(action):
            for root in set((info["code"], info["project"])):
                for flags in self.flags:
                    with self.hidden(root, flags):
                        with self.assertRaisesRegex(ValueError, "Recheck"):
                            action()
                        self.assertEqual(self.store.read(), record)
        check(stage)
        record = stage()
        check(retry)
        record = retry()
        record = stop(self.store, record, "T3", inactive=set())
        record = retry()
        record = resume(self.store, record, self.binding, {}, "T3", verified=True)
        check(stage)
        self.assertEqual(stage()["state"]["pending"]["task"], "T3")

    def test_standalone_launch_retry_and_deferred_dispatch(self):
        self.launch_checks(False)

    def test_paired_launch_retry_and_deferred_dispatch(self):
        self.launch_checks(True)

    def test_before_callback_rejects_even_an_unchanged_flagged_file(self):
        import anchor_parallel as helper
        from unittest.mock import patch, Mock
        record = self.ready_tasks(False, ["T3", "T8"])
        original = helper._git
        def flag(root, *args):
            result = original(root, *args)
            if args[0] == "merge":
                git(root, "update-index", "--assume-unchanged", "CLAUDE.md")
            return result
        check = Mock(side_effect=AssertionError("called on an unverifiable checkout"))
        with patch.object(helper, "_git", side_effect=flag), self.assertRaises(ValueError):
            helper.combine(record, self.repo, self.team, self.root / "bad", ["T3"], check,
                           approved={"T3"}, requires={}, integrated=())
        check.assert_not_called()
        self.assertEqual(self.store.read(), record)
        self.candidate(record, ["T3"], "clean")

    def test_callback_cannot_hide_edits_in_either_combined_root(self):
        from anchor_parallel import combine
        self.binding["mode"] = "manual"
        record = self.ready_tasks(True, ["T3", "T8"])
        for role, flags in itertools.product(("project", "code"), self.flags):
            def check(project, code, revision, selected):
                root = project if role == "project" else code
                for flag in flags:
                    git(root, "update-index", "--" + flag, "CLAUDE.md")
                (root / "CLAUDE.md").write_text("hidden")
                self.assertEqual(git(root, "status", "--porcelain"), "")
                return dict(project_commit=git(project, "rev-parse", "HEAD"),
                            checks=[dict(command="run checks", count=1, revision=revision, status=0)])
            parent = self.root / (role + flags[0] + str(len(flags)))
            with self.assertRaises(ValueError):
                combine(record, self.repo, self.team, parent, ["T3"], check,
                        approved={"T3"}, requires={}, integrated=())
            self.assertEqual(self.store.read(), record)
            self.assertEqual(git(self.team, "rev-parse", "HEAD"), self.binding["code_commit"])
        self.candidate(record, ["T3"], "clean")

    def guarded(self, paired):
        import anchor_parallel as helper
        from contextlib import contextmanager
        from unittest.mock import patch
        record = self.ready_tasks(paired, ["T3", "T8"])
        candidate = self.candidate(record, ["T3"], "combined")
        worker = record["state"]["workers"]["T3"]["checkout"]
        original = helper._prepared_ref
        def advance():
            return helper.advance(self.store, record, self.team, candidate, default="main", approved=True)
        def destination():
            return git(self.team, "rev-parse", "HEAD"), git(self.team, "ls-files", "--stage"), (self.team / "T3.txt").exists()
        before = destination()
        roles = ["code", "project"] if paired else ["code"]
        for source, role in [*itertools.product(("worker", "combined"), roles), ("target", "code")]:
            path = {"worker": worker, "combined": candidate, "target": {"code": self.team}}[source][role]
            @contextmanager
            def change(root, command, refusal):
                with original(root, command, refusal) as txn:
                    if command.startswith("update "):
                        with self.hidden(path, ("skip-worktree",)):
                            yield txn
                    else:
                        yield txn
            with patch.object(helper, "_prepared_ref", change), self.assertRaises(ValueError):
                advance()
            self.assertEqual(destination(), before)
            latest = self.store.read()
            self.assertEqual(latest["state"]["workers"], record["state"]["workers"])
            self.assertEqual(latest["state"]["pending"]["operation"], "advance")
            record = helper.reconcile(self.store, latest, self.team, continuing=True)["record"]
            candidate = self.candidate(record, ["T3"], "retry" + str(record["generation"]))
        advance()
        self.assertEqual(git(self.team, "rev-parse", "HEAD"), candidate["revision"])

    def test_final_standalone_worker_candidate_and_destination(self):
        self.guarded(False)

    def test_final_paired_workers_candidates_and_destination(self):
        self.binding["mode"] = "manual"
        self.guarded(True)

    def test_verification_only_rechecks_the_combined_checkout(self):
        from anchor_parallel import advance, combine, confirm_launch, collect
        self.layout(False)
        record = self.reserve()
        record = confirm_launch(self.store, self.stage(record, "T3"), "T3", "writer")
        record = collect(self.store, record, "T3", "writer", self.proof(record, "T3"), approved=True)
        def check(project, code, revision, selected):
            return dict(project_commit=revision, checks=[dict(command="verify", count=1, revision=revision, status=0)])
        candidate = combine(record, self.repo, self.team, self.root / "verified", ["T3"], check,
                            approved={"T3"}, requires={}, integrated=())
        self.assertEqual(candidate["base"], candidate["revision"])
        with self.hidden(candidate["code"], self.flags[2]), self.assertRaises(ValueError):
            advance(self.store, record, self.team, candidate, default="main", approved=True)
        self.assertEqual(self.store.read(), record)
        advance(self.store, record, self.team, candidate, default="main", approved=True)


class TemporaryHookTests(IntegrationFixture):
    def install_markers(self):
        self.marker = self.root / "called"
        hooks = self.repo / ".githooks"
        hooks.mkdir()
        for name in ("post-checkout", "post-merge", "pre-merge-commit"):
            hook = hooks / name
            hook.write_text(f'#!/bin/sh\necho {name} >> "{self.marker}"\n')
            hook.chmod(0o755)
        git(self.repo, "add", ".githooks")
        git(self.repo, "commit", "-qm", "Add marker hooks")
        self.binding.update(project_commit=git(self.repo, "rev-parse", "HEAD"),
                            code_commit=git(self.repo, "rev-parse", "HEAD"))

    def layout(self, companion):
        super().layout(companion)
        for root in {self.repo, self.team}:
            git(root, "config", "core.hooksPath", ".githooks")

    def proof(self, record, task, change):
        if task == "T3":
            code = Path(record["state"]["workers"][task]["checkout"]["code"])
            with (code / ".githooks/post-merge").open("a") as hook:
                hook.write(f'echo changed >> "{self.marker}"\n')
        return super().proof(record, task, change)

    def exercise(self, companion):
        from anchor_parallel import _retire_checkout
        self.install_markers()
        record = self.ready_tasks(companion, ["T3", "T8"])
        self.assertFalse(self.marker.exists(), "worker checkout ran a hook")
        with self.assertRaises(ValueError):
            self.candidate(record, ["T3"], "failed", wrong_project=True)
        self.assertFalse(self.marker.exists(), "hook ran before failed verification")
        self.assertEqual(self.store.read(), record)
        candidate = self.candidate(record, ["T3", "T8"], "retry")
        self.assertEqual(len(git(candidate["code"], "show", "-s", "--format=%P").split()), 2)
        self.assertIn("changed", (Path(candidate["code"]) / ".githooks/post-merge").read_text())
        self.assertTrue(_retire_checkout(self.team, candidate["code"], candidate["revision"], ""))
        if companion:
            self.assertTrue(_retire_checkout(self.repo, candidate["project"], candidate["project_commit"], ""))
        self.assertFalse(self.marker.exists())
        for root in {self.repo, self.team}:
            self.assertEqual(git(root, "config", "core.hooksPath"), ".githooks")
            self.assertEqual(git(root, "status", "--porcelain"), "")

    def test_temporary_git_keeps_standalone_hooks_inert(self):
        self.exercise(False)

    def test_temporary_git_keeps_paired_hooks_inert(self):
        self.binding["mode"] = "manual"
        self.exercise(True)


class ProgressTransitionTests(IntegrationFixture):
    def follow_action(self, companion, mode, interrupted=False):
        from anchor_parallel import advance, choose, reconcile, resume, save_progress, stop
        action = ProtectionTests.root / ".claude/skills/anchor/actions/parallel.md"
        normal = action.read_text().split("## Advance and recover", 1)[1].split("After a stop or lost reply", 1)[0]
        self.assertRegex(" ".join(normal.split()),
                         r"After a successful advance.*?reconcile.*?continuing=True.*?returned.*?save_progress")
        self.binding["mode"] = mode
        record = self.ready_tasks(companion, ["T3", "T8"])
        ids = ["T3"] if mode == "manual" else choose(
            record, automatic=True, approved={"T3", "T8"})["selected"]
        candidate = self.candidate(record, ids, "first")
        if interrupted:
            pending = dict(candidate, operation="advance")
            record = self.store.save(record, self.binding, dict(record["state"], pending=pending))
            stop(self.store, record, inactive={"T3", "T8"})
            stopped = self.restart()
            self.assertEqual(reconcile(self.store, stopped, self.team)["landed"], [])
            with self.assertRaises(ValueError):
                save_progress(self.store, stopped, self.repo, self.team)
            self.assertEqual(self.store.read(), stopped)
            self.assertEqual(git(self.team, "rev-parse", "HEAD"), candidate["base"])
            cleared = reconcile(self.store, stopped, self.team, continuing=True)["record"]
            record = resume(self.store, cleared, self.binding, {}, verified=True)
            candidate = self.candidate(record, ids, "retry")
        pending = advance(self.store, record, self.team, candidate, default="main", approved=True)
        if interrupted:
            stop(self.store, self.restart(), inactive={"T3", "T8"})
            stopped = self.restart()
            with self.assertRaises(ValueError):
                save_progress(self.store, stopped, self.repo, self.team)
            self.assertEqual(self.store.read(), stopped)
        else:
            self.assertEqual(self.store.read(), pending)
        self.save_landed(candidate)
        self.assertEqual((self.repo / self.feature / "tasks.md").read_text().count("- Done: yes"), len(ids))

    def test_ac6_auto_standalone_normal(self):
        self.follow_action(False, "auto")

    def test_ac6_auto_standalone_restart(self):
        self.follow_action(False, "auto", interrupted=True)

    def test_ac6_auto_companion_normal(self):
        self.follow_action(True, "auto")

    def test_ac6_auto_companion_restart(self):
        self.follow_action(True, "auto", interrupted=True)

    def test_ac7_manual_standalone_normal(self):
        self.follow_action(False, "manual")

    def test_ac7_manual_standalone_restart(self):
        self.follow_action(False, "manual", interrupted=True)

    def test_ac7_manual_companion_normal(self):
        self.follow_action(True, "manual")

    def test_ac7_manual_companion_restart(self):
        self.follow_action(True, "manual", interrupted=True)


class PairedWorkflowTests(IntegrationFixture):
    def exercise(self, companion, arguments):
        from anchor_parallel import (advance, answer, ask, choose, collect, complete, confirm_launch,
                                     focus, parse_request, reconcile, recover_launch, resume, save_progress,
                                     start_batch, stop, transfer)
        self.layout(companion)
        operation, ids, manual = parse_request("parallel start" + arguments)
        self.assertEqual(operation, "start")
        self.binding["mode"] = "manual" if manual else "auto"
        capabilities = dict(isolated=True, communication=True, ownership=True, protected=True)
        record = start_batch(self.store, self.repo, self.binding, "batch", ids, capabilities, **self.analysis)
        selected = record["state"]["selected"]
        self.assertCountEqual(selected, ids or ["T2", "T3", "T8"])
        for index, task in enumerate(selected):
            staged = self.stage(record, task)
            pending = staged["state"]["pending"]
            if index == 1:
                held = confirm_launch(self.store, staged, task, None)
                self.assertEqual(self.restart(), held)
                staged = recover_launch(self.store, held, "batch", pending, outcome="absent",
                                        protected=True, available=1)
                self.assertEqual(staged["state"]["pending"]["checkout"], pending["checkout"])
            record = confirm_launch(self.store, staged, task, "host-" + task,
                                    attempt=staged["state"]["pending"].get("attempt"))
        workers = record["state"]["workers"]
        self.assertEqual(len(set(record["state"]["owners"].values())), len(selected))
        self.assertEqual(len({item["checkout"]["branch"] for item in workers.values()}), len(selected))
        self.assertTrue(all(item["stage"] == "running" for item in workers.values()))

        record = ask(self.store, record, ["T8"], "Which input?", "input")
        if "T2" in selected:
            record = ask(self.store, record, ["T2"], "Approve?", "tests")
        for task in selected:
            if task != "T3":
                self.assertTrue(focus(self.store, "T3")["tasks"][task]["question"])
        third = self.proof(record, "T3", "T3.txt")
        record = collect(self.store, record, "T3", "host-T3", third, approved=True)
        with self.assertRaises(ValueError):
            choose(record, ["T3", "T2" if "T2" in selected else "T8"], approved=set(selected))
        self.assertEqual(self.restart(), record)
        stop(self.store, record, "T8", inactive={"T8"})
        record = resume(self.store, self.restart(), self.binding, {"T8": "back"}, "T8", verified=True)
        choices = {"T8": ("input", "A")}
        if "T2" in selected:
            choices["T2"] = ("tests", "approve")
        record = answer(self.store, record, choices)
        if "T2" in selected:
            proof = self.proof(record, "T2", "T2.txt")
            record = collect(self.store, record, "T2", "host-T2", proof, approved=True)

        old = self.proof(record, "T8", "T8.txt")
        record = collect(self.store, record, "T8", "back", old, approved=True)
        manual_work = transfer(self.store, record, "T8", "developer", inactive=True)
        root = Path(old["cwd"])
        (root / "manual").write_text("checked")
        git(root, "add", "manual")
        git(root, "commit", "-qm", "Manual change")
        record = transfer(self.store, self.restart(), "T8", "returned", inactive=True)
        self.assertEqual(manual_work["state"]["owners"]["T8"], "developer")
        with self.assertRaises(ValueError):
            collect(self.store, record, "T8", "returned", old, approved=True)
        tip = git(root, "rev-parse", "HEAD")
        with self.assertRaises(ValueError):
            collect(self.store, record, "T8", "returned", dict(old, revision=tip), approved=True)
        self.assertEqual((root / "manual").read_text(), "checked")
        self.assertEqual((root / "T8.txt").read_text(), "T8")
        proof = dict(old, revision=tip, checks=[
            dict(command="read manual and T8.txt", count=2, revision=tip, status=0),
            dict(command="run tests", count=1, revision=tip, status=0)])
        record = collect(self.store, record, "T8", "returned", proof, approved=True)
        self.assertEqual(record["state"]["workers"]["T8"]["proof"]["checks"], proof["checks"])

        automatic = choose(record, automatic=True, approved=set(selected))["selected"]
        self.assertCountEqual(automatic, [] if manual else selected)
        if manual:
            picker = choose(record, approved=set(selected))
            self.assertCountEqual(picker["ready"], selected)
            self.assertEqual(picker["selected"], [])
            self.assertEqual(self.restart(), record)
        groups = [["T3"], [t for t in selected if t != "T3"]] if manual else [automatic]
        before = git(self.team, "rev-parse", "HEAD")
        with self.assertRaisesRegex(ValueError, "wrong project revision"):
            self.candidate(record, groups[0], "wrong", wrong_project=True)
        self.assertEqual(git(self.team, "rev-parse", "HEAD"), before)
        self.assertEqual(self.restart(), record)
        for number, group in enumerate(groups):
            candidate = self.candidate(record, group, "pass-" + str(number))
            self.assertEqual(candidate["base"], before)
            if number:
                self.assertEqual((Path(candidate["code"]) / "T3.txt").read_text(), "T3")
            advance(self.store, record, self.team, candidate, default="main", approved=True)
            if number == 0:
                record = self.save_landed(candidate)
            else:
                # The landed list includes the first selection on a later manual pass.
                result = reconcile(self.store, self.restart(), self.team, continuing=True)
                self.assertCountEqual(result["landed"], selected)
                self.assertEqual(result["revision"], candidate["revision"])
                record = save_progress(self.store, result["record"], self.repo, self.team)
                self.assertEqual(record, save_progress(self.store, record, self.repo, self.team))
                parent = candidate["revision"] if self.repo == self.team else candidate["project_commit"]
                self.assertEqual(git(self.repo, "rev-parse", "HEAD^"), parent)
            self.assertEqual(choose(record, group, approved=set())["selected"], [])
            before = git(self.team, "rev-parse", "HEAD")
        report = complete(self.store, self.restart(), self.repo, self.team, self.analysis)
        self.assertCountEqual(report["integrated"], selected)
        self.assertEqual(report["retained"], [])
        self.assertEqual(self.store.read()["state"]["owners"], {})
        self.assertEqual((self.team / "manual").read_text(), "checked")
        history = (self.repo / self.feature / "tasks.md").read_text()
        self.assertEqual(history.count("- Done: yes"), len(selected))
        for item in self.store.read()["state"]["workers"].values():
            self.assertEqual(history.count(item["proof"]["test"]), 1)
            for pair in (item["checkout"], item["combined"]):
                for key in ("code", "project"):
                    self.assertFalse(Path(pair[key]).exists())

    def test_ac6_standalone_automatic_recommended(self):
        self.exercise(False, "")

    def test_ac6_standalone_automatic_named(self):
        self.exercise(False, " T8 T3")

    def test_ac7_standalone_manual_recommended(self):
        self.exercise(False, " --manual-integration")

    def test_ac7_standalone_manual_named(self):
        self.exercise(False, " T8 T3 --manual-integration")

    def test_ac6_companion_automatic_recommended(self):
        self.exercise(True, "")

    def test_ac6_companion_automatic_named(self):
        self.exercise(True, " T8 T3")

    def test_ac7_companion_manual_recommended(self):
        self.exercise(True, " --manual-integration")

    def test_ac7_companion_manual_named(self):
        self.exercise(True, " T8 T3 --manual-integration")


class TakeoverRaceTests(WorkflowFixture):
    def exercise(self, companion):
        from concurrent.futures import ThreadPoolExecutor
        from threading import Barrier, Event
        from unittest.mock import patch
        from anchor_parallel import collect, confirm_launch, transfer

        self.layout(companion)
        record = self.reserve(["T8", "T3"])
        for task in ("T8", "T3"):
            record = confirm_launch(self.store, self.stage(record, task), task, "host-" + task)
        both_running = Barrier(2, timeout=20)
        at_save, release = Event(), Event()
        save = self.store.save

        def check(task):
            both_running.wait()
            return self.proof(record, task, task + ".txt")

        def delayed_save(prior, binding, state):
            if state["workers"]["T8"]["stage"] == "ready":
                at_save.set()
                self.assertTrue(release.wait(20))
            return save(prior, binding, state)

        with ThreadPoolExecutor(2) as pool:
            first = pool.submit(check, "T8")
            second = pool.submit(check, "T3")
            proof = first.result()
            other = second.result()
            with patch.object(self.store, "save", side_effect=delayed_save):
                reply = pool.submit(collect, self.store, record, "T8", "host-T8", proof, approved=True)
                self.assertTrue(at_save.wait(20))
                try:
                    held = transfer(self.store, record, "T8", "developer", inactive=True)
                    edit = Path(proof["cwd"]) / "manual"
                    edit.write_text("keep")
                finally:
                    release.set()
                with self.assertRaises(ValueError):
                    reply.result()
        self.assertEqual(self.restart(), held)
        self.assertEqual(held["state"]["owners"], {"T8": "developer", "T3": "host-T3"})
        self.assertNotIn("proof", held["state"]["workers"]["T8"])
        self.assertEqual(edit.read_text(), "keep")
        updated = collect(self.store, held, "T3", "host-T3", other, approved=True)
        self.assertEqual(updated["state"]["workers"]["T3"]["stage"], "ready")

    def test_ac4_standalone_late_reply_during_takeover(self):
        self.exercise(False)

    def test_ac4_companion_late_reply_during_takeover(self):
        self.exercise(True)


class DecisionTests(RunningFixture):
    def test_two_decisions_apply_once_while_an_independent_task_runs(self):
        from anchor_parallel import ask, answer, status
        record = self.launch(("T2","T3","T8"))
        record = ask(self.store, record, ["T2"], "Approve tests?", "scope2")
        record = ask(self.store, record, ["T8"], "Which host?", "scope8")
        view = status(self.store, eligible=["T4"])
        self.assertEqual(view["tasks"]["T3"]["stage"], "running")
        self.assertEqual(view["tasks"]["T2"]["question"], "Approve tests?")
        self.assertEqual(view["mode"], "auto")
        self.assertEqual(view["target"], "feat/sample")
        self.assertEqual(view["eligible"], ["T4"])
        with self.assertRaises(ValueError):
            answer(self.store, record, "yes")
        with self.assertRaises(ValueError):
            answer(self.store, record, {"T8": ("old", "A")})
        self.assertEqual(record, self.store.read())
        choices = {"T8": ("scope8", "A"), "T2": ("scope2", "approve")}
        result = answer(self.store, record, choices)
        self.assertEqual(status(self.store)["tasks"]["T8"]["stage"], "running")
        self.assertEqual(answer(self.store, result, choices), result)
        self.assertEqual(len(result["state"]["workers"]["T2"]["answers"]), 1)

    def test_shared_change_and_decline_block_only_affected_tasks(self):
        from anchor_parallel import ask, answer, status
        record = self.launch(("T2","T3","T8"))
        record = ask(self.store, record, ["T2","T8"], "Revise plan?", "shared")
        record = answer(self.store, record, {"T2": ("shared", "decline")})
        self.assertEqual(status(self.store)["tasks"]["T2"]["stage"], "blocked")
        record = answer(self.store, record, {"T8": ("shared", "revise")})
        self.assertEqual(status(self.store)["tasks"]["T8"]["stage"], "reassess")
        self.assertEqual(status(self.store)["tasks"]["T3"]["stage"], "running")
        self.assertEqual(self.store.read(), record)


class ControlTests(RunningFixture):
    def test_focus_and_switch_keep_ownership_and_questions(self):
        from anchor_parallel import focus, ask
        record = ask(self.store, self.launch(), ["T3"], "Approve?", "approval")
        for target in ("T8", "T3", None):
            view = focus(self.store, target)
            self.assertEqual(view["focus"], target)
            self.assertEqual(view["tasks"]["T3"]["question"], "Approve?")
            if target:
                self.assertEqual(view["detail"]["checkout"], record["state"]["workers"][target]["checkout"])
            self.assertEqual(self.store.read(), record)

    def test_takeover_waits_for_inactivity_then_invalidates_prior_results(self):
        from anchor_parallel import transfer, collect
        record = self.launch()
        proof = self.proof(record, "T8")
        record = collect(self.store, record, "T8", "host-T8", proof, approved=True)
        pending = transfer(self.store, record, "T8", "developer", inactive=False)
        self.assertEqual(pending["state"]["owners"]["T8"], "host-T8")
        self.assertEqual(pending["state"]["workers"]["T8"]["stage"], "transferring")
        held = transfer(self.store, pending, "T8", "developer", inactive=True)
        (Path(proof["cwd"]) / "manual").write_text("edit")
        returned = transfer(self.store, held, "T8", "new-worker", inactive=True)
        worker = returned["state"]["workers"]["T8"]
        self.assertNotIn("proof", worker)
        self.assertTrue(worker["recheck"])
        self.assertEqual(returned["state"]["owners"]["T3"], "host-T3")
        with self.assertRaises(ValueError):
            collect(self.store, returned, "T8", "host-T8", proof, approved=True)
        self.assertEqual((Path(proof["cwd"]) / "manual").read_text(), "edit")


class ResumeTests(RunningFixture):
    def test_stop_one_then_all_and_restore_only_unfinished_work(self):
        from anchor_parallel import stop, resume, collect, Recovery
        self.binding["mode"] = "manual"
        r = self.launch()
        edit = Path(r["state"]["workers"]["T8"]["checkout"]["code"]) / "local"
        edit.write_text("keep")
        r = stop(self.store, r, "T8", inactive={"T8"})
        self.assertEqual(r["state"]["workers"]["T3"]["stage"], "running")
        self.assertTrue(r["state"]["hold"])
        r = collect(self.store, r, "T3", "host-T3", self.proof(r,"T3"), approved=True)
        r = stop(self.store, r, inactive={"T8","T3"})
        self.assertTrue(r["state"]["stopped"])
        other = Recovery(self.home, self.repo, self.repo)
        restored = resume(other, r, self.binding, {"T8": "replacement"}, verified=True)
        self.assertEqual(restored["binding"]["mode"], "manual")
        self.assertEqual(restored["state"]["workers"]["T3"]["stage"], "ready")
        self.assertEqual(restored["state"]["owners"]["T8"], "replacement")
        self.assertEqual(edit.read_text(), "keep")
        self.assertEqual(resume(other, restored, self.binding, {"T8":"replacement"},
                                verified=True), restored)

    def test_unknown_owner_missing_checkout_and_changed_base_hold_resume(self):
        from anchor_parallel import stop, resume
        r = stop(self.store, self.launch(), "T8", inactive=set())
        self.assertEqual(r["state"]["workers"]["T8"]["stage"], "stopping")
        with self.assertRaises(ValueError):
            resume(self.store, r, self.binding, {"T8": "new"}, "T8", verified=True)
        r = stop(self.store, r, "T8", inactive={"T8"})
        with self.assertRaises(ValueError):
            resume(self.store, r, dict(self.binding, code_commit="a"*40),
                   {"T8":"new"}, "T8", verified=True)
        checkout = Path(r["state"]["workers"]["T8"]["checkout"]["code"])
        checkout.rename(self.root / "moved")
        with self.assertRaises(ValueError):
            resume(self.store, r, self.binding, {"T8":"new"}, "T8", verified=True)
        self.assertEqual(self.store.read(), r)

    def test_named_resume_preserves_pending_question_and_other_stops(self):
        from anchor_parallel import ask, stop, resume
        r = ask(self.store, self.launch(), ["T8"], "Approve?", "approval")
        r = stop(self.store, r, inactive={"T8","T3"})
        r = resume(self.store, r, self.binding, {"T8":"new"}, "T8", verified=True)
        self.assertEqual(r["state"]["workers"]["T8"]["stage"], "waiting")
        self.assertEqual(r["state"]["workers"]["T3"]["stage"], "stopped")
        self.assertTrue(r["state"]["hold"])


class ReadyFixture(RunningFixture):
    def ready(self, tasks=("T3","T8"), changes=None):
        from anchor_parallel import collect
        r = self.launch(tasks)
        for task in r["state"]["workers"]:
            proof = self.proof(r, task, (changes or {}).get(task, task + ".txt"))
            r = collect(self.store, r, task, "host-" + task, proof, approved=True)
        return r


class IntegrationSelectionTests(ReadyFixture):
    def test_manual_and_automatic_share_checked_eligibility(self):
        from anchor_parallel import choose
        record = self.ready()
        approved = {"T3","T8"}
        for mode in ("auto","manual"):
            for ids in ([], ["T3","T8"]):
                state = record["state"]
                saved = dict(record, binding=dict(record["binding"], mode=mode),
                             state=dict(state, intent=dict(state["intent"], ids=ids)))
                result = choose(saved, automatic=True, approved=approved)
                self.assertEqual(result["selected"], ["T3","T8"] if mode == "auto" else [])
                picker = choose(saved, approved=approved)
                self.assertEqual(picker["selected"], [])
                self.assertEqual(picker["ready"], ["T3","T8"])
                self.assertEqual(picker["target"], "feat/sample")
                self.assertEqual(choose(saved, ["T8","T3"], approved=approved,
                                        requires={"T8":["T3"]})["selected"], ["T3","T8"])
        self.assertEqual(self.store.read(), record)

    def test_unsafe_selection_refuses_everything_and_offers_safe_subset(self):
        from anchor_parallel import choose
        record = self.ready(("T2","T3","T8"))
        for stage in ("failed","waiting","blocked","stopped"):
            record["state"]["workers"]["T2"]["stage"] = stage
            self.assertEqual(choose(record, automatic=True, approved={"T3","T8"})["selected"], [])
            with self.assertRaisesRegex(ValueError, "/anchor parallel integrate T3"):
                choose(record, ["T3","T2"], approved={"T3","T8"})
        with self.assertRaises(ValueError):
            choose(record, ["T8"], approved={"T8"}, requires={"T8":["T3"]})
        self.assertEqual(choose(record, ["T3"], approved={"T3"})["selected"], ["T3"])
        record["state"]["workers"]["T3"]["stage"] = "integrated"
        self.assertEqual(choose(record, ["T3"], approved=set())["selected"], [])
        self.assertEqual(choose(record, ["T8"], approved={"T8"}, requires={"T8":["T3"]})["selected"], ["T8"])


class CandidateFixture(ReadyFixture):
    def combine(self, r, ids=("T3","T8"), folder="combined", check=None):
        from anchor_parallel import combine
        return combine(r, self.repo, self.repo, self.root / folder, ids,
                       check or self.passing_checks, approved=set(ids), requires={}, integrated=())

    def passing_checks(self, project, code, revision, tasks):
        self.assertEqual(git(code, "rev-parse", "HEAD"), revision)
        self.assertEqual(project, code)
        for task in tasks:
            self.assertTrue((Path(code) / (task + ".txt")).exists())
        return dict(project_commit=revision, checks=[
            dict(command="check callers", revision=revision, count=2, status=0),
            dict(command="run tests", revision=revision, count=1, status=0)])


class CombinedRevisionTests(CandidateFixture):
    def test_failed_or_mismatched_combined_checks_hold_the_destination_and_allow_retry(self):
        record = self.ready()
        base = git(self.repo, "rev-parse", "HEAD")
        for field in ("status","revision","project_commit"):
            def fail(project, code, revision, tasks):
                report = self.passing_checks(project, code, revision, tasks)
                if field == "project_commit":
                    report[field] = base
                else:
                    report["checks"][0][field] = 1 if field == "status" else base
                return report
            with self.assertRaises(ValueError):
                self.combine(record, folder=field, check=fail)
            self.assertEqual(git(self.repo,"rev-parse","HEAD"), base)
            self.assertEqual(self.store.read(), record)
        candidate = self.combine(record)
        for worker in record["state"]["workers"].values():
            git(self.repo, "merge-base", "--is-ancestor", worker["proof"]["test"], candidate["revision"])

    def test_conflict_keeps_worker_results_and_target(self):
        record = self.ready(changes={"T3":"same","T8":"same"})
        with self.assertRaisesRegex(ValueError, "T8"):
            self.combine(record)
        self.assertEqual(git(self.repo,"rev-parse","HEAD"), self.binding["code_commit"])
        self.assertEqual(git(self.repo,"status","--porcelain"), "")
        self.assertEqual(self.store.read(), record)

    def test_later_selection_includes_an_earlier_manual_update(self):
        record = self.ready()
        first = self.combine(record, ["T3"])
        git(self.repo, "merge", "--ff-only", first["revision"])
        later = self.combine(record, ["T8"], "later")
        self.assertEqual(later["base"], first["revision"])
        git(self.repo, "merge-base", "--is-ancestor", first["revision"], later["revision"])
        self.assertEqual(git(self.repo,"show",later["revision"]+":T8.txt"),"T8")


class ProgressTests(CandidateFixture):
    def prepared(self, companion=False):
        from anchor_parallel import Recovery
        self.project = self.repo
        if companion:
            self.project = self.root / "companion"
            git(self.repo, "clone", "-q", str(self.repo), str(self.project))
            git(self.project, "config", "user.name", "Test")
            git(self.project, "config", "user.email", "test@example.invalid")
            git(self.project, "switch", "-q", "-c", "main")
            (self.project / "docs").mkdir()
            (self.project / "docs/adopted-repo.md").write_text("- Code repo: ../project\n")
        self.pointer = self.project / "CLAUDE.md"
        self.plan = self.project / self.feature / "plan.md"
        self.tasks = self.project / self.feature / "tasks.md"
        self.pointer.write_text(self.pointer.read_text() + "- Task: T3\n- Next: /anchor build T3\n")
        self.plan.write_text(self.plan.read_text() + "## Task sequences\n")
        self.tasks.write_text(self.tasks.read_text().replace("- Done: no",
            "- Test commit: none\n- Test fixes: none\n- Done: no") + "## Reviews\nold\n## Later\nkeep\n")
        git(self.project, "add", ".")
        git(self.project, "commit", "-qm", "Progress fixture")
        project_commit = git(self.project, "rev-parse", "HEAD")
        self.binding["project_commit"] = self.binding["code_commit"] = git(self.repo, "rev-parse", "HEAD")
        r = self.ready()
        pending = dict(self.combine(r, ["T3"]), operation="progress")
        git(self.repo, "merge", "--ff-only", pending["revision"])
        if companion:
            self.binding["project_commit"] = project_commit
            self.store = Recovery(self.home, self.project, self.repo)
            pending["project_commit"] = self.binding["project_commit"]
            return self.store.save(None, self.binding, dict(r["state"], pending=pending))
        return self.store.save(r, self.binding, dict(r["state"], pending=pending))

    def test_interrupted_writes_and_lost_reply_repair_only_missing_progress(self):
        from anchor_parallel import save_progress, atomic_save
        from unittest.mock import patch
        record = self.prepared()
        first = record["state"]["pending"]["revision"]
        for path in (self.tasks, self.plan, self.pointer, self.store.path):
            def interrupt(target, *args, **kwargs):
                if target == path:
                    raise OSError("interrupted")
                atomic_save(target, *args, **kwargs)
            with patch("anchor_parallel.atomic_save", side_effect=interrupt):
                with self.assertRaises(OSError):
                    save_progress(self.store, record, self.project, self.repo)
        saved = save_progress(self.store, record, self.project, self.repo)
        self.assertEqual(save_progress(self.store, saved, self.project, self.repo), saved)
        self.assertEqual(git(self.project, "rev-list", "--count", first + "..HEAD"), "1")
        self.assertEqual(self.tasks.read_text().count("- Done: yes"), 1)
        self.assertEqual(self.plan.read_text().count("### T3: Work"), 1)
        self.assertIn("- Task: T2", self.pointer.read_text())
        self.assertIn("- Next: /anchor build T2", self.pointer.read_text())
        self.assertEqual(git(self.repo, "status", "--porcelain"), "")
        self.assertIsNone(saved["state"]["pending"])
        self.assertEqual(saved["state"]["workers"]["T3"]["integrated_revision"], first)
        self.assertNotIn("T3", saved["state"]["owners"])
        self.assertEqual(saved["state"]["workers"]["T8"]["stage"], "ready")

    def test_companion_preserves_other_edits_and_records_proof_in_its_own_history(self):
        from anchor_parallel import save_progress
        record = self.prepared(companion=True)
        tip = git(self.repo, "rev-parse", "HEAD")
        self.plan.write_text(self.plan.read_text() + "### T2: Other\nKeep this\n")
        self.pointer.write_text(self.pointer.read_text().replace("T3", "T8"))
        note = self.project / "docs/handoff.md"
        note.write_text("Important")
        save_progress(self.store, record, self.project, self.repo)
        self.assertEqual(tip, git(self.repo, "rev-parse", "HEAD"))
        self.assertEqual(note.read_text(), "Important")
        self.assertIn("Keep this", self.plan.read_text())
        self.assertNotIn("Keep this", git(self.project, "show", "HEAD:" + self.feature + "/plan.md"))
        self.assertIn("- Task: T8", self.pointer.read_text())
        self.assertIn("## Reviews\nold\n## Later\nkeep", self.tasks.read_text())
        test = record["state"]["workers"]["T3"]["proof"]["test"]
        self.assertIn(test, self.tasks.read_text())
        git(self.repo, "merge-base", "--is-ancestor", test, tip)
        message = git(self.project, "log", "-1", "--format=%B")
        for proof in (tip, "approved", "run tests", "check callers", "T3.txt"):
            self.assertIn(proof, message)

    def test_conflicting_progress_stops_before_any_write(self):
        from anchor_parallel import save_progress
        record = self.prepared()
        self.tasks.write_text(self.tasks.read_text().replace("## T3: Work", "## T3: Replaced"))
        before = git(self.repo, "diff")
        with self.assertRaises(ValueError):
            save_progress(self.store, record, self.project, self.repo)
        self.assertEqual(git(self.repo, "diff"), before)
        self.assertEqual(self.store.read(), record)


class TestHistoryTests(WorkflowFixture):
    prepared = ProgressTests.prepared
    ready = ReadyFixture.ready
    combine = CandidateFixture.combine
    passing_checks = CandidateFixture.passing_checks

    def start_worker(self, companion):
        from anchor_parallel import confirm_launch
        self.layout(companion)
        return confirm_launch(self.store, self.stage(self.reserve(), "T3"), "T3", "writer")

    def submit(self, record, proof):
        from anchor_parallel import collect
        return collect(self.store, record, "T3", "writer", proof, approved=True)

    def test_tests_only_requires_a_real_task_commit_and_accepts_the_tip(self):
        record = self.start_worker(True)
        root = Path(record["state"]["workers"]["T3"]["checkout"]["code"])
        (root / "test_feature").write_text("test_T3")
        git(root, "add", "test_feature")
        git(root, "commit", "-qm", "Test feature")
        proof = dict(self.proof(record, "T3"), kind="tests-only")
        tip = proof["revision"]
        unrelated = git(root, "commit-tree", "HEAD^{tree}", "-m", "Unrelated")
        for value in (None, "", tip[:12], "HEAD", "--all", tip + "\n", "0" * len(tip),
                      git(root, "rev-parse", "HEAD^{tree}"), unrelated, self.binding["code_commit"]):
            with self.assertRaises(ValueError):
                self.submit(record, dict(proof, test=value))
            self.assertEqual(self.store.read(), record)
        self.submit(record, dict(proof, test=tip))
        self.assertEqual(self.restart()["state"]["workers"]["T3"]["proof"]["test"], tip)

    def test_tasks_without_test_history_reject_test_fields(self):
        record = self.start_worker(False)
        proof = self.proof(record, "T3")
        for kind in ("documentation", "setup", "verification"):
            for fields in (dict(test=proof["revision"]), dict(fixes=[proof["revision"]])):
                with self.assertRaises(ValueError):
                    self.submit(record, dict(proof, kind=kind, **fields))
                self.assertEqual(self.store.read(), record)
        self.submit(record, proof)

    def test_corrections_must_follow_the_first_test_and_survive_restart(self):
        from anchor_parallel import choose, status, transfer
        record = self.start_worker(False)
        proof = self.proof(record, "T3", "change")
        root = Path(proof["cwd"])
        for fixes in (["HEAD"], [proof["test"]], [self.binding["code_commit"]],
                      [{"commit": "--all", "reason": "bad"}], "bad"):
            with self.assertRaises(ValueError):
                self.submit(record, dict(proof, fixes=fixes))
            self.assertEqual(self.store.read(), record)
        (root / "test_T3").write_text("corrected test_T3")
        git(root, "commit", "-qam", "Correct test")
        fix = git(root, "rev-parse", "HEAD")
        current = dict(self.proof(record, "T3"), kind="build", test=proof["test"],
                       fixes=[dict(commit=fix, reason="Correct the fixture")])
        self.submit(record, current)
        ready = self.restart()
        self.assertEqual(choose(ready, approved={"T3"})["ready"], ["T3"])
        changed = transfer(self.store, ready, "T3", "new", inactive=True)
        with self.assertRaises(ValueError):
            from anchor_parallel import collect
            collect(self.store, changed, "T3", "new", dict(current, test=proof["revision"]),
                    approved=True)
        self.assertEqual(status(self.store)["tasks"]["T3"]["stage"], "running")

    def test_saved_proof_is_checked_again_before_selection(self):
        from anchor_parallel import choose, status
        record = self.ready_tasks(True, ["T3", "T8"])
        state = json.loads(json.dumps(record["state"]))
        state["workers"]["T3"]["proof"]["test"] = "HEAD"
        self.store.save(record, record["binding"], state)
        stale = self.restart()
        self.assertTrue(status(self.store)["tasks"]["T3"]["stale"])
        self.assertEqual(choose(stale, approved={"T3", "T8"})["ready"], ["T8"])
        self.assertEqual(self.store.read(), stale)

    def test_progress_refuses_stale_test_references_before_git_or_file_writes(self):
        from anchor_parallel import save_progress
        from unittest.mock import patch
        self.binding["mode"] = "manual"
        record = self.prepared(companion=True)
        before = self.tasks.read_bytes(), self.plan.read_bytes(), git(self.project, "rev-parse", "HEAD")
        state = json.loads(json.dumps(record["state"]))
        state["workers"]["T3"]["proof"]["test"] = "HEAD"
        stale = self.store.save(record, record["binding"], state)
        with patch("subprocess.run", wraps=subprocess.run) as commands:
            with self.assertRaises(ValueError):
                save_progress(self.store, stale, self.project, self.repo)
            for call in commands.call_args_list:
                if "merge-base" in call.args[0]:
                    self.assertNotIn("HEAD", call.args[0])
        self.assertEqual(self.store.read(), stale)
        self.assertEqual(before, (self.tasks.read_bytes(), self.plan.read_bytes(),
                                  git(self.project, "rev-parse", "HEAD")))
        restored = self.store.save(stale, record["binding"], record["state"])
        saved = save_progress(self.store, restored, self.project, self.repo)
        self.assertEqual(save_progress(self.store, saved, self.project, self.repo), saved)
        self.assertIn(record["state"]["workers"]["T3"]["proof"]["test"], self.tasks.read_text())


class ProgressPrivacyTests(CandidateFixture):
    prepared = ProgressTests.prepared

    def save(self, record):
        from anchor_parallel import save_progress
        return save_progress(self.store, record, self.project, self.repo)

    def snapshot(self):
        return [(git(root, "show-ref"), (root / ".git/index").read_bytes(),
                 git(root, "diff", "HEAD")) for root in {self.repo, self.project}]

    def exercise(self, companion):
        from unittest.mock import patch
        import anchor_parallel
        self.binding["mode"] = "manual" if companion else "auto"
        record = self.prepared(companion)
        state = json.loads(json.dumps(record["state"]))
        proof = state["workers"]["T3"]["proof"]
        pending = state["pending"]
        proof["extra"] = {"raw": "/private/worker-marker"}
        proof["checks"][0].update(command="python3 " + proof["cwd"] + "/scripts/run.py",
                                  log="/private/check-marker")
        pending["report"]["checks"][0].update(command="check tests/example.py",
                                              details={"path": "/private/combined-marker"})
        record = self.store.save(record, record["binding"], state)
        expected = git(self.project, "rev-parse", "HEAD")
        original = anchor_parallel.atomic_save
        def lost_reply(path, *args):
            if path == self.store.path:
                raise OSError("interrupted")
            original(path, *args)
        with patch("anchor_parallel.atomic_save", side_effect=lost_reply), self.assertRaises(OSError):
            self.save(record)
        self.assertEqual(self.store.read(), record)
        saved = self.save(record)
        self.assertEqual(self.save(saved), saved)
        self.assertEqual(git(self.project, "rev-list", "--count", expected + "..HEAD"), "1")
        for root in {self.repo, self.project}:
            history = git(root, "log", "--all", "--format=%B", "-p")
            for marker in ("worker-marker", "check-marker", "combined-marker", str(self.root)):
                self.assertNotIn(marker, history)
            self.assertEqual(git(root, "status", "--porcelain"), "")
        message = git(self.project, "log", "-1", "--format=%B")
        for value in ("python3 ./scripts/run.py", "check tests/example.py", "approved", proof["test"]):
            self.assertIn(value, message)
        self.assertEqual(saved["state"]["workers"]["T3"]["proof"]["extra"], proof["extra"])
        if companion:
            self.assertEqual(git(self.repo, "rev-parse", "HEAD"), pending["revision"])

    def test_only_permitted_evidence_survives_standalone_repair(self):
        self.exercise(False)

    def test_only_permitted_evidence_survives_companion_repair(self):
        self.exercise(True)

    def test_unsafe_fields_stop_before_any_write(self):
        record = self.prepared(True)
        original = record["state"]
        before = self.snapshot()
        cases = [
            ("worker", "python3 --log=/private/worker-marker"),
            ("combined", r"check \/private\/escaped-marker"),
            ("combined", "check %2Fprivate%2Fencoded-marker"),
            ("combined", "check ../companion/tests"),
            ("combined", r"check C:\Users\private\marker"),
            ("decisions", ["approved\n/private/decision-marker"]),
            ("decisions", [{"value": "/private/nested-marker"}]),
            ("changes", ["../companion/plan.md"]),
            ("sequence", "sequenceDiagram\n    A->>B: See ~/private-marker"),
        ]
        for field, value in cases:
            state = json.loads(json.dumps(original))
            item = state["workers"]["T3"]
            if field == "worker":
                item["proof"]["checks"][0]["command"] = value
            elif field == "combined":
                state["pending"]["report"]["checks"][0]["command"] = value
            elif field == "changes":
                item[field] = value
            else:
                item["proof"][field] = value
            record = self.store.save(record, record["binding"], state)
            with self.assertRaises(ValueError):
                self.save(record)
            self.assertEqual(self.store.read(), record)
            self.assertEqual(self.snapshot(), before)
        restored = self.store.save(record, record["binding"], original)
        self.assertIsNone(self.save(restored)["state"]["pending"])

    def test_private_fix_reason_cannot_enter_task_files(self):
        record = self.prepared()
        state = json.loads(json.dumps(record["state"]))
        proof = state["workers"]["T3"]["proof"]
        proof["fixes"] = [dict(commit=proof["revision"], reason="see /tmp/fix-marker",
                               debug="/private/extra-marker")]
        record = self.store.save(record, record["binding"], state)
        before = self.snapshot()
        with self.assertRaises(ValueError):
            self.save(record)
        self.assertEqual(self.snapshot(), before)
        state["workers"]["T3"]["proof"]["fixes"][0]["reason"] = "Correct fixture"
        self.save(self.store.save(record, record["binding"], state))
        self.assertIn("Correct fixture", self.tasks.read_text())
        for content in (self.tasks.read_text(), git(self.repo, "show", ":" + self.feature + "/tasks.md"),
                        git(self.repo, "log", "-1", "--format=%B", "-p")):
            self.assertNotIn("extra-marker", content)


class ProgressRaceTests(CandidateFixture):
    prepared = ProgressTests.prepared

    def setup_progress(self, companion, mode):
        self.binding["mode"] = mode
        self.record = self.prepared(companion)
        self.parent = git(self.project, "rev-parse", "HEAD")
        self.index = self.project / ".git/index"
        self.lock = self.index.with_name("index.lock")
        self.note = self.project / "handoff"
        self.note.write_text("staged")
        git(self.project, "add", "handoff")
        self.note.write_text("working")

    def save(self):
        from anchor_parallel import save_progress
        return save_progress(self.store, self.record, self.project, self.repo)

    def check_recovery(self):
        saved = self.save()
        self.assertIsNone(saved["state"]["pending"])
        self.assertEqual(git(self.project, "rev-list", "--count", self.parent + "..HEAD"), "1")
        self.assertEqual(self.tasks.read_text().count("- Done: yes"), 1)
        self.assertEqual(self.plan.read_text().count("### T3: Work"), 1)
        self.assertEqual(git(self.project, "show", ":handoff"), "staged")
        self.assertEqual(self.note.read_text(), "working")
        self.assertEqual(git(self.project, "diff", "--cached", "--name-only"), "handoff")
        if self.repo != self.project:
            self.assertEqual(git(self.repo, "rev-parse", "HEAD"), self.record["state"]["pending"]["revision"])

    def at_branch_write(self, callback, *, after=False):
        # Synchronize an independent Git command with the exact write, without sleeps.
        from unittest.mock import patch
        call = subprocess.check_output

        def barrier(args, **kwargs):
            if len(args) < 4 or args[3] not in ("commit", "update-ref"):
                return call(args, **kwargs)
            if not after:
                callback()
            result = call(args, **kwargs)
            if after:
                callback()
            return result

        return patch("subprocess.check_output", side_effect=barrier)

    def competing_commit(self, companion, mode):
        self.setup_progress(companion, mode)
        tree = git(self.project, "write-tree")
        other = git(self.project, "commit-tree", tree, "-p", self.parent, "-m", "Other writer")

        # Use an independent process outside the intercepted progress command.
        def compete():
            subprocess.run(["git", "-C", self.project, "update-ref", "HEAD", other, self.parent],
                           check=True)

        with self.at_branch_write(compete), self.assertRaises(ValueError):
            self.save()
        self.assertEqual(git(self.project, "rev-parse", "HEAD"), other)
        self.assertEqual(git(self.project, "show", "HEAD:handoff"), "staged")
        self.assertEqual(self.store.read(), self.record)
        self.assertEqual(self.note.read_text(), "working")
        git(self.project, "branch", "other-work", other)
        git(self.project, "update-ref", "HEAD", self.parent, other)
        self.check_recovery()
        self.assertEqual(git(self.project, "show", "other-work:handoff"), "staged")

    def test_ac7_locked_index_and_rejected_hook_prevent_commit(self):
        self.setup_progress(True, "manual")
        hook = self.project / ".git/hooks/pre-commit"
        hook.write_text("#!/bin/sh\nexit 1\n")
        hook.chmod(0o755)
        with self.assertRaises((ValueError, subprocess.CalledProcessError)):
            self.save()
        self.assertEqual(git(self.project, "rev-parse", "HEAD"), self.parent)
        hook.unlink()
        self.lock.write_bytes(b"other writer")
        before = self.index.read_bytes()
        with self.assertRaises((ValueError, subprocess.CalledProcessError)):
            self.save()
        self.assertEqual(git(self.project, "rev-parse", "HEAD"), self.parent)
        self.assertEqual(self.index.read_bytes(), before)
        self.assertEqual(self.lock.read_bytes(), b"other writer")
        self.assertEqual(self.store.read(), self.record)
        self.lock.unlink()
        self.check_recovery()

    def interrupt_after_commit(self):
        def interrupt():
            raise OSError("lost reply")

        with self.at_branch_write(interrupt, after=True), self.assertRaisesRegex(OSError, "lost reply"):
            self.save()
        self.assertEqual(self.store.read(), self.record)
        self.assertFalse(self.lock.exists())
        self.assertEqual(git(self.project, "rev-parse", "HEAD^"), self.parent)

    def test_ac5_retry_validates_all_entries_before_repair(self):
        self.setup_progress(False, "manual")
        self.interrupt_after_commit()
        git(self.project, "update-index", "--chmod=+x", "CLAUDE.md")
        before = git(self.project, "ls-files", "--stage")
        with self.assertRaises(ValueError):
            self.save()
        self.assertEqual(git(self.project, "ls-files", "--stage"), before)
        self.assertEqual(self.store.read(), self.record)
        git(self.project, "update-index", "--chmod=-x", "CLAUDE.md")
        self.check_recovery()

    def race_staging(self, companion, mode, retry):
        import os
        from unittest.mock import patch

        self.setup_progress(companion, mode)
        if retry:
            self.interrupt_after_commit()
        blob = git(self.project, "hash-object", "-w", "handoff")
        results = []
        replace = os.replace
        call = subprocess.check_output

        def stage():
            result = subprocess.run(["git", "-C", self.project, "update-index", "--cacheinfo",
                                     "100755", blob, "CLAUDE.md"], capture_output=True)
            results.append(result)

        def index_command(args, **kwargs):
            if args[3:4] and args[3] == "update-index" and "CLAUDE.md" in args and not kwargs.get("env"):
                stage()
            return call(args, **kwargs)

        def index_replace(source, destination):
            if Path(destination) == self.index:
                stage()
            return replace(source, destination)

        with patch("subprocess.check_output", side_effect=index_command), patch("os.replace", index_replace):
            self.save()
        self.assertEqual(len(results), 1)
        if results[0].returncode == 0:
            self.assertEqual(git(self.project, "show", ":CLAUDE.md"), "working")
            self.assertTrue(git(self.project, "ls-files", "-s", "CLAUDE.md").startswith("100755 "))
        else:
            self.assertIn(b"index.lock", results[0].stderr)
        self.assertEqual(git(self.project, "show", ":handoff"), "staged")
        self.assertIsNone(self.store.read()["state"]["pending"])
        self.assertEqual(git(self.project, "rev-list", "--count", self.parent + "..HEAD"), "1")

    def test_ac6_competing_commit_keeps_its_tree(self):
        self.competing_commit(False, "auto")

    def test_ac7_companion_competing_commit_keeps_its_tree(self):
        self.competing_commit(True, "manual")

    def test_ac7_staging_during_first_save(self):
        self.race_staging(True, "manual", False)

    def test_ac6_staging_during_first_save(self):
        self.race_staging(False, "auto", False)

    def test_ac5_staging_during_companion_repair(self):
        self.race_staging(True, "auto", True)

    def test_ac5_staging_during_standalone_repair(self):
        self.race_staging(False, "manual", True)


class CompanionAdvanceTests(RunningFixture):
    def setUp(self):
        super().setUp()
        from anchor_parallel import Recovery

        self.team = self.root / "team"
        git(self.repo, "clone", "-q", str(self.repo), str(self.team))
        git(self.team, "config", "user.name", "Test")
        git(self.team, "config", "user.email", "test@example.invalid")
        git(self.repo, "switch", "-qc", "main")
        (self.repo / "docs").mkdir()
        (self.repo / "docs/adopted-repo.md").write_text("- Code repo: ../team\n")
        git(self.repo, "add", "docs")
        git(self.repo, "commit", "-qm", "Adopt team")
        self.binding["project_commit"] = git(self.repo, "rev-parse", "HEAD")
        self.store = Recovery(self.home, self.repo, self.team)
        self.spec = self.repo / self.feature / "spec.md"
        self.before = self.destination()

    def destination(self):
        return (git(self.team, "rev-parse", "HEAD"), git(self.team, "ls-files", "--stage"),
                git(self.team, "status", "--porcelain"), git(self.team, "diff", "HEAD"))

    def prepare(self, mode):
        from anchor_parallel import choose, collect, confirm_launch, prepare_checkout, stage_launch

        self.binding["mode"] = mode
        tasks = ["T3", "T8"]
        record = self.reserve(tasks)
        for task in tasks:
            info = prepare_checkout(self.store, record, task, self.repo, self.team, self.root / task)
            staged = stage_launch(self.store, record, task, info, True)
            owner = "host-" + task
            record = confirm_launch(self.store, staged, task, owner)
            proof = self.proof(record, task, task + ".txt")
            record = collect(self.store, record, task, owner, proof, approved=True)
        self.ids = choose(record, automatic=True, approved=set(tasks))["selected"] if mode == "auto" else ["T3"]
        self.assertEqual(self.ids, tasks if mode == "auto" else ["T3"])
        self.combine("candidate")

    def combine(self, folder):
        from anchor_parallel import combine

        def check(project, code, revision, tasks):
            self.assertNotEqual(project, self.repo)
            self.assertEqual(git(code, "rev-parse", "HEAD"), revision)
            for task in tasks:
                self.assertEqual((code / (task + ".txt")).read_text(), task)
            return dict(project_commit=git(project, "rev-parse", "HEAD"), checks=[
                dict(command="check files", count=len(tasks), status=0, revision=revision),
                dict(command="run tests", revision=revision, count=1, status=0)])

        self.record = self.store.read()
        self.candidate = combine(self.record, self.repo, self.team, self.root / folder,
                                 self.ids, check, approved=set(self.ids), requires={}, integrated=())

    def advance(self):
        from anchor_parallel import advance
        return advance(self.store, self.record, self.team, self.candidate, default="main", approved=True)

    def verify_refusal(self):
        from anchor_parallel import reconcile
        self.assertEqual(self.destination(), self.before)
        self.assertFalse((self.team / "T3.txt").exists())
        saved = self.store.read()
        self.assertEqual(saved["state"]["workers"], self.record["state"]["workers"])
        if saved["state"].get("pending"):
            result = reconcile(self.store, saved, self.team, continuing=True)
            self.assertEqual(result["landed"], [])
            self.assertIsNone(result["record"]["state"]["pending"])

    def finish(self):
        from anchor_parallel import reconcile, save_progress
        actual = git(self.team, "rev-parse", "HEAD")
        self.assertEqual(actual, self.candidate["revision"])
        landed = reconcile(self.store, self.store.read(), self.team, continuing=True)["record"]
        saved = save_progress(self.store, landed, self.repo, self.team)
        self.assertEqual(save_progress(self.store, saved, self.repo, self.team), saved)
        self.assertEqual(git(self.repo, "rev-parse", "HEAD^"), self.candidate["project_commit"])
        self.assertEqual(git(self.team, "rev-parse", "HEAD"), actual)
        tasks = (self.repo / self.feature / "tasks.md").read_text()
        self.assertEqual(tasks.count("- Done: yes"), len(self.ids))
        for task in self.ids:
            self.assertEqual(saved["state"]["workers"][task]["stage"], "integrated")
            self.assertEqual(git(self.team, "log", "--format=%s", "--", task + ".txt"), "Implement")

    def writer_first(self, mode):
        from unittest.mock import patch
        self.prepare(mode)
        original = self.spec.read_text()
        save = self.store.save

        def withdraw(*args, **kwargs):
            pending = save(*args, **kwargs)
            self.spec.write_text(original.replace("approved", "draft"))
            git(self.repo, "commit", "-qam", "Withdraw approval")
            return pending

        with patch.object(self.store, "save", side_effect=withdraw), self.assertRaises(ValueError):
            self.advance()
        self.verify_refusal()
        self.assertIn("draft", self.spec.read_text())
        self.assertEqual(git(self.candidate["project"], "rev-parse", "HEAD"),
                         self.candidate["project_commit"])
        self.spec.write_text(original)
        git(self.repo, "commit", "-qam", "Approve reviewed inputs again")
        self.combine("retry")
        self.advance()
        self.finish()

    def anchor_first(self, mode):
        import anchor_parallel
        from unittest.mock import patch
        self.prepare(mode)
        old = self.candidate["project_commit"]
        other = git(self.repo, "commit-tree", "HEAD^{tree}", "-p", old, "-m", "Concurrent")
        update = ["git", "-C", self.repo, "update-ref", "refs/heads/main", other, old]
        call = anchor_parallel._git
        attempts = []

        def compete(root, *args):
            if args[0] == "read-tree":
                attempts.append(subprocess.run(update, capture_output=True))
            return call(root, *args)

        note = self.repo / "docs/handoff.md"
        note.write_text("Keep local progress")
        with patch.object(anchor_parallel, "_git", side_effect=compete):
            self.advance()
        self.assertEqual(len(attempts), 1)
        self.assertNotEqual(attempts[0].returncode, 0)
        self.assertEqual(git(self.repo, "rev-parse", "HEAD"), old)
        self.finish()
        self.assertEqual(note.read_text(), "Keep local progress")
        self.assert_unlocked()

    def assert_unlocked(self):
        for root in (self.repo, self.team):
            tip = git(root, "rev-parse", "HEAD")
            git(root, "update-ref", "HEAD", tip, tip)

    def test_ac6_automatic_writer_first(self):
        self.writer_first("auto")

    def test_ac7_manual_writer_first(self):
        self.writer_first("manual")

    def test_ac6_automatic_guard_first(self):
        self.anchor_first("auto")

    def test_ac7_manual_guard_first(self):
        self.anchor_first("manual")

    def test_ac7_reject_stale_inputs_and_unbound_candidate(self):
        from anchor_parallel import Recovery
        self.prepare("manual")
        original = self.candidate
        legacy = ("base", "revision", "project_commit", "selected", "report", "code",
                  "project", "target", "source")
        self.candidate = {key: original[key] for key in legacy}
        with self.assertRaises(ValueError):
            self.advance()
        self.verify_refusal()
        self.combine("wrong-root")
        other = self.root / "second"
        git(self.repo, "worktree", "add", "-q", "--detach", str(other), "HEAD")
        store = self.store
        self.store = Recovery(self.home, other, self.team)
        with self.assertRaises(ValueError):
            self.advance()
        self.store = store
        self.verify_refusal()
        self.combine("branch")
        git(self.repo, "switch", "-qc", "other")
        with self.assertRaises(ValueError):
            self.advance()
        self.verify_refusal()
        git(self.repo, "switch", "-q", "main")
        for name in ("spec.md", "plan.md", "tasks.md", "CLAUDE.md"):
            self.combine("changed-" + name)
            path = self.repo / name if name == "CLAUDE.md" else self.repo / self.feature / name
            prior = path.read_text()
            path.write_text(prior.replace("Approval: user", "Approval: pending").replace(
                self.feature, "specs/002-other"))
            with self.assertRaises(ValueError):
                self.advance()
            self.verify_refusal()
            path.write_text(prior)
        self.combine("worker")
        worker = Path(self.record["state"]["workers"]["T3"]["proof"]["cwd"])
        (worker / "T3.txt").write_text("changed")
        with self.assertRaises(ValueError):
            self.advance()
        self.verify_refusal()
        self.assertEqual((worker / "T3.txt").read_text(), "changed")

    def test_ac6_release_guards_after_hook_refusal_and_interruption(self):
        import anchor_parallel
        from unittest.mock import patch
        self.prepare("auto")
        hook = self.team / ".git/hooks/reference-transaction"
        hook.write_text("#!/bin/sh\nexit 1\n")
        hook.chmod(0o755)
        with self.assertRaises(ValueError):
            self.advance()
        hook.unlink()
        self.verify_refusal()
        self.assert_unlocked()
        self.combine("interrupt")
        call = anchor_parallel._git
        blocked = []

        def interrupt(root, *args):
            if args[0] == "read-tree":
                tip = self.candidate["project_commit"]
                result = subprocess.run(["git", "-C", self.repo, "update-ref", "HEAD", tip, tip],
                                        capture_output=True)
                blocked.append(result.returncode != 0)
                raise OSError("interruption")
            return call(root, *args)

        with patch.object(anchor_parallel, "_git", side_effect=interrupt), self.assertRaises(OSError):
            self.advance()
        self.assertEqual(blocked, [True])
        self.verify_refusal()
        self.assert_unlocked()
        self.combine("resume")
        self.advance()
        self.finish()


class ProtectedTargetTests(IntegrationFixture):
    def prepare(self, branch, default, companion=False):
        git(self.repo, "branch", "-m", branch)
        self.binding.update(target=branch, default_branch=default)
        record = self.ready_tasks(companion, ["T3", "T8"])
        return record, self.candidate(record, ["T3", "T8"], "combined")

    def snapshot(self):
        return (git(self.team, "show-ref"), (self.team / ".git/index").read_bytes(),
                git(self.team, "diff", "HEAD"), (self.team / "T3.txt").exists(),
                self.store.path.read_bytes())

    def refused(self, record, candidate, default):
        from anchor_parallel import advance
        before = self.snapshot()
        with self.assertRaises(ValueError):
            advance(self.store, record, self.team, candidate, default=default, approved=True)
        self.assertEqual(self.snapshot(), before)

    def test_main_is_protected_even_with_another_default(self):
        self.refused(*self.prepare("main", "stable"), "stable")

    def test_master_is_protected_in_manual_mode(self):
        self.binding["mode"] = "manual"
        self.refused(*self.prepare("master", "main"), "main")

    def test_custom_default_refuses_a_substituted_argument_and_recovery(self):
        from anchor_parallel import reconcile
        record, candidate = self.prepare("stable", "stable", True)
        pending = dict(candidate, operation="advance")
        saved = self.store.save(record, record["binding"], dict(record["state"], pending=pending))
        before = self.snapshot()
        with self.assertRaises(ValueError):
            reconcile(self.store, saved, self.team, continuing=True)
        self.assertEqual(self.snapshot(), before)
        restored = self.store.save(saved, record["binding"], record["state"])
        self.refused(restored, self.candidate(restored, ["T3"], "retry"), "main")

    def test_missing_or_inconsistent_default_stops_before_progress(self):
        from anchor_parallel import advance, save_progress, reconcile
        record, candidate = self.prepare("feat/main-page", "stable", True)
        for value in (None, "", "main", "old-default"):
            self.refused(record, candidate, value)
        git(self.team, "switch", "-qc", "stable")
        self.refused(record, candidate, "stable")
        git(self.team, "switch", "-q", "feat/main-page")
        updated = advance(self.store, record, self.team, candidate, default="stable", approved=True)
        progress = reconcile(self.store, updated, self.team, continuing=True)["record"]
        state = dict(progress["state"])
        state.pop("default_branch", None)
        missing = self.store.save(progress, progress["binding"], state)
        before = self.snapshot(), git(self.repo, "rev-parse", "HEAD")
        with self.assertRaises(ValueError):
            save_progress(self.store, missing, self.repo, self.team)
        self.assertEqual((self.snapshot(), git(self.repo, "rev-parse", "HEAD")), before)
        restored = self.store.save(missing, progress["binding"], progress["state"])
        saved = save_progress(self.store, restored, self.repo, self.team)
        self.assertIsNone(saved["state"]["pending"])
        self.assertEqual(git(self.repo, "branch", "--show-current"), "main")
        self.assertEqual(git(self.team, "rev-parse", "HEAD"), candidate["revision"])

    def variant(self, branch, default, companion, mode):
        # Rename after the layout exists. A file system that ignores letter case
        # cannot hold companion main and a variant of it in one repository.
        from anchor_parallel import confirm_launch, collect
        self.layout(companion)
        git(self.team, "branch", "-M", branch)
        self.binding.update(target=branch, default_branch=default, mode=mode)
        record = self.reserve(["T3", "T8"])
        for task in ("T3", "T8"):
            record = confirm_launch(self.store, self.stage(record, task), task, "host-" + task)
            record = collect(self.store, record, task, "host-" + task,
                             self.proof(record, task, task + ".txt"), approved=True)
        return record, self.candidate(record, ["T3", "T8"], "combined")

    def refused_as_default(self, action, *args, **options):
        before = self.snapshot()
        with self.assertRaisesRegex(ValueError, "Verify the reserved default"):
            action(*args, **options)
        self.assertEqual(self.snapshot(), before)

    def letter_case(self, branch, default, companion, mode, retry_first):
        from anchor_parallel import advance, reconcile
        record, candidate = self.variant(branch, default, companion, mode)

        def retry(record):
            pending = dict(candidate, operation="advance")
            saved = self.store.save(record, record["binding"], dict(record["state"], pending=pending))
            self.refused_as_default(reconcile, self.store, saved, self.team, continuing=True)
            return self.store.save(saved, record["binding"], record["state"])

        if retry_first:
            record = retry(record)
            candidate = self.candidate(record, ["T3", "T8"], "again")
        self.refused_as_default(advance, self.store, record, self.team, candidate,
                                default=default, approved=True)
        if not retry_first:
            retry(record)

    def test_main_in_another_letter_case_is_protected(self):
        self.letter_case("Main", "main", False, "auto", False)

    def test_upper_case_master_is_protected_in_a_companion(self):
        self.letter_case("MASTER", "main", True, "manual", True)

    def test_custom_default_in_another_letter_case_is_protected(self):
        self.letter_case("Trunk", "trunk", True, "auto", False)

    def test_upper_case_main_is_protected_with_another_default(self):
        self.letter_case("MAIN", "stable", False, "manual", True)

    def test_branch_that_contains_a_protected_name_still_advances(self):
        from anchor_parallel import advance
        record, candidate = self.variant("feat/Main-menu", "main", False, "auto")
        advance(self.store, record, self.team, candidate, default="main", approved=True)
        self.assertEqual(git(self.team, "rev-parse", "HEAD"), candidate["revision"])
        self.assertEqual(git(self.team, "branch", "--show-current"), "feat/Main-menu")

    def test_branch_that_starts_with_a_protected_name_still_saves_progress(self):
        from anchor_parallel import advance
        record, candidate = self.variant("maintenance", "main", True, "manual")
        advance(self.store, record, self.team, candidate, default="main", approved=True)
        self.save_landed(candidate)
        self.assertEqual(git(self.team, "branch", "--show-current"), "maintenance")


class BranchUpdateTests(CandidateFixture):
    def test_update_keeps_files_and_index_at_the_exact_verified_revision(self):
        from anchor_parallel import advance
        r = self.ready()
        candidate = self.combine(r)
        pending = advance(self.store, r, self.repo, candidate, default="main", approved=True)
        self.assertEqual(pending["state"]["pending"]["revision"], candidate["revision"])
        self.assertEqual(git(self.repo, "rev-parse", "HEAD"), candidate["revision"])
        self.assertEqual(git(self.repo, "status", "--porcelain"), "")
        self.assertEqual((self.repo / "T3.txt").read_text(), "T3")

    def test_default_dirty_ignored_and_hook_refusal_preserve_checkout(self):
        from anchor_parallel import advance
        r = self.ready()
        candidate = self.combine(r)
        tree = git(self.repo, "write-tree")
        def refused(default="main"):
            with self.assertRaises(ValueError):
                advance(self.store, r, self.repo, candidate, default=default, approved=True)
            self.assertEqual(git(self.repo, "rev-parse", "HEAD"), candidate["base"])
            self.assertEqual(git(self.repo, "write-tree"), tree)
            self.assertFalse((self.repo / "T8.txt").exists())
        refused("feat/sample")
        tracked = self.repo / "CLAUDE.md"
        original = tracked.read_text()
        tracked.write_text("local")
        refused()
        self.assertEqual(tracked.read_text(), "local")
        tracked.write_text(original)
        (self.repo / ".git/info/exclude").write_text("T3.txt\n")
        local = self.repo / "T3.txt"
        local.write_text("keep")
        refused()
        self.assertEqual(local.read_text(), "keep")
        local.unlink()
        hook = self.repo / ".git/hooks/reference-transaction"
        hook.write_text("#!/bin/sh\necho called >> hook-ran\nexit 1\n")
        hook.chmod(0o755)
        refused()
        self.assertTrue((self.repo / "hook-ran").exists())

    def test_other_client_wins_after_validation_without_unintended_checkout_changes(self):
        from anchor_parallel import advance
        from unittest.mock import patch
        r = self.ready()
        candidate = self.combine(r)
        old_tree = git(self.repo, "write-tree")
        other = git(self.repo, "commit-tree", old_tree, "-p", candidate["base"], "-m", "Other")
        save = self.store.save
        def race(*args, **kwargs):
            pending = save(*args, **kwargs)
            git(self.repo, "update-ref", "refs/heads/feat/sample", other, candidate["base"])
            return pending
        with patch.object(self.store, "save", side_effect=race):
            with self.assertRaises(ValueError):
                advance(self.store, r, self.repo, candidate, default="main", approved=True)
        self.assertEqual(git(self.repo, "rev-parse", "HEAD"), other)
        self.assertEqual(git(self.repo, "write-tree"), old_tree)
        self.assertEqual(git(self.repo, "status", "--porcelain"), "")


class VerificationRecoveryTests(WorkflowFixture):
    def prepare(self, companion, mode, mixed=False):
        from anchor_parallel import collect, confirm_launch
        self.binding["mode"] = mode
        self.layout(companion)
        record = self.reserve(["T3", "T8"])
        for key in ("T3", "T8"):
            record = confirm_launch(self.store, self.stage(record, key), key, key)
            change = "T8.txt" if mixed and key == "T8" else None
            proof = self.proof(record, key, change)
            record = collect(self.store, record, key, key, proof, approved=True)
        return record

    def candidate(self, record, ids, name):
        from anchor_parallel import combine

        def check(project, code, revision, selected):
            self.assertEqual(git(code, "rev-parse", "HEAD"), revision)
            self.assertEqual(list(selected), ids)
            return dict(project_commit=git(project, "rev-parse", "HEAD"),
                        checks=[dict(command="verify inputs", count=1, status=0, revision=revision),
                                dict(command="run tests", count=1, status=0, revision=revision)])

        return combine(record, self.repo, self.team, self.root / name, ids, check,
                       approved=set(ids), requires={}, integrated=())

    def advance(self, record, candidate):
        from anchor_parallel import advance
        return advance(self.store, record, self.team, candidate, default="main", approved=True)

    def snapshot(self):
        return [(git(root, "show-ref"), (root / ".git/index").read_bytes(),
                 git(root, "diff", "HEAD")) for root in {self.repo, self.team}]

    def pending_only(self, record):
        from anchor_parallel import complete, reconcile, save_progress, status
        before = self.snapshot()
        owners = record["state"]["owners"]
        view = status(self.store)
        self.assertEqual(view["pending"], record["state"]["pending"])
        for key in ("T3", "T8"):
            self.assertNotEqual(view["tasks"][key]["stage"], "integrated")
            self.assertEqual(view["tasks"][key]["owner"], key)
        with self.assertRaises(ValueError):
            complete(self.store, record, self.repo, self.team, self.analysis)
        with self.assertRaises(ValueError):
            save_progress(self.store, record, self.repo, self.team)
        report = reconcile(self.store, record, self.team)
        self.assertEqual(self.store.read(), record)
        self.assertEqual(report["landed"], [])
        self.assertEqual(report["remaining"], ["T3", "T8"])
        result = reconcile(self.store, record, self.team, continuing=True)
        self.assertEqual(result["landed"], [])
        cleared = result["record"]
        self.assertIsNone(cleared["state"]["pending"])
        self.assertEqual(cleared["state"]["owners"], owners)
        self.assertEqual(self.snapshot(), before)
        return cleared

    def finish_once(self, record, ids):
        from anchor_parallel import reconcile, save_progress, stop
        from unittest.mock import patch
        candidate = self.candidate(record, ids, "fresh")
        self.advance(record, candidate)  # Lose the reply after successful verification.
        stopped = stop(self.store, self.restart(), inactive={"T3", "T8"})
        self.assertCountEqual(reconcile(self.store, stopped, self.team)["landed"], ids)
        progress = reconcile(self.store, stopped, self.team, continuing=True)["record"]
        self.assertEqual(progress["state"]["pending"]["operation"], "progress")
        with patch.object(self.store, "save", side_effect=OSError("lost progress reply")):
            with self.assertRaisesRegex(OSError, "lost progress reply"):
                save_progress(self.store, progress, self.repo, self.team)
        head = git(self.repo, "rev-parse", "HEAD")
        self.assertEqual(git(self.repo, "rev-parse", "HEAD^"), candidate["project_commit"])
        saved = save_progress(self.store, self.restart(), self.repo, self.team)
        self.assertEqual(save_progress(self.store, self.restart(), self.repo, self.team), saved)
        self.assertEqual(git(self.repo, "rev-parse", "HEAD"), head)
        if self.repo != self.team:
            self.assertEqual(git(self.team, "rev-parse", "HEAD"), candidate["revision"])
        tasks = (self.repo / self.feature / "tasks.md").read_text()
        self.assertEqual(tasks.count("- Done: yes"), len(ids))
        self.assertEqual(set(saved["state"]["owners"]), {"T3", "T8"} - set(ids))

    def test_verification_retry_rechecks_inputs(self):
        from unittest.mock import patch
        import anchor_parallel as a
        record = self.prepare(True, "manual")
        candidate = self.candidate(record, ["T3"], "verified")
        pending = self.advance(record, candidate)
        progress = a.reconcile(self.store, pending, self.team, continuing=True)["record"]
        project_head = git(self.repo, "rev-parse", "HEAD")
        old = candidate["revision"]
        other = git(self.team, "commit-tree", "HEAD^{tree}", "-p", old, "-m", "New input")
        save = a._progress_commit
        def changed(*args):
            git(self.team, "update-ref", "HEAD", other, old)
            return save(*args)
        with patch.object(a, "_progress_commit", side_effect=changed), self.assertRaisesRegex(ValueError, "team"):
            a.save_progress(self.store, self.restart(), self.repo, self.team)
        self.assertEqual(self.restart(), progress)
        self.assertEqual(git(self.repo, "rev-parse", "HEAD"), project_head)
        git(self.team, "update-ref", "HEAD", old, other)
        saved = a.save_progress(self.store, self.restart(), self.repo, self.team)
        self.assertEqual(a.save_progress(self.store, self.restart(), self.repo, self.team), saved)

    def test_unchanged_tip_before_and_after_intent_does_not_prove_completion(self):
        from unittest.mock import patch
        record = self.prepare(False, "auto")
        ids = ["T3", "T8"]
        candidate = self.candidate(record, ids, "first")
        self.assertEqual(candidate["base"], candidate["revision"])
        save = self.store.save

        def interrupt(*args):
            save(*args)
            raise OSError("after intent")

        with patch.object(self.store, "save", side_effect=OSError("before intent")):
            with self.assertRaisesRegex(OSError, "before intent"):
                self.advance(record, candidate)
        self.assertEqual(self.restart(), record)
        with patch.object(self.store, "save", side_effect=interrupt):
            with self.assertRaisesRegex(OSError, "after intent"):
                self.advance(record, candidate)
        interrupted = self.restart()
        with self.assertRaises(ValueError):
            self.advance(interrupted, candidate)
        self.finish_once(self.pending_only(interrupted), ids)

    def test_stop_during_final_check_requires_a_fresh_manual_attempt(self):
        import anchor_parallel as helper
        from unittest.mock import patch
        record = self.prepare(True, "manual", mixed=True)
        candidate = self.candidate(record, ["T3"], "first")
        self.assertEqual(candidate["base"], candidate["revision"])
        with patch.object(helper, "_check_companion", side_effect=OSError("final check")):
            with self.assertRaisesRegex(OSError, "final check"):
                self.advance(record, candidate)
        helper.stop(self.store, self.restart(), inactive={"T3", "T8"})
        cleared = self.pending_only(self.restart())
        self.assertTrue(cleared["state"]["stopped"])
        resumed = helper.resume(self.store, cleared, self.binding, {}, verified=True)
        self.finish_once(resumed, ["T3", "T8"])

    def test_refused_worker_cannot_be_recorded_by_continuing_after_restart(self):
        from anchor_parallel import reconcile, status
        from unittest.mock import patch
        record = self.prepare(False, "manual", mixed=True)
        candidate = self.candidate(record, ["T3"], "first")
        edit = Path(record["state"]["workers"]["T3"]["checkout"]["code"]) / "unfinished"
        save = self.store.save

        def invalidate(*args):
            pending = save(*args)
            edit.write_text("keep")
            return pending

        with patch.object(self.store, "save", side_effect=invalidate), self.assertRaises(ValueError):
            self.advance(record, candidate)
        stale = self.restart()
        self.assertTrue(status(self.store)["tasks"]["T3"]["stale"])
        report = reconcile(self.store, stale, self.team, continuing=True)
        self.assertEqual(report["landed"], [])
        self.assertIsNone(report["record"]["state"]["pending"])
        self.assertEqual(edit.read_text(), "keep")
        self.assertEqual(report["record"]["state"]["owners"], record["state"]["owners"])
        self.finish_once(report["record"], ["T8"])
        self.assertEqual(edit.read_text(), "keep")

    def test_legacy_progress_without_proof_cannot_write_an_unchanged_selection(self):
        from anchor_parallel import save_progress
        record = self.prepare(True, "auto")
        candidate = self.candidate(record, ["T3", "T8"], "legacy")
        pending = dict(candidate, operation="progress")
        saved = self.store.save(record, self.binding, dict(record["state"], pending=pending))
        before = self.snapshot()
        with self.assertRaises(ValueError):
            save_progress(self.store, self.restart(), self.repo, self.team)
        self.assertEqual(self.store.read(), saved)
        self.assertEqual(self.snapshot(), before)

    def test_stale_completion_cannot_authorize_another_attempt_with_the_same_inputs(self):
        from anchor_parallel import reconcile, save_progress
        record = self.prepare(True, "manual")
        candidate = self.candidate(record, ["T3"], "first")
        self.advance(record, candidate)
        progress = reconcile(self.store, self.restart(), self.team, continuing=True)["record"]
        # Simulate a retry carrying earlier completion data under a new source record.
        pending = dict(progress["state"]["pending"], source=progress["checksum"])
        retry = self.store.save(progress, self.binding, dict(progress["state"], pending=pending))
        before = self.snapshot()
        with self.assertRaises(ValueError):
            save_progress(self.store, self.restart(), self.repo, self.team)
        self.assertEqual(self.store.read(), retry)
        self.assertEqual(self.snapshot(), before)

    def test_completed_verification_does_not_cover_a_different_selection_at_the_same_tip(self):
        from anchor_parallel import reconcile, save_progress
        record = self.prepare(False, "manual")
        candidate = self.candidate(record, ["T3"], "first")
        self.advance(record, candidate)
        progress = reconcile(self.store, self.restart(), self.team, continuing=True)["record"]
        pending = dict(progress["state"]["pending"], selected=["T8"])
        changed = self.store.save(progress, self.binding, dict(progress["state"], pending=pending))
        before = self.snapshot()
        with self.assertRaises(ValueError):
            save_progress(self.store, self.restart(), self.repo, self.team)
        self.assertEqual(self.store.read(), changed)
        self.assertEqual(self.snapshot(), before)


class BranchRecoveryTests(CandidateFixture):
    def test_stop_before_update_reports_pending_without_moving_the_target(self):
        from anchor_parallel import reconcile, stop
        r = self.ready()
        candidate = self.combine(r)
        pending = dict(candidate, operation="advance")
        saved = self.store.save(r, r["binding"], dict(r["state"], pending=pending))
        stopped = stop(self.store, saved, inactive={"T3","T8"})
        report = reconcile(self.store, stopped, self.repo)
        self.assertEqual(report["landed"], [])
        self.assertEqual(report["remaining"], ["T3","T8"])
        self.assertEqual(self.store.read(), stopped)
        result = reconcile(self.store, stopped, self.repo, continuing=True)
        self.assertIsNone(result["record"]["state"]["pending"])
        self.assertEqual(git(self.repo,"rev-parse","HEAD"), candidate["base"])

    def test_lost_reply_after_update_resumes_only_progress_in_manual_mode(self):
        from anchor_parallel import advance, stop, reconcile
        self.binding["mode"] = "manual"
        r = self.ready()
        candidate = self.combine(r, ["T3"])
        advance(self.store, r, self.repo, candidate, default="main", approved=True)
        stopped = stop(self.store, self.store.read(), inactive={"T3","T8"})
        report = reconcile(self.store, stopped, self.repo)
        self.assertEqual(report["landed"], ["T3"])
        self.assertEqual(report["remaining"], ["T8"])
        self.assertEqual(self.store.read(), stopped)
        resumed = reconcile(self.store, stopped, self.repo, continuing=True)["record"]
        self.assertEqual(resumed["state"]["pending"]["operation"], "progress")
        self.assertEqual(resumed["binding"]["mode"], "manual")
        self.assertEqual(reconcile(self.store, resumed, self.repo)["record"], resumed)
        self.assertEqual(git(self.repo,"rev-parse","HEAD"), candidate["revision"])

    def test_unrecognized_target_or_partial_checkout_cannot_be_declared_integrated(self):
        from anchor_parallel import reconcile
        r = self.ready()
        candidate = self.combine(r)
        saved = self.store.save(r, r["binding"], dict(r["state"], pending=dict(candidate, operation="advance")))
        git(self.repo, "commit", "-qm", "Unrelated", "--allow-empty")
        other = git(self.repo, "rev-parse", "HEAD")
        with self.assertRaises(ValueError):
            reconcile(self.store, saved, self.repo, continuing=True)
        self.assertEqual(git(self.repo, "rev-parse", "HEAD"), other)
        git(self.repo, "update-ref", "HEAD", candidate["revision"], other)
        with self.assertRaises(ValueError):
            reconcile(self.store, saved, self.repo, continuing=True)
        self.assertEqual(self.store.read(), saved)


class ProgressRestartTests(CandidateFixture):
    def test_continue_landed_selection_allows_progress_but_keeps_the_other_worker_paused(self):
        from anchor_parallel import advance, reconcile, stop
        self.binding["mode"] = "manual"
        r = self.ready()
        candidate = self.combine(r, ["T3"])
        pending = advance(self.store, r, self.repo, candidate, default="main", approved=True)
        for phase in ("advance", "progress"):
            stopped = stop(self.store, pending, inactive={"T3", "T8"})
            self.assertTrue(stopped["state"]["stopped"])
            self.assertEqual(stopped["state"]["pending"]["operation"], phase)
            pending = reconcile(self.store, stopped, self.repo, continuing=True)["record"]
            self.assertFalse(pending["state"]["stopped"])
            self.assertEqual(pending["state"]["paused"], ["T8"])
            self.assertEqual(pending["state"]["workers"]["T8"]["stage"], "stopped")
            self.assertEqual(pending["state"]["pending"]["operation"], "progress")
            self.assertEqual(git(self.repo, "rev-parse", "HEAD"), candidate["revision"])


class CompletionTests(CandidateFixture):
    def integrated(self):
        from anchor_parallel import advance, reconcile, save_progress
        r = self.ready()
        candidate = self.combine(r, ["T8"])
        pending = advance(self.store, r, self.repo, candidate, default="main", approved=True)
        landed = reconcile(self.store, pending, self.repo, continuing=True)["record"]
        return save_progress(self.store, landed, self.repo, self.repo)

    def test_repeat_after_interrupted_cleanup_preserves_pending_work(self):
        from anchor_parallel import complete, choose
        from unittest.mock import patch
        saved = self.integrated()
        workers = saved["state"]["workers"]
        code = Path(workers["T8"]["checkout"]["code"])
        other = Path(workers["T3"]["checkout"]["code"])
        head = git(self.repo, "rev-parse", "HEAD")
        analysis = dict(self.analysis)
        analysis["pairs"] = {("T2","T9"): (True, "independent")}
        with patch.object(self.store, "save", side_effect=OSError("lost reply")):
            with self.assertRaises(OSError):
                complete(self.store, saved, self.repo, self.repo, analysis)
        report = complete(self.store, self.store.read(), self.repo, self.repo, analysis)
        self.assertFalse(code.exists())
        self.assertTrue(other.exists())
        self.assertEqual(report["remaining"], ["T3"])
        self.assertEqual(report["integrated"]["T8"]["revision"], workers["T8"]["integrated_revision"])
        self.assertTrue(report["integrated"]["T8"]["checks"])
        self.assertIn("T9", report["eligible"])
        self.assertEqual(report["target"], "feat/sample")
        self.assertIn("/anchor parallel integrate T3", report["commands"])
        self.assertEqual(choose(self.store.read(), ["T8"], approved=set())["selected"], [])
        self.assertEqual(git(self.repo, "rev-parse", "HEAD"), head)
        self.assertNotIn("T9", self.store.read()["state"]["owners"])

    def test_keep_dirty_ignored_and_unrelated_entries(self):
        from anchor_parallel import complete
        saved = self.integrated()
        path = Path(saved["state"]["workers"]["T8"]["checkout"]["code"])
        (self.repo / ".git/info/exclude").write_text("ignored\n")
        for name in ("ignored","untracked","T8.txt"):
            local = path / name
            local.write_text("keep")
            report = complete(self.store, self.store.read(), self.repo, self.repo, self.analysis)
            self.assertIn(str(path), report["retained"])
            self.assertEqual(local.read_text(), "keep")
            if name != "T8.txt":
                local.unlink()
        self.assertTrue((self.repo / "T8.txt").exists())


class CleanupFlagTests(RunningFixture):
    filename = "tracked\nS ordinary name"

    def integrated(self, companion, mode):
        from anchor_parallel import (Recovery, advance, choose, collect, combine, confirm_launch,
                                     prepare_checkout, reconcile, save_progress, stage_launch)

        (self.repo / self.filename).write_bytes(b"base")
        git(self.repo, "add", self.filename)
        git(self.repo, "commit", "-qm", "Track a multiline name")
        self.team = self.repo
        if companion:
            self.team = self.root / "team"
            git(self.repo, "clone", "-q", str(self.repo), str(self.team))
            git(self.team, "config", "user.name", "Test")
            git(self.team, "config", "user.email", "test@example.invalid")
            git(self.repo, "switch", "-qc", "main")
            (self.repo / "docs").mkdir()
            (self.repo / "docs/adopted-repo.md").write_text("- Code repo: ../team\n")
            git(self.repo, "add", "docs")
            git(self.repo, "commit", "-qm", "Adopt team")
            self.store = Recovery(self.home, self.repo, self.team)
        self.binding.update(mode=mode, project_commit=git(self.repo, "rev-parse", "HEAD"),
                            code_commit=git(self.team, "rev-parse", "HEAD"))
        tasks = ("T8", "T3")
        record = self.reserve(tasks)
        for task in tasks:
            info = prepare_checkout(self.store, record, task, self.repo, self.team, self.root / task)
            staged = stage_launch(self.store, record, task, info, True)
            owner = "host-" + task
            record = confirm_launch(self.store, staged, task, owner)
            proof = self.proof(record, task, task + ".txt")
            record = collect(self.store, record, task, owner, proof, approved=True)

        def checks(project, code, revision, selected):
            for task in selected:
                self.assertEqual((code / (task + ".txt")).read_text(), task)
            return dict(project_commit=git(project, "rev-parse", "HEAD"), checks=[
                dict(command="check files", revision=revision, count=len(selected), status=0),
                dict(command="run tests", revision=revision, count=1, status=0)])

        ids = ["T8"] if mode == "manual" else choose(
            record, automatic=True, approved=set(tasks))["selected"]
        candidate = combine(record, self.repo, self.team, self.root / "combined", ids, checks,
                            approved=set(tasks), requires={}, integrated=())
        pending = advance(self.store, record, self.team, candidate, default="main", approved=True)
        landed = reconcile(self.store, pending, self.team, continuing=True)["record"]
        saved = save_progress(self.store, landed, self.repo, self.team)
        return saved["state"]["workers"]

    def finish(self):
        from anchor_parallel import complete
        return complete(self.store, self.store.read(), self.repo, self.team, self.analysis)

    def check_flags(self, companion, mode):
        from unittest.mock import patch
        import anchor_parallel

        workers = self.integrated(companion, mode)
        roots = [self.repo, self.team]
        heads = [git(root, "rev-parse", "HEAD") for root in roots]
        worker = workers["T8"]
        copies = [(self.team, Path(worker["checkout"]["code"]), ["assume-unchanged"]),
                  (self.team, Path(worker["combined"]["code"]), ["skip-worktree"])]
        if companion:
            copies.extend([(self.repo, Path(worker["checkout"]["project"]), ["skip-worktree"]),
                           (self.repo, Path(worker["combined"]["project"]), ["assume-unchanged"])])
        for _, path, flags in copies:
            git(path, "update-index", "--" + flags[0], self.filename)
            (path / self.filename).write_bytes(b"keep\x00edit")
            self.assertEqual(git(path, "status", "--porcelain"), "")

        def verify_retained():
            with patch.object(anchor_parallel, "_git", wraps=anchor_parallel._git) as calls:
                report = self.finish()
            self.assertCountEqual(report["retained"], [str(path) for _, path, _ in copies])
            for root, path, flags in copies:
                self.assertNotIn(str(path), self.store.read()["state"].get("cleaned", []))
                self.assertIn("worktree " + str(path), git(root, "worktree", "list", "--porcelain").splitlines())
                self.assertFalse(any(c.args[1:] == ("worktree", "remove", str(path))
                                     for c in calls.call_args_list))
                self.assertEqual((path / self.filename).read_bytes(), b"keep\x00edit")
                tag = "s" if len(flags) == 2 else ("S" if flags[0] == "skip-worktree" else "h")
                self.assertEqual(git(path, "ls-files", "-v", "-z", "--", self.filename),
                                 tag + " " + self.filename + "\0")

        if mode == "auto":
            # The other integrated worker is clean. Interrupt after its removal.
            with patch.object(self.store, "save", side_effect=OSError("lost reply")):
                with self.assertRaisesRegex(OSError, "lost reply"):
                    self.finish()
            self.assertFalse(Path(workers["T3"]["checkout"]["code"]).exists())
        verify_retained()
        for _, path, flags in copies:
            flags.append("skip-worktree" if flags[0] == "assume-unchanged" else "assume-unchanged")
            git(path, "update-index", "--" + flags[-1], self.filename)
            self.assertEqual(git(path, "status", "--porcelain"), "")
        verify_retained()
        for _, path, flags in copies:
            for flag in flags:
                git(path, "update-index", "--no-" + flag, self.filename)
        self.assertCountEqual(self.finish()["retained"], [str(path) for _, path, _ in copies])
        for _, path, _ in copies:
            self.assertEqual((path / self.filename).read_bytes(), b"keep\x00edit")
            git(path, "restore", "--", self.filename)
        self.assertEqual(self.finish()["retained"], [])
        cleaned = self.store.read()
        self.finish()
        self.assertEqual(self.store.read(), cleaned)
        for _, path, _ in copies:
            self.assertFalse(path.exists())
            self.assertIn(str(path), cleaned["state"]["cleaned"])
        self.assertEqual([git(root, "rev-parse", "HEAD") for root in roots], heads)
        if mode == "manual":
            self.assertTrue(Path(workers["T3"]["checkout"]["code"]).exists())
            self.assertEqual(cleaned["state"]["workers"]["T3"], workers["T3"])

    def test_ac6_automatic_cleanup_keeps_hidden_edits(self):
        self.check_flags(False, "auto")

    def test_ac6_automatic_companion_cleanup_keeps_hidden_edits(self):
        self.check_flags(True, "auto")

    def test_ac7_manual_cleanup_keeps_hidden_edits(self):
        self.check_flags(False, "manual")

    def test_ac7_manual_companion_cleanup_keeps_hidden_edits(self):
        self.check_flags(True, "manual")

    def test_ac7_keep_unchanged_flagged_files_and_unreadable_indexes(self):
        from unittest.mock import patch
        workers = self.integrated(False, "manual")
        code = workers["T8"]["checkout"]["code"]
        combined = workers["T8"]["combined"]["code"]
        git(code, "update-index", "--assume-unchanged", self.filename)
        output = subprocess.check_output

        def fail_inspection(args, **kwargs):
            if "ls-files" in args and str(args[2]) == combined:
                raise subprocess.CalledProcessError(1, args)
            return output(args, **kwargs)

        with patch("subprocess.check_output", side_effect=fail_inspection):
            self.assertCountEqual(self.finish()["retained"], [code, combined])
        self.assertEqual(self.finish()["retained"], [code])
        git(code, "update-index", "--no-assume-unchanged", self.filename)
        self.assertEqual(self.finish()["retained"], [])


class RoutingTests(CandidateFixture):
    def test_all_command_forms_and_both_action_names(self):
        from anchor_parallel import parse_request
        forms = ("", "start", "start T8 T3", "start --manual-integration", "status",
                 "integrate", "integrate T8 T3", "focus T8", "unfocus", "takeover T8",
                 "stop", "stop T8", "resume", "resume T8", "start T8 T3 --manual-integration")
        for name in ("parallel", "build-parallel"):
            for form in forms:
                mode, ids, manual = parse_request(name + " " + form)
                self.assertEqual(mode, form.split()[0] if form else "discover")
                self.assertEqual(ids, [arg for arg in form.split() if arg.startswith("T")])
                self.assertEqual(manual, form.endswith("--manual-integration"))
        for request in ("parallelism", "parallel start T8", "parallel start T8 T8", "parallel stop T1 T2",
                        "parallel status T1", "parallel takeover", "parallel focus ../T3",
                        "parallel integrate --manual-integration", "parallel start T2 T3; echo"):
            with self.assertRaises(ValueError):
                parse_request(request)
        self.assertIsNone(self.store.read())

    def test_checker_requires_unique_route_help_and_handler(self):
        fixture = ProtectionTests()
        self.addCleanup(fixture.doCleanups)
        copy = fixture.copy_starter()
        directory = copy / ".claude/skills/anchor"
        for file, error in (("SKILL.md", "anchor menu:"), ("help.md", "anchor help:"),
                            ("actions/parallel.md", "anchor action:")):
            path = directory / file
            original = path.read_text()
            if file.startswith("actions/"):
                path.unlink()
            else:
                path.write_text("".join(line for line in original.splitlines(True)
                                        if "build-parallel" not in line))
            ProtectionTests.check(self, copy, error)
            path.write_text(original)
            ProtectionTests.check(self, copy)
        (directory / "actions/build-parallel.md").touch()
        ProtectionTests.check(self, copy, "ambiguous instructions")
        self.assertIn("## build-feature / build", (directory / "help.md").read_text())
        self.assertTrue((directory / "actions/build.md").is_file())


    def run_batch(self, arguments):
        from anchor_parallel import (parse_request, start_batch, prepare_checkout, stage_launch,
                                     confirm_launch, collect, choose, combine, advance, reconcile,
                                     save_progress, complete)
        _, ids, manual = parse_request("parallel start " + arguments)
        self.binding["mode"] = "manual" if manual else "auto"
        self.analysis["available"] = 2
        self.analysis["owners"] = {"T2":"other"}
        capabilities = dict(isolated=True, communication=True, ownership=True, protected=True)
        r = start_batch(self.store, self.repo, self.binding, "first", ids, capabilities, **self.analysis)
        for key in r["state"]["selected"]:
            path = self.repo.parent / key
            checkout = prepare_checkout(self.store, r, key, self.repo, self.repo, path)
            r = confirm_launch(self.store, stage_launch(self.store,r,key,checkout,True), key,"host-"+key)
            r = collect(self.store,r,key,"host-"+key,self.proof(r,key,key+".txt"),approved=True)
        approved = {"T3","T8"}
        selected = choose(r, automatic=True, approved=approved)["selected"]
        if manual:
            self.assertEqual(selected, [])
        else:
            self.assertEqual(set(selected), approved)
        for group in ([["T3"],["T8"]] if manual else [selected]):
            old = git(self.repo,"rev-parse","HEAD")
            candidate = combine(r, self.repo, self.repo, self.repo.parent / ("combined-" + group[0]),
                                group, self.passing_checks, approved=approved, requires={}, integrated=())
            self.assertEqual(candidate["base"], old)
            r = advance(self.store,r,self.repo,candidate,default="main",approved=True)
            r = reconcile(self.store,r,self.repo,continuing=True)["record"]
            r = save_progress(self.store,r,self.repo,self.repo)
            self.assertEqual(choose(r,group,approved=approved)["selected"], [])
        report = complete(self.store,r,self.repo,self.repo,self.analysis)
        self.assertEqual(set(report["integrated"]), approved)
        self.assertEqual((self.repo/self.feature/"tasks.md").read_text().count("- Done: yes"), 2)
        self.assertEqual(git(self.repo,"status","--porcelain"), "")

    def test_automatic_start(self):
        self.run_batch("")

    def test_named_start(self):
        self.run_batch("T8 T3")

    def test_manual_start(self):
        self.run_batch("--manual-integration")

    def test_named_manual_start(self):
        self.run_batch("T8 T3 --manual-integration")


class CheckoutContinuityTests(IntegrationFixture):
    from contextlib import contextmanager

    @contextmanager
    def replacement(self, root, path):
        parked = self.root / "original"
        branch = git(path, "branch", "--show-current")
        tip = git(path, "rev-parse", "HEAD")
        git(root, "worktree", "move", path, str(parked))
        if branch:
            git(parked, "switch", "-q", "--detach")
        git(root, "worktree", "add", "-q", *([] if branch else ["--detach"]), path, branch or tip)
        try:
            yield
        finally:
            if Path(path).exists():
                git(root, "worktree", "remove", path)
            if branch:
                git(parked, "switch", "-q", branch)
            git(root, "worktree", "move", str(parked), path)

    def test_ac1_replaced_worker_cannot_supply_or_reuse_proof(self):
        import anchor_parallel as a
        self.layout(False)
        r = self.reserve(["T3", "T8"])
        r = a.confirm_launch(self.store, self.stage(r, "T3"), "T3", "worker")
        proof = self.proof(r, "T3", "T3.txt")
        def collect():
            return a.collect(self.store, r, "T3", "worker", proof, approved=True)
        with self.replacement(self.team, proof["cwd"]):
            with self.assertRaises(ValueError):
                collect()
            self.assertEqual(self.restart(), r)
        r = collect()
        with self.replacement(self.team, proof["cwd"]):
            self.assertTrue(a.status(self.store)["tasks"]["T3"]["stale"])
            self.assertNotIn("T3", a.choose(r, approved={"T3"})["ready"])
            self.assertEqual(self.restart(), r)
        self.assertFalse(a.status(self.store)["tasks"]["T3"]["stale"])

    def test_ac7_swapped_companion_and_combined_copies(self):
        import anchor_parallel as a
        self.binding["mode"] = "manual"
        r = self.ready_tasks(True, ["T3", "T8"])
        first, second = [r["state"]["workers"][t]["checkout"] for t in ("T3", "T8")]
        CheckoutOwnershipTests.swap_projects(self, first, second)
        self.assertTrue(a.status(self.store)["tasks"]["T3"]["stale"])
        CheckoutOwnershipTests.swap_projects(self, first, second)
        c = self.candidate(r, ["T3"], "combined")
        with self.replacement(self.repo, c["project"]):
            with self.assertRaises(ValueError):
                a.advance(self.store, r, self.team, c, default="main", approved=True)
            self.assertEqual(git(self.team, "rev-parse", "HEAD"), c["base"])
            self.assertEqual(self.restart(), r)
        a.advance(self.store, r, self.team, c, default="main", approved=True)
        self.save_landed(c)

    def cleanup(self, paired):
        import anchor_parallel as a
        self.binding["mode"] = "manual" if paired else "auto"
        r = self.ready_tasks(paired, ["T3", "T8"])
        c = self.candidate(r, ["T3", "T8"], "combined")
        a.advance(self.store, r, self.team, c, default="main", approved=True)
        self.save_landed(c)
        path = c["project"] if paired else r["state"]["workers"]["T3"]["checkout"]["code"]
        def finish():
            return a.complete(self.store, self.restart(), self.repo, self.team, self.analysis)
        with self.replacement(self.repo, path):
            self.assertIn(path, finish()["retained"])
            self.assertTrue(Path(path).exists())
        self.assertFalse(finish()["retained"])
        self.assertFalse(Path(path).exists())

    def test_ac6_worker_cleanup(self):
        self.cleanup(False)

    def test_ac7_combined_cleanup(self):
        self.cleanup(True)


class ProgressFieldTests(CandidateFixture):
    prepared = ProgressTests.prepared
    save = ProgressPrivacyTests.save
    snapshot = ProgressPrivacyTests.snapshot

    def proof(self, record, task, change=None):
        code = Path(record["state"]["workers"][task]["checkout"]["code"])
        if self.project != self.repo:
            return super().proof(record, task, change)
        page = code / "src/home/page.py"
        page.parent.mkdir(parents=True)
        page.write_text("page")
        return super().proof(record, task, change)

    def test_ac6_relative_filename_survives_repair(self):
        from unittest.mock import patch
        record = self.prepared()
        with patch.object(self.store, "save", side_effect=OSError("lost reply")):
            with self.assertRaises(OSError):
                self.save(record)
        head = git(self.repo, "rev-parse", "HEAD")
        self.assertIn("src/home/page.py", git(self.repo, "log", "-1", "--format=%B"))
        self.assertIsNone(self.save(self.store.read())["state"]["pending"])
        self.assertEqual(git(self.repo, "rev-parse", "HEAD"), head)

    def test_ac7_reject_attached_arguments_before_writing(self):
        record = self.prepared(True)
        original = record["state"]
        before = self.snapshot()
        for command in ("cc -I/opt/worker-marker/include", "cc -I /opt/worker-marker",
                        'cc "-L/opt/worker-marker"', "cc --dir=/opt/worker-marker"):
            for kind in ("worker", "combined", "decision", "sequence", "reason"):
                state = json.loads(json.dumps(original))
                proof = state["workers"]["T3"]["proof"]
                if kind == "decision":
                    proof["decisions"] = [command]
                elif kind == "sequence":
                    proof["sequence"] += command
                elif kind == "reason":
                    proof["fixes"] = [dict(commit=proof["revision"], reason=command)]
                else:
                    result = proof if kind == "worker" else state["pending"]["report"]
                    result["checks"][0]["command"] = command
                record = self.store.save(record, record["binding"], state)
                with self.assertRaises(ValueError):
                    self.save(record)
                self.assertEqual(self.snapshot(), before)
                self.assertEqual(self.store.read(), record)
        record = self.store.save(record, record["binding"], original)
        self.assertIsNone(self.save(record)["state"]["pending"])
        self.assertNotIn("worker-marker", git(self.project, "log", "-1", "--format=%B", "-p"))


class DefaultRecordTests(IntegrationFixture):
    def exercise(self, default, line):
        import anchor_parallel as a
        self.layout(True)
        rules = self.repo / "docs/adopted-repo.md"
        def commit(text):
            rules.write_text("- Code repo: ../team\n- Default branch: " + text + "\n")
            git(self.repo, "commit", "-qam", "Set default")
            return git(self.repo, "rev-parse", "HEAD")
        invalid = [commit(value) for value in ("other", "`" + default,
                   default + "\n- Default branch: " + default, "`" + default + "` or `other`")]
        self.binding.update(project_commit=commit(line), default_branch=default)
        r = self.reserve(["T3", "T8"])
        for task in ("T3", "T8"):
            r = a.confirm_launch(self.store, self.stage(r, task), task, task)
            r = a.collect(self.store, r, task, task, self.proof(r, task, task+".txt"), approved=True)
        for revision in invalid:
            wrong = dict(r, binding=dict(r["binding"], project_commit=revision))
            with self.assertRaises(ValueError):
                a._destination_default(self.store, wrong, self.binding["target"])
        self.assertEqual(self.restart(), r)
        c = self.candidate(r, ["T3", "T8"], "combined")
        a.advance(self.store, r, self.team, c, default=default, approved=True)
        self.save_landed(c)

    def test_ac6_existing_companion(self):
        self.exercise("main", "`main`. It changes only through merged PRs.")

    def test_ac7_plain_custom_branch(self):
        self.binding["mode"] = "manual"
        self.exercise("trunk", "trunk")


class DeferredAdvanceTests(IntegrationFixture):
    def exercise(self, paired, mode):
        import anchor_parallel as a
        self.binding["mode"] = mode
        self.layout(paired)
        ids = ["T3", "T2"] if paired else ["T3"]
        r = self.reserve([*ids, "T8"])
        for key in ids:
            r = a.confirm_launch(self.store, self.stage(r, key), key, key)
            r = a.collect(self.store, r, key, key, self.proof(r, key, key+".txt"), approved=True)
        staged = self.stage(r, "T8")
        r = a.stop(self.store, staged, "T8", inactive=set())
        r = a.recover_launch(self.store, r, "first", staged["state"]["pending"],
                             outcome="absent", protected=True)
        info = r["state"]["deferred"]["T8"]
        for key in ids:
            c = self.candidate(r, [key], "combined"+key)
            pending = a.advance(self.store, r, self.team, c, default="main", approved=True)
            with self.assertRaises(ValueError):
                a.resume(self.store, pending, self.binding, {}, "T8", verified=True)
            progress = a.reconcile(self.store, pending, self.team, continuing=True)["record"]
            r = a.save_progress(self.store, progress, self.repo, self.team)
        heads = [git(root, "rev-parse", "HEAD") for root in (self.repo, self.team)]
        r = a.resume(self.store, self.restart(), self.binding, {}, "T8", verified=True)
        def launch():
            return a.stage_launch(self.store, r, "T8", info, True, available=1)
        git(self.team, "commit", "--allow-empty", "-qm", "Unrelated")
        with self.assertRaises(ValueError):
            launch()
        git(self.team, "update-ref", "HEAD", heads[1], git(self.team, "rev-parse", "HEAD"))
        with self.assertRaises(ValueError):
            a.stage_launch(self.store, r, "T8", info, False, available=1)
        self.assertEqual(self.restart(), r)
        retry = launch()
        with self.assertRaises(ValueError):
            launch()
        pending = retry["state"]["pending"]
        active = a.recover_launch(self.store, self.restart(), "first", pending,
                                  outcome="existing", worker="one", protected=True)
        self.assertEqual(active["state"]["owners"], {"T8": "one"})
        self.assertEqual([git(root, "rev-parse", "HEAD") for root in (self.repo, self.team)], heads)
        ready = a.collect(self.store, active, "T8", "one", self.proof(active, "T8", "T8.txt"), approved=True)
        combined = self.candidate(ready, ["T8"], "final")
        self.assertEqual(combined["base"], heads[1])
        for key in ids:
            self.assertEqual((Path(combined["code"]) / (key+".txt")).read_text(), key)

    def test_ac6_standalone(self):
        self.exercise(False, "auto")

    def test_ac7_paired(self):
        self.exercise(True, "manual")

    def test_ac7_standalone(self):
        self.exercise(False, "manual")

    def test_ac6_paired(self):
        self.exercise(True, "auto")


class PendingOwnershipTests(WorkflowFixture):
    prepare = VerificationRecoveryTests.prepare
    candidate = VerificationRecoveryTests.candidate
    advance = VerificationRecoveryTests.advance

    def exercise(self, paired, ids, changed):
        import anchor_parallel as a
        from unittest.mock import patch
        r = self.prepare(paired, "manual" if paired else "auto", mixed=changed)
        candidate = self.candidate(r, ids, "combined")
        self.advance(r, candidate)
        def held(saved):
            for task in ids:
                for inactive in (True, False):
                    with self.assertRaises(ValueError):
                        a.transfer(self.store, saved, task, "developer", inactive=inactive)
                with self.assertRaises(ValueError):
                    a.release(self.store, saved, task, inactive=True)
                with self.assertRaises(ValueError):
                    a.ask(self.store, saved, [task], "New question?", "new")
            self.assertEqual(self.restart(), saved)
        pending = self.restart()
        held(pending)
        r = a.reconcile(self.store, pending, self.team, continuing=True)["record"]
        held(r)
        if len(ids) == 1:
            r = a.ask(self.store, r, ["T3"], "Check?", "independent")
            self.assertEqual(r["state"]["workers"]["T3"]["stage"], "waiting")
        def interrupt(*args):
            held(self.restart())
            raise OSError("lost reply")
        with patch.object(self.store, "save", side_effect=interrupt):
            with self.assertRaisesRegex(OSError, "lost reply"):
                a.save_progress(self.store, r, self.repo, self.team)
        head = git(self.repo, "rev-parse", "HEAD")
        held(self.restart())
        saved = a.save_progress(self.store, self.restart(), self.repo, self.team)
        self.assertEqual(git(self.repo, "rev-parse", "HEAD"), head)
        self.assertEqual(a.save_progress(self.store, saved, self.repo, self.team), saved)
        with self.assertRaises(ValueError):
            a.transfer(self.store, saved, "T8", "developer", inactive=True)
        if len(ids) == 1:
            moved = a.transfer(self.store, saved, "T3", "developer", inactive=True)
            self.assertEqual(moved["state"]["owners"], {"T3": "developer"})

    def test_ac5_unchanged_tip(self):
        self.exercise(False, ["T8"], False)

    def test_ac6_mixed_tips(self):
        self.exercise(False, ["T3", "T8"], True)

    def test_ac7_changed_tip(self):
        self.exercise(True, ["T8"], True)

    def test_ac7_unchanged_tip(self):
        self.exercise(True, ["T8"], False)


class FirstTestContinuityTests(IntegrationFixture):
    def exercise(self, paired):
        import anchor_parallel as a
        self.binding["required_checks"]["T3"]["test"] = "test"
        self.binding["mode"] = "manual" if paired else "auto"
        r = self.ready_tasks(paired, ["T3", "T8"])
        first = r["state"]["workers"]["T3"]["proof"]["test"]
        r = a.ask(self.store, r, ["T3"], "Approve extra check?", "extra")
        r = a.answer(self.store, self.restart(), {"T3": ("extra", "approve")})
        root = Path(r["state"]["workers"]["T3"]["checkout"]["code"])
        (root / "test_T3").write_text("new check " + self.binding["required_checks"]["T3"]["test"])
        git(root, "commit", "-qam", "Correct test")
        fix = git(root, "rev-parse", "HEAD")
        (root / "other").write_text("follow up")
        git(root, "add", "other")
        git(root, "commit", "-qm", "Apply follow up")
        proof = dict(self.proof(r, "T3"), kind="build", test=fix)
        with self.assertRaises(ValueError):
            a.collect(self.store, r, "T3", "host-T3", proof, approved=True)
        self.assertEqual(self.restart(), r)
        corrected = dict(proof, test=first, fixes=[dict(commit=fix, reason="Extra check")])
        ready = a.collect(self.store, r, "T3", "host-T3", corrected, approved=True)
        moved = a.transfer(self.store, ready, "T3", "next", inactive=True)
        for wrong in (proof, dict(corrected, fixes=[])):
            with self.assertRaises(ValueError):
                a.collect(self.store, moved, "T3", "next", wrong, approved=True)
        r = a.collect(self.store, self.restart(), "T3", "next", corrected, approved=True)
        c = self.candidate(r, ["T3"], "combined")
        a.advance(self.store, r, self.team, c, default="main", approved=True)
        self.save_landed(c)
        tasks = (self.repo / self.feature / "tasks.md").read_text()
        self.assertIn("- Test commit: " + first, tasks)
        self.assertIn(fix, tasks.split("- Test fixes: ")[1].splitlines()[0])
        self.assertEqual(git(self.team, "show", first + ":test_T3"), "test")

    def test_ac6_question_then_transfer(self):
        self.exercise(False)

    def test_ac7_companion_question_then_transfer(self):
        self.exercise(True)


class DestinationFlagTests(IntegrationFixture):
    hidden = CheckoutValidationTests.hidden

    def exercise(self, paired, mode):
        from contextlib import contextmanager
        from unittest.mock import patch
        import anchor_parallel as a
        self.binding["mode"] = mode
        r = self.ready_tasks(paired, ["T3", "T8"])
        ids = ["T3", "T8"] if mode == "auto" else ["T3"]
        original = a._prepared_ref
        def snapshot():
            return (git(self.team, "rev-parse", "HEAD"), git(self.team, "ls-files", "-v", "--stage"),
                    (self.team / ".git/index").read_bytes(), (self.team / "CLAUDE.md").read_bytes(),
                    (self.team / "T3.txt").exists(), (self.team / "T8.txt").exists(),
                    (self.repo / self.feature / "tasks.md").read_bytes())
        for flags, edit in itertools.product(CheckoutValidationTests.flags, (False, True)):
            c = self.candidate(r, ids, "candidate" + str(r["generation"]))
            @contextmanager
            def change(root, command, refusal):
                with original(root, command, refusal) as txn:
                    if not command.startswith("update "):
                        yield txn
                        return
                    with self.hidden(self.team, flags, edit=edit):
                        before = snapshot()
                        try:
                            yield txn
                        finally:
                            self.assertEqual(snapshot(), before)
            with patch.object(a, "_prepared_ref", change), self.assertRaisesRegex(
                    ValueError, "Destination index may hide edits"):
                a.advance(self.store, r, self.team, c, default="main", approved=True)
            latest = self.restart()
            self.assertEqual(latest["state"]["workers"], r["state"]["workers"])
            self.assertEqual(latest["state"]["pending"]["operation"], "advance")
            self.assertEqual(git(self.team, "rev-parse", "HEAD"), c["base"])
            r = a.reconcile(self.store, latest, self.team, continuing=True)["record"]
        c = self.candidate(r, ids, "clean")
        a.advance(self.store, r, self.team, c, default="main", approved=True)
        self.save_landed(c)

    def test_ac6_standalone(self):
        self.exercise(False, "auto")

    def test_ac7_paired(self):
        self.exercise(True, "manual")

    def test_ac7_standalone(self):
        self.exercise(False, "manual")

    def test_ac6_paired(self):
        self.exercise(True, "auto")


class OlderRecordTests(IntegrationFixture):
    """A record saved without registration identities proves no ownership."""

    @staticmethod
    def older(item):
        return {key: value for key, value in item.items() if key != "registrations"}

    def save_older(self, record, tasks):
        import anchor_parallel as a
        workers = dict(record["state"]["workers"])
        for task in tasks:
            workers[task] = {key: self.older(value) if key in ("checkout", "combined") else value
                             for key, value in workers[task].items()}
            self.assertNotIn("registrations", workers[task]["checkout"])
        return a._save(self.store, record, workers=workers)

    def observed(self):
        roots = sorted({self.repo, self.team})
        return (self.store.path.read_bytes(), [git(root, "show-ref") for root in roots],
                [((root / ".git/index").read_bytes(),
                  git(root, "--no-optional-locks", "status", "--porcelain")) for root in roots],
                [git(root, "worktree", "list", "--porcelain") for root in roots])

    def refused(self, action, *args, **kwargs):
        before = self.observed()
        with self.assertRaises(ValueError):
            action(*args, **kwargs)
        self.assertEqual(self.observed(), before)

    def cleanup(self, paired):
        import anchor_parallel as a
        from unittest.mock import patch
        self.binding["mode"] = "manual" if paired else "auto"
        r = self.ready_tasks(paired, ["T3", "T8"])
        c = self.candidate(r, ["T3", "T8"], "combined")
        a.advance(self.store, r, self.team, c, default="main", approved=True)
        current = self.save_landed(c)
        paths = {c["code"]}
        for task in ("T3", "T8"):
            checkout = current["state"]["workers"][task]["checkout"]
            paths.add(checkout["code"])
            if paired:
                paths.update((checkout["project"], c["project"]))
        self.assertEqual(len(paths), 6 if paired else 3)
        removals = []
        real = a._git
        def spy(root, *args):
            if args[:2] == ("worktree", "remove"):
                removals.append(args[2])
            return real(root, *args)
        def finish():
            with patch.object(a, "_git", spy):
                return a.complete(self.store, self.restart(), self.repo, self.team, self.analysis)

        old = self.save_older(current, ["T3", "T8"])
        before = self.observed(), {path: (git(path, "branch", "--show-current"),
                                          git(path, "rev-parse", "HEAD")) for path in paths}
        self.assertCountEqual(finish()["retained"], paths)
        self.assertEqual(removals, [])
        self.assertTrue(all(Path(path).is_dir() for path in paths))
        self.assertEqual((self.observed(), {path: (git(path, "branch", "--show-current"),
                                                   git(path, "rev-parse", "HEAD")) for path in paths}), before)
        self.assertFalse(self.store.read()["state"].get("cleaned"))

        a._save(self.store, old, workers=current["state"]["workers"])
        self.assertFalse(finish()["retained"])
        self.assertCountEqual(removals, paths)
        self.assertFalse(any(Path(path).exists() for path in paths))
        self.assertCountEqual(self.store.read()["state"]["cleaned"], paths)
        self.assertFalse(finish()["retained"])
        self.assertEqual(len(removals), len(paths))

    def test_ac6_standalone_cleanup_retains_worker_and_combined_checkouts(self):
        self.cleanup(False)

    def test_ac7_paired_cleanup_retains_worker_and_combined_checkouts(self):
        self.cleanup(True)

    def ready(self, paired):
        import anchor_parallel as a
        self.binding["mode"] = "manual" if paired else "auto"
        r = self.save_older(self.ready_tasks(paired, ["T3", "T8"]), ["T8"])
        before = self.observed()
        view = a.status(self.store)["tasks"]
        self.assertEqual(a.focus(self.store, "T8")["tasks"], view)
        self.assertTrue(view["T8"]["stale"])
        self.assertIn("recheck", view["T8"]["next_action"])
        self.assertFalse(view["T3"]["stale"])
        picker = a.choose(r, approved={"T3", "T8"})
        self.assertEqual(picker["ready"], ["T3"])
        self.assertEqual(picker["blockers"]["T8"], view["T8"]["blocker"])
        self.assertEqual(self.observed(), before)
        self.refused(self.candidate, r, ["T8"], "older")
        self.assertFalse((self.root / "older").exists())

    def test_ac6_standalone_ready_record_is_stale_and_not_selectable(self):
        self.ready(False)

    def test_ac7_paired_ready_record_is_stale_and_not_selectable(self):
        self.ready(True)

    def resume(self, paired):
        import anchor_parallel as a
        self.binding["mode"] = "manual" if paired else "auto"
        valid = self.ready_tasks(paired, ["T3", "T8"])
        r = self.save_older(valid, ["T8"])
        stopped = a.stop(self.store, r, "T8", inactive={"T8"})
        self.refused(a.resume, self.store, stopped, self.binding, {}, "T8", verified=True)
        workers = dict(stopped["state"]["workers"])
        workers["T8"] = dict(workers["T8"], checkout=valid["state"]["workers"]["T8"]["checkout"])
        restored = a._save(self.store, stopped, workers=workers)
        resumed = a.resume(self.store, restored, self.binding, {}, "T8", verified=True)
        self.assertEqual(resumed["state"]["workers"]["T8"]["stage"], "ready")

    def test_ac6_standalone_resume_holds_the_older_record(self):
        self.resume(False)

    def test_ac7_paired_resume_holds_the_older_record(self):
        self.resume(True)

    def collection(self, paired):
        import anchor_parallel as a
        self.layout(paired)
        r = self.reserve(["T3", "T8"])
        for task in ("T3", "T8"):
            r = a.confirm_launch(self.store, self.stage(r, task), task, "host-" + task)
        valid = r["state"]["workers"]["T8"]["checkout"]
        r = self.save_older(r, ["T8"])
        view = a.status(self.store)["tasks"]
        self.assertTrue(view["T8"]["stale"])
        self.assertFalse(view["T3"]["stale"])
        proof = self.proof(r, "T8", "T8.txt")
        self.refused(a.collect, self.store, r, "T8", "host-T8", proof, approved=True)
        r = a.collect(self.store, r, "T3", "host-T3", self.proof(r, "T3", "T3.txt"), approved=True)
        workers = dict(r["state"]["workers"])
        workers["T8"] = dict(workers["T8"], checkout=valid)
        r = a.collect(self.store, a._save(self.store, r, workers=workers), "T8", "host-T8", proof, approved=True)
        self.assertEqual(r["state"]["workers"]["T8"]["stage"], "ready")

    def test_ac6_standalone_collection_refuses_the_older_record(self):
        self.collection(False)

    def test_ac7_paired_collection_refuses_the_older_record(self):
        self.collection(True)

    def launch_retry(self, paired):
        import anchor_parallel as a
        self.layout(paired)
        r = self.reserve(["T3", "T8"])
        info = a.prepare_checkout(self.store, r, "T3", self.repo, self.team, self.root / "T3")
        self.refused(a.stage_launch, self.store, r, "T3", self.older(info), True, available=1)
        staged = a.stage_launch(self.store, r, "T3", info, True, available=1)
        pending = staged["state"]["pending"]
        old = a._save(self.store, staged, pending=dict(pending, checkout=self.older(info)))
        for outcome, worker in (("absent", None), ("existing", "host-T3")):
            self.refused(a.recover_launch, self.store, old, "first", old["state"]["pending"],
                         outcome=outcome, worker=worker, protected=True, available=1)
        self.assertNotIn("T3", self.store.read()["state"].get("workers", {}))
        restored = a._save(self.store, old, pending=pending)
        retry = a.recover_launch(self.store, restored, "first", pending,
                                 outcome="absent", protected=True, available=1)
        self.assertEqual(retry["state"]["pending"]["checkout"], info)
        active = a.recover_launch(self.store, retry, "first", retry["state"]["pending"],
                                  outcome="existing", worker="host-T3", protected=True)
        self.assertEqual(active["state"]["owners"]["T3"], "host-T3")

    def test_ac6_standalone_launch_and_retry_refuse_the_older_record(self):
        self.launch_retry(False)

    def test_ac7_paired_launch_and_retry_refuse_the_older_record(self):
        self.launch_retry(True)

    def combined(self, paired):
        import anchor_parallel as a
        self.binding["mode"] = "manual" if paired else "auto"
        r = self.ready_tasks(paired, ["T3", "T8"])
        c = self.candidate(r, ["T3"], "combined")
        tip = git(self.team, "rev-parse", "HEAD")
        self.refused(a.advance, self.store, r, self.team, self.older(c), default="main", approved=True)
        self.assertEqual(git(self.team, "rev-parse", "HEAD"), tip)
        self.assertEqual(self.store.read(), r)
        a.advance(self.store, r, self.team, c, default="main", approved=True)
        self.save_landed(c)

    def test_ac6_standalone_advance_refuses_the_older_combined_record(self):
        self.combined(False)

    def test_ac7_paired_advance_refuses_the_older_combined_record(self):
        self.combined(True)

    def reassessment(self, paired):
        import anchor_parallel as a
        self.binding["mode"] = "manual" if paired else "auto"
        r = self.ready_tasks(paired, ["T3", "T8"])
        r = a.ask(self.store, r, ["T8"], "Proceed?", "first")
        r = a.answer(self.store, r, {"T8": ("first", "decline")})
        valid = r["state"]["workers"]["T8"]["checkout"]
        commit = r["binding"]["project_commit"]
        def reopen(record):
            return a.reassess(self.store, record, ["T8"], "first", "Proceed now?", "second",
                              project_commit=commit, approved=True)
        old = self.save_older(r, ["T8"])
        self.refused(reopen, old)
        workers = dict(old["state"]["workers"])
        workers["T8"] = dict(workers["T8"], checkout=valid)
        waiting = reopen(a._save(self.store, old, workers=workers))
        self.assertEqual(waiting["state"]["workers"]["T8"]["stage"], "waiting")

    def test_ac6_standalone_reassessment_refuses_the_older_record(self):
        self.reassessment(False)

    def test_ac7_paired_reassessment_refuses_the_older_record(self):
        self.reassessment(True)

    def running_resume(self, paired):
        import anchor_parallel as a
        self.layout(paired)
        r = self.reserve(["T3", "T8"])
        for task in ("T3", "T8"):
            r = a.confirm_launch(self.store, self.stage(r, task), task, "host-" + task)
        valid = r["state"]["workers"]["T8"]["checkout"]
        stopped = a.stop(self.store, self.save_older(r, ["T8"]), "T8", inactive={"T8"})
        self.assertEqual(stopped["state"]["workers"]["T8"]["before_stop"], "running")
        self.refused(a.resume, self.store, stopped, self.binding, {"T8": "fresh"}, "T8", verified=True)
        workers = dict(stopped["state"]["workers"])
        workers["T8"] = dict(workers["T8"], checkout=valid)
        resumed = a.resume(self.store, a._save(self.store, stopped, workers=workers), self.binding,
                           {"T8": "fresh"}, "T8", verified=True)
        self.assertEqual(resumed["state"]["workers"]["T8"]["stage"], "running")
        self.assertEqual(resumed["state"]["owners"]["T8"], "fresh")

    def test_ac6_standalone_resume_of_a_running_worker_holds_the_older_record(self):
        self.running_resume(False)

    def test_ac7_paired_resume_of_a_running_worker_holds_the_older_record(self):
        self.running_resume(True)


class FirstTestReturnTests(WorkflowFixture):
    """Reassessment and resume also return a task to running."""

    def exercise(self, paired):
        import anchor_parallel as a
        r = self.ready_tasks(paired, ["T3", "T8"])
        first = r["state"]["workers"]["T3"]["proof"]["test"]
        r = a.ask(self.store, r, ["T3"], "Proceed?", "first")
        r = a.answer(self.store, r, {"T3": ("first", "decline")})
        commit = r["binding"]["project_commit"]
        r = a.reassess(self.store, r, ["T3"], "first", "Proceed now?", "second",
                       project_commit=commit, approved=True)
        r = a.answer(self.store, self.restart(), {"T3": ("second", "approve")})
        r = a.stop(self.store, r, "T3", inactive={"T3"})
        r = a.resume(self.store, self.restart(), r["binding"], {"T3": "fresh"}, "T3", verified=True)
        self.assertEqual(r["state"]["workers"]["T3"]["stage"], "running")
        self.assertNotIn("proof", r["state"]["workers"]["T3"])
        root = Path(r["state"]["workers"]["T3"]["checkout"]["code"])
        (root / "test_T3").write_text("new check " + self.binding["required_checks"]["T3"]["test"])
        git(root, "commit", "-qam", "Correct test")
        fix = git(root, "rev-parse", "HEAD")
        (root / "other").write_text("follow up")
        git(root, "add", "other")
        git(root, "commit", "-qm", "Apply follow up")
        proof = dict(self.proof(r, "T3"), kind="build", scope="second", project_commit=commit)
        for wrong in (dict(proof, test=fix), dict(proof, test=None)):
            with self.assertRaisesRegex(ValueError, "original test"):
                a.collect(self.store, r, "T3", "fresh", wrong, approved=True)
            self.assertEqual(self.restart(), r)
        corrected = dict(proof, test=first, fixes=[dict(commit=fix, reason="Extra check")])
        ready = a.collect(self.store, r, "T3", "fresh", corrected, approved=True)
        self.assertEqual(ready["state"]["workers"]["T3"]["test_history"]["test"], first)
        self.assertEqual(a.choose(ready, approved={"T3", "T8"})["ready"], ["T3", "T8"])

    def test_ac6_standalone_reassessment_and_resume_keep_the_first_test(self):
        self.exercise(False)

    def test_ac7_paired_reassessment_and_resume_keep_the_first_test(self):
        self.binding["mode"] = "manual"
        self.exercise(True)


class DeferredOutcomeTests(IntegrationFixture):
    """An unknown outcome of a deferred launch assigns no writer."""

    def exercise(self, paired):
        import anchor_parallel as a
        self.binding["mode"] = "manual" if paired else "auto"
        self.layout(paired)
        r = self.reserve(["T3", "T8"])
        r = a.confirm_launch(self.store, self.stage(r, "T3"), "T3", "T3")
        r = a.collect(self.store, r, "T3", "T3", self.proof(r, "T3", "T3.txt"), approved=True)
        staged = self.stage(r, "T8")
        r = a.stop(self.store, staged, "T8", inactive=set())
        r = a.recover_launch(self.store, r, "first", staged["state"]["pending"],
                             outcome="absent", protected=True)
        info = r["state"]["deferred"]["T8"]
        c = self.candidate(r, ["T3"], "combined")
        pending = a.advance(self.store, r, self.team, c, default="main", approved=True)
        progress = a.reconcile(self.store, pending, self.team, continuing=True)["record"]
        a.save_progress(self.store, progress, self.repo, self.team)
        r = a.resume(self.store, self.restart(), self.binding, {}, "T8", verified=True)
        launch = a.stage_launch(self.store, r, "T8", info, True, available=1)["state"]["pending"]
        heads = [git(root, "rev-parse", "HEAD") for root in (self.repo, self.team)]
        def unknown():
            return a.recover_launch(self.store, self.restart(), "first", launch, outcome="unknown")
        held = unknown()
        self.assertEqual(held["state"]["hold"], "Verify host ownership of T8")
        self.assertEqual(held["state"]["pending"], launch)
        self.assertEqual(held["state"]["owners"], {"T8": "first"})
        self.assertNotIn("T8", held["state"]["workers"])
        self.assertEqual(unknown(), held)
        for refused in (lambda: a.stage_launch(self.store, held, "T8", info, True, available=1),
                        lambda: a.confirm_launch(self.store, held, "T8", "one"),
                        lambda: a.resume(self.store, held, self.binding, {"T8": "one"}, "T8", verified=True)):
            with self.assertRaises(ValueError):
                refused()
            self.assertEqual(self.restart(), held)
        active = a.recover_launch(self.store, held, "first", launch,
                                  outcome="existing", worker="one", protected=True)
        self.assertEqual(active["state"]["owners"], {"T8": "one"})
        self.assertEqual(active["state"]["workers"]["T8"]["stage"], "running")
        self.assertIsNone(active["state"]["hold"])
        with self.assertRaises(ValueError):
            a.recover_launch(self.store, active, "first", launch,
                             outcome="existing", worker="two", protected=True)
        self.assertEqual(self.restart(), active)
        self.assertEqual([git(root, "rev-parse", "HEAD") for root in (self.repo, self.team)], heads)

    def test_ac6_standalone_unknown_outcome_holds_the_deferred_launch(self):
        self.exercise(False)

    def test_ac7_paired_unknown_outcome_holds_the_deferred_launch(self):
        self.exercise(True)


class CheckoutStateFixture(IntegrationFixture):
    def snapshot_roots(self):
        roots = sorted({self.repo, self.team})
        lists = [git(root, "worktree", "list", "--porcelain", "-z") for root in roots]
        paths = {Path(line[9:]) for listing in lists for line in listing.split("\0")
                 if line.startswith("worktree ")}

        def contents(root):
            index = git(root, "rev-parse", "--path-format=absolute", "--git-path", "index")
            files = {str(p.relative_to(root)): p.read_bytes() for p in root.rglob("*")
                     if ".git" not in p.relative_to(root).parts and p.is_file()}
            return Path(index).read_bytes(), files

        return (self.store.path.read_bytes(), [git(root, "show-ref") for root in roots],
                lists, {root: contents(root) for root in paths})

    def unchanged(self, operation, error):
        before = self.snapshot_roots()
        with self.assertRaisesRegex(ValueError, error):
            operation()
        self.assertEqual(self.snapshot_roots(), before)


class AssignmentIdentityTests(CheckoutStateFixture):
    def exercise(self, paired, operation):
        import anchor_parallel as a
        launch = operation in ("initial", "retry")
        if launch:
            self.layout(paired)
            r = self.reserve(["T3", "T8"])
            r = a.confirm_launch(self.store, self.stage(r, "T3"), "T3", "host-T3")
            r = self.stage(r, "T8")
            if operation == "retry":
                r = a.recover_launch(self.store, r, "first", r["state"]["pending"],
                                     outcome="absent", protected=True, available=1)
            pending = r["state"]["pending"]
            info = pending["checkout"]
            owner = "host-T8"
        else:
            r = self.ready_tasks(paired, ["T3", "T8"])
            owner = "developer"
            if operation == "return":
                r = a.transfer(self.store, r, "T8", owner, inactive=True)
                owner = "new"
            if operation == "waiting":
                r = a.transfer(self.store, r, "T8", owner, inactive=False)
            info = r["state"]["workers"]["T8"]["checkout"]
        edit = Path(info["code"]) / "local"
        edit.write_text("keep")

        def replace(current, checkout):
            if launch:
                return a._save(self.store, current, pending=dict(pending, checkout=checkout))
            workers = dict(current["state"]["workers"])
            workers["T8"] = dict(workers["T8"], checkout=checkout)
            return a._save(self.store, current, workers=workers)

        def assign(record):
            if launch:
                return a.confirm_launch(self.store, record, "T8", owner, attempt=pending.get("attempt"))
            return a.transfer(self.store, record, "T8", owner, inactive=True)

        def variants():
            yield OlderRecordTests.older(info)
            saved = info["registrations"]
            for path, identity in saved.items():
                yield dict(info, registrations={k: v for k, v in saved.items() if k != path})
                for field in (1, 3):
                    wrong = identity.copy()
                    wrong[field] += 1
                    yield dict(info, registrations={**saved, path: wrong})

        for invalid in variants():
            r = replace(r, invalid)
            self.unchanged(lambda: assign(r), "registration")
        before = r["state"]
        r = a.transfer(self.store, r, "T3", "other", inactive=True)
        self.assertEqual(r["state"]["owners"]["T3"], "other")
        self.assertEqual(r["state"]["owners"]["T8"], before["owners"]["T8"])
        self.assertEqual(r["state"].get("pending"), before.get("pending"))
        self.assertEqual(r["state"]["workers"].get("T8"), before["workers"].get("T8"))
        replace(r, info)
        valid = self.restart()
        assigned = assign(valid)
        self.assertEqual(assigned["state"]["owners"], {"T3": "other", "T8": owner})
        self.assertIsNone(assigned["state"].get("pending"))
        self.assertEqual(edit.read_text(), "keep")
        with self.assertRaises(ValueError):
            assign(valid)
        self.assertEqual(self.restart(), assigned)
        if operation == "return":
            worker = assigned["state"]["workers"]["T8"]
            self.assertTrue(worker["recheck"])
            self.assertNotIn("proof", worker)
            proof = dict(worker["previous_proof"])
            git(edit.parent, "add", "local")
            git(edit.parent, "commit", "-qm", "Keep manual edit")
            with self.assertRaises(ValueError):
                a.collect(self.store, assigned, "T8", owner, proof, approved=True)
            proof["revision"] = git(edit.parent, "rev-parse", "HEAD")
            proof["checks"] = [dict(command=command, revision=proof["revision"], count=1, status=0)
                               for command in ("check local", "run tests")]
            ready = a.collect(self.store, assigned, "T8", owner, proof, approved=True)
            self.assertFalse(ready["state"]["workers"]["T8"]["recheck"])

    def test_ac5_standalone_initial(self):
        self.exercise(False, "initial")

    def test_ac5_paired_initial(self):
        self.exercise(True, "initial")

    def test_ac5_standalone_retry(self):
        self.exercise(False, "retry")

    def test_ac5_paired_retry(self):
        self.exercise(True, "retry")

    def test_ac4_standalone_takeover(self):
        self.exercise(False, "takeover")

    def test_ac4_paired_takeover(self):
        self.exercise(True, "takeover")

    def test_ac4_standalone_waiting(self):
        self.exercise(False, "waiting")

    def test_ac4_paired_waiting(self):
        self.exercise(True, "waiting")

    def test_ac4_standalone_return(self):
        self.exercise(False, "return")

    def test_ac4_paired_return(self):
        self.exercise(True, "return")


class CheckoutRefusalTests(CheckoutStateFixture):
    """Replay the older fixtures with all linked indexes and files under observation."""
    older = staticmethod(OlderRecordTests.older)
    save_older = OlderRecordTests.save_older
    observed = CheckoutStateFixture.snapshot_roots

    def refused(self, action, *args, **kwargs):
        self.unchanged(lambda: action(*args, **kwargs), "registration")

    def selection(self, paired):
        import anchor_parallel as a
        self.binding["mode"] = "manual" if paired else "auto"
        valid = self.ready_tasks(paired, ["T3", "T8"])
        old = self.save_older(valid, ["T8"])
        before = self.snapshot_roots()
        view = a.status(self.store)["tasks"]
        self.assertEqual(a.focus(self.store, "T8")["tasks"], view)
        self.assertTrue(view["T8"]["stale"])
        self.assertEqual(a.choose(old, approved={"T3", "T8"})["ready"], ["T3"])
        self.assertEqual(self.snapshot_roots(), before)
        self.refused(a.choose, old, ["T8"], approved={"T8"})
        checks = []

        def check(project, code, revision, selected):
            self.assertEqual(git(code, "rev-parse", "HEAD"), revision)
            self.assertEqual((code / "T8.txt").read_text(), "T8")
            checks.append((selected, revision))
            return dict(project_commit=git(project, "rev-parse", "HEAD"),
                        checks=[dict(command="read T8.txt", revision=revision, count=1, status=0),
                                dict(command="run tests", revision=revision, count=1, status=0)])

        def combine(record):
            return a.combine(record, self.repo, self.team, self.root / "retry", ["T8"], check,
                             approved={"T8"}, requires={}, integrated=())

        self.refused(combine, old)
        self.assertEqual(checks, [])
        self.assertFalse((self.root / "retry").exists())
        restored = a._save(self.store, old, workers=valid["state"]["workers"])
        self.assertFalse(a.status(self.store)["tasks"]["T8"]["stale"])
        self.assertFalse(a.focus(self.store, "T8")["tasks"]["T8"]["stale"])
        self.assertEqual(a.choose(restored, ["T8"], approved={"T8"})["selected"], ["T8"])
        result = combine(restored)
        self.assertEqual(checks, [(("T8",), result["revision"])])

    def test_ac6_standalone_launch_retry(self):
        OlderRecordTests.launch_retry(self, False)

    def test_ac7_paired_launch_retry(self):
        OlderRecordTests.launch_retry(self, True)

    def test_ac6_standalone_collection(self):
        OlderRecordTests.collection(self, False)

    def test_ac7_paired_collection(self):
        OlderRecordTests.collection(self, True)

    def test_ac6_standalone_reassessment(self):
        OlderRecordTests.reassessment(self, False)

    def test_ac7_paired_reassessment(self):
        OlderRecordTests.reassessment(self, True)

    def test_ac6_standalone_resume(self):
        OlderRecordTests.resume(self, False)

    def test_ac7_paired_resume(self):
        OlderRecordTests.resume(self, True)

    def test_ac6_standalone_running_resume(self):
        OlderRecordTests.running_resume(self, False)

    def test_ac7_paired_running_resume(self):
        OlderRecordTests.running_resume(self, True)

    def test_ac6_standalone_selection(self):
        self.selection(False)

    def test_ac7_paired_selection(self):
        self.selection(True)

    def test_ac6_standalone_combined(self):
        OlderRecordTests.combined(self, False)

    def test_ac7_paired_combined(self):
        OlderRecordTests.combined(self, True)


class ProgressRepairRaceTests(WorkflowFixture):
    prepare = VerificationRecoveryTests.prepare
    candidate = VerificationRecoveryTests.candidate
    advance = VerificationRecoveryTests.advance

    def exercise(self, paired, mode, kind):
        import os
        from concurrent.futures import ThreadPoolExecutor
        from threading import Event
        from unittest.mock import patch
        import anchor_parallel as a

        selected = ["T3", "T8"] if kind == "mixed" else ["T8"]
        record = self.prepare(paired, mode, mixed=kind != "unchanged")
        workers = record["state"]["workers"]
        base = git(self.team, "rev-parse", "HEAD")
        for key, worker in workers.items():
            tip = git(worker["checkout"]["code"], "rev-parse", "HEAD")
            self.assertEqual(tip, worker["proof"]["revision"])
            self.assertEqual(tip == base, key == "T3" or kind == "unchanged")
        combined = self.candidate(record, selected, "combined")
        self.advance(record, combined)
        landed = git(self.team, "rev-parse", "HEAD")
        self.assertEqual(landed, combined["revision"])
        self.assertEqual(landed == base, kind == "unchanged")
        pending = a.reconcile(self.store, self.restart(), self.team, continuing=True)["record"]
        self.assertEqual(pending["state"]["pending"]["operation"], "progress")
        index = Path(git(self.repo, "rev-parse", "--path-format=absolute", "--git-path", "index"))
        prior = index.read_bytes()
        replace = os.replace
        repairing, proceed = Event(), Event()

        def interrupt(src, dst):
            if Path(dst) == index:
                raise OSError("lost progress reply")
            return replace(src, dst)

        with patch("os.replace", interrupt), self.assertRaisesRegex(OSError, "lost progress reply"):
            a.save_progress(self.store, pending, self.repo, self.team)
        head = git(self.repo, "rev-parse", "HEAD")
        self.assertEqual(git(self.repo, "rev-parse", "HEAD^"), combined["project_commit"])
        self.assertEqual(self.restart(), pending)
        self.assertEqual(index.read_bytes(), prior)
        self.assertTrue(git(self.repo, "diff", "--cached", "--name-only"))

        def pause(src, dst):
            if Path(dst) == index:
                repairing.set()
                self.assertTrue(proceed.wait(30))
            return replace(src, dst)

        with patch("os.replace", pause), ThreadPoolExecutor(1) as pool:
            repair = pool.submit(a.save_progress, self.store, pending, self.repo, self.team)
            try:
                self.assertTrue(repairing.wait(30))
                observer = a.Recovery(self.home, self.repo, self.team)
                for key in selected:
                    current = observer.read()
                    with self.assertRaisesRegex(ValueError, "repair progress"):
                        a.transfer(observer, current, key, "developer", inactive=True)
                    self.assertEqual(observer.read(), pending)
                self.assertFalse(repair.done())
                self.assertEqual(index.read_bytes(), prior)
            finally:
                proceed.set()
            saved = repair.result()

        self.assertEqual(a.save_progress(self.store, self.restart(), self.repo, self.team), saved)
        self.assertEqual(git(self.repo, "rev-parse", "HEAD"), head)
        self.assertEqual(git(self.team, "rev-parse", "HEAD"), landed if paired else head)
        self.assertFalse(git(self.repo, "--no-optional-locks", "status", "--porcelain"))
        self.assertIsNone(saved["state"]["pending"])
        message = json.loads(git(self.repo, "log", "-1", "--format=%B").split("\n\n", 1)[1])
        self.assertEqual(message["revision"], landed)
        self.assertCountEqual(message["tasks"], selected)
        tasks = (self.repo / self.binding["feature"] / "tasks.md").read_text()
        for key in selected:
            item = saved["state"]["workers"][key]
            self.assertEqual(item["stage"], "integrated")
            self.assertEqual(item["proof"], workers[key]["proof"])
            self.assertEqual(message["tasks"][key]["proof"]["revision"], item["proof"]["revision"])
            self.assertEqual(message["tasks"][key]["proof"]["decisions"], item["proof"]["decisions"])
            self.assertEqual(tasks.split("## " + key + ":")[1].split("## ")[0].count("- Done: yes"), 1)
            with self.assertRaises(ValueError):
                a.transfer(self.store, saved, key, "developer", inactive=True)
        if "T3" not in selected:
            moved = a.transfer(self.store, saved, "T3", "developer", inactive=True)
            self.assertEqual(moved["state"]["owners"], {"T3": "developer"})

    def test_ac6_standalone_unchanged(self):
        self.exercise(False, "auto", "unchanged")

    def test_ac6_paired_unchanged(self):
        self.exercise(True, "auto", "unchanged")

    def test_ac7_standalone_unchanged(self):
        self.exercise(False, "manual", "unchanged")

    def test_ac7_paired_unchanged(self):
        self.exercise(True, "manual", "unchanged")

    def test_ac6_standalone_mixed(self):
        self.exercise(False, "auto", "mixed")

    def test_ac6_paired_mixed(self):
        self.exercise(True, "auto", "mixed")

    def test_ac7_standalone_mixed(self):
        self.exercise(False, "manual", "mixed")

    def test_ac7_paired_mixed(self):
        self.exercise(True, "manual", "mixed")

    def test_ac6_standalone_changed(self):
        self.exercise(False, "auto", "changed")

    def test_ac6_paired_changed(self):
        self.exercise(True, "auto", "changed")

    def test_ac7_standalone_changed(self):
        self.exercise(False, "manual", "changed")

    def test_ac7_paired_changed(self):
        self.exercise(True, "manual", "changed")


class MergeProgressTests(WorkflowFixture):
    real_progress = True

    def prepare(self, paired, mode, count):
        import anchor_parallel as a
        self.binding["mode"] = mode
        self.layout(paired)
        folder = self.repo / self.feature
        (self.repo / "SPEC.md").write_text("Status: approved\n")
        (self.repo / ".claude").mkdir()
        (self.repo / ".claude/settings.json").write_text(json.dumps({"permissions": {"ask": ["Edit(tests/**)"]}}))
        with (folder / "spec.md").open("a") as f:
            f.write("## Acceptance criteria\n- AC1: Each item exists\n")
        tasks = folder / "tasks.md"
        tasks.write_text(tasks.read_text().replace("- Done:", "- Criteria: AC1\n- Done:"))
        with (self.repo / "CLAUDE.md").open("a") as f:
            f.write("- Test paths: tests/**\n")
            if paired:
                f.write("@docs/adopted-repo.md\n")
        git(self.repo, "add", ".")
        git(self.repo, "commit", "-qm", "Approve\n\nApproval: user")
        self.binding.update(project_commit=git(self.repo, "rev-parse", "HEAD"),
                            code_commit=git(self.team, "rev-parse", "HEAD"))
        git(self.team, "update-ref", "refs/remotes/origin/main", "HEAD")
        import os
        from unittest.mock import patch
        decision = dict(roots=[str(self.repo),str(self.team)], versions=[
            dict(workflow=self.binding["project_commit"], code=self.binding["code_commit"], paths=["tests/**"])])
        context = patch.dict(os.environ, ANCHOR_TEST_APPROVAL=json.dumps(decision))
        context.start()
        self.addCleanup(context.stop)
        ids = ["T2", "T3", "T8"][:count]
        self.binding["required_checks"] = {key: dict(test="test_item_"+str(i), command="test_item_"+str(i),
                                                      also=[]) for i,key in enumerate(ids)}
        record = self.reserve(ids)
        for index, task in enumerate(ids):
            owner = "host-" + task
            record = a.confirm_launch(self.store, self.stage(record, task), task, owner)
            code = Path(record["state"]["workers"][task]["checkout"]["code"])
            test = "test_item_" + str(index)
            (code / "tests").mkdir(exist_ok=True)
            path = code / ("item" + str(index))
            (code / "tests" / test).write_text(test)
            self.assertFalse(path.exists())
            fields = dict(Criterion="AC1", Test=test, Command=test, Revision="tree", Expected="absent", Observed="1 failure")
            red = "Red 001 " + task + ": " + " | ".join(k + ": " + v for k, v in fields.items())
            git(code, "add", ".")
            git(code, "commit", "-qm", "Test" if paired else "Test\n\n" + red)
            first = git(code, "rev-parse", "HEAD")
            if paired:
                record = a.save_red(self.store, record, task, owner, first, fields)
            path.write_text("ready")
            green = f"Green 001 {task}: Test: {test} | Command: {test} | Result: pass"
            git(code, "add", ".")
            git(code, "commit", "-qm", "Implement" if paired else "Implement\n\n" + green)
            tip = git(code, "rev-parse", "HEAD")
            proof = dict(task=task, kind="build", test=first, revision=tip, decisions=["approved"],
                         cwd=str(code), sequence="sequenceDiagram\n    A->>B: Check",
                         checks=[dict(command=test, revision=tip, count=1, status=0)])
            record = a.collect(self.store, record, task, owner, proof, approved=True)
        return record, ids

    def exercise(self, paired, mode, count):
        import anchor_parallel as a
        from unittest.mock import patch
        record, ids = self.prepare(paired, mode, count)
        selected = a.choose(record, ids if mode == "manual" else (), automatic=mode == "auto",
                            approved=set(ids))["selected"]
        self.assertEqual(selected, ids)
        calls = []
        def check(project, code, revision, tasks):
            checks = []
            for index, key in enumerate(tasks):
                self.assertEqual((code / ("item" + str(index))).read_text(), "ready")
                checks.extend(record["state"]["workers"][key]["proof"]["checks"])
            calls.append(revision)
            return dict(project_commit=git(project, "rev-parse", "HEAD"),
                        checks=[dict(c, revision=revision) for c in checks])

        candidate = a.combine(record, self.repo, self.team, self.root / "combined", ids,
                              check, approved=set(ids), requires={}, integrated=())
        self.assertEqual(len(calls), count - 1)
        before = git(self.team, "rev-parse", "HEAD")
        incomplete = dict(candidate, report=dict(candidate["report"], checks=candidate["report"]["checks"][:-1]))
        with self.assertRaisesRegex(ValueError, "evidence"):
            a.advance(self.store, record, self.team, incomplete, default="main", approved=True)
        self.assertEqual(self.store.read(), record)
        self.assertEqual(git(self.team, "rev-parse", "HEAD"), before)
        pending = a.advance(self.store, record, self.team, candidate, default="main", approved=True)
        pending = a.reconcile(self.store, pending, self.team, continuing=True)["record"]
        with patch.object(a, "_save", side_effect=OSError("reply lost")), self.assertRaises(OSError):
            a.save_progress(self.store, pending, self.repo, self.team)
        landed = git(self.repo, "rev-parse", "HEAD")
        saved = a.save_progress(self.store, self.restart(), self.repo, self.team)
        self.assertEqual(git(self.repo, "rev-parse", "HEAD"), landed)
        self.assertFalse(saved["state"]["pending"])
        self.assertEqual(git(self.team, "rev-list", "--count", "--merges", before + "..HEAD"), str(count-1))
        progress = json.loads(git(self.repo, "log", "-1", "--format=%b"))
        self.assertEqual([step["revision"] for step in progress.get("intermediate", [])] +
                         [progress["revision"]], calls)
        if paired:
            self.assertNotIn("001 T", git(self.team, "log", "--format=%B"))
            self.assertEqual(git(self.team, "rev-parse", "HEAD"), calls[-1])

    def test_standalone_automatic_merge_retries_only_progress(self):
        self.exercise(False, "auto", 2)

    def test_companion_manual_merge_retries_only_progress(self):
        self.exercise(True, "manual", 2)

    def test_three_automatic_workers_check_both_merges(self):
        self.exercise(True, "auto", 3)

    def test_merge_requires_primary_observation_at_each_revision(self):
        import anchor_parallel as a
        from unittest.mock import patch
        record, ids = self.prepare(True, "auto", 3)
        for missing in (2, 3, 0):
            def check(project, code, revision, tasks):
                observed.stage = len(tasks)
                return dict(project_commit=git(project, "rev-parse", "HEAD"),
                            checks=[dict(command="test_item_" + str(i), revision=revision, count=1, status=0)
                                    for i in range(len(tasks))])
            original = a._read_primary
            def observed(project, team, saved, key, revision):
                item = original(project, team, saved, key, revision)
                if getattr(observed, "stage", None) == missing:
                    item["status"] = 1
                return item
            def combine():
                return a.combine(record, self.repo, self.team, self.root / str(missing), ids,
                                 check, approved=set(ids), requires={}, integrated=())
            with patch.object(a, "_read_primary", side_effect=observed):
                if missing:
                    with self.assertRaisesRegex(ValueError, "primary"):
                        combine()
                else:
                    self.assertEqual(combine()["selected"], ids)
            self.assertEqual(self.restart(), record)

    def test_merge_rejects_incomplete_results(self):
        import anchor_parallel as a
        record, ids = self.prepare(True, "auto", 3)
        for missing in (3, 2, 0):
            def check(project, code, revision, tasks):
                checks = [dict(command="test_item_" + str(i), revision=revision, count=1, status=0)
                          for i in range(len(tasks))]
                if len(tasks) == missing:
                    checks.pop()
                return dict(project_commit=git(project, "rev-parse", "HEAD"), checks=checks)

            def combine():
                return a.combine(self.restart(), self.repo, self.team, self.root / str(missing), ids,
                                 check, approved=set(ids), requires={}, integrated=())
            if missing:
                with self.assertRaisesRegex(ValueError, "required"):
                    combine()
            else:
                self.assertEqual(combine()["selected"], ids)
            self.assertEqual(self.restart(), record)
            self.assertEqual(git(self.team, "rev-parse", "HEAD"), self.binding["code_commit"])

    def test_each_merge_requires_the_approved_commands(self):
        import anchor_parallel as a
        record, ids = self.prepare(True, "auto", 3)
        def check(project, code, revision, tasks):
            commands = ["test_item_" + str(i) for i in range(len(tasks))]
            if len(tasks) == 2:
                commands.pop()
            return dict(project_commit=git(project, "rev-parse", "HEAD"),
                        checks=[dict(command=c, revision=revision, count=1, status=0) for c in commands])
        with self.assertRaisesRegex(ValueError, "required"):
            a.combine(record, self.repo, self.team, self.root / "missing", ids,
                      check, approved=set(ids), requires={}, integrated=())
        self.assertEqual(self.restart(), record)
        self.assertEqual(git(self.team, "rev-parse", "HEAD"), self.binding["code_commit"])
        self.assertEqual(a.choose(record, automatic=True, approved=set(ids))["selected"], ids)

    def test_large_integration_checker(self):
        import anchor_parallel as a
        from unittest.mock import patch

        source = Path(a.__file__).with_name("check-starter.sh").read_bytes()
        for paired in (False, True):
            fixture = MergeProgressTests()
            fixture.setUp()
            self.addCleanup(fixture.doCleanups)
            record, ids = fixture.prepare(paired, "auto", 2)

            def check(project, code, revision, tasks):
                return dict(project_commit=git(project, "rev-parse", "HEAD"),
                            checks=[dict(command=f"test_item_{i}", revision=revision, count=1, status=0)
                                    for i in range(len(tasks))])

            candidate = a.combine(record, fixture.repo, fixture.team, fixture.root / "combined", ids,
                                  check, approved=set(ids), requires={}, integrated=())
            installed = fixture.root / "installed"
            installed.mkdir()
            checker = installed / "check-starter.sh"
            payload = source + b"\n#" + b"x" * 140000
            real = subprocess.run
            invoked = []

            def observe(argv, *args, **kwargs):
                if "--protected-evidence" in argv:
                    self.assertLess(max(len(str(x)) for x in argv), 131072)
                    script = Path(argv[1])
                    self.assertEqual(script.read_bytes(), payload)
                    self.assertEqual(argv[-2], git(fixture.team, "rev-parse", "refs/remotes/origin/main"))
                    self.assertEqual(argv[-1], "../team" if paired else ".")
                    invoked.append(script)
                    if interrupt:
                        raise KeyboardInterrupt
                return real(argv, *args, **kwargs)

            def advance():
                return a.advance(fixture.store, record, fixture.team, candidate, default="main", approved=True)

            before = CheckoutStateFixture.snapshot_roots(fixture)
            with patch.object(a, "__file__", str(installed / "anchor_parallel.py")), \
                    patch.object(subprocess, "run", observe):
                interrupt = True
                checker.write_bytes(payload)
                with self.assertRaises(KeyboardInterrupt):
                    advance()
                self.assertFalse(invoked[-1].exists())
                self.assertEqual(CheckoutStateFixture.snapshot_roots(fixture), before)
                checker.unlink()
                for mode in ("missing", "damaged", "linked"):
                    if mode == "damaged":
                        checker.write_bytes(b"incomplete")
                    if mode == "linked":
                        other = installed / "other"
                        other.write_bytes(payload)
                        checker.symlink_to(other)
                    with self.assertRaises((OSError, ValueError)):
                        advance()
                    self.assertEqual(CheckoutStateFixture.snapshot_roots(fixture), before)
                    checker.unlink(missing_ok=True)
                checker.write_bytes(payload)
                interrupt = False
                pending = advance()
                self.assertTrue(pending["state"]["pending"])
                self.assertEqual(len(invoked), 2)
                self.assertFalse(invoked[-1].exists())
                self.assertNotEqual(*invoked)
                self.assertEqual(git(fixture.team, "rev-parse", "HEAD"), candidate["revision"])

    def test_parallel_refuses_incompatible_evidence(self):
        import anchor_parallel as a
        from unittest.mock import patch
        record, ids = self.prepare(True, "auto", 2)
        def check(project, code, revision, tasks):
            return dict(project_commit=git(project, "rev-parse", "HEAD"),
                        checks=[dict(command="test_item_" + str(i), revision=revision, count=1, status=0)
                                for i in range(len(tasks))])
        candidate = a.combine(record, self.repo, self.team, self.root / "combined", ids,
                              check, approved=set(ids), requires={}, integrated=())
        read = Path.read_text
        def legacy(path, *args, **kwargs):
            text = read(path, *args, **kwargs)
            if path.name == "check-starter.sh":
                return text.replace("INDEPENDENT_EVIDENCE_PROTOCOL=2", "INDEPENDENT_EVIDENCE_PROTOCOL=1")
            return text
        with patch.object(Path, "read_text", legacy), self.assertRaisesRegex(ValueError, "evidence"):
            a.advance(self.store, record, self.team, candidate, default="main", approved=True)
        self.assertEqual(self.restart(), record)
        self.assertEqual(git(self.team, "rev-parse", "HEAD"), self.binding["code_commit"])
        self.assertTrue(a.advance(self.store, record, self.team, candidate, default="main", approved=True))

    def test_merge_cannot_move_the_cutoff(self):
        import os
        import anchor_parallel as a
        from unittest.mock import patch
        record, ids = self.prepare(True, "auto", 2)
        def check(project, code, revision, tasks):
            return dict(project_commit=git(project, "rev-parse", "HEAD"),
                        checks=[dict(command="test_item_" + str(i), revision=revision, count=1, status=0)
                                for i in range(len(tasks))])
        candidate = a.combine(record, self.repo, self.team, self.root / "combined", ids,
                              check, approved=set(ids), requires={}, integrated=())
        decision = dict(roots=[str(self.repo), str(self.team)], workflow=self.binding["code_commit"])
        with patch.dict(os.environ, ANCHOR_WORKFLOW_BASE=json.dumps(decision)):
            with self.assertRaisesRegex(ValueError, "workflow base"):
                a.advance(self.store, record, self.team, candidate, default="main", approved=True)
        self.assertEqual(self.restart(), record)
        self.assertEqual(git(self.team, "rev-parse", "HEAD"), self.binding["code_commit"])
        decision["workflow"] = self.binding["project_commit"]
        with patch.dict(os.environ, ANCHOR_WORKFLOW_BASE=json.dumps(decision)):
            self.assertTrue(a.advance(self.store, record, self.team, candidate, default="main", approved=True))

    def verify_batch(self, paired, mixed, built=False):
        import anchor_parallel as a
        import os
        from unittest.mock import patch
        self.binding["mode"] = "manual" if paired else "auto"
        self.layout(paired)
        (self.repo / "SPEC.md").write_text("Status: approved\n")
        (self.repo / ".claude").mkdir()
        (self.repo / ".claude/settings.json").write_text(json.dumps({"permissions":{"ask":["Edit(tests/**)"]}}))
        with (self.repo / self.feature / "spec.md").open("a") as spec:
            spec.write("## Acceptance criteria\n- AC1: Verify\n")
        tasks = self.repo / self.feature / "tasks.md"
        tasks.write_text(tasks.read_text().replace("- Done:", "- Criteria: AC1\n- Done:"))
        with (self.repo / "CLAUDE.md").open("a") as rules:
            rules.write("- Test paths: tests/**\n")
            if paired:
                rules.write("@docs/adopted-repo.md\n")
        git(self.repo, "add", ".")
        git(self.repo, "commit", "-qm", "Approve\n\nApproval: user")
        workflow = git(self.repo, "rev-parse", "HEAD")
        base = git(self.team, "rev-parse", "HEAD")
        self.binding.update(project_commit=workflow, code_commit=base)
        git(self.team, "update-ref", "refs/remotes/origin/main", base)
        history = dict(roots=[str(self.repo), str(self.team)], versions=[
            dict(workflow=workflow, code=base, paths=["tests/**"])])
        ids = ["T3", "T8"]
        if built:
            self.binding["required_checks"] = {"T3": dict(test="test_item_0", command="test_item_0", also=[])}
        record = self.reserve(ids)
        for key in ids:
            record = a.confirm_launch(self.store, self.stage(record, key), key, key)
            root = Path(record["state"]["workers"][key]["checkout"]["code"])
            if built and key == "T3":
                record = self.build_item(record, key, root, paired)
                continue
            if mixed and key == "T8":
                (root / "guide.md").write_text("Guide")
                git(root, "add", "guide.md")
                git(root, "commit", "-qm", "Document")
                kind, fields = "documentation", RedEvidenceTests.DOC
            else:
                kind, fields = "verification", dict(Command="verify", Revision=base, Result="pass")
            tip = git(root, "rev-parse", "HEAD")
            proof = dict(task=key, kind=kind, revision=tip, cwd=str(root), decisions=["approved"],
                         checks=[dict(command="verify", revision=tip, count=1, status=0)], evidence=fields)
            record = a.collect(self.store, record, key, key, proof, approved=True)
        def check(project, code, revision, selected):
            commands = ["verify"] + ["test_item_0"] * built
            return dict(project_commit=git(project, "rev-parse", "HEAD"),
                        checks=[dict(command=c, revision=revision, count=1, status=0) for c in commands])
        candidate = a.combine(record, self.repo, self.team, self.root / "combined", ids, check,
                              approved=set(ids), requires={}, integrated=())
        def snapshot():
            return [(git(root, "show-ref"), (root / ".git/index").read_bytes(), git(root, "diff", "HEAD"))
                    for root in dict.fromkeys((self.repo, self.team))]
        with patch.dict(os.environ, ANCHOR_TEST_APPROVAL=json.dumps(history)):
            before = snapshot()
            bad = dict(candidate, report=dict(candidate["report"], checks=[dict(
                candidate["report"]["checks"][0], command="other")]))
            with self.assertRaises(ValueError):
                a.advance(self.store, record, self.team, bad, default="main", approved=True)
            self.assertEqual(self.restart(), record)
            self.assertEqual(snapshot(), before)
            pending = a.advance(self.store, self.restart(), self.team, candidate, default="main", approved=True)
            self.assertEqual(self.restart(), pending)
            pending = a.reconcile(self.store, self.restart(), self.team, continuing=True)["record"]
            with patch.object(a, "_save", side_effect=OSError("lost reply")), self.assertRaises(OSError):
                a.save_progress(self.store, pending, self.repo, self.team)
            landed = git(self.repo, "rev-parse", "HEAD")
            saved = a.save_progress(self.store, self.restart(), self.repo, self.team)
            self.assertEqual(a.save_progress(self.store, self.restart(), self.repo, self.team), saved)
            self.assertEqual(git(self.repo, "rev-parse", "HEAD"), landed)
            self.assertEqual(tasks.read_text().count("- Done: yes"), 2)
            if paired:
                self.assertNotIn("Record integrated task progress", git(self.team, "log", "--format=%B"))
            self.assertEqual(git(self.team, "rev-parse", "HEAD" if paired else "HEAD^"), candidate["revision"])

    def build_item(self, record, task, code, paired):
        """Build one test-first task in the worker and collect its result."""
        import anchor_parallel as a
        fields = dict(Criterion="AC1", Test="test_item_0", Command="test_item_0", Revision="tree",
                      Expected="absent", Observed="1 failure")
        red = f"Red 001 {task}: " + " | ".join(k + ": " + v for k, v in fields.items())
        (code / "tests").mkdir(exist_ok=True)
        (code / "tests/test_item_0").write_text("test_item_0")
        git(code, "add", ".")
        git(code, "commit", "-qm", "Test" if paired else "Test\n\n" + red)
        test = git(code, "rev-parse", "HEAD")
        if paired:
            record = a.save_red(self.store, record, task, task, test, fields)
        (code / "item0").write_text("ready")
        git(code, "add", ".")
        green = f"Green 001 {task}: Test: test_item_0 | Command: test_item_0 | Result: pass"
        git(code, "commit", "-qm", "Implement" if paired else "Implement\n\n" + green)
        tip = git(code, "rev-parse", "HEAD")
        proof = dict(task=task, kind="build", test=test, revision=tip, decisions=["approved"], cwd=str(code),
                     sequence="sequenceDiagram\n    A->>B: Check",
                     checks=[dict(command="test_item_0", revision=tip, count=1, status=0)])
        return a.collect(self.store, record, task, task, proof, approved=True)

    def test_workflow_w8_parallel_batch(self):
        self.verify_batch(False, False, built=True)

    def test_workflow_w8_companion_parallel_batch(self):
        self.verify_batch(True, False, built=True)

    def test_verification_batch_reaches_real_checker(self):
        self.verify_batch(False, False)

    def test_verification_batch_restart_preserves_completion(self):
        self.verify_batch(True, True)

    def test_merge_preserves_instruction_notices(self):
        import anchor_parallel as a
        record, ids = self.prepare(True, "auto", 2)

        def check(project, code, revision, tasks):
            return dict(project_commit=git(project, "rev-parse", "HEAD"),
                        checks=[dict(command="test_item_" + str(i), revision=revision, count=1, status=0)
                                for i in range(len(tasks))])

        candidate = a.combine(record, self.repo, self.team, self.root / "combined", ids,
                              check, approved=set(ids), requires={}, integrated=())
        revision = git(self.repo, "rev-parse", "--short", self.binding["project_commit"])
        notice = f"REVIEW {revision}: loaded instructions: CLAUDE.md"
        pending = a.advance(self.store, record, self.team, candidate, default="main", approved=True)
        self.assertIn(notice, pending["state"]["pending"].get("notices", []))
        self.assertEqual(self.restart(), pending)
        pending = a.reconcile(self.store, pending, self.team, continuing=True)["record"]
        a.save_progress(self.store, pending, self.repo, self.team)
        self.assertNotIn(notice, git(self.team, "log", "--format=%B"))

    def test_progress_cannot_add_instructions(self):
        from anchor_parallel import _progress_files
        original = ("## T3: Item\n- Done: no\n", "# Plan\n",
                    "## Current work\n- Task: T3\n- Next: /anchor build T3\n")
        selected = {"T3": dict(proof={})}
        for value in ("- Next: free text", "- Task: T3", "## Current work", "@instructions.md"):
            altered = (*original[:2], original[2] + value + "\n")
            with self.assertRaisesRegex(ValueError, "progress"):
                _progress_files(original, altered, selected, self.feature)
            fixed = _progress_files(original, original, selected, self.feature)
            self.assertIn("- Task: none", fixed[2])

    def test_integration_keeps_approved_test_paths(self):
        import os, anchor_parallel as a
        from unittest.mock import patch
        record, ids = self.prepare(True, "manual", 2)
        def check(project, code, revision, tasks):
            return dict(project_commit=git(project, "rev-parse", "HEAD"),
                        checks=[dict(command="test_item_" + str(i), revision=revision, count=1, status=0)
                                for i in range(len(tasks))])
        candidate = a.combine(record, self.repo, self.team, self.root / "pair", ids,
                              check, approved=set(ids), requires={}, integrated=())
        with patch.dict(os.environ, ANCHOR_TEST_APPROVAL=""), self.assertRaisesRegex(ValueError, "test path"):
            a.advance(self.store, record, self.team, candidate, default="main", approved=True)
        self.assertEqual(self.store.read(), record)
        self.assertEqual(git(self.team, "rev-parse", "HEAD"), self.binding["code_commit"])
        a.advance(self.store, record, self.team, candidate, default="main", approved=True)
        self.assertEqual(git(self.team, 'rev-parse', 'HEAD'), candidate['revision'])

    def test_integration_keeps_scope_after_a_later_criterion(self):
        import anchor_parallel as a
        record, ids = self.prepare(True, "manual", 2)
        folder = self.repo / self.feature
        with (folder / "spec.md").open("a") as spec:
            spec.write("- AC9: Another behavior\n")
        with (folder / "tasks.md").open("a") as tasks:
            tasks.write("## T19: Later\n- Criteria: AC9\n- Done: no\n")
        git(self.repo, "commit", "-qam", "Approve another behavior\n\nApproval: user")
        def check(project, code, revision, tasks):
            return dict(project_commit=git(project, "rev-parse", "HEAD"),
                        checks=[dict(command="test_item_" + str(i), revision=revision, count=1, status=0)
                                for i in range(len(tasks))])
        candidate = a.combine(record, self.repo, self.team, self.root / "combined", ids,
                              check, approved=set(ids), requires={}, integrated=())
        a.advance(self.store, record, self.team, candidate, default="main", approved=True)
        self.assertEqual(git(self.team, "rev-parse", "HEAD"), candidate["revision"])

    def test_three_manual_workers_check_both_merges(self):
        self.exercise(False, "manual", 3)


class RedEvidenceTests(IntegrationFixture):
    """A companion worker saves its failing result before any implementation commit."""
    RED = dict(Criterion="AC1", Test="test_T3", Command="run tests", Revision="working tree",
               Expected="the check is missing", Observed="1 failure")
    DOC = dict(Location="README.md", Old="missing", Correction="add the guide", Verified="read in context",
               Diff="no behavior change", Checks="none available")

    def worker(self, companion, task="T3", mode="auto"):
        from anchor_parallel import confirm_launch
        self.binding["mode"] = mode
        self.layout(companion)
        r = confirm_launch(self.store, self.stage(self.reserve(), task), task, "host-" + task)
        return r, Path(r["state"]["workers"][task]["checkout"]["code"])

    @staticmethod
    def commit(root, name, content, message):
        (root / name).write_text(content)
        git(root, "add", name)
        git(root, "commit", "-qm", message)
        return git(root, "rev-parse", "HEAD")

    def result(self, root, task, test, kind="build", **extra):
        head = git(root, "rev-parse", "HEAD")
        return dict(task=task, cwd=str(root), revision=head, test=test, kind=kind,
                    sequence="sequenceDiagram\n    A->>B: Check", decisions=["approved"],
                    checks=[dict(command="run tests", revision=head, count=1, status=0)], **extra)

    def test_parallel_paths_keep_exact_names(self):
        import anchor_parallel as a
        record, root = self.worker(True)
        name = '  café "notes".md'
        self.commit(root, name, "guide", "Guide")
        proof = self.result(root, "T3", None, "documentation", evidence=self.DOC)
        ready = a.collect(self.store, record, "T3", "host-T3", proof, approved=True)
        worker = ready["state"]["workers"]["T3"]
        self.assertEqual(worker["changes"], [name])
        self.assertEqual(a._progress_evidence(root, "T3", worker, proof["revision"])["changes"], [name])

    def test_collection_rejects_late_setup_approval(self):
        import os
        import anchor_parallel as a
        from unittest.mock import patch
        tasks = self.repo / self.feature / "tasks.md"
        tasks.write_text(tasks.read_text().replace("## T3: Work", "## T3: Work\n- Tests: format"))
        git(self.repo, "commit", "-qam", "Approve format\n\nApproval: user")
        approval = git(self.repo, "rev-parse", "HEAD")
        record, root = self.worker(True)
        base = record["binding"]["code_commit"]
        tip = self.commit(root, "format", "ready", "Setup")
        fields = dict(Check="format", Before="accepts bad input", After="rejects bad input", Result="pass")
        proof = self.result(root, "T3", None, "setup", evidence=fields)
        proof["checks"][0]["command"] = "format"
        before = dict(command="format", revision=base, status=0, count=1, observation=fields["Before"])
        after = dict(before, revision=tip, observation=fields["After"])
        boundary = dict(task="001 T3", workflow=approval, code=tip, command="format")
        setup = dict(command="format", approval=approval, before=before, after=after, boundary=boundary)
        data = dict(roots=[str(self.repo),str(self.team)], tasks={"001 T3":dict(setup=setup)})
        def collect():
            with patch.dict(os.environ, ANCHOR_REQUIRED_CHECKS=json.dumps(data)):
                return a.collect(self.store, self.restart(), "T3", "host-T3", proof, approved=True)
        with self.assertRaisesRegex(ValueError, "setup"):
            collect()
        self.assertEqual(record, self.restart())
        boundary["code"] = base
        self.assertEqual(collect()["state"]["workers"]["T3"]["stage"], "ready")

    def test_setup_retry_keeps_the_verified_commit(self):
        import os
        import anchor_parallel as a
        from unittest.mock import patch
        tasks = self.repo / self.feature / "tasks.md"
        tasks.write_text(tasks.read_text().replace("## T3: Work", "## T3: Work\n- Tests: format"))
        git(self.repo, "commit", "-qam", "Approve format\n\nApproval: user")
        approved = git(self.repo, "rev-parse", "HEAD")
        self.binding.update(project_commit=approved, code_commit=approved)
        record, root = self.worker(False)
        first = self.commit(root, "format", "check", "Setup")
        second = self.commit(root, "other", "change", "Other")
        def collect(tip):
            fields = dict(Check="format", Before="accepts bad input", After="rejects bad input", Result="pass")
            proof = self.result(root, "T3", None, "setup", evidence=fields)
            proof["checks"][0]["command"] = "format"
            prior = dict(command="format", revision=approved, status=0, count=1, observation=fields["Before"])
            final = dict(prior, revision=tip, observation=fields["After"])
            setup = dict(approval=approved, command="format", before=prior, after=final)
            data = dict(roots=[str(self.repo)]*2, tasks={"001 T3":dict(setup=setup)})
            with patch.dict(os.environ, ANCHOR_REQUIRED_CHECKS=json.dumps(data)):
                return a.collect(self.store, self.restart(), "T3", "host-T3", proof, approved=True)
        with self.assertRaisesRegex(ValueError, "setup"):
            collect(second)
        self.assertEqual(self.restart(), record)
        git(root, "reset", "--hard", first)
        ready = collect(first)
        self.assertEqual(ready["state"]["workers"]["T3"]["commits"], [first])

    def test_setup_outcome_uses_the_result_field(self):
        from anchor_parallel import _exception_outcome
        fields = dict(Check="format", Before="1 error", After="12 passed, 0 failed", Result="pass")
        for text in (fields["After"], "skipped files are listed", "an unknown option is an error"):
            _exception_outcome("setup", dict(fields, After=text))
        for bad in (dict(Result="fail"), dict(Result="skipped"), dict(Result=""), dict(After=""), dict(Before="")):
            with self.subTest(bad=bad), self.assertRaisesRegex(ValueError, "setup"):
                _exception_outcome("setup", dict(fields, **bad))

    def test_red_description_reaches_collection(self):
        import anchor_parallel as a
        from unittest.mock import patch
        text = "AssertionError: SyntaxError not raised"
        self.host_red.stop()
        host = patch("anchor_parallel._read_red", side_effect=lambda project, team, record, task, revision: dict(
            test="test_T3", command="run tests", revision=revision, expected=text, failure=text, count=1, status=1))
        host.start()
        self.addCleanup(host.stop)
        record, root = self.worker(True)
        first = self.commit(root, "test_T3", "test_T3", "Test")
        record = a.save_red(self.store, record, "T3", "host-T3", first, dict(self.RED, Expected=text))
        self.commit(root, "T3.txt", "ready", "Implement")
        proof = self.result(root, "T3", first)
        ready = a.collect(self.store, record, "T3", "host-T3", proof, approved=True)
        self.assertEqual(ready["state"]["workers"]["T3"]["stage"], "ready")

    def test_failed_setup_cannot_advance(self):
        import anchor_parallel as a
        import os
        from unittest.mock import patch
        tasks = self.repo / self.feature / "tasks.md"
        tasks.write_text(tasks.read_text().replace("## T3: Work", "## T3: Work\n- Tests: format"))
        git(self.repo, "commit", "-qam", "Approve format\n\nApproval: user")
        approval = git(self.repo, "rev-parse", "HEAD")
        self.binding.update(project_commit=approval, code_commit=approval)
        record, root = self.worker(False)
        tip = self.commit(root, "format", "check", "Setup")
        fields = dict(Check="format", Before="accepts bad input", After="failed with details", Result="pass")
        proof = self.result(root, "T3", None, "setup", evidence=fields)
        with self.assertRaisesRegex(ValueError, "setup"):
            a.collect(self.store, record, "T3", "host-T3", proof, approved=True)
        self.assertEqual(self.restart(), record)
        self.assertEqual(git(self.team, "rev-parse", "HEAD"), approval)
        fields["After"] = "rejects bad input"
        proof["checks"][0]["command"] = "format"
        prior = dict(command="format", revision=approval, status=0, count=1, observation=fields["Before"])
        final = dict(prior, revision=tip, observation=fields["After"])
        setup = dict(approval=approval, command="format", before=prior, after=final)
        data = dict(roots=[str(self.repo)]*2, tasks={"001 T3":dict(setup=setup)})
        with patch.dict(os.environ, ANCHOR_REQUIRED_CHECKS=json.dumps(data)):
            ready = a.collect(self.store, self.restart(), "T3", "host-T3", proof, approved=True)
        self.assertEqual(ready["state"]["workers"]["T3"]["stage"], "ready")

    def test_failed_exception_cannot_advance(self):
        import anchor_parallel as a
        record, root = self.worker(True)
        self.commit(root, "guide.md", "guide", "Guide")
        proof = self.result(root, "T3", None, "documentation", evidence=self.DOC)
        for value in ("failed", "skipped", "pass and fail"):
            invalid = dict(proof, evidence=dict(self.DOC, Checks=value))
            with self.assertRaisesRegex(ValueError, "proof"):
                a.collect(self.store, record, "T3", "host-T3", invalid, approved=True)
            self.assertEqual(self.restart(), record)
            self.assertEqual(git(self.team, "rev-parse", "HEAD"), self.binding["code_commit"])
        ready = a.collect(self.store, record, "T3", "host-T3", proof, approved=True)
        self.assertEqual(ready["state"]["workers"]["T3"]["stage"], "ready")

    def test_batch_primary_result_requires_verified_execution(self):
        import os
        from unittest.mock import patch
        import anchor_parallel as a
        self.host_results.stop()
        record, root = self.worker(True)
        first = self.commit(root, "test_T3", "test_T3", "Test")
        record = a.save_red(self.store, record, "T3", "host-T3", first, self.RED)
        tip = self.commit(root, "T3.txt", "ready", "Implement")
        proof = self.result(root, "T3", first)
        primary = dict(test="test_T3", command="run tests", status=0, count=1, revision=tip)
        entry = dict(test="test_T3", command="run tests", also=[])
        data = dict(roots=[str(self.repo), str(self.team)], tasks={"001 T3":entry})
        for bad in (None, dict(primary, revision=first), dict(primary, test="other"), dict(primary, count=0)):
            entry["primary"] = bad
            with patch.dict(os.environ, ANCHOR_REQUIRED_CHECKS=json.dumps(data)):
                with self.assertRaisesRegex(ValueError, "primary"):
                    a.collect(self.store, record, "T3", "host-T3", proof, approved=True)
            self.assertEqual(self.restart(), record)
        entry["primary"] = primary
        with patch.dict(os.environ, ANCHOR_REQUIRED_CHECKS=json.dumps(data)):
            ready = a.collect(self.store, self.restart(), "T3", "host-T3", proof, approved=True)
        self.assertEqual(ready["state"]["workers"]["T3"]["stage"], "ready")

    def test_collection_requires_prior_scope(self):
        import anchor_parallel as a
        record, root = self.worker(True)
        first = self.commit(root, "test_T3", "test_T3", "Test")
        record = a.save_red(self.store, record, "T3", "host-T3", first, self.RED)
        tip = self.commit(root, "T3.txt", "ready", "Implement")
        proof = self.result(root, "T3", first)
        late = self.store.save(record, dict(record["binding"], code_commit=tip), record["state"])
        with self.assertRaisesRegex(ValueError, "scope"):
            a.collect(self.store, late, "T3", "host-T3", proof, approved=True)
        self.assertEqual(self.restart(), late)
        restored = self.store.save(late, record["binding"], record["state"])
        ready = a.collect(self.store, restored, "T3", "host-T3", proof, approved=True)
        self.assertEqual(ready["state"]["workers"]["T3"]["stage"], "ready")

    def test_worker_scope_survives_a_later_criterion(self):
        import anchor_parallel as a
        record, root = self.worker(True)
        first = self.commit(root, "test_T3", "test_T3", "Test")
        record = a.save_red(self.store, record, "T3", "host-T3", first, self.RED)
        self.commit(root, "T3.txt", "ready", "Implement")
        spec = self.repo / self.feature / "spec.md"
        spec.write_text(spec.read_text() + "- AC9: Another behavior\n")
        git(self.repo, "commit", "-qam", "Approve another behavior\n\nApproval: user")
        ready = a.collect(self.store, record, "T3", "host-T3", self.result(root, "T3", first), approved=True)
        self.assertEqual(ready["state"]["workers"]["T3"]["stage"], "ready")

    def test_collection_requires_the_red_test_result(self):
        import anchor_parallel as a
        self.binding["required_checks"]["T3"]["also"] = ["lint", "caller"]
        record, root = self.worker(True)
        first = self.commit(root, "test_T3", "test_T3", "Test")
        record = a.save_red(self.store, record, "T3", "host-T3", first, self.RED)
        self.commit(root, "T3.txt", "T3", "Implement")
        proof = self.result(root, "T3", first)
        for commands in (["lint"], ["other test", "lint", "caller"], ["run tests", "lint"]):
            checks = [dict(proof["checks"][0], command=command) for command in commands]
            with self.assertRaisesRegex(ValueError, "required"):
                a.collect(self.store, record, "T3", "host-T3", dict(proof, checks=checks), approved=True)
            self.assertEqual(self.restart(), record)
        checks = [dict(proof["checks"][0], command=c) for c in ("caller", "run tests", "lint")]
        ready = a.collect(self.store, record, "T3", "host-T3", dict(proof, checks=checks), approved=True)
        self.assertEqual(ready["state"]["workers"]["T3"]["stage"], "ready")

    def test_progress_keeps_evidence_values_separate_from_control_fields(self):
        from anchor_parallel import save_red
        r, root = self.worker(True)
        test = self.commit(root, "test_T3", "test_T3", "Test")
        for field in (dict(Batch="yes"), dict(Commits=test), dict(Implementation=test),
                      dict(Observed="failed | Result: pass")):
            with self.subTest(field=field), self.assertRaises(ValueError):
                save_red(self.store, r, "T3", "host-T3", test, dict(self.RED, **field))
            self.assertEqual(self.store.read(), r)
        saved = save_red(self.store, r, "T3", "host-T3", test, self.RED)
        self.assertEqual(saved["state"]["workers"]["T3"]["red"]["fields"], self.RED)

    def test_collection_requires_the_corrected_test(self):
        import anchor_parallel as a
        record, root = self.worker(True)
        original = self.commit(root, "test_T3", "test_T3", "Test")
        record = a.save_red(self.store, record, "T3", "host-T3", original, self.RED)
        fix = self.commit(root, "test_T3", "test_T3_other", "Replace")
        self.commit(root, "app", "ready", "Implement")
        proof = self.result(root, "T3", original, fixes=[fix])
        with self.assertRaisesRegex(ValueError, "test reference"):
            a.collect(self.store, record, "T3", "host-T3", proof, approved=True)
        self.assertEqual(self.restart(), record)
        git(root, "reset", "--hard", fix)
        restored = self.commit(root, "test_T3", "test_T3", "Restore")
        self.commit(root, "app", "ready", "Implement")
        proof = self.result(root, "T3", original, fixes=[fix, restored])
        ready = a.collect(self.store, record, "T3", "host-T3", proof, approved=True)
        self.assertEqual(ready["state"]["workers"]["T3"]["proof"]["test"], original)

    def test_red_requires_the_expected_failure(self):
        import anchor_parallel as a
        record, root = self.worker(True)
        test = self.commit(root, "test_T3", "test_T3", "Test")
        for outcome in ("pass", "0 failures", "skipped", "syntax error", "missing dependency",
                        "1 failure: other test"):
            with self.assertRaisesRegex(ValueError, "failure"):
                a.save_red(self.store, record, "T3", "host-T3", test, dict(self.RED, Observed=outcome))
            self.assertEqual(self.restart(), record)
        saved = a.save_red(self.store, record, "T3", "host-T3", test, self.RED)
        self.assertEqual(self.restart(), saved)
        self.assertEqual(saved["state"]["workers"]["T3"]["red"]["commit"], test)

    def test_red_is_saved_after_the_test_commit(self):
        from anchor_parallel import save_red
        for companion in (False, True):
            with self.subTest(companion=companion):
                self.setUp()
                r, root = self.worker(companion)
                test = self.commit(root, "test_T3", "test_T3", "Test")
                saved = save_red(self.store, r, "T3", "host-T3", test, self.RED)
                item = saved["state"]["workers"]["T3"]
                self.assertEqual(item["red"], dict(commit=test, fields=self.RED))
                self.assertEqual(item["stage"], "running")
                self.assertEqual(self.restart(), saved)
                self.assertEqual(save_red(self.store, saved, "T3", "host-T3", test, self.RED), saved)

    def test_red_is_refused_after_an_implementation_commit(self):
        from anchor_parallel import save_red
        for companion in (False, True):
            with self.subTest(companion=companion):
                self.setUp()
                r, root = self.worker(companion)
                test = self.commit(root, "test_T3", "test_T3", "Test")
                self.commit(root, "T3.txt", "T3", "Implement")
                with self.assertRaises(ValueError):
                    save_red(self.store, r, "T3", "host-T3", test, self.RED)
                self.assertEqual(self.store.read(), r)
                git(root, "reset", "-q", "--hard", test)
                (root / "scratch").write_text("edit")
                with self.assertRaises(ValueError):
                    save_red(self.store, r, "T3", "host-T3", test, self.RED)
                (root / "scratch").unlink()
                for owner, commit, fields in (("other", test, self.RED), ("host-T3", test[:12], self.RED),
                                              ("host-T3", test, {}),
                                              ("host-T3", test, dict(self.RED, Observed="/Users/me/log")),
                                              ("host-T3", test, {"bad key": "value"})):
                    with self.assertRaises(ValueError):
                        save_red(self.store, r, "T3", owner, commit, fields)
                    self.assertEqual(self.store.read(), r)
                saved = save_red(self.store, r, "T3", "host-T3", test, self.RED)
                self.assertEqual(saved["state"]["workers"]["T3"]["red"]["commit"], test)

    def test_red_survives_restart_and_transfer(self):
        from anchor_parallel import resume, save_red, stop, transfer
        r, root = self.worker(True)
        test = self.commit(root, "test_T3", "test_T3", "Test")
        save_red(self.store, r, "T3", "host-T3", test, self.RED)
        expected = dict(commit=test, fields=self.RED)
        moved = transfer(self.store, self.restart(), "T3", "next", inactive=True)
        self.assertEqual(moved["state"]["workers"]["T3"]["red"], expected)
        stopped = stop(self.store, moved, "T3", inactive={"T3"})
        resumed = resume(self.store, self.restart(), stopped["binding"], {"T3": "fresh"}, "T3", verified=True)
        self.assertEqual(resumed["state"]["workers"]["T3"]["red"], expected)
        self.assertEqual(save_red(self.store, resumed, "T3", "fresh", test, self.RED), resumed)
        with self.assertRaises(ValueError):
            save_red(self.store, resumed, "T3", "fresh", test, dict(self.RED, Observed="2 failures"))
        self.assertEqual(self.restart(), resumed)

    def test_collection_requires_the_saved_red(self):
        from anchor_parallel import collect, save_red
        r, root = self.worker(True)
        base = r["state"]["workers"]["T3"]["checkout"]["base"]
        test = self.commit(root, "test_T3", "test_T3", "Test")
        self.commit(root, "T3.txt", "T3", "Implement")
        for kind in ("build", "tests-only"):
            with self.assertRaises(ValueError):
                collect(self.store, r, "T3", "host-T3", self.result(root, "T3", test, kind), approved=True)
            self.assertEqual(self.store.read(), r)
        git(root, "reset", "-q", "--hard", test)
        r = save_red(self.store, r, "T3", "host-T3", test, self.RED)
        git(root, "reset", "-q", "--hard", base)
        other = self.commit(root, "test_T3", "another test", "Test")
        self.commit(root, "T3.txt", "T3", "Implement")
        with self.assertRaises(ValueError):
            collect(self.store, r, "T3", "host-T3", self.result(root, "T3", other), approved=True)
        git(root, "reset", "-q", "--hard", test)
        self.commit(root, "T3.txt", "T3", "Implement")
        for kind in ("refactoring", "walkthrough", "recovered"):
            with self.assertRaises(ValueError):
                collect(self.store, r, "T3", "host-T3", self.result(root, "T3", test, kind), approved=True)
        self.assertEqual(self.store.read(), r)
        ready = collect(self.store, r, "T3", "host-T3", self.result(root, "T3", test), approved=True)
        self.assertEqual(ready["state"]["workers"]["T3"]["stage"], "ready")

    def test_progress_message_carries_red_and_proof_fields(self):
        import anchor_parallel as a
        r, root = self.worker(True)
        test = self.commit(root, "test_T3", "test_T3", "Test")
        r = a.save_red(self.store, r, "T3", "host-T3", test, self.RED)
        self.commit(root, "T3.txt", "T3", "Implement")
        r = a.collect(self.store, r, "T3", "host-T3", self.result(root, "T3", test), approved=True)
        r = a.confirm_launch(self.store, self.stage(r, "T8"), "T8", "host-T8")
        other = Path(r["state"]["workers"]["T8"]["checkout"]["code"])
        self.commit(other, "T8.txt", "T8", "Implement")
        r = a.collect(self.store, r, "T8", "host-T8",
                      self.result(other, "T8", None, "documentation", evidence=self.DOC), approved=True)
        c = self.candidate(r, ["T3", "T8"], "combined")
        a.advance(self.store, r, self.team, c, default="main", approved=True)
        self.save_landed(c)
        message = git(self.repo, "log", "-1", "--format=%B")
        tasks = json.loads(message.split("\n", 2)[2])["tasks"]
        self.assertEqual(tasks["T3"]["proof"]["evidence"], self.RED)
        self.assertEqual(tasks["T8"]["proof"]["evidence"], self.DOC)
        team_log = git(self.team, "log", "--format=%B")
        for private in ("Red ", "Criterion", "evidence", "001", "Approval"):
            self.assertNotIn(private, team_log)

    def test_automatic_approval_saves_red_without_a_question(self):
        from anchor_parallel import save_red, status
        for mode in ("auto", "manual"):
            with self.subTest(mode=mode):
                self.setUp()
                r, root = self.worker(True, mode=mode)
                test = self.commit(root, "test_T3", "test_T3", "Test")
                saved = save_red(self.store, r, "T3", "host-T3", test, self.RED)
                item = saved["state"]["workers"]["T3"]
                self.assertNotIn("question", {k for k, v in item.items() if v})
                self.assertEqual(item["stage"], "running")
                self.assertEqual(status(self.store), status(self.store))

    def test_standalone_worker_commits_keep_their_records(self):
        import anchor_parallel as a
        self.layout(False)
        r = self.reserve()
        for task in ("T3", "T8"):
            r = a.confirm_launch(self.store, self.stage(r, task), task, "host-" + task)
            root = Path(r["state"]["workers"][task]["checkout"]["code"])
            test = self.commit(root, "test_" + task, "test_" + task,
                               f"Test\n\nRed 001 {task}: Criterion: AC1 | Test: test_{task} | Command: run tests"
                               " | Revision: working tree | Expected: missing | Observed: 1 failure")
            self.commit(root, task + ".txt", task,
                        f"Implement\n\nGreen 001 {task}: Test: test_{task} | Command: run tests | Result: pass")
            r = a.collect(self.store, r, task, "host-" + task, self.result(root, task, test), approved=True)
        c = self.candidate(r, ["T3", "T8"], "combined")
        a.advance(self.store, r, self.team, c, default="main", approved=True)
        self.save_landed(c)
        log = git(self.team, "log", "--format=%B")
        for task in ("T3", "T8"):
            self.assertIn(f"Red 001 {task}: Criterion: AC1", log)
            self.assertIn(f"Green 001 {task}: Test: test_{task}", log)


class WindowTests(unittest.TestCase):
    """Read the session records that Claude Code writes, in the forms that it uses."""

    SESSION = "4ea72d58-9a13-47a3-b4f6-817ffc8e2529"
    MODES = ("default", "acceptEdits", "plan", "auto", "dontAsk", "bypassPermissions")

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.projects = Path(temporary.name) / "projects"
        self.path = self.projects / "-work-app" / (self.SESSION + ".jsonl")
        self.path.parent.mkdir(parents=True)

    def message(self, text, mode="acceptEdits", origin="human", **fields):
        entry = dict(type="user", isSidechain=False, sessionId=self.SESSION,
                     message=dict(role="user", content=text), **fields)
        if mode:
            entry["permissionMode"] = mode
        if origin:
            entry["origin"] = dict(kind=origin)
        return entry

    def answer(self, text, **fields):
        return dict(dict(type="assistant", isSidechain=False, sessionId=self.SESSION,
                         message=dict(role="assistant", content=[dict(type="text", text=text)])), **fields)

    def queued(self, text, origin="human"):
        """Text that arrives while the session is busy has its own entry type and no mode."""
        prompt = [dict(type="text", text=text)] if origin == "human" else text
        return dict(type="attachment", isSidechain=False, sessionId=self.SESSION,
                    attachment=dict(type="queued_command", commandMode="prompt",
                                    origin=dict(kind=origin), prompt=prompt))

    def tool_result(self, text):
        return self.message([dict(type="tool_result", content=text)], mode=None, origin=None)

    def write(self, *entries, path=None):
        lines = [entry if isinstance(entry, str) else json.dumps(entry, ensure_ascii=False) for entry in entries]
        (path or self.path).write_text("\n".join(lines) + "\n", encoding="utf-8")

    def mode(self, *mark):
        from anchor_parallel import window_mode
        before = self.files()
        result = window_mode(self.projects, self.SESSION, *mark)
        self.assertEqual(self.files(), before)
        return result

    def replies(self, mark="q-1"):
        from anchor_parallel import typed_replies
        before = self.files()
        result = typed_replies(self.projects, self.SESSION, mark)
        self.assertEqual(self.files(), before)
        return result

    def files(self):
        return {path: (path.read_bytes(), path.stat().st_mtime_ns)
                for path in self.projects.rglob("*") if path.is_file()}

    def test_window_mode_of_marked_message(self):
        for mode, other in zip(self.MODES, self.MODES[1:] + self.MODES[:1]):
            for origin in ("peer", "human"):
                with self.subTest(mode=mode, origin=origin):
                    self.write(self.message("Start", other, None),
                               self.message("Status question, mark q-1", mode, origin),
                               self.answer("OK q-1"),
                               self.message("Another message", other))
                    self.assertEqual(self.mode("q-1"), mode)

    def test_window_mode_of_repeated_mark(self):
        self.write(self.message("Question q-1", "auto", "peer"), self.message("Question q-1", "default", "peer"))
        self.assertEqual(self.mode("q-1"), "default")

    def test_window_mode_unknown(self):
        good = self.message("Question q-1", "acceptEdits", "peer")
        cases = {
            "no message with the mark": [self.message("Question q-2", "auto", "peer")],
            "mark only in an answer": [self.message("Start"), self.answer("OK q-1")],
            "mark only in a tool result": [self.message("Start"), self.tool_result("q-1")],
            "mark only in a side conversation": [dict(good, isSidechain=True)],
            "no mode": [self.message("Question q-1", None, "peer")],
            "unknown mode name": [self.message("Question q-1", "newMode", "peer")],
            "mode of another type": [dict(good, permissionMode=["auto"])],
            "arrived while busy": [self.message("Start"), self.queued("Question q-1", "peer")],
            "unreadable line": [good, '{"type": "user", "mess'],
            "line that is not an object": [good, "[1]"],
        }
        for name, entries in cases.items():
            with self.subTest(name):
                self.write(*entries)
                self.assertEqual(self.mode("q-1"), "unknown")
        self.write(good)
        self.assertEqual(self.mode("q-1"), "acceptEdits")
        second = self.projects / "-other" / self.path.name
        second.parent.mkdir()
        self.write(good, path=second)
        self.assertEqual(self.mode("q-1"), "unknown")
        second.unlink()
        self.path.unlink()
        self.assertEqual(self.mode("q-1"), "unknown")

    def test_window_mode_refuses_other_session_names(self):
        from anchor_parallel import typed_replies, window_mode
        self.write(self.message("Question q-1", "acceptEdits", "peer"), self.answer("q-1"), self.message("Yes"))
        for session in ("*", "", "../" + self.SESSION, self.SESSION[:-1] + "?", None):
            with self.subTest(session=session):
                self.assertEqual(window_mode(self.projects, session, "q-1"), "unknown")
                self.assertEqual(typed_replies(self.projects, session, "q-1"), [])

    def test_newest_window_mode(self):
        command = "<command-message>anchor</command-message>\n<command-name>/anchor</command-name>"
        self.write(self.message("First", "auto"), self.answer("Done"),
                   self.message("Second", "acceptEdits"), self.tool_result("Result"),
                   self.message(command, None), self.answer("Working"))
        self.assertEqual(self.mode(), "acceptEdits")
        self.write(self.message("First", "acceptEdits"), self.message("Second", "newMode"))
        self.assertEqual(self.mode(), "unknown")
        self.write(self.message(command, None))
        self.assertEqual(self.mode(), "unknown")

    def test_typed_replies_after_mark(self):
        self.write(self.message("Typed before"), self.answer("Is the test correct? q-1"),
                   self.message("Yes, I approve", "acceptEdits"),
                   self.message([dict(type="image", source={}), dict(type="text", text="See this")], "default"),
                   self.answer("I commit the test"), self.queued("And rename it"))
        self.assertEqual(self.replies(), [("Yes, I approve", "acceptEdits"), ("See this", "default"),
                                          ("And rename it", "unknown")])

    def test_typed_replies_use_the_last_question(self):
        self.write(self.answer("First version q-1"), self.message("No, change it"),
                   self.answer("Second version q-1"), self.message("Approved"))
        self.assertEqual(self.replies(), [("Approved", "acceptEdits")])

    def test_typed_replies_keep_a_line_separator(self):
        self.write(self.answer("Correct? q-1"), self.message("Yes\u2028I approve"))
        self.assertEqual(self.replies(), [("Yes\u2028I approve", "acceptEdits")])

    def test_reply_not_confirmed(self):
        question = self.answer("Is the test correct? q-1")
        cases = {
            "typed before the question": [self.message("Approved"), question],
            "sent by another session": [question, self.message("Approved", origin="peer")],
            "sent by another session while busy": [question, self.queued("Approved", "peer")],
            "sent by a task": [question, self.message("Approved", origin="task-notification")],
            "no origin": [question, self.message("Approved", origin=None)],
            "tool result": [question, self.tool_result("Approved")],
            "side conversation": [question, self.message("Approved") | dict(isSidechain=True)],
            "no question with the mark": [self.answer("Correct? q-2"), self.message("Approved")],
            "mark only in a typed message": [self.message("What is q-1?"), self.message("Approved")],
            "question in a side conversation": [dict(question, isSidechain=True), self.message("Approved")],
            "unreadable line": [question, self.message("Approved"), "{"],
            "message in another format": [question, dict(self.message("Approved"), message="Approved")],
        }
        for name, entries in cases.items():
            with self.subTest(name):
                self.write(*entries)
                self.assertEqual(self.replies(), [])
        self.write(question, self.message("Approved"))
        self.assertEqual(self.replies(), [("Approved", "acceptEdits")])
        self.path.unlink()
        self.assertEqual(self.replies(), [])


    def test_typed_text_without_panel_parts(self):
        from anchor_parallel import confirmed_mode
        def part(text):
            return dict(type="text", text=text)
        question, image = self.answer("Start these tasks? q-1"), dict(type="image", source={})
        extras = {
            "open file": "<ide_opened_file>The user opened the file /work/ok.md in the IDE.</ide_opened_file>",
            "selection": "<ide_selection>The user selected the lines 1 to 2:\nok\n</ide_selection>",
            "selection with an end tag": "<ide_selection>a </ide_selection> ok\n</ide_selection>",
            "selection with the mark": "<ide_selection>q-1 ok</ide_selection>",
            "list of problems": "<ide_diagnostics>[]</ide_diagnostics>",
        }
        for name, extra in extras.items():
            for typed in ("ok", "no", "ok, but only T2", "Approve the T2 test, commit it"):
                for parts in ([part(extra), part(typed)], [part(typed), part(extra)],
                              [part(extra), image, part(typed)]):
                    with self.subTest(name, typed=typed, first=parts[0]["type"]):
                        self.write(question, self.message(parts))
                        self.assertEqual(self.replies(), [(typed, "acceptEdits")])
                        busy = self.queued("")
                        busy["attachment"]["prompt"] = parts
                        self.write(question, busy)
                        self.assertEqual(self.replies(), [(typed, "unknown")])
                with self.subTest(name, typed=typed, reader="confirmed_mode"):
                    self.write(question, self.message([part(extra), part(typed)], "default"))
                    if typed == "ok":
                        self.assertEqual(confirmed_mode(self.replies()), "default")
                    else:
                        with self.assertRaisesRegex(ValueError, "Nothing started"):
                            confirmed_mode(self.replies())
            with self.subTest(name, typed="nothing"):
                self.write(question, self.message([part(extra)]))
                self.assertEqual(self.replies(), [("", "acceptEdits")])
        # The mode of a status question is not the mode of a message that only selects its mark.
        with self.subTest("mode of a mark in a selection"):
            self.write(self.message("Which mode? q-1", "default", origin="peer"),
                       self.message([part(extras["selection with the mark"]), part("See this")], "acceptEdits"))
            self.assertEqual(self.mode("q-1"), "default")
        # Text that the user typed around a tag stays.
        self.write(question, self.message([part("ok <ide_selection>a</ide_selection>")]))
        self.assertEqual(self.replies(), [("ok <ide_selection>a</ide_selection>", "acceptEdits")])


def rules_for_the_copy(rules, rule, project):
    """Leave out what protects the original folder. test_original_folder_stays_protected checks that part."""
    folder = re.sub(r"[\\[\]]", r"\\\g<0>", str(project))
    if re.match(r"\w+\((//|~/)", rule):
        rest = [item for item in rules if item != rule]
    else:
        rest = [item for item in rules if f"(/{folder}/" not in item]
    return rest or [rule]


class WindowFileTests(BatchFixture):
    """Write the workspace file and path rules of one worker, and remove only unchanged files."""

    LOCAL = ".claude/settings.local.json"
    companion = False

    def setUp(self):
        from unittest.mock import patch
        from anchor_parallel import Recovery, prepare_checkout
        super().setUp()
        home = patch.dict("os.environ", HOME=str(self.root))
        home.start()
        self.addCleanup(home.stop)
        self.team = self.repo
        if self.companion:
            self.team = self.root / "team"
            git(self.root, "init", "-q", "-b", "feat/sample", str(self.team))
            (self.team / "app.txt").write_text("code")
            git(self.team, "add", ".")
            git(self.team, "-c", "user.name=Test", "-c", "user.email=test@example.invalid", "commit", "-qm", "Code")
            (self.repo / "docs").mkdir()
            (self.repo / "docs/adopted-repo.md").write_text("- Code repo: ../team\n")
        (self.repo / ".claude").mkdir()
        (self.repo / ".claude/settings.json").write_text("{}")
        (self.repo / ".gitignore").write_text(self.LOCAL + "\n")
        git(self.repo, "add", ".")
        git(self.repo, "commit", "-qm", "Settings")
        self.binding.update(project_commit=git(self.repo, "rev-parse", "HEAD"),
                            code_commit=git(self.team, "rev-parse", "HEAD"))
        self.store = Recovery(self.home, self.repo, self.team)
        self.record = self.reserve()
        self.batch = self.root / "work files"
        self.batch.mkdir()
        self.folder = self.batch / "t3-filter-rows"
        self.info = prepare_checkout(self.store, self.record, "T3", self.repo, self.team, self.folder)
        self.worker, self.code = Path(self.info["project"]), Path(self.info["code"])

    def rules(self, shared=None, local=None):
        """Save the rules of the original project. The worker has the shared file from Git."""
        (self.repo / ".claude/settings.json").write_text(json.dumps(dict(permissions=shared or {})))
        (self.repo / self.LOCAL).write_text(json.dumps(dict(permissions=local or {})))

    def write(self, name="filter-rows", feature="specs/001-export"):
        from anchor_parallel import write_window_files
        return write_window_files(self.store, self.info, self.folder, "T3", name, feature)

    def remove(self, live=False):
        from anchor_parallel import remove_window_files
        return remove_window_files(self.info, self.folder, live=live)

    def retire(self):
        """Use the existing removal with the values that complete supplies."""
        from anchor_parallel import _retire_checkout
        pairs = [(self.team, self.code, self.info["base"], self.info["branch"], 1)]
        if self.team != self.repo:
            pairs.append((self.repo, self.worker, self.info["project_commit"], "", 0))
        return [_retire_checkout(root, path, tip, branch, registration=(
                    self.record["roots"][index], self.info["registrations"][str(path)]))
                for root, path, tip, branch, index in pairs]

    def files(self):
        return {path: path.read_bytes() for path in self.root.rglob("*")
                if path.is_file() and ".git" not in path.relative_to(self.root).parts}

    def test_workspace_file_layouts(self):
        from anchor_parallel import stage_launch
        self.rules()
        result = self.write()
        workspace = Path(result["workspace"])
        self.assertEqual(workspace, self.folder / "t3-filter-rows.code-workspace")
        self.assertEqual(result["title"], "export / t3 filter-rows")
        saved = json.loads(workspace.read_text())
        self.assertEqual(saved["settings"], {"window.title": "export / t3 filter-rows"})
        self.assertEqual([(self.folder / item["path"]).resolve() for item in saved["folders"]],
                         [self.worker, self.code] if self.companion else [self.code])
        self.assertFalse(any(Path(item["path"]).is_absolute() for item in saved["folders"]))
        for root in {self.worker, self.code}:
            self.assertEqual(git(root, "status", "--porcelain"), "")
        staged = stage_launch(self.store, self.record, "T3", self.info, True)
        self.assertEqual(staged["state"]["pending"]["task"], "T3")

    def test_worker_path_rules(self):
        alias = self.root / "alias"
        alias.symlink_to(self.root, target_is_directory=True)
        root, name = self.team, self.team.name
        ask = [f"Edit(/{root}/tests/**)", f"Edit(~/{name}/spec/*.py)", f"Edit(/{alias}/{name}/checks/**)",
               f"Edit(/{self.repo}/docs/**)"]
        deny = [f"Read(/{root}/secrets/**)", f"Read(/{root})"]
        other = ["Edit(tests/**)", "Edit(/scripts/run-checks.sh)", "Bash(git push *)",
                 f"Edit(/{root}-old/tests/**)", f"Read(/{self.root}/**/.env)", f"Read(/{self.root}/*-other/x)"]
        self.rules(shared=dict(ask=ask + other, deny=deny, allow=[f"Edit(/{root}/free/**)"]),
                   local=dict(ask=["Edit(local/**)", ask[0]], deny=[f"Edit(/{root}-old/x)", f"Read(/{root}/keys/**)"],
                              allow=["Bash(rm *)", f"Edit(/{root}/**)"]))
        # The worker has the committed shared file. One rule is not committed yet.
        shared = json.loads((self.repo / ".claude/settings.json").read_text())
        shared["permissions"]["ask"].remove("Edit(/scripts/run-checks.sh)")
        (self.worker / ".claude/settings.json").write_text(json.dumps(shared))
        self.write()
        saved = json.loads((self.worker / self.LOCAL).read_text())
        self.assertEqual(saved, dict(permissions=dict(
            ask=[f"Edit(/{self.code}/tests/**)", f"Edit(/{self.code}/spec/*.py)", f"Edit(/{self.code}/checks/**)",
                 f"Edit(/{self.worker}/docs/**)", f"Edit(/{self.repo}/**/tests/**)", "Edit(/scripts/run-checks.sh)",
                 f"Edit(/{self.repo}/scripts/run-checks.sh)", "Edit(local/**)", f"Edit(/{self.repo}/**/local/**)", ask[0]],
            deny=[f"Read(/{self.code}/secrets/**)", f"Read(/{self.code})",
                  f"Edit(/{root}-old/x)", f"Read(/{root}/keys/**)", f"Read(/{self.code}/keys/**)"])))

    def test_rules_that_cannot_be_converted(self):
        root = self.team
        for rule in (f"Edit({root}/tests/**)", f"Bash(git -C {root} push*)", f"Edit(/{root}*/tests/**)",
                     f"Edit(/{self.root}/*/tests/**)", f"Edit(/{self.root}/{root.name[:2]}*/tests/**)",
                     f"Read(!/{root}/.env.example)"):
            for source in ("shared", "local"):
                for kind in ("ask", "deny"):
                    with self.subTest(rule=rule, source=source, kind=kind):
                        self.rules(**{source: {kind: ["Edit(tests/**)", rule]}})
                        before = self.files()
                        with self.assertRaises(ValueError) as error:
                            self.write()
                        self.assertIn(rule, str(error.exception))
                        self.assertEqual(self.files(), before)
        self.rules()
        self.write()

    def pairs(self):
        return {self.repo: self.worker, self.team: self.code}.items()

    def spellings(self, root):
        """Name one folder in each form that the disk accepts. Linux has no second letter case."""
        def other_case(path):
            return path.with_name(path.name.swapcase())
        alias, link = self.root / "alias", self.root / ("link to " + root.name)
        for path, target in ((alias, self.root), (link, root)):
            if not path.is_symlink():
                path.symlink_to(target, target_is_directory=True)
        forms = {"exact": root, "link": link, "link to the parent": alias / root.name,
                 "other case": other_case(root), "parent in other case": other_case(self.root) / root.name,
                 "link in other case": other_case(link),
                 "second system path": Path("/System/Volumes/Data" + str(root))}
        return {name: path for name, path in forms.items() if path.exists() and path.samefile(root)}

    def saved_rule(self, rule):
        """Put one rule into both settings files. Return what the worker gets for each, or the refusal."""
        self.rules(shared=dict(ask=[rule]), local=dict(deny=[rule]))
        before = self.files()
        try:
            self.write()
        except ValueError as error:
            self.assertIn(rule, str(error))
            self.assertEqual(self.files(), before)
            return "refused"
        saved = json.loads((self.worker / self.LOCAL).read_text())["permissions"]
        for path in self.files().keys() - before.keys():
            path.unlink()
        return [item for kind in ("ask", "deny") for item in rules_for_the_copy(saved[kind], rule, self.repo)]

    def window_rules(self, **files):
        """Return each rule that holds in the worker's window. Git gives the worker the shared file."""
        self.rules(**files)
        shared = self.worker / ".claude/settings.json"
        before = shared.read_text()
        shared.write_text((self.repo / ".claude/settings.json").read_text())
        old = self.files().keys()
        self.write()
        found = [rule for path in (shared, self.worker / self.LOCAL)
                 for kind in ("ask", "deny") for rule in json.loads(path.read_text())["permissions"].get(kind, [])]
        for path in self.files().keys() - old:
            path.unlink()
        shared.write_text(before)
        return found

    def test_original_folder_stays_protected(self):
        """A file that Git ignores, such as .env, is only in the original folder. The worker must not read it."""
        # A rule for one name covers each folder below the project. A rule with a longer path starts at the project.
        forms = {".env": "**/.env", "./.env": "**/.env", "*.pem": "**/*.pem", "secrets/**": "**/secrets/**",
                 "secrets/": "**/secrets/", "./secrets/**": "**/secrets/**", "**/.env": "**/.env",
                 "config/*.yml": "config/*.yml", "sub/keys/**": "sub/keys/**", "/ideas/**": "ideas/**", "/.env": ".env",
                 "/sub/*.pem": "sub/*.pem"}
        for kind, tool in (("ask", "Edit"), ("deny", "Read")):
            for source in ("shared", "local"):
                for form, path in forms.items():
                    rule, full = f"{tool}({form})", f"{tool}(/{self.repo}/{path})"
                    with self.subTest(rule=rule, source=source):
                        found = self.window_rules(**{source: {kind: [rule]}})
                        self.assertEqual(sorted(found), sorted([rule, full]))
                for root, copy in self.pairs():
                    home = f"~/{root.relative_to(self.root)}/.env"
                    for rule in (f"{tool}(/{root}/.env)", f"{tool}({home})"):
                        with self.subTest(rule=rule, source=source):
                            found = self.window_rules(**{source: {kind: [rule]}})
                            self.assertEqual(sorted(found), sorted([rule, f"{tool}(/{copy}/.env)"]))
                for rule in (f"{tool}(!.env.example)", "Bash(git push *)", "WebFetch(domain:example.com)",
                             f"{tool}(~/.ssh/**)", f"{tool}(//etc/hosts)"):
                    with self.subTest(unchanged=rule, source=source):
                        self.assertEqual(self.window_rules(**{source: {kind: [rule]}}), [rule])

    def test_worker_rules_by_folder_identity(self):
        for root, copy in self.pairs():
            (root / "tests").mkdir()
            deep = self.root / ("tests of " + root.name)
            deep.symlink_to(root / "tests", target_is_directory=True)
            (root / "shared").symlink_to(self.root, target_is_directory=True)
            cases = {f"Edit(/{deep}/**)": f"Edit(/{copy}/tests/**)",
                     f"Edit(/{root}/shared/x/**)": f"Edit(/{copy}/shared/x/**)"}
            for path in (*self.spellings(root).values(), f"{root}/../{root.name}"):
                for end in ("", "/tests/**", "/**/.env", "/not/there/*.py"):
                    cases[f"Edit(/{path}{end})"] = f"Edit(/{copy}{end})"
            for path in self.spellings(root).values():
                if path.parent == self.root:
                    cases[f"Read(~/{path.name}/keys/**)"] = f"Read(/{copy}/keys/**)"
            for rule, moved in cases.items():
                with self.subTest(rule=rule):
                    self.assertEqual(self.saved_rule(rule), [moved, moved])

    def test_rules_that_miss_the_worker(self):
        from anchor_parallel import _worker_rule
        for root, copy in self.pairs():
            rules = [f"Edit(/{self.root.parent}/**/{self.root.name}/{root.name}/tests/**)",
                     f"Edit(/{self.root.parent}/*/{root.name}/tests/**)"]
            for path in self.spellings(root).values():
                rules += [f"Bash(git -C {path} push *)", f'Bash(git -C "{path}" push)', f"Bash(rm {path}/build/*)",
                          "Bash(git -C {} push)".format(str(path).replace(" ", "\\ ")),
                          f"Bash(git --git-dir={path}/.git *)", f"Bash(cd {path}&&git push)",
                          f"Edit({path}/tests/**)", f"Read(!/{path}/.env.example)"]
                if path.parent == self.root:
                    rules += [f"Bash(git -C {home}/{path.name} push *)" for home in ("~", "$HOME", "${HOME}")]
                if path.name.casefold() == root.name.casefold():
                    start = path.parent / path.name[:3]
                    rules += [f"Edit(/{path}*/tests/**)", f"Edit(/{start}*/tests/**)",
                              f"Edit(/{path.parent}/*/tests/**)",
                              f"Bash(git -C {path}* push)", f"Bash(git -C {start}* push)"]
            for rule in rules:
                with self.subTest(rule=rule):
                    self.assertEqual(self.saved_rule(rule), "refused")
            # The code repository can have another parent folder than the project and its workers.
            for rule in (f"Read(/{self.root})", f"Read(/{self.root}/**/.env)", f"Bash(ls {self.root}/*)"):
                with self.subTest(rule=rule, worker="elsewhere"), self.assertRaisesRegex(ValueError, re.escape(rule)):
                    _worker_rule(rule, [(root, Path("/elsewhere") / root.name)])
            # The worker's folder can have the same name. Then the pattern still covers it.
            rule = f"Read(/{self.root}/**/{root.name}/keys/**)"
            self.assertEqual(self.saved_rule(rule), [rule, rule] if copy.name == root.name else "refused")

    def test_rules_for_other_files_stay(self):
        for root, _ in self.pairs():
            self.spellings(root)
            similar = str(root) + "-old"
            for rule in ("Edit(tests/**)", "Edit(/scripts/run-checks.sh)", "Bash(git push *)",
                         "WebFetch(domain:example.com)", f"Edit(/{similar}/tests/**)",
                         f"Edit(/{root.parent}/{root.name.swapcase()}-old/x)", f"Bash(ls {similar} *)",
                         f"Read(/{self.root}/**/.env)", f"Read(/{self.root})", f"Read(/{self.root}/alias/**/.env)",
                         f"Read(/{self.root.parent}/{self.root.name.swapcase()}/**/.env)",
                         f"Read(/{self.root}/*-other/x)",
                         "Read(~/.ssh/**)", f"Bash(ls {self.root}/*)", f"Bash(cat {self.root}/*/.env)",
                         f"Bash(git -C ../{root.name} push *)", "Read(//**/.env)", "Bash(cat /etc/hosts)"):
                with self.subTest(rule=rule):
                    self.assertEqual(self.saved_rule(rule), [rule, rule])

    def test_unclear_path_rules_stop_the_start(self):
        from anchor_parallel import unclear_rules
        for root, copy in self.pairs():
            self.spellings(root)
            first, rest = root.name[0], root.name[1:]
            link = str(self.root / ("link to " + root.name)).replace(" ", "\\ ")
            for rule in (f"Edit(/{self.root}/\\{root.name}/tests/**)", f"Read(~/\\{root.name}/keys/**)",
                         f"Edit(/{link}/tests/**)", f"Edit(/{root}/my\\ notes/**)",
                         f"Edit(/{self.root}/other/my\\ notes/**)", f"Edit(/{self.root}/[{first}]{rest}/tests/**)",
                         f"Edit(/{self.root}/[^#]{rest}/tests/**)", f"Edit(/{self.root}/[!#]{rest}/tests/**)",
                         f"Edit(/{self.root}/[[:alpha:]]{rest}/tests/**)", f"Read(/{self.root}/**/[.]env)"):
                with self.subTest(rule=rule):
                    self.assertEqual(self.saved_rule(rule), "refused")
                    # The same check stops the start before the user confirms it, and says how to correct the rule.
                    with self.assertRaisesRegex(ValueError, "plain full path.*" + re.escape(rule)):
                        unclear_rules(self.repo, self.team)
            # A class below a root, or in another folder, does not decide which folder a rule names.
            for rule, saved in ((f"Edit(/{root}/tests/[a-z]*.py)", f"Edit(/{copy}/tests/[a-z]*.py)"),
                                (f"Edit(/{self.root}/other/[a-z]*/x)",) * 2):
                with self.subTest(rule=rule):
                    self.assertEqual(self.saved_rule(rule), [saved, saved])
                    self.assertEqual(unclear_rules(self.repo, self.team), [])

    def test_unclear_rules_are_listed(self):
        from anchor_parallel import unclear_rules
        for root, _ in self.pairs():
            name, parent = root.name, self.root
            commands = (f'git -C "$HOME"/{name} push *', f"git -C '{parent}'/{name} push *",
                        f'git -C "${{HOME}}"/{name} push', f"git -C ~user/{name} push", f"make -C{root} deploy",
                        f"git -C */{parent.name}/{name} push*", f"git -C *{name} push*",
                        f'git -C {parent}/{name[:2]}""{name[2:]} push', f"git -C {parent}/{name[0]}\\{name[1:]} push",
                        f"git -C $PWD/../{name} push", "git -C $PROJECT push",
                        "git -C $(git rev-parse --show-toplevel) push", f"git -C ../{name} push *",
                        f"cd .. && cd {name} && git push", f"git clone file://{root} *",
                        f"git -C *{name.swapcase()} push*", f"~/{name}/run.sh *", f"/{root}/run.sh *",
                        f"{root}/run.sh *", "gh api */merges*")
            rules = [f"Bash({command})" for command in commands]
            rules += [f"PowerShell(cd {root})", f"mcp__fs__write({root}/tests/*)", f"mcp__fs__write(~/{name}/tests/*)",
                      f"Edit(~user/{name}/tests/**)", f"Edit($HOME/{name}/tests/**)", f"Edit(../{name}/tests/**)",
                      f"Edit(**/{name}/tests/**)", f"Edit( /{root}/tests/**)", "Edit(../*/tests/**)", "Read(~)",
                      "Edit(my\\ notes/**)"]
            for rule in rules:
                with self.subTest(rule=rule):
                    saved = self.saved_rule(rule)
                    if saved == "refused":
                        with self.assertRaisesRegex(ValueError, "without the project folder.*" + re.escape(rule)):
                            unclear_rules(self.repo, self.team)
                    else:
                        self.assertEqual(saved, [rule, rule])
                        self.assertEqual(unclear_rules(self.repo, self.team), [rule])
            clear = ["Edit(tests/**)", "Edit(/scripts/run-checks.sh)", "Read(**/.env)", "Read(!.env.example)", "Bash",
                     "Bash(git push *)", "Bash(git *--no-verify*)", "WebFetch(domain:example.com)", "Read(~/.ssh/**)",
                     f"Edit(/{root}/tests/**)", f"Read(/{parent}/**/.env)"]
            with self.subTest("no unclear rule"):
                self.rules(shared=dict(ask=clear), local=dict(deny=clear))
                self.assertEqual(unclear_rules(self.repo, self.team), [])
        # Each rule appears once, in the order of the files. A rule that allows something needs no attention.
        self.rules(shared=dict(ask=["Edit(tests/**)", "Bash(rm ~/x)"], deny=["Bash(cat /etc/hosts)"],
                               allow=["Bash(ls /tmp)"]),
                   local=dict(ask=["Bash(cat /etc/hosts)", "Bash(echo $X)"], allow=["Bash(ls ~)"]))
        before = self.files(), sorted(self.root.iterdir())
        self.assertEqual(unclear_rules(self.repo, self.team),
                         ["Bash(rm ~/x)", "Bash(cat /etc/hosts)", "Bash(echo $X)"])
        self.assertEqual((self.files(), sorted(self.root.iterdir())), before)
        (self.repo / self.LOCAL).write_text("{")
        with self.assertRaisesRegex(ValueError, "settings.local.json"):
            unclear_rules(self.repo, self.team)

    def test_rules_behind_an_outside_link_stay(self):
        """Claude Code also protects the real folder behind a link. A worker's copy can lack that link."""
        import os
        from anchor_parallel import unclear_rules
        outside = self.root / "vault"
        (outside / "deep").mkdir(parents=True)
        (outside / "keys.txt").write_text("")
        for root, copy in self.pairs():
            for place in (root, copy):
                (place / "sub").mkdir()
                # Git can track these links. The relative one leads to another place from the copy.
                (place / "relative").symlink_to(os.path.relpath(outside, root))
                (place / "full path").symlink_to(outside)
                (place / "inner").symlink_to("sub")
            for name, target in (("ignored", outside), ("sub/ignored", outside), ("one.txt", outside / "keys.txt"),
                                 ("chain", "ignored"), ("missing", self.root / "later")):
                (root / name).symlink_to(target)
            if self.team != self.repo:
                (root / "other").symlink_to(self.team if root == self.repo else self.repo)
            ends = ["ignored/**", "ignored", "ignored/deep/**", "ignored/keys.txt", "ignored/*/b.txt", "relative/**",
                    "full path/**", "sub/ignored/**", "sub/../ignored/**", "one.txt", "chain/**", "missing/**"]
            if (root / "IGNORED").exists():
                ends.append("IGNORED/**")

            def forms(end):
                """Give the rule for this path and what each settings file of the worker must have."""
                moved = f"{copy}/{os.path.normpath(end)}"
                yield f"Read(/{root}/{end})", f"Read(/{moved})"
                yield f"Edit(~/{root.relative_to(self.root)}/{end})", f"Edit(/{moved})"
                if root == self.repo:
                    yield (f"Read(/{end})",) * 2

            for end in ends:
                for rule, saved in forms(end):
                    with self.subTest(rule=rule):
                        self.assertEqual(self.saved_rule(rule), [saved, saved])
                    for files in (dict(shared=dict(ask=[rule])), dict(shared=dict(deny=[rule])),
                                  dict(local=dict(ask=[rule])), dict(local=dict(deny=[rule]))):
                        with self.subTest(rule=rule, files=files):
                            # The full path of the original link leads to the outside folder from each window.
                            full = f"Read(/{self.repo}/{end})" if rule.startswith("Read(/") and "(//" not in rule else rule
                            self.assertIn(full, self.window_rules(**files))
                            self.assertEqual(unclear_rules(self.repo, self.team), [rule] if ".." in end and full != rule else [])
            for end in ("sub/**", "inner/**", "new/**", "*/ignored/**", *(["other/**"] if self.team != self.repo else [])):
                for rule in (*(rule for rule, _ in forms(end)), f"Read({end})", "Read(ignored/**)", f"Read(/{outside}/**)"):
                    with self.subTest(clear=rule):
                        self.rules(shared=dict(ask=[rule]), local=dict(deny=[rule]))
                        self.assertEqual(unclear_rules(self.repo, self.team), [])

    def test_unclear_settings_and_names(self):
        self.rules()
        before = self.files()
        for name, feature in (("../rows", "specs/001-export"), ("", "specs/001-export"),
                              ("filter-rows", "001-export")):
            with self.subTest(name=name, feature=feature), self.assertRaises(ValueError):
                self.write(name, feature)
        self.assertEqual(self.files(), before)
        for text in ("{", "[]", '{"permissions": []}', '{"permissions": {"ask": "Edit(x)"}}',
                     '{"permissions": {"deny": [1]}}'):
            for source in (".claude/settings.json", self.LOCAL):
                with self.subTest(text=text, source=source):
                    self.rules()
                    (self.repo / source).write_text(text)
                    before = self.files()
                    with self.assertRaisesRegex(ValueError, re.escape(Path(source).name)):
                        self.write()
                    self.assertEqual(self.files(), before)
        self.rules()
        (self.repo / self.LOCAL).unlink()
        self.write()

    def test_existing_or_tracked_settings_file(self):
        self.rules()
        existing = self.worker / self.LOCAL
        existing.write_text("keep")
        before = self.files()
        with self.assertRaisesRegex(ValueError, "settings.local.json"):
            self.write()
        self.assertEqual(self.files(), before)
        existing.unlink()
        ignore = self.worker / ".gitignore"
        text = ignore.read_text()
        ignore.write_text("\n")
        before = self.files()
        with self.assertRaisesRegex(ValueError, "ignore"):
            self.write()
        self.assertEqual(self.files(), before)
        ignore.write_text(text)
        self.write()

    def test_failed_write_leaves_no_window_file(self):
        from unittest.mock import patch
        self.rules()
        before = self.files()
        original = Path.write_text
        def fail(path, *args, **options):
            if path.suffix == ".code-workspace":
                raise OSError("disk full")
            return original(path, *args, **options)
        with patch.object(Path, "write_text", fail), self.assertRaises(OSError):
            self.write()
        self.assertEqual(self.files(), before)
        self.write()

    def test_remove_window_files(self):
        self.rules(local=dict(ask=["Edit(local/**)"]))
        self.write()
        self.assertTrue(self.remove())
        self.assertFalse((self.worker / self.LOCAL).exists())
        self.assertTrue((self.folder / "t3-filter-rows.code-workspace").exists())
        self.assertTrue(self.remove())
        other = self.batch / "t8-other"
        other.mkdir()
        self.assertEqual(set(self.retire()), {True})
        self.assertTrue(self.remove())
        self.assertFalse(self.folder.exists())
        self.assertTrue(other.exists())
        self.assertTrue(self.remove())

    def test_remove_the_batch_folder_with_its_last_task(self):
        self.rules()
        self.write()
        self.remove()
        self.retire()
        self.assertTrue(self.remove())
        self.assertFalse(self.batch.exists())
        self.assertTrue(self.repo.exists() and self.team.exists())

    def test_keep_changed_window_files(self):
        self.rules()
        self.write()
        workspace = self.folder / "t3-filter-rows.code-workspace"
        settings = self.worker / self.LOCAL
        def refused(live=False):
            before = self.files()
            self.assertFalse(self.remove(live))
            self.assertEqual(self.files(), before)
        for live in (True, None, "unknown"):
            with self.subTest(live=live):
                refused(live)
        for path in (settings, workspace):
            with self.subTest(changed=path.name):
                text = path.read_text()
                path.write_text(text + " ")
                refused()
                path.write_text(text)
        for root in {self.worker, self.code}:
            for name in ("new.txt", "cache.tmp"):
                with self.subTest(root=root.name, extra=name):
                    exclude = Path(git(root, "rev-parse", "--path-format=absolute", "--git-common-dir")) / "info/exclude"
                    exclude.write_text("*.tmp\n")
                    (root / name).write_text("keep")
                    refused()
                    (root / name).unlink()
        # The settings file alone stops the existing removal of its worktree.
        self.assertFalse(self.retire()[-1])
        self.assertTrue(self.worker.is_dir())

    def test_keep_changed_workspace_file_after_the_worktrees(self):
        self.rules()
        self.write()
        workspace = self.folder / "t3-filter-rows.code-workspace"
        self.assertTrue(self.remove())
        self.retire()
        text = workspace.read_text()
        workspace.write_text(text + " ")
        self.assertFalse(self.remove())
        self.assertEqual(workspace.read_text(), text + " ")
        workspace.write_text(text)
        (self.folder / "note.txt").write_text("keep")
        self.assertFalse(self.remove())
        self.assertEqual((self.folder / "note.txt").read_text(), "keep")
        self.assertTrue(self.batch.is_dir())


class PairedWindowFileTests(WindowFileTests):
    companion = True


class PathRuleTests(unittest.TestCase):
    """Give a worker the path rules of projects in different places and with unusual folder names."""

    LOCAL = ".claude/settings.local.json"
    FILES = ("tests/a.py", "tests/deep/b.py", ".env", "docs/x.md")

    def setUp(self):
        from unittest.mock import patch
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        home = patch.dict("os.environ", HOME=str(self.root))
        home.start()
        self.addCleanup(home.stop)

    def place(self, project, team):
        """Create the project, the code repository and the folders of one worker."""
        from types import SimpleNamespace
        from pr_candidate import snapshot_roots
        project, team = self.root / project, self.root / team
        for root in (project, team):
            (root / ".claude").mkdir(parents=True, exist_ok=True)
        folder = project.parent / (project.name + "-windows") / "t3-rows"
        worker, code = snapshot_roots((project, team), folder)
        for root in (worker, code):
            root.mkdir(parents=True, exist_ok=True)
        git(self.root, "init", "-q", str(worker))
        (worker / ".gitignore").write_text(self.LOCAL + "\n")
        return SimpleNamespace(project=project, team=team, worker=worker, code=code, folder=folder)

    def saved(self, place, rule):
        """Return the rules that the worker gets for one rule, or None if the start stops."""
        from anchor_parallel import write_window_files
        (place.project / self.LOCAL).write_text(json.dumps(dict(permissions=dict(ask=[rule]))))
        try:
            write_window_files(place, dict(project=str(place.worker), code=str(place.code)), place.folder,
                               "T3", "rows", "specs/001-export")
            saved = json.loads((place.worker / self.LOCAL).read_text())["permissions"]["ask"]
            return rules_for_the_copy(saved, rule, place.project)
        except ValueError as error:
            self.assertIn(rule, str(error))
            return None
        finally:
            for path in (place.worker / self.LOCAL, *place.folder.glob("*.*")):
                path.unlink(missing_ok=True)

    def test_path_rules_of_unusual_folders(self):
        import unicodedata
        names = "my app", "app [2]", unicodedata.normalize("NFD", "\u00c9quipe")
        for i, name in enumerate(names):
            for kind, project, team in (("standalone", f"work/{name}", f"work/{name}"),
                                        ("companion", f"work/{name}-claude", f"work/{name}"),
                                        ("code elsewhere", f"work/{name}-claude", f"other/{name}")):
                place = self.place(f"{i} {kind}/{project}", f"{i} {kind}/{team}")
                to_project, to_team = self.root / f"project {i} {kind}", self.root / f"team {i} {kind}"
                to_project.symlink_to(place.project)
                to_team.symlink_to(place.team)
                (place.project / "code").symlink_to(place.team / "docs")
                # A bracket is a pattern in a rule, so the path of the copy needs an escape.
                worker, code = (str(path).replace("[", "\\[").replace("]", "\\]")
                                for path in (place.worker, place.code))
                start = unicodedata.normalize("NFC", name)[0]
                above = f"Read(/{place.team.parent}/** )"
                cases = {
                    f"Edit(/{to_team}/tests/**)": [f"Edit(/{code}/tests/**)"],
                    f"Edit(~//{to_team.name}//tests/**)": [f"Edit(/{code}/tests/**)"],
                    # Claude Code also protects the real folder behind a link.
                    "Edit(/code/x/**)": ["Edit(/code/x/**)", f"Edit(/{code}/docs/x/**)"],
                    f"Edit(/{to_project}/code/x/**)": [f"Edit(/{worker}/code/x/**)", f"Edit(/{code}/docs/x/**)"],
                    "Edit(/tests/**)": ["Edit(/tests/**)"],
                    f"Edit(/{place.team.parent}/{start}*/tests/**)": None,
                    # A space at the end of a rule has no effect.
                    above: None if kind == "code elsewhere" else [above],
                }
                for rule, expected in cases.items():
                    with self.subTest(name, kind=kind, rule=rule):
                        self.assertEqual(self.saved(place, rule), expected)

    def random_rule(self, pick, root):
        """Name one file below the root in a form that a rule permits."""
        parts, start = list((root / pick(self.FILES)).parts[1:]), len(self.root.parts) - 1
        for i in range(start, len(parts)):
            part = parts[i]
            if pick(range(10)) < 3:
                parts[i] = pick((part.swapcase(), part[:2] + "*", "*" + part[-2:], "?" + part[1:], "*", "**",
                                 f"[{part[0]}]{part[1:]}", "[^#]" + part[1:], "[[:alpha:]]" + part[1:], "\\" + part))
        if pick(range(10)) < 3:
            i = pick(range(start, len(parts)))
            parts[i:pick(range(i, len(parts) + 1))] = ["**"]
        if pick(range(4)) == 0:
            parts = parts[:pick(range(start, len(parts) + 1))]
        return f"Edit(//{'/'.join(parts)}{pick(('', '', '/**', '/*', '/'))})"

    def covered(self, name, cases):
        """Ask Git which files below a folder some rules cover. Each case has its own ignore file."""
        repo, paths = self.root / name, []
        git(self.root, "init", "-q", str(repo))
        for i, (rules, folder) in enumerate(cases):
            (repo / str(i)).mkdir()
            (repo / str(i) / ".gitignore").write_text("".join(rule[6:-1] + "\n" for rule in rules))
            paths += [f"{i}{folder}/{file}" for file in self.FILES]
        found = subprocess.run(["git", "-C", str(repo), "check-ignore", "--no-index", "-z", "--stdin"],
                               input="\0".join(paths), capture_output=True, text=True).stdout.split("\0")
        return [{file for file in self.FILES if f"{i}{folder}/{file}" in found} for i, (_, folder) in enumerate(cases)]

    def test_original_folder_with_unusual_name(self):
        from anchor_parallel import write_window_files
        for name in ("my app", "app [2]"):
            place = self.place(f"{name}/work/{name}", f"{name}/work/{name}")
            (place.project / self.LOCAL).write_text(json.dumps(dict(permissions=dict(deny=["Read(.env)"]))))
            write_window_files(place, dict(project=str(place.worker), code=str(place.code)), place.folder,
                               "T3", "rows", "specs/001-export")
            saved = json.loads((place.worker / self.LOCAL).read_text())["permissions"]["deny"]
            folder = str(place.project).replace("[", "\\[").replace("]", "\\]")
            with self.subTest(name):
                self.assertEqual(saved, ["Read(.env)", f"Read(/{folder}/**/.env)"])

    def test_random_path_rules_against_git(self):
        import random
        number = random.Random(21).random
        def pick(options):
            return options[int(number() * len(options))]
        places = [self.place("1/work/app", "1/work/app"), self.place("2/work/app-claude", "2/work/app"),
                  self.place("3/work/app-claude", "3/other/app")]
        rules, before, after = [], [], []
        for _ in range(300):
            place = pick(places)
            root, copy = pick(((place.project, place.worker), (place.team, place.code)))
            rules.append(self.random_rule(pick, root))
            before.append((rules[-1:], root))
            after.append((self.saved(place, rules[-1]), copy))
        # None means that the start stops and names the rule. That is not a silent loss.
        protected = self.covered("before", before)
        kept = self.covered("after", [(saved or [], copy) for saved, copy in after])
        lost = [rule for rule, (saved, _), old, new in zip(rules, after, protected, kept) if saved and not old <= new]
        self.assertEqual(lost, [])
        # The set must be useful: many rules protect a file, and most of them do not stop the start.
        useful = [saved for (saved, _), old in zip(after, protected) if old]
        self.assertGreater(len(useful), 150)
        self.assertGreater(sum(map(bool, useful)), len(useful) / 2)


class WindowStartTests(unittest.TestCase):
    """Choose the kind of worker, check the modes and open one window with its session."""

    SESSION = "4ea72d58-9a13-47a3-b4f6-817ffc8e2529"
    LINK = "vscode://anthropic.claude-code/open?session=" + SESSION

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.sessions = self.root / "sessions"
        self.sessions.mkdir()
        self.folder = self.root / "work files" / "app"
        self.folder.mkdir(parents=True)
        self.workspace = self.root / "work files" / "t3-filter-rows.code-workspace"
        self.save("own", sessionId="11111111-1111-4111-8111-111111111111")

    def save(self, name, **fields):
        import os
        entry = dict(dict(sessionId=self.SESSION, pid=os.getpid(), cwd=str(self.folder), status="idle"), **fields)
        (self.sessions / (name + ".json")).write_text(json.dumps(entry))

    def state(self):
        from anchor_parallel import window_session
        return window_session(self.sessions, self.SESSION)

    def test_kind_of_worker(self):
        from anchor_parallel import uses_windows
        def record(request):
            return dict(state=dict(intent=dict(request=request)))
        window, background = record("window:7f31"), record("batch-7f31")
        panel = dict(platform="darwin", entrypoint="claude-vscode")
        others = (dict(platform="linux", entrypoint="claude-vscode"), dict(platform="win32", entrypoint="claude-vscode"),
                  dict(platform="darwin", entrypoint="cli"), dict(platform="darwin", entrypoint="claude-desktop"),
                  dict(platform="darwin", entrypoint=None))
        for old in (None, window, background):
            self.assertIs(uses_windows("start", old, **panel), True)
            for host in others:
                with self.subTest(host=host):
                    self.assertIs(uses_windows("start", old, **host), False)
        for operation in ("status", "resume", "stop", "takeover", "focus", "unfocus", "integrate"):
            for host in (panel, *others):
                with self.subTest(operation=operation, host=host):
                    self.assertIs(uses_windows(operation, window, **host), True)
                    self.assertIs(uses_windows(operation, background, **host), False)
                    self.assertIs(uses_windows(operation, None, **host), False)

    def test_window_start_refusals(self):
        from anchor_parallel import confirmed_mode
        for mode in ("default", "acceptEdits"):
            for text in ("ok", "OK", " Ok. ", "ok\n"):
                with self.subTest(mode=mode, text=text):
                    self.assertEqual(confirmed_mode([(text, mode)]), mode)
        self.assertEqual(confirmed_mode([("Which tasks?", "auto"), ("ok", "acceptEdits")]), "acceptEdits")
        for replies in ([], [("no", "acceptEdits")], [("ok, but only T2", "acceptEdits")], [("", "default")],
                        [("ok", "acceptEdits"), ("wait", "acceptEdits")], [("not ok", "default")]):
            with self.subTest(replies=replies), self.assertRaisesRegex(ValueError, "ok"):
                confirmed_mode(replies)
        for mode in ("auto", "plan", "dontAsk", "bypassPermissions", "unknown"):
            with self.subTest(mode=mode), self.assertRaises(ValueError) as error:
                confirmed_mode([("ok", mode)])
            for part in (mode, "Ask before edits", "Edit automatically"):
                self.assertIn(part, str(error.exception))

    def test_worker_mode_matches(self):
        from anchor_parallel import check_worker_mode
        modes = ("default", "acceptEdits", "plan", "auto", "dontAsk", "bypassPermissions", "unknown")
        for expected, found in itertools.product(modes, modes):
            with self.subTest(expected=expected, found=found):
                if expected == found and expected in ("default", "acceptEdits"):
                    check_worker_mode(expected, found)
                    continue
                with self.assertRaises(ValueError) as error:
                    check_worker_mode(expected, found)
                self.assertIn(expected, str(error.exception))
                self.assertIn(found, str(error.exception))

    def test_window_session_state(self):
        self.assertEqual(self.state(), dict(state="closed"))
        self.save("worker", status="waiting", waitingFor="permission prompt")
        live = dict(state="live", status="waiting", waiting="permission prompt", folder=str(self.folder))
        self.assertEqual(self.state(), live)
        (self.sessions / "other.json").write_text("{")
        self.assertEqual(self.state(), live)
        self.save("worker")
        self.assertEqual(self.state(), dict(live, status="idle", waiting=None))

    def test_window_session_of_a_stopped_process(self):
        process = subprocess.Popen(["true"])
        process.wait()
        self.save("worker", pid=process.pid)
        self.assertEqual(self.state(), dict(state="closed"))

    def test_window_session_unknown(self):
        unknown = dict(state="unknown")
        (self.sessions / "other.json").write_text("{")
        self.assertEqual(self.state(), unknown)
        (self.sessions / "other.json").unlink()
        self.save("worker")
        self.save("second")
        self.assertEqual(self.state(), unknown)
        (self.sessions / "second.json").unlink()
        for fields in (dict(pid=None), dict(pid="1"), dict(cwd=None), dict(status=None)):
            with self.subTest(fields=fields):
                self.save("worker", **fields)
                self.assertEqual(self.state(), unknown)
        # A new format can hide each session, so an empty list proves nothing.
        for path in self.sessions.iterdir():
            path.unlink()
        self.assertEqual(self.state(), unknown)
        self.sessions.rmdir()
        self.assertEqual(self.state(), unknown)

    def open(self, live_after=None, fields=None, fail=None):
        """Run open_window on a host whose session starts with one command of the list."""
        from anchor_parallel import open_window
        commands, waited = [], []
        def run(command, **options):
            commands.append([str(part) for part in command])
            if len(commands) == live_after:
                self.save("worker", **fields or {})
            return subprocess.CompletedProcess(command, int(len(commands) == fail))
        result = open_window(self.sessions, self.workspace, self.SESSION, self.folder, run=run, sleep=waited.append)
        self.assertLess(sum(waited), 90)
        return result, commands

    def test_open_window(self):
        new, link, front = ["code", "-n", str(self.workspace)], ["open", self.LINK], ["code", str(self.workspace)]
        for live_after, expected in ((1, [new]), (2, [new, link]), (3, [new, link, front]),
                                     (4, [new, link, front, link])):
            with self.subTest(live_after=live_after):
                self.assertEqual(self.open(live_after), ("live", expected))
                (self.sessions / "worker.json").unlink()
        self.assertEqual(self.open(), ("closed", [new, link, front, link]))

    def test_open_window_while_the_session_file_is_incomplete(self):
        """A new session file has no status at first. Give it time, but send no link meanwhile."""
        from anchor_parallel import open_window
        new, link, front = ["code", "-n", str(self.workspace)], ["open", self.LINK], ["code", str(self.workspace)]
        steps, path = [new, link, front, link], self.sessions / "worker.json"
        def incomplete(form):
            self.save("worker", status=None)
            if form == "unreadable":
                path.write_text('{"sessionId": "4ea7')
        for after, form, complete in itertools.product(range(5), ("without status", "unreadable"), (True, False)):
            with self.subTest(after=after, form=form, complete=complete):
                commands, checks = [], []
                path.unlink(missing_ok=True)
                if after == 0:
                    incomplete(form)
                def run(command, **options):
                    commands.append([str(part) for part in command])
                    if len(commands) == after:
                        incomplete(form)
                    return subprocess.CompletedProcess(command, 0)
                def sleep(seconds):
                    if path.exists():
                        checks.append(seconds)
                        if complete and len(checks) == 2:
                            self.save("worker")
                result = open_window(self.sessions, self.workspace, self.SESSION, self.folder, run=run, sleep=sleep)
                self.assertEqual(result, "live" if complete else "unknown")
                self.assertEqual(commands, steps[:after] if after or not complete else [front])
                self.assertLessEqual(sum(checks), 10)

    def test_open_window_of_a_live_session(self):
        self.save("worker")
        self.assertEqual(self.open(), ("live", [["code", str(self.workspace)]]))

    def test_open_window_problems(self):
        new, link = ["code", "-n", str(self.workspace)], ["open", self.LINK]
        self.assertEqual(self.open(2, dict(cwd=str(self.root))), ("wrong folder", [new, link]))
        self.assertEqual(self.open(), ("wrong folder", []))
        (self.sessions / "worker.json").unlink()
        self.assertEqual(self.open(1, dict(cwd=None)), ("unknown", [new]))
        self.save("worker", cwd=None)
        self.assertEqual(self.open(), ("unknown", []))
        (self.sessions / "worker.json").unlink()
        for fail in (1, 2, 3, 4):
            with self.subTest(fail=fail), self.assertRaisesRegex(ValueError, "code|open"):
                self.open(fail=fail)
        from anchor_parallel import open_window
        def missing(command, **options):
            raise FileNotFoundError(command[0])
        with self.assertRaisesRegex(ValueError, "code"):
            open_window(self.sessions, self.workspace, self.SESSION, self.folder, run=missing, sleep=lambda _: None)


class WindowWorkerTests(WorkflowFixture):
    """Let a worker window save its own results while other windows use the same record."""

    def batch(self, companion=False):
        from anchor_parallel import confirm_launch
        self.layout(companion)
        self.binding["live_roots"] = [str(self.repo), str(self.team)]
        record = self.reserve(("T3", "T8"))
        for task in ("T3", "T8"):
            record = confirm_launch(self.store, self.stage(record, task), task, "window:" + task + ":1")
        return record

    def other_window(self, scope, task="T8"):
        """Save a question of another task from a second process."""
        import sys
        code = """if True:
            import sys
            from anchor_parallel import Recovery, ask
            home, project, team, task, scope = sys.argv[1:]
            store = Recovery(home, project, team)
            ask(store, store.read(), [task], "Is this test right?", scope)
        """
        subprocess.run([sys.executable, "-B", "-c", code, str(self.home), str(self.repo), str(self.team), task, scope],
                       cwd=Path(__file__).parent, check=True)

    def test_repeat_a_save_after_a_conflict(self):
        from anchor_parallel import answer, ask, save_again
        self.batch()
        calls = []

        def question(record):
            calls.append(record["generation"])
            if len(calls) == 1:
                self.other_window("other")
            return ask(self.store, record, ["T3"], "Is the T3 test right?", "mark")

        saved = save_again(self.store, question)
        self.assertEqual(calls, [calls[0], calls[0] + 1])
        self.assertEqual(saved, self.store.read())
        workers = saved["state"]["workers"]
        self.assertEqual({task: (workers[task]["stage"], workers[task]["scope"]) for task in ("T3", "T8")},
                         {"T3": ("waiting", "mark"), "T8": ("waiting", "other")})

        # An answer refuses a changed record with another message than a save.
        calls.clear()

        def reply(record):
            calls.append(record["generation"])
            if len(calls) == 1:
                answer(self.store, record, {"T8": ("other", "approve")})
            return answer(self.store, record, {"T3": ("mark", "approve")})

        saved = save_again(self.store, reply)
        self.assertEqual(len(calls), 2)
        self.assertEqual({task: saved["state"]["workers"][task]["answers"] for task in ("T3", "T8")},
                         {"T3": {"mark": "approve"}, "T8": {"other": "approve"}})

    def test_repeat_stops(self):
        from anchor_parallel import answer, save_again
        record = self.batch()
        calls = []

        def refused(current):
            calls.append(current)
            return answer(self.store, current, {"T3": ("unknown", "approve")})

        with self.assertRaisesRegex(ValueError, "Missing or changed decision scope"):
            save_again(self.store, refused)
        self.assertEqual(calls, [record])
        self.assertEqual(self.store.read(), record)

        calls.clear()

        def always_late(current):
            calls.append(current)
            self.store.save(current, current["binding"], dict(current["state"], note=len(calls)))
            return self.store.save(current, current["binding"], dict(current["state"], lost=True))

        with self.assertRaisesRegex(ValueError, "five times"):
            save_again(self.store, always_late)
        self.assertEqual(len(calls), 5)
        kept = self.store.read()
        self.assertEqual(kept["state"], dict(record["state"], note=5))

        self.store.path.unlink()
        calls.clear()
        with self.assertRaisesRegex(ValueError, "No saved batch"):
            save_again(self.store, always_late)
        self.assertEqual(calls, [])

    def check_original_folders(self, companion):
        from anchor_parallel import worker_batch
        record = self.batch(companion)
        workers = record["state"]["workers"]
        for task in ("T3", "T8"):
            folder = Path(workers[task]["checkout"]["project"])
            for place in (folder, folder / "specs"):
                with self.subTest(task=task, place=place.name):
                    store, found = worker_batch(self.home, place)
                    self.assertEqual((store.project, store.team, found), (self.repo, self.team, task))
                    self.assertEqual(store.read(), record)

        unrelated = self.root / "unrelated"
        git(self.repo, "worktree", "add", "-q", "--detach", str(unrelated))
        no_repository = self.root / "plain"
        no_repository.mkdir()
        outside = [self.repo, unrelated, no_repository, self.root / "missing"]
        if companion:
            # The session of a companion worker starts in the companion copy.
            outside += [self.team, Path(workers["T3"]["checkout"]["code"])]
        for place in outside:
            with self.subTest(place=place.name), self.assertRaisesRegex(ValueError, "not a worker folder"):
                worker_batch(self.home, place)
        folder = workers["T3"]["checkout"]["project"]
        with self.assertRaisesRegex(ValueError, "not a worker folder"):
            worker_batch(self.root / "other records", folder)
        self.assertEqual(self.store.read(), record)

        live = [str(self.repo), str(self.team)]
        for roots in (None, [], live[:1], [str(unrelated), live[1]], [live[0], str(unrelated)]):
            with self.subTest(roots=roots):
                current = self.store.read()
                changed = self.store.save(current, dict(current["binding"], live_roots=roots), current["state"])
                with self.assertRaisesRegex(ValueError, "original folders"):
                    worker_batch(self.home, folder)
                self.assertEqual(self.store.read(), changed)

    def test_original_folders_of_a_worker(self):
        self.check_original_folders(False)

    def test_original_folders_of_a_companion_worker(self):
        self.check_original_folders(True)


class WindowIntegrationTests(IntegrationFixture):
    """Integrate a window batch from any of its windows, with the saved record and Git only."""

    MAIN = "11111111-1111-4111-8111-111111111111"
    WINDOWS = {"T3": "33333333-3333-4333-8333-333333333333", "T8": "88888888-8888-4888-8888-888888888888"}

    def setUp(self):
        super().setUp()
        self.sessions, self.projects = self.root / "sessions", self.root / "projects"
        for folder in (self.sessions, self.projects):
            folder.mkdir()
        for session in (self.MAIN, *self.WINDOWS.values()):
            self.open(session)

    def open(self, session):
        import os
        (self.sessions / (session + ".json")).write_text(
            json.dumps(dict(sessionId=session, pid=os.getpid(), cwd=str(self.root), status="idle")))

    def close(self, session):
        (self.sessions / (session + ".json")).unlink()

    def said(self, session, *messages):
        """Add messages to a session record, each as (origin, text). The origin "claude" is an answer."""
        path = self.projects / "-work-app" / (session + ".jsonl")
        path.parent.mkdir(exist_ok=True)
        with path.open("a") as stream:
            for origin, text in messages:
                role = "assistant" if origin == "claude" else "user"
                entry = dict(type=role, message=dict(role=role, content=[dict(type="text", text=text)]))
                if role == "user":
                    entry.update(origin=dict(kind=origin), permissionMode="acceptEdits")
                stream.write(json.dumps(entry) + "\n")

    def mark(self, task):
        return "approve-" + task + "-1a2b"

    def batch(self, companion=False, ready=("T3", "T8")):
        from anchor_parallel import answer, ask, collect, confirm_launch
        self.layout(companion)
        self.binding["live_roots"] = [str(self.repo), str(self.team)]
        record = self.reserve(("T3", "T8"), request="window:first")
        for task, session in self.WINDOWS.items():
            record = confirm_launch(self.store, self.stage(record, task), task, "window:" + session + ":1")
        for task in ready:
            session = self.WINDOWS[task]
            record = ask(self.store, record, [task], "Is this test right?", self.mark(task))
            self.said(session, ("claude", "Is this test right? " + self.mark(task)), ("human", "Yes, commit it"))
            record = answer(self.store, record, {task: (self.mark(task), "approve")})
            proof = self.proof(record, task, task + ".txt")
            record = collect(self.store, record, task, record["state"]["owners"][task], proof, approved=True)
        return record

    def claim(self, window, store=None):
        from anchor_parallel import claim_integration
        session = self.WINDOWS.get(window, self.MAIN)
        return claim_integration(store or self.store, self.sessions, session, window)

    def release(self, window):
        from anchor_parallel import release_integration
        return release_integration(self.store, self.WINDOWS.get(window, self.MAIN))

    def test_claim_the_integration(self):
        from anchor_parallel import claim_integration
        self.batch(ready=())
        first = self.claim("T3")
        self.assertEqual(first, self.store.read())
        self.assertEqual(self.claim("T3"), self.store.read())

        for state in ("live", "unknown"):
            if state == "unknown":
                (self.sessions / (self.WINDOWS["T3"] + ".json")).write_text("{")
            before = self.store.read()
            for window in ("T8", "coordinator"):
                with self.subTest(state=state, window=window), self.assertRaisesRegex(ValueError, "T3"):
                    self.claim(window)
                self.assertEqual(self.store.read(), before)
            # Only the window that has the claim can release it.
            self.release("T8")
            self.assertEqual(self.store.read(), before)

        self.close(self.WINDOWS["T3"])
        self.claim("coordinator")
        self.open(self.WINDOWS["T3"])
        with self.assertRaisesRegex(ValueError, "coordinator"):
            self.claim("T3")
        self.release("coordinator")
        self.claim("T3")
        self.release("T3")
        free = self.store.read()
        self.assertEqual(self.release("T3"), free)
        for session in (None, ""):
            with self.subTest(session=session), self.assertRaises(ValueError):
                claim_integration(self.store, self.sessions, session, "T3")
        self.assertEqual(self.store.read(), free)

    def test_two_claims_at_the_same_time(self):
        from anchor_parallel import Recovery
        from concurrent.futures import ThreadPoolExecutor
        from threading import Barrier
        self.batch(ready=())
        barrier = Barrier(2)

        def compete(window):
            store = Recovery(self.home, self.repo, self.team)
            barrier.wait()
            try:
                self.claim(window, store)
                return window, None
            except ValueError as error:
                return window, str(error)

        with ThreadPoolExecutor(2) as pool:
            for attempt in range(10):
                with self.subTest(attempt=attempt):
                    results = dict(pool.map(compete, ("T3", "T8")))
                    winners = [window for window, error in results.items() if error is None]
                    self.assertEqual(len(winners), 1, results)
                    loser = {"T3": "T8", "T8": "T3"}[winners[0]]
                    self.assertIn(winners[0], results[loser])
                    self.release(winners[0])

    def approvals(self, session=None):
        from anchor_parallel import typed_approvals
        before = self.store.read()
        result = typed_approvals(before, self.projects, session or self.MAIN)
        self.assertEqual(self.store.read(), before)
        return result

    def test_missing_typed_approvals(self):
        from anchor_parallel import answer, ask
        record = self.batch()
        reply = ("Yes, commit it", "acceptEdits")
        self.assertEqual(self.approvals(), dict(missing=[], replies={
            task: {self.mark(task): [reply]} for task in ("T3", "T8")}))

        # The record has the approval, but the user did not type one in that window.
        path = self.projects / "-work-app" / (self.WINDOWS["T8"] + ".jsonl")
        path.unlink()
        self.assertEqual(self.approvals()["missing"], ["T8"])
        self.said(self.WINDOWS["T8"], ("human", "Yes, commit it"), ("claude", "Is it right? " + self.mark("T8")),
                  ("peer", "approved"))
        found = self.approvals()
        self.assertEqual((found["missing"], found["replies"]["T8"]), (["T8"], {self.mark("T8"): []}))

        # The user can answer in the window that integrates.
        self.said(self.WINDOWS["T3"], ("claude", "T8 has no approval. " + self.mark("T8")), ("human", "I approve T8"))
        self.assertEqual(self.approvals(self.WINDOWS["T3"])["missing"], [])
        self.said(self.MAIN, ("claude", "T8 has no approval. " + self.mark("T8")), ("human", "I approve T8 here"))
        self.assertEqual(self.approvals()["replies"]["T8"][self.mark("T8")][-1], ("I approve T8 here", "acceptEdits"))
        self.said(self.WINDOWS["T8"], ("human", "It is right"))
        self.assertEqual(self.approvals()["missing"], [])

        # A decision for two tasks needs one reply, in the window that asked.
        record = ask(self.store, record, ["T3", "T8"], "Which date form?", "decide-9f3c")
        record = answer(self.store, record, {task: ("decide-9f3c", "ISO") for task in ("T3", "T8")})
        self.assertEqual(self.approvals()["missing"], ["T3", "T8"])
        self.said(self.WINDOWS["T3"], ("claude", "Which date form? decide-9f3c"), ("human", "ISO"))
        self.assertEqual(self.approvals()["missing"], [])

    def test_a_command_or_another_mode_is_no_approval(self):
        self.batch()
        path = self.projects / "-work-app" / (self.WINDOWS["T8"] + ".jsonl")
        question = dict(type="assistant", message=dict(content="Is it right? " + self.mark("T8")))

        def found(text, mode):
            reply = dict(type="user", origin=dict(kind="human"), message=dict(content=text))
            if mode:
                reply["permissionMode"] = mode
            path.write_text(json.dumps(question) + "\n" + json.dumps(reply) + "\n")
            return self.approvals()["missing"]

        command = ("<command-message>anchor</command-message>\n<command-name>/anchor</command-name>\n"
                   "<command-args>parallel status</command-args>")
        for text, mode in ((command, None), (command, "acceptEdits"), ("approve it", "auto"), ("approve it", "plan"),
                           ("approve it", "dontAsk"), ("approve it", "bypassPermissions")):
            with self.subTest(text=text[:20], mode=mode):
                self.assertEqual(found(text, mode), ["T8"])
        # Text that the user types while a step runs has no mode.
        for mode in ("default", "acceptEdits", None):
            with self.subTest(mode=mode):
                self.assertEqual(found("approve it", mode), [])

    def test_missing_approval_of_a_task_with_no_question(self):
        from anchor_parallel import collect
        record = self.batch(ready=("T3",))
        proof = self.proof(record, "T8", "T8.txt")
        collect(self.store, record, "T8", record["state"]["owners"]["T8"], proof, approved=True)
        self.assertEqual(self.approvals()["missing"], ["T8"])

    def progress_commits(self):
        return git(self.repo, "log", "--format=%s").splitlines().count("Record integrated task progress")

    def check_integration(self, companion):
        from anchor_parallel import advance, worker_batch
        record = self.batch(companion)
        checkout = record["state"]["workers"]["T8"]["checkout"]
        start = git(self.team, "rev-parse", "HEAD")
        # The coordinator is closed. A new store shows that nothing depends on its memory.
        self.close(self.MAIN)
        self.store, window = worker_batch(self.home, checkout["project"])
        self.assertEqual(window, "T8")
        record = self.claim(window)
        self.assertEqual(self.approvals(self.WINDOWS["T8"])["missing"], [])
        candidate = self.candidate(record, ["T3", "T8"], "combined")
        advance(self.store, record, self.team, candidate, default="main", approved=True)
        self.save_landed(candidate)
        done = self.release(window)
        self.assertEqual(done, self.store.read())
        self.assertEqual({task: done["state"]["workers"][task]["stage"] for task in ("T3", "T8")},
                         {"T3": "integrated", "T8": "integrated"})
        self.assertEqual(self.progress_commits(), 1)
        self.assertEqual((self.repo / self.feature / "tasks.md").read_text().count("- Done: yes"), 2)
        history = git(self.team, "rev-list", "--reverse", "--topo-order", start + "..HEAD").splitlines()
        for task in ("T3", "T8"):
            proof = done["state"]["workers"][task]["proof"]
            self.assertLess(history.index(proof["test"]), history.index(proof["revision"]))
        # The next window can claim, and it finds nothing to integrate.
        self.assertEqual(self.claim("T3")["state"]["pending"], None)

    def test_integrate_from_a_worker_folder(self):
        self.check_integration(False)

    def test_integrate_from_a_companion_worker_folder(self):
        self.check_integration(True)

    def check_interruption(self, companion):
        from anchor_parallel import advance, worker_batch
        record = self.batch(companion)
        checkout = record["state"]["workers"]["T3"]["checkout"]
        record = self.claim("T8")
        candidate = self.candidate(record, ["T3", "T8"], "combined")
        advance(self.store, record, self.team, candidate, default="main", approved=True)
        self.assertEqual(git(self.team, "rev-parse", "HEAD"), candidate["revision"])
        self.assertEqual(self.progress_commits(), 0)
        with self.assertRaisesRegex(ValueError, "T8"):
            self.claim("T3")
        self.close(self.WINDOWS["T8"])

        self.store, window = worker_batch(self.home, checkout["project"])
        record = self.claim(window)
        self.assertEqual(record["state"]["pending"]["operation"], "advance")
        self.save_landed(candidate)
        self.release(window)
        merges = git(self.team, "rev-list", "--merges", candidate["base"] + ".." + candidate["revision"])
        self.assertEqual(git(self.team, "rev-list", "--merges", candidate["base"] + "..HEAD"), merges)
        self.assertEqual(self.progress_commits(), 1)

    def test_finish_an_interrupted_integration(self):
        self.check_interruption(False)

    def test_finish_an_interrupted_companion_integration(self):
        self.check_interruption(True)

    def test_refused_integration_keeps_the_target(self):
        from anchor_parallel import collect, combine
        record = self.batch(ready=("T3",))
        before = git(self.team, "rev-parse", "HEAD")
        record = self.claim("T3")
        with self.assertRaisesRegex(ValueError, "T8.*running"):
            self.candidate(record, ["T3", "T8"], "not ready")
        proof = self.proof(record, "T8", "T8.txt")
        record = collect(self.store, record, "T8", record["state"]["owners"]["T8"], proof, approved=True)

        def failed(project, code, revision, selected):
            return dict(project_commit=git(project, "rev-parse", "HEAD"),
                        checks=[dict(command="run tests", revision=revision, count=2, status=1)])

        with self.assertRaises(ValueError):
            combine(record, self.repo, self.team, self.root / "failed", ["T3", "T8"], failed,
                    approved={"T3", "T8"}, requires={}, integrated=())
        self.assertEqual(self.store.read(), record)
        self.assertEqual(git(self.team, "rev-parse", "HEAD"), before)
        self.assertEqual(self.progress_commits(), 0)
        self.release("T3")
        self.claim("T8")


class WindowStatusTests(IntegrationFixture):
    """Name the state of each window task, and the next step of each command in that state."""

    MAIN, WINDOWS = WindowIntegrationTests.MAIN, WindowIntegrationTests.WINDOWS
    mark, close, claim = WindowIntegrationTests.mark, WindowIntegrationTests.close, WindowIntegrationTests.claim
    COMMANDS = ("resume", "stop", "takeover", "integrate")
    # One row for each state. The cells have the numbers 1 to 44, from left to right.
    STEPS = {
        "On hold, session not open": ("open", "stop", "refuse", "refuse"),
        "On hold, task not sent or a problem": ("send", "stop", "transfer", "refuse"),
        "Working": ("nothing", "stop later", "transfer later", "refuse"),
        "Permission prompt": ("nothing", "stop later", "transfer later", "refuse"),
        "Waiting for your approval": ("nothing", "stop", "transfer", "refuse"),
        "Not reachable": ("reopen", "stop", "transfer", "refuse"),
        "Stopped": ("continue", "nothing", "refuse", "refuse"),
        "Taken over": ("return", "stop", "nothing", "refuse"),
        "Ready": ("nothing", "stop", "transfer", "integrate"),
        "Integrated": ("nothing", "nothing", "refuse", "report"),
        "Another window integrates": ("nothing", "stop", "refuse", "refuse"),
    }

    def setUp(self):
        super().setUp()
        self.sessions, self.projects = self.root / "sessions", self.root / "projects"
        for folder in (self.sessions, self.projects):
            folder.mkdir()
        for session in (self.MAIN, *self.WINDOWS.values()):
            self.open(session)
        self.said(self.MAIN, ("human", "ok"))

    def open(self, session, status="idle", waiting=None):
        import os
        entry = dict(sessionId=session, pid=os.getpid(), cwd=str(self.root), status=status)
        if waiting:
            entry["waitingFor"] = waiting
        (self.sessions / (session + ".json")).write_text(json.dumps(entry))

    def said(self, session, *messages, mode="acceptEdits"):
        path = self.projects / "-work-app" / (session + ".jsonl")
        path.parent.mkdir(exist_ok=True)
        with path.open("a") as stream:
            for origin, text in messages:
                role = "assistant" if origin == "claude" else "user"
                entry = dict(type=role, message=dict(role=role, content=[dict(type="text", text=text)]))
                if role == "user":
                    entry.update(origin=dict(kind=origin), permissionMode=mode)
                stream.write(json.dumps(entry) + "\n")

    def owner(self, task):
        return "window:" + self.WINDOWS[task] + ":1"

    def reserved(self, companion=False):
        """T3 runs. The window of T8 has a pending launch."""
        from anchor_parallel import confirm_launch
        self.layout(companion)
        self.binding["live_roots"] = [str(self.repo), str(self.team)]
        record = self.reserve(("T3", "T8"), request="window:first")
        record = confirm_launch(self.store, self.stage(record, "T3"), "T3", self.owner("T3"))
        return self.stage(record, "T8")

    def running(self, companion=False):
        return self.running_from(self.reserved(companion))

    def running_from(self, record):
        """Both windows are open and answered the status question. They have no work yet."""
        from anchor_parallel import confirm_launch
        for session in self.WINDOWS.values():
            self.said(session, ("peer", "Status question"), ("claude", "READY"))
        return confirm_launch(self.store, record, "T8", self.owner("T8"))

    def send(self, task="T8"):
        self.said(self.WINDOWS[task], ("peer", f"Build {task}. Approval mark: {self.mark(task)}."), ("claude", "I start."))

    def finish(self, *tasks):
        from anchor_parallel import collect
        for task in tasks:
            record = self.store.read()
            proof = self.proof(record, task, task + ".txt")
            record = collect(self.store, record, task, record["state"]["owners"][task], proof, approved=True)
        return record

    def integrate(self):
        from anchor_parallel import advance
        record = self.store.read()
        candidate = self.candidate(record, ["T3", "T8"], "combined")
        advance(self.store, record, self.team, candidate, default="main", approved=True)
        return self.save_landed(candidate)

    def status(self, task="T8", session=None):
        from anchor_parallel import window_status
        return window_status(self.store, self.sessions, self.projects, session or self.MAIN)["tasks"][task]

    def word(self, task="T8"):
        return self.status(task)["word"]

    def restore(self, record):
        """Return to an earlier record of this test, so that the next case starts there."""
        self.store.path.write_text(json.dumps(record, sort_keys=True))
        self.assertEqual(self.store.read(), record)

    def test_status_words(self):
        from anchor_parallel import answer, ask, stop, transfer
        window = self.WINDOWS["T8"]
        record = self.reserved()
        self.assertEqual(self.word(), "On hold")
        self.assertIn("not open", self.status()["reason"])

        record = self.running_from(record)
        self.assertEqual(self.word(), "On hold")
        self.assertIn("not sent", self.status()["reason"])
        self.said(window, ("peer", "Status question"), mode="auto")
        self.assertEqual(self.word(), "On hold")
        for mode in ("auto", "acceptEdits"):
            self.assertIn(mode, self.status()["reason"])

        self.send()
        self.open(window, "busy")
        self.assertEqual(self.word(), "Working")
        self.open(window, "waiting", "permission prompt")
        self.assertEqual(self.word(), "Permission prompt")
        # A finished turn with no result in the record.
        self.open(window)
        self.assertEqual(self.word(), "Waiting for your approval")
        record = ask(self.store, record, ["T8"], "Is this test right?", self.mark("T8"))
        self.assertEqual((self.word(), self.status()["reason"]), ("Waiting for your approval", "Is this test right?"))
        self.close(window)
        self.assertEqual(self.word(), "Not reachable")
        self.open(window)
        waiting = record

        stop(self.store, record, "T8", inactive={"T8"})
        self.assertEqual(self.word(), "Stopped")
        self.restore(waiting)
        transfer(self.store, waiting, "T8", "developer", inactive=True)
        self.assertEqual(self.word(), "Taken over")
        self.restore(waiting)
        for choice in ("decline", "revise"):
            with self.subTest(choice=choice):
                answer(self.store, waiting, {"T8": (self.mark("T8"), choice)})
                self.assertEqual(self.word(), "On hold")
                self.assertTrue(self.status()["reason"])
                self.restore(waiting)
        answer(self.store, waiting, {"T8": (self.mark("T8"), "approve")})
        self.finish("T3", "T8")
        self.assertEqual(self.word(), "Ready")
        self.integrate()
        self.assertEqual(self.word(), "Integrated")

    def test_status_of_a_changed_or_unreadable_task(self):
        record = self.running()
        self.send()
        path = self.sessions / (self.WINDOWS["T8"] + ".json")
        path.write_text("{")
        self.assertEqual(self.word(), "On hold")
        self.assertIn("cannot", self.status()["reason"])
        self.open(self.WINDOWS["T8"])
        self.finish("T8")
        self.assertEqual(self.word(), "Ready")
        # The result does not pass the check any more.
        (Path(record["state"]["workers"]["T8"]["checkout"]["code"]) / "T8.txt").write_text("changed")
        self.assertEqual(self.word(), "On hold")
        self.assertIn("edits", self.status()["reason"])

    def test_status_word_order(self):
        from anchor_parallel import ask, stop, transfer
        window = self.WINDOWS["T8"]
        record = self.running()

        def windows(expected):
            for status, waiting in (("idle", None), ("busy", None), ("waiting", "permission prompt")):
                self.open(window, status, waiting)
                with self.subTest(expected=expected, window=status):
                    self.assertEqual(self.word(), expected)

        def closed(expected):
            self.close(window)
            with self.subTest(expected=expected, window="closed"):
                self.assertEqual(self.word(), expected)
            self.open(window)

        # The task was not sent.
        windows("On hold")
        closed("Not reachable")
        stop(self.store, record, "T8", inactive={"T8"})
        windows("Stopped")
        self.restore(record)

        self.send()
        closed("Not reachable")
        record = ask(self.store, record, ["T8"], "Right?", self.mark("T8"))
        self.open(window, "busy")
        self.assertEqual(self.word(), "Waiting for your approval")
        self.open(window, "waiting", "permission prompt")
        self.assertEqual(self.word(), "Permission prompt")
        closed("Not reachable")
        for inactive in ({"T8"}, set()):
            stop(self.store, record, "T8", inactive=inactive)
            windows("Stopped")
            closed("Stopped")
            self.restore(record)

        taken = transfer(self.store, record, "T8", "developer", inactive=True)
        windows("Taken over")
        closed("Taken over")
        stop(self.store, taken, "T8", inactive={"T8"})
        windows("Taken over")
        self.restore(record)
        # A takeover that waits for the worker is not done yet.
        transfer(self.store, record, "T8", "developer", inactive=False)
        self.assertEqual(self.word(), "On hold")
        self.restore(record)

        from anchor_parallel import answer
        answer(self.store, record, {"T8": (self.mark("T8"), "approve")})
        record = self.finish("T3", "T8")
        windows("Ready")
        closed("Ready")
        stop(self.store, record, "T8", inactive={"T8"})
        closed("Stopped")
        self.restore(record)
        self.integrate()
        windows("Integrated")
        closed("Integrated")

    def check_nothing_changes(self, companion):
        from anchor_parallel import window_status, worker_batch
        record = self.running(companion)
        self.send()
        checkout = record["state"]["workers"]["T8"]["checkout"]
        (Path(checkout["code"]) / "edit.txt").write_text("keep")

        def files():
            """Each file of the record, the session files, both repositories and all worktrees."""
            return {path: path.read_bytes() for path in sorted(self.root.rglob("*")) if path.is_file()}

        before = files()
        self.assertTrue(any(path.name == "index" for path in before))
        store, task = worker_batch(self.home, checkout["project"])
        view = window_status(store, self.sessions, self.projects, self.WINDOWS["T8"])
        self.assertEqual((task, view["tasks"]["T8"]["word"]), ("T8", "Waiting for your approval"))
        self.assertEqual(view["tasks"]["T3"]["word"], "On hold")
        self.assertIsNone(view["integrating"])
        self.assertEqual({key: value["session"] for key, value in view["tasks"].items()}, self.WINDOWS)
        self.assertEqual(files(), before)

    def test_status_word_changes_nothing(self):
        self.check_nothing_changes(False)

    def test_status_word_changes_nothing_in_a_companion(self):
        self.check_nothing_changes(True)

    def test_window_commands_in_each_state(self):
        from anchor_parallel import (advance, answer, ask, choose, confirm_launch, next_window_owner,
                                     recover_launch, resume, stop, transfer, window_step)
        window, tested = self.WINDOWS["T8"], []

        def cells(state):
            """Check the row of this state. Without a result to integrate, the helper refuses too."""
            tested.append(state)
            self.assertEqual(self.status()["state"], state)
            for command, step in zip(self.COMMANDS, self.STEPS[state]):
                with self.subTest(state=state, command=command):
                    self.assertEqual(window_step(state, command), step)
            record = self.store.read()
            if self.STEPS[state][3] == "refuse" and state != "Another window integrates":
                self.assertEqual(choose(record, automatic=True, approved={"T3", "T8"})["selected"], [])
                with self.assertRaises(ValueError):
                    choose(record, ["T8"], approved={"T3", "T8"})
            return record

        def stage(record):
            return record["state"]["workers"]["T8"]["stage"]

        def stopped(record, before):
            """Stop the task, continue it, and find the earlier state in the same session."""
            held = stop(self.store, record, "T8", inactive={"T8"})
            self.assertEqual((stage(held), self.word()), ("stopped", "Stopped"))
            self.assertTrue(Path(held["state"]["workers"]["T8"]["checkout"]["code"]).is_dir())
            back = resume(self.store, held, self.binding, {"T8": next_window_owner(held, "T8")}, "T8", verified=True)
            self.assertEqual((stage(back), self.status()["session"]), (before, window))
            self.restore(record)

        def taken(record, after):
            """Take the task over, and return it to the same session."""
            mine = transfer(self.store, record, "T8", "developer", inactive=True)
            self.assertEqual(self.word(), "Taken over")
            back = transfer(self.store, mine, "T8", next_window_owner(mine, "T8"), inactive=True)
            self.assertEqual((stage(back), self.status()["session"]), (after, window))
            self.restore(record)

        def later(record):
            """The worker still writes. The command waits until it is inactive."""
            half = stop(self.store, record, "T8", inactive=set())
            self.assertEqual((stage(half), self.word()), ("stopping", "Stopped"))
            with self.assertRaisesRegex(ValueError, "inactivity"):
                resume(self.store, half, self.binding, {"T8": next_window_owner(half, "T8")}, "T8", verified=True)
            self.assertEqual(stage(stop(self.store, half, "T8", inactive={"T8"})), "stopped")
            self.restore(record)
            half = transfer(self.store, record, "T8", "developer", inactive=False)
            self.assertEqual(half["state"]["owners"]["T8"], self.owner("T8"))
            self.assertNotEqual(self.word(), "Taken over")
            transfer(self.store, half, "T8", "developer", inactive=True)
            self.assertEqual(self.word(), "Taken over")
            self.restore(record)

        self.reserved()
        record = cells("On hold, session not open")
        held = stop(self.store, record, "T8", inactive=set())
        free = recover_launch(self.store, held, "window:first", held["state"]["pending"], outcome="absent")
        self.assertIsNone(free["state"]["pending"])
        self.assertIn("T8", free["state"]["deferred"])
        self.restore(record)
        held = confirm_launch(self.store, record, "T8", None)
        self.assertEqual(self.status()["state"], "On hold, session not open")
        record = self.running_from(held)
        self.assertEqual((stage(record), record["state"]["pending"], record["state"]["hold"]), ("running", None, None))

        cells("On hold, task not sent or a problem")
        stopped(record, "running")
        taken(record, "running")

        self.send()
        self.open(window, "busy")
        later(cells("Working"))
        self.open(window, "waiting", "permission prompt")
        later(cells("Permission prompt"))

        self.open(window)
        record = ask(self.store, record, ["T8"], "Right?", self.mark("T8"))
        cells("Waiting for your approval")
        stopped(record, "waiting")
        taken(record, "waiting")
        self.close(window)
        cells("Not reachable")
        stopped(record, "waiting")
        taken(record, "waiting")
        self.open(window)

        held = stop(self.store, record, "T8", inactive={"T8"})
        cells("Stopped")
        with self.assertRaises(ValueError):
            transfer(self.store, held, "T8", "developer", inactive=True)
        self.restore(record)

        mine = transfer(self.store, record, "T8", "developer", inactive=True)
        cells("Taken over")
        self.assertEqual(mine["state"]["workers"]["T8"]["question"], "Right?")
        held = stop(self.store, mine, "T8", inactive={"T8"})
        back = resume(self.store, held, self.binding, {"T8": next_window_owner(held, "T8")}, "T8", verified=True)
        if back["state"]["owners"]["T8"] == "developer":
            back = transfer(self.store, back, "T8", next_window_owner(back, "T8"), inactive=True)
        self.assertEqual((stage(back), self.status()["session"]), ("waiting", window))
        self.restore(record)

        answer(self.store, record, {"T8": (self.mark("T8"), "approve")})
        record = self.finish("T3", "T8")
        cells("Ready")
        self.assertEqual(choose(record, automatic=True, approved={"T3", "T8"})["selected"], ["T3", "T8"])
        stopped(record, "ready")
        taken(record, "running")
        held = stop(self.store, record, "T8", inactive={"T8"})
        self.assertEqual(choose(held, automatic=True, approved={"T3", "T8"})["blockers"], {"T8": "stopped"})
        self.restore(record)

        self.claim("T3")
        busy = cells("Another window integrates")
        before = git(self.team, "rev-parse", "HEAD")
        candidate = self.candidate(busy, ["T3", "T8"], "stopped")
        held = stop(self.store, busy, "T8", inactive={"T8"})
        with self.assertRaises(ValueError):
            advance(self.store, held, self.team, candidate, default="main", approved=True)
        self.assertEqual(git(self.team, "rev-parse", "HEAD"), before)
        self.restore(busy)
        self.assertEqual(self.status(session=self.WINDOWS["T3"])["state"], "Ready")
        self.close(self.WINDOWS["T3"])
        self.assertEqual(self.status()["state"], "Ready")
        self.open(self.WINDOWS["T3"])
        self.restore(record)

        done = self.integrate()
        cells("Integrated")
        with self.assertRaises(ValueError):
            transfer(self.store, done, "T8", "developer", inactive=True)
        self.assertEqual(choose(done, ["T8"], approved={"T8"})["selected"], [])
        self.assertCountEqual(tested, self.STEPS)
        for state, command in (("Lost", "stop"), ("Ready", "start")):
            with self.subTest(state=state, command=command), self.assertRaises(ValueError):
                window_step(state, command)

    def test_window_owner_after_stop(self):
        from anchor_parallel import next_window_owner, resume, stop, transfer
        record, numbers = self.running(), [1]
        for attempt in range(2):
            held = stop(self.store, record, "T8", inactive={"T8"})
            owner = next_window_owner(held, "T8")
            record = resume(self.store, held, self.binding, {"T8": owner}, "T8", verified=True)
            self.assertEqual(record["state"]["owners"]["T8"], owner)
            kind, session, number = owner.split(":")
            self.assertEqual((kind, session), ("window", self.WINDOWS["T8"]))
            numbers.append(int(number))
        record = transfer(self.store, record, "T8", "developer", inactive=True)
        owner = next_window_owner(record, "T8")
        self.assertEqual(owner.split(":")[1], self.WINDOWS["T8"])
        numbers.append(int(owner.split(":")[2]))
        self.assertEqual(numbers, sorted(set(numbers)))

    def test_owner_of_a_record_without_a_session(self):
        """A batch from before this change has the session in the owner only."""
        from anchor_parallel import next_window_owner
        record = self.running()
        workers = record["state"]["workers"]
        old = dict(workers["T8"])
        old.pop("session", None)
        state = dict(record["state"], workers=dict(workers, T8=old))
        record = self.store.save(record, record["binding"], state)
        self.assertIn(self.WINDOWS["T8"], next_window_owner(record, "T8"))
        state = dict(state, owners=dict(state["owners"], T8="developer"))
        record = self.store.save(record, record["binding"], state)
        with self.assertRaisesRegex(ValueError, "T8"):
            next_window_owner(record, "T8")

    def test_window_worker_inactive(self):
        from anchor_parallel import worker_inactive
        window = self.WINDOWS["T8"]

        def inactive(mark="stop-1a2b"):
            return worker_inactive(self.sessions, self.projects, window, mark)

        self.said(window, ("peer", "Build it"), ("claude", "I start."))
        self.assertIs(inactive(), False)
        self.said(window, ("peer", "Stop now. stop-1a2b"))
        self.assertIs(inactive(), False)
        self.said(window, ("claude", "I stopped."))
        self.assertIs(inactive(), True)
        self.assertIs(inactive("stop-9f9f"), False)
        for status, waiting in (("busy", None), ("waiting", "permission prompt"), ("another", None)):
            self.open(window, status, waiting)
            with self.subTest(status=status):
                self.assertIs(inactive(), False)
        (self.sessions / (window + ".json")).write_text("{")
        self.assertIs(inactive(), False)
        self.close(window)
        self.assertIs(inactive("stop-9f9f"), True)

    def test_lost_task_message(self):
        from anchor_parallel import task_mark
        window = self.WINDOWS["T8"]
        self.assertIsNone(task_mark(self.projects, window, "T8"))
        self.said(window, ("peer", "Status question. mode-1a2b"), ("claude", "READY"),
                  ("human", "What is approve-T8-0000?"), ("peer", "The mark of T3 is approve-T3-1a2b"),
                  ("peer", "The mark of T80 is approve-T80-1a2b"))
        self.assertEqual(task_mark(self.projects, window, "T8"), "")
        self.send()
        self.assertEqual(task_mark(self.projects, window, "T8"), self.mark("T8"))
        with (self.projects / "-work-app" / (window + ".jsonl")).open("a") as stream:
            stream.write("{\n")
        self.assertIsNone(task_mark(self.projects, window, "T8"))

    def test_task_mark_in_another_letter_case(self):
        """A coordinator wrote approve-t2-3624 in a live run. The task must not be sent again."""
        from anchor_parallel import task_mark
        self.running()
        window = self.WINDOWS["T8"]
        for text in ("approve-t80-1a2b", "approve-t3-1a2b"):
            self.said(window, ("peer", "Another mark: " + text))
        self.assertEqual(task_mark(self.projects, window, "T8"), "")
        self.assertEqual(self.word(), "On hold")
        for text in ("approve-t8-3624", "Approve-T8-A0DF", "APPROVE-T8-1a2b"):
            with self.subTest(text=text):
                self.said(window, ("peer", f"Build it. Approval mark: `{text}`."))
                self.assertEqual(task_mark(self.projects, window, "T8"), text)
        self.assertEqual(self.word(), "Waiting for your approval")


if __name__ == "__main__":
    unittest.main()
