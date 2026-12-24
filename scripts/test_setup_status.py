#!/usr/bin/env python3
"""Tests of the setup checks: the proof for the controller's own tests."""
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
import urllib.error
import urllib.request

sys.path.insert(0, str(Path(__file__).resolve().parent))
import anchor_local as local
from test_pr_candidate import commit, git, init

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = """on: pull_request
jobs:
  starter:
    runs-on: ubuntu-latest
  controller_1:
    runs-on: ubuntu-latest
  controller_2:
    runs-on: ubuntu-latest
  checks:
    needs: [starter, controller_1, controller_2]
"""


def passed(name, **changes):
    return dict(dict(name=name, status="completed", conclusion="success", app=dict(slug="github-actions")), **changes)


class ProofTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        self.project = self.root / "project"
        self.project.mkdir()
        self.home = self.root / "private/projects/acme"
        self.source = self.root / "source"
        init(self.source)
        git(self.source, "checkout", "-qb", "main")
        git(self.source, "remote", "add", "origin", "https://github.com/acme/starter.git")
        workflow = self.source / ".github/workflows/starter-checks.yml"
        workflow.parent.mkdir(parents=True)
        workflow.write_text(WORKFLOW)
        commit(self.source)
        self.pin = self.merge("one")
        self.requests = []

    def merge(self, text, *, extra=False):
        """Merge a pull request branch. An extra edit makes the merge differ from the tested head."""
        git(self.source, "checkout", "-qb", "topic-" + text)
        (self.source / "app").write_text(text)
        commit(self.source)
        git(self.source, "checkout", "-q", "main")
        git(self.source, "merge", "-q", "--no-ff", "--no-commit", "topic-" + text)
        if extra:
            (self.source / "app").write_text("edited in the merge")
        return commit(self.source)

    def tree(self, revision):
        return git(self.source, "rev-parse", revision + "^{tree}")

    def network(self, answer):
        """Answer each request to GitHub. An exception stands for a failed connection."""
        def respond(request, *args, **options):
            self.requests.append(request)
            if isinstance(answer, Exception):
                raise answer
            return io.BytesIO(answer if isinstance(answer, bytes) else json.dumps(answer).encode())
        return patch.object(urllib.request, "urlopen", side_effect=respond)

    def runs(self, *runs, total=None):
        return dict(total_count=len(runs) if total is None else total, check_runs=list(runs))

    def complete(self):
        return self.runs(passed("starter"), passed("controller_1"), passed("controller_2"))

    def files(self):
        return {path: path.read_bytes() for path in self.root.joinpath("private").rglob("*") if path.is_file()}

    def saved(self, pin=None):
        with self.network(self.complete()):
            local.prove(self.home, self.source, pin or self.pin)
        (path, data), = self.files().items()
        return path, data

    def test_github_proof_for_same_content(self):
        # AC6: the merge has the tested content, and every group passed.
        with self.network(self.complete()):
            proof = local.prove(self.home, self.source, self.pin)
        self.assertEqual(proof["tree"], self.tree(self.pin))
        self.assertEqual(local.saved_proof(self.home, self.tree(self.pin)), proof)
        (path, _), = self.files().items()
        self.assertIn(self.tree(self.pin), path.name)
        self.assertNotIn(self.project, path.parents)
        self.assertNotIn(self.home, path.parents)
        self.assertEqual(path.parent.stat().st_mode & 0o777, 0o700)
        self.assertEqual(path.stat().st_mode & 0o077, 0)
        tested = git(self.source, "rev-parse", self.pin + "^2")
        for request in self.requests:
            url = request if isinstance(request, str) else request.full_url
            self.assertTrue(url.startswith("https://api.github.com/repos/acme/starter/"), url)
            self.assertIn(tested, url)
            headers = {} if isinstance(request, str) else dict(request.header_items())
            self.assertNotIn("authorization", {name.lower() for name in headers})
        self.assertTrue(self.requests)

    def test_github_proof_refusals(self):
        # AC6: anything other than a pass of every group for this content saves nothing.
        one, two = passed("controller_1"), passed("controller_2")
        answers = {
            "missing group": self.runs(one),
            "failed group": self.runs(one, passed("controller_2", conclusion="failure")),
            "skipped group": self.runs(one, passed("controller_2", conclusion="skipped")),
            "unfinished group": self.runs(one, passed("controller_2", status="in_progress", conclusion=None)),
            "other app": self.runs(one, passed("controller_2", app=dict(slug="other-app"))),
            "pass and failure": self.runs(one, two, passed("controller_2", conclusion="failure")),
            "incomplete list": self.runs(one, two, total=101),
            "no network": urllib.error.URLError("offline"),
            "time limit": TimeoutError("slow"),
            "request limit": urllib.error.HTTPError("https://api.github.com", 403, "limit", {}, None),
            "not JSON": b"<html>",
            "other format": [one, two],
            "other fields": dict(total_count=2, check_runs=["controller_1", "controller_2"]),
        }
        for name, answer in answers.items():
            with self.subTest(name), self.network(answer):
                with self.assertRaisesRegex(ValueError, "prove --run"):
                    local.prove(self.home, self.source, self.pin)
                self.assertFalse(self.files())

        edited = self.merge("two", extra=True)
        direct = git(self.source, "rev-parse", "topic-two")
        # GitHub tested this head together with a base that later lost a change.
        git(self.source, "checkout", "-qb", "topic-late")
        (self.source / "late").write_text("late")
        commit(self.source)
        git(self.source, "checkout", "-q", "main")
        (self.source / "base").write_text("base")
        commit(self.source)
        (self.source / "base").unlink()
        commit(self.source)
        git(self.source, "merge", "-q", "--no-ff", "--no-commit", "topic-late")
        behind = commit(self.source)
        self.assertEqual(self.tree(behind), self.tree(behind + "^2"))
        for name, pin in (("other tree", edited), ("no merged pull request", direct), ("head behind base", behind)):
            with self.subTest(name), self.network(self.complete()):
                with self.assertRaisesRegex(ValueError, "prove --run"):
                    local.prove(self.home, self.source, pin)
                self.assertFalse(self.files())

        git(self.source, "remote", "set-url", "origin", "https://example.com/acme/starter.git")
        with self.network(self.complete()), self.assertRaisesRegex(ValueError, "prove --run"):
            local.prove(self.home, self.source, self.pin)
        self.assertFalse(self.files())

    def test_revision_without_groups_has_no_proof(self):
        # AC6: an empty list of required groups cannot pass.
        git(self.source, "checkout", "-qb", "topic-empty")
        (self.source / ".github/workflows/starter-checks.yml").write_text("jobs:\n  starter:\n")
        commit(self.source)
        git(self.source, "checkout", "-q", "main")
        git(self.source, "merge", "-q", "--no-ff", "--no-commit", "topic-empty")
        pin = commit(self.source)
        with self.network(self.complete()), self.assertRaisesRegex(ValueError, "prove --run"):
            local.prove(self.home, self.source, pin)
        self.assertFalse(self.files())

    def test_saved_proof_is_read_without_network(self):
        # AC6: the same content needs one proof, also for another project.
        _, data = self.saved()
        other = self.merge("two")
        self.requests.clear()
        with self.network(urllib.error.URLError("offline")):
            for home in (self.home, self.home.with_name("other")):
                proof = local.prove(home, self.source, self.pin)
                self.assertEqual(proof["tree"], self.tree(self.pin))
            self.assertFalse(self.requests)
            self.assertIsNone(local.saved_proof(self.home, self.tree(other)))
            with self.assertRaisesRegex(ValueError, "prove --run"):
                local.prove(self.home, self.source, other)
        self.assertEqual(list(self.files().values()), [data])

    def test_damaged_proof_does_not_count(self):
        # AC6: a file proves only what it completely states.
        path, data = self.saved()
        tree = self.tree(self.pin)
        record = json.loads(data)
        other = json.dumps(dict(record, tree="0" * len(tree))).encode()
        for name, damage in {"empty": b"", "cut": data[:-5], "list": b"[]", "other tree": other,
                             "no fields": b"{}"}.items():
            with self.subTest(name):
                path.write_bytes(damage)
                self.assertIsNone(local.saved_proof(self.home, tree))
                with self.network(self.complete()):
                    local.prove(self.home, self.source, self.pin)
                self.assertEqual(local.saved_proof(self.home, tree), record)
        path.rename(self.root / "elsewhere")
        path.symlink_to(self.root / "elsewhere")
        self.assertIsNone(local.saved_proof(self.home, tree))
        path.unlink()
        path.write_bytes(data)
        path.parent.chmod(0o777)
        self.assertIsNone(local.saved_proof(self.home, tree))
        path.parent.chmod(0o700)
        self.assertEqual(local.saved_proof(self.home, tree), record)

    def test_failed_save_keeps_the_earlier_proof(self):
        # AC6: a save that fails leaves no partial file.
        self.saved()
        before = self.files()
        other = self.merge("two")
        with self.network(self.complete()), patch.object(os, "replace", side_effect=OSError("full disk")):
            with self.assertRaisesRegex(OSError, "full disk"):
                local.prove(self.home, self.source, other)
        self.assertEqual(self.files(), before)

    def test_prove_command(self):
        # AC6: the setup steps call the command, and it needs no registration.
        argv = ["ctl", "prove", *map(str, (self.home, self.project, self.project)),
                "--source", str(self.source), "--pin", self.pin]
        with patch.object(sys, "argv", argv), self.network(self.complete()):
            proof = local.command_line()
        self.assertEqual(proof["tree"], self.tree(self.pin))
        self.assertFalse(self.home.exists())

    def test_ci_runs_this_file(self):
        # AC6: a project without the starter's own workflow has no such job.
        workflow = ROOT / ".github/workflows/starter-checks.yml"
        if not workflow.exists():
            self.skipTest("not the starter")
        job = workflow.read_text().split("\n  verification:\n")[1].split("\n  lint:\n")[0]
        self.assertIn("run: python3 scripts/test_setup_status.py\n", job)


if __name__ == "__main__":
    unittest.main()
