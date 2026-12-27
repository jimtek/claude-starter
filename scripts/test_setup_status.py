#!/usr/bin/env python3
"""Tests of the setup checks: the proof for the controller's own tests."""
import contextlib
import http.client
import io
import json
import os
from pathlib import Path
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch
import urllib.error
import urllib.request

sys.path.insert(0, str(Path(__file__).resolve().parent))
import anchor_local as local
import setup_status
import test_anchor_local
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


# Each group reports its folder, its process and the tested content. It ends only after both groups started.
GROUPS = """import os, sys, time
from pathlib import Path
shared, group = Path(os.environ["SHARED"]), sys.argv[1]
report = shared / ("pending-" + group)
report.write_text("\\n".join([os.getcwd(), str(os.getpid()), Path("app").read_text()]))
report.rename(shared / group)
limit = time.monotonic() + 10
while not all((shared / name).exists() for name in "12"):
    if time.monotonic() > limit:
        sys.exit("the groups did not run at the same time")
    time.sleep(0.01)
if (shared / "wait").exists():
    time.sleep(60)
if (shared / ("fail-" + group)).exists():
    sys.exit("broken example")
"""


def movable(pin):
    """Return other names of a revision on main. Most of them can name other content a moment later."""
    return "main", "refs/heads/main", "HEAD", "v1", pin[:10], pin.upper(), pin + "~0"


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

    def test_proof_folders_are_private(self):
        # AC6: the proof is the first file of a new computer. Folders that exist keep their permissions.
        before = os.umask(0o022)
        self.addCleanup(os.umask, before)
        existing = self.root / "private"
        existing.mkdir(mode=0o755)
        self.saved()
        self.assertEqual(existing.stat().st_mode & 0o777, 0o755)
        for folder in (self.home.parent, self.home.parent / ".proofs"):
            self.assertEqual(folder.stat().st_mode & 0o777, 0o700, folder)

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
            "cut answer": http.client.IncompleteRead(b"{"),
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
        for name, pin in (("other tree", edited), ("no merged pull request", direct)):
            with self.subTest(name), self.network(self.complete()):
                with self.assertRaisesRegex(ValueError, "prove --run"):
                    local.prove(self.home, self.source, pin)
                self.assertFalse(self.files())

        git(self.source, "remote", "set-url", "origin", "https://example.com/acme/starter.git")
        with self.network(self.complete()), self.assertRaisesRegex(ValueError, "prove --run"):
            local.prove(self.home, self.source, self.pin)
        self.assertFalse(self.files())

    def test_source_address_forms(self):
        # AC6: a source that was cloned in another way has the same proof.
        for number, address in enumerate(("git@github.com:acme/starter.git", "ssh://git@github.com/acme/starter",
                                          "https://user:SECRET@github.com/acme/starter.git")):
            git(self.source, "remote", "set-url", "origin", address)
            with self.subTest(address), self.network(self.complete()):
                home = self.root / f"private-{number}/projects/acme"
                self.assertEqual(local.prove(home, self.source, self.pin)["tree"], self.tree(self.pin))
                self.assertTrue(self.requests.pop().startswith("https://api.github.com/repos/acme/starter/"))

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

    def local_run(self):
        """Merge a revision with runnable groups. Return its pin and the folder of the group reports."""
        shared = self.root / "shared"
        shared.mkdir()
        (self.source / ".github/controller_groups.py").write_text(GROUPS)
        commit(self.source)
        environment = patch.dict(os.environ, SHARED=str(shared))
        environment.start()
        self.addCleanup(environment.stop)
        return self.merge("groups"), shared

    def reports(self, shared):
        """Return the folder, process and content of each group, and clear the reports."""
        found = {}
        for name in "12":
            folder, process, content = (shared / name).read_text().split("\n")
            found[name] = Path(folder), int(process), content
            (shared / name).unlink()
        return found

    def test_local_run_saves_proof(self):
        # AC6: every group runs at the same time, and the proof then needs no network.
        pin, shared = self.local_run()
        argv = ["ctl", "prove", *map(str, (self.home, self.project, self.project)),
                "--source", str(self.source), "--pin", pin, "--run"]
        with self.network(urllib.error.URLError("offline")):
            with patch.object(sys, "argv", argv):
                proof = local.command_line()
            self.assertEqual(proof["tree"], self.tree(pin))
            self.assertEqual(proof["groups"], ["controller_1", "controller_2"])
            self.assertEqual(self.reports(shared).keys(), {"1", "2"})
            self.assertEqual(local.prove(self.home, self.source, pin), proof)
        self.assertFalse(self.requests)
        self.assertFalse(list(shared.iterdir()))

    def test_prove_starts_no_group_by_itself(self):
        # AC6: the user chooses the long run.
        pin, shared = self.local_run()
        with self.network(urllib.error.URLError("offline")), self.assertRaisesRegex(ValueError, "prove --run"):
            local.prove(self.home, self.source, pin)
        self.assertFalse(list(shared.iterdir()))

    def test_failed_group_saves_no_proof(self):
        # AC6: a failure or a stop proves nothing and leaves nothing behind.
        pin, shared = self.local_run()
        (shared / "fail-2").touch()
        with self.assertRaisesRegex(ValueError, "controller_2") as refusal:
            local.prove(self.home, self.source, pin, run=True)
        self.assertNotIn("controller_1", str(refusal.exception))
        self.assertIn("broken example", str(refusal.exception))
        self.assertFalse(self.files())
        for folder, _, _ in self.reports(shared).values():
            self.assertFalse(folder.exists())

        (shared / "fail-2").unlink()
        (shared / "wait").touch()
        command = [sys.executable, "-IS", str(ROOT / "scripts/anchor_local.py"), "prove", str(self.home),
                   str(self.project), str(self.project), "--source", str(self.source), "--pin", pin, "--run"]
        # A closed terminal sends SIGHUP. The groups have their own sessions, so only the command can stop them.
        for number in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
            with self.subTest(signal=number.name):
                child = subprocess.Popen(command, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
                limit = time.monotonic() + 10
                while not all((shared / name).exists() for name in "12"):
                    if child.poll() is not None or time.monotonic() > limit:
                        child.kill()
                        self.fail(child.communicate()[1])
                    time.sleep(0.01)
                child.send_signal(number)
                child.communicate(timeout=10)
                self.assertNotEqual(child.returncode, 0)
                self.assertFalse(self.files())
                for folder, process, _ in self.reports(shared).values():
                    self.assertFalse(folder.exists())
                    with self.assertRaises(ProcessLookupError):
                        os.kill(process, 0)

    def test_local_run_uses_the_approved_revision(self):
        # AC6: later commits and open edits in the source are not part of the approved content.
        pin, shared = self.local_run()
        self.merge("later")
        (self.source / "app").write_text("open edit")
        (self.source / ".github/controller_groups.py").write_text("raise SystemExit('open edit')")
        before = git(self.source, "status", "--porcelain"), git(self.source, "rev-parse", "HEAD")
        proof = local.prove(self.home, self.source, pin, run=True)
        self.assertEqual(proof["tree"], self.tree(pin))
        for folder, _, content in self.reports(shared).values():
            self.assertEqual(content, "groups")
            self.assertNotEqual(folder, self.source)
            self.assertFalse(folder.exists())
        self.assertEqual((git(self.source, "status", "--porcelain"), git(self.source, "rev-parse", "HEAD")), before)

    def test_proof_needs_the_full_hash(self):
        # AC6: a branch that moves during the lookup would give its old content the result of the new content.
        pin, shared = self.local_run()
        git(self.source, "tag", "v1", pin)
        with self.network(self.complete()):
            for known in (False, True):
                if known:
                    local.prove(self.home, self.source, pin)
                before = self.files()
                self.requests.clear()
                for name in movable(pin):
                    for run in (False, True):
                        with self.subTest(name=name, run=run, known=known):
                            with self.assertRaisesRegex(ValueError, "full hash"):
                                local.prove(self.home, self.source, name, run=run)
                            self.assertEqual(self.files(), before)
                self.assertFalse(self.requests)
        self.assertFalse(list(shared.iterdir()))

    def test_ci_runs_this_file(self):
        # AC6: a project without the starter's own workflow has no such job.
        workflow = ROOT / ".github/workflows/starter-checks.yml"
        if not workflow.exists():
            self.skipTest("not the starter")
        job = workflow.read_text().split("\n  verification:\n")[1].split("\n  lint:\n")[0]
        self.assertIn("run: python3 scripts/test_setup_status.py\n", job)


class InstallerTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        self.project, self.team = self.root / "project", self.root / "team"
        self.project.mkdir()
        self.team.mkdir()
        self.source, self.pin = test_anchor_local.LocalTests.distribution(self)
        self.runtime = dict(docker="/bin/echo", socket=str(self.root / "socket"), image="sha256:" + "a" * 64)

    def prove(self, home, pin):
        tree = git(self.source, "rev-parse", pin + "^{tree}")
        local.save_proof(home, dict(version=1, tree=tree, tested=pin, groups=["controller_1"], source="local"))

    def install(self, action, home, team, pin):
        import anchor_worker
        argv = ["ctl", action, *map(str, (home, self.project, team)), "--source", str(self.source), "--pin", pin]
        if action == "migrate":
            argv += ["--mode", "local"]
        profile = {} if action == "upgrade" else dict(runtimes=[self.runtime])
        with patch.object(sys, "argv", argv), patch.object(sys, "stdin", io.StringIO(json.dumps(profile))), \
                patch.object(anchor_worker, "select_runtime", return_value=self.runtime):
            return local.command_line()

    def files(self, home):
        return {path: path.read_bytes() for path in home.rglob("*") if path.is_file()}

    def layouts(self):
        """Yield each installer action with a home. An upgrade starts from an older installation without a proof."""
        for action, team in (("setup", self.project), ("adopt", self.team), ("migrate", self.project),
                             ("migrate", self.team), ("upgrade", self.project), ("upgrade", self.team)):
            home = self.root / f"{action}-{team.name}/projects/acme"
            if action == "upgrade":
                local.configure(home, self.project, team, self.source, self.pin, runtimes=[self.runtime],
                                operation="setup" if team == self.project else "adopt")
            yield action, team, home

    def test_installer_requires_proof(self):
        # AC6: every installer action stops before its first change.
        old = self.pin
        layouts = list(self.layouts())
        (self.source / "app").write_text("next")
        new = commit(self.source)
        for action, team, home in layouts:
            with self.subTest(action=action, layout=team.name):
                before = self.files(home)
                for case in ("no proof", "proof for other content"):
                    if case != "no proof":
                        self.prove(home, old)
                    with self.assertRaisesRegex(ValueError, "prove"):
                        self.install(action, home, team, new)
                    self.assertEqual(self.files(home), before)
                    self.assertEqual(home.exists(), action == "upgrade")

    def test_installer_accepts_proof(self):
        # AC6: the same four actions install the approved revision with its proof.
        layouts = list(self.layouts())
        (self.source / "app").write_text("next")
        new = commit(self.source)
        for action, team, home in layouts:
            with self.subTest(action=action, layout=team.name):
                self.prove(home, new)
                self.assertEqual(self.install(action, home, team, new)["pin"], new)

    def test_proof_needs_the_full_hash(self):
        # AC6: the installer stops before its first change, also with a proof for that content.
        layouts = list(self.layouts())
        git(self.source, "checkout", "-qB", "main")
        (self.source / "app").write_text("next")
        new = commit(self.source)
        git(self.source, "tag", "v1", new)
        for action, team, home in layouts:
            self.prove(home, new)
            before = self.files(home)
            for name in movable(new):
                with self.subTest(action=action, layout=team.name, name=name):
                    with self.assertRaisesRegex(ValueError, "full hash"):
                        self.install(action, home, team, name)
                    self.assertEqual(self.files(home), before)
                    self.assertEqual(home.exists(), action == "upgrade")

    def test_older_installation_continues(self):
        # AC6: a controller from before this rule needs no proof to run.
        for action, team, home in self.layouts():
            if action == "upgrade":
                with self.subTest(layout=team.name):
                    result = subprocess.run(
                        [sys.executable, "-IS", local.status(home, self.project, team)["controller"], "status",
                         *map(str, (home, self.project, team))], capture_output=True, text=True)
                    self.assertEqual(json.loads(result.stdout or "{}").get("pin"), self.pin, result.stderr)
                    self.assertFalse(local.proof_path(home, "x").parent.exists())


IMAGE = "sha256:" + "a" * 64
# STATE holds the condition of the fake tools: contexts, engines, images and a login.
DOCKER = """#!/bin/sh
state='STATE'
echo "$*" >> "$state/docker.log"
engine=$(basename "${DOCKER_HOST:-$(cat "$state/active")}")
case $1 in
  --context) engine=$2; shift 2 ;;
  -H) engine=$(basename "$2"); shift 2 ;;
esac
[ ! -e "$state/hang" ] || exec sleep 30
case "$1 $2" in
  "context ls") cat "$state/contexts"; exit ;;
  "context inspect") case $3 in --*) ;; *) engine=$3 ;; esac; echo "unix://$state/$engine"; exit ;;
esac
[ -e "$state/engine-$engine" ] || exit 1
case "$1 $2" in
  "version "*) echo 29 ;;
  "image inspect") grep -x "$5" "$state/images" ;;
  "run --name")
    case "$*" in
      *" load") rm -rf "$state/copy" && mkdir "$state/copy" && tar -xf - -C "$state/copy" ;;
      *" status "*) mark="$*"; mark=${mark##* status }; echo "${mark%% *} start"; echo "checks ran" >&2; [ ! -e "$state/fail" ] ;;
      *) echo "checks ran" >&2; [ ! -e "$state/fail" ] ;;
    esac ;;
  "rm -f" | "volume create" | "volume rm") ;;
  *) exit 1 ;;
esac
"""
GH = """#!/bin/sh
[ -e 'STATE/login' ]
"""


class Fixture:
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        self.state, tools = self.root / "state", self.root / "tools"
        self.temporary = self.root / "temporary"
        self.temporary.mkdir()
        self.state.mkdir()
        tools.mkdir()
        for name, text in (("docker", DOCKER), ("gh", GH)):
            (tools / name).write_text(text.replace("STATE", str(self.state)))
            (tools / name).chmod(0o755)
        self.tools = tools
        (self.state / "active").write_text("default\n")
        (self.state / "contexts").write_text("default\nother\n")
        (self.state / "images").write_text(IMAGE + "\n")
        for name in ("engine-default", "login"):
            (self.state / name).touch()
        self.project = self.repo("project")
        for change in (patch.dict(os.environ, PATH=f"{tools}:{os.environ['PATH']}", HOME=str(self.root / "user")),
                       patch.object(tempfile, "tempdir", str(self.temporary)),
                       patch.object(setup_status, "PROJECT", self.project)):
            change.start()
            self.addCleanup(change.stop)

    def repo(self, name):
        path = self.root / name
        init(path)
        git(path, "remote", "add", "origin", "https://github.com/acme/app.git")
        (path / "CLAUDE.md").write_text("## Current work\n- Next: /anchor setup\n")
        commit(path)
        return path

    def show(self, *argv):
        """Return the exit code, the status of each part and the complete output."""
        with contextlib.redirect_stdout(io.StringIO()) as output:
            code = setup_status.main(list(argv))
        parts = {}
        for line in output.getvalue().splitlines():
            if line and line[0] in "🟢🔴⚪":
                name, _, rest = line[2:].partition(": ")
                parts[name] = rest.partition(".")[0], rest.partition(". ")[2]
        return code, parts, output.getvalue()

    def colors(self, parts):
        return {name: status for name, (status, _) in parts.items()}

    def companion(self):
        """Give the project a separate code repo, as an adopted project has."""
        team = self.repo("team")
        (self.project / "docs").mkdir()
        (self.project / "docs/adopted-repo.md").write_text("- Code repo: ../team\n- Default branch: `main`.\n")
        commit(self.project)
        return team

    def state_of(self, *repos):
        """Return everything that Git and the disk hold for these repos."""
        return [(git(repo, "status", "--porcelain", "--ignored"), git(repo, "for-each-ref"),
                 (repo / ".git/index").read_bytes(), (repo / ".git/HEAD").read_text(),
                 {path: path.read_bytes() for path in repo.rglob("*") if path.is_file() and ".git" not in path.parts})
                for repo in repos]

    def runtime(self):
        return dict(docker=str(self.tools / "docker"), socket=str(self.state / "default"), image=IMAGE)

    def early(self, *argv):
        return self.show("--early", "--image", IMAGE, *argv)


class StatusTests(Fixture, unittest.TestCase):
    def test_redirected_progress_before_completion(self):
        output = self.root / "status.txt"
        container = "Project checks in the review container"
        computer = "Project checks on this computer"
        repair = "Restore the worker image and retry."
        private = self.root / "private" / "container.log"

        def held(**options):
            current = output.read_text()
            self.assertIn(container, current)
            self.assertIn(repair, current)
            self.assertIn(computer, current)
            self.assertNotIn(str(private), current)
            self.assertNotIn("Setup incomplete", current)
            deadline = time.monotonic() + 2
            while "still running" not in output.read_text() and time.monotonic() < deadline:
                time.sleep(0.01)
            self.assertIn("still running", output.read_text())
            return "green", "Readiness checks succeeded."

        with patch.object(setup_status, "check_container", return_value=("red", f"Read {private}. {repair}")), \
                patch.object(setup_status, "check_computer", side_effect=held), \
                patch.object(setup_status, "PROGRESS_INTERVAL", 0.02, create=True), \
                patch.object(setup_status, "check_repo", return_value=("green", "Repo exists.")), \
                output.open("w") as stream, contextlib.redirect_stdout(stream):
            code = setup_status.main(["--upgrade", "--image", IMAGE])
        text = output.read_text()
        self.assertEqual(code, 1)
        self.assertEqual([l[2:].split(": ")[0] for l in text.splitlines() if l.startswith(("🟢", "🔴", "⚪"))],
                         list(PARTS))
        self.assertIn("elapsed", text.lower())
        self.assertIn("Setup incomplete", text)
        self.assertEqual(text.splitlines()[-1], "Next: unchanged")

    @staticmethod
    def run_stages(runtime, tree, directory, checks):
        for command in checks:
            subprocess.run(command, cwd=tree / directory, stdout=sys.stderr, stderr=sys.stderr, check=True)

    def test_setup_failure_before_runner(self):
        runner = self.project / "scripts/run-checks.sh"
        runner.parent.mkdir()
        calls = self.state / "project-started"
        runner.write_text(f'#!/bin/sh\necho started >> "{calls}"\n')
        runner.chmod(0o755)
        out = self.root / "progress.txt"
        ready = ["sh", "-c", "echo ready"]
        fail = ["sh", "-c", "echo private-setup-detail; echo '== project level: full'; exit 7"]

        def held(**kwargs):
            report = out.read_text()
            row, = [line.lower() for line in report.splitlines() if "review container —" in line]
            self.assertNotIn("private-setup-detail", report)
            if failing:
                self.assertFalse(calls.exists())
                self.assertIn("setup", row)
                self.assertIn("retry", row)
                self.assertNotIn("full checks", row)
            else:
                self.assertIn("full checks", row)
                self.assertEqual(calls.read_text().splitlines(), ["started"])
                calls.unlink()
            return "green", "Full checks succeeded."

        with patch.object(setup_status, "review_worker") as worker, \
                patch.object(setup_status, "check_computer", side_effect=held), \
                patch.object(setup_status, "check_repo", return_value=("green", "ok")), \
                patch.object(setup_status, "check_controller", return_value=("green", "ok")), \
                patch.object(setup_status, "check_proof", return_value=("green", "ok")):
            worker.return_value.run_container.side_effect = self.run_stages
            for steps in ([fail, ready], [ready, fail], [fail], [ready], []):
                failing = fail in steps
                runtime = dict(self.runtime(), setup=steps)
                with patch.object(setup_status, "saved", return_value=[runtime]), \
                        out.open("w") as stream, contextlib.redirect_stdout(stream):
                    status = setup_status.main(["--full", "--upgrade"])
                self.assertEqual(status, int(failing))
                self.assertIn("8 parts,", out.read_text())
                self.assertIn("elapsed", out.read_text())
                self.assertEqual(out.read_text().splitlines()[-1], "Next: unchanged")
        self.assertTrue(any("private-setup-detail" in f.read_text() for f in self.temporary.rglob("*.log")))

        runner.chmod(0o644)
        status, detail = setup_status.check_computer(full=True)
        self.assertEqual(status, "red")
        self.assertNotIn("full checks", str(detail).lower())
        runner.chmod(0o755)
        self.assertEqual(setup_status.check_computer(full=True)[0], "green")

    def legacy_rows(self, history, setup, *args):
        runtime = dict(self.runtime(), setup=setup)
        with patch.object(setup_status, "review_worker") as worker, \
                patch.object(setup_status, "status_history", return_value=history), \
                patch.object(setup_status, "saved", return_value=[runtime]), \
                patch.object(setup_status, "check_repo", return_value=("green", "ok")), \
                patch.object(setup_status, "check_controller", return_value=("green", "ok")), \
                patch.object(setup_status, "check_proof", return_value=("green", "ok")):
            def offline(*values):
                with patch.dict(os.environ, ANCHOR_PATH_HISTORY=json.dumps(history)):
                    self.run_stages(*values)
            worker.return_value.run_container.side_effect = offline
            code, parts, output = self.show(*args)
            self.assertEqual(tuple(parts), PARTS)
            if "--upgrade" in args:
                self.assertTrue(output.rstrip().endswith("Next: unchanged"))
            return code, [parts[key] for key in PARTS[:2]]

    def test_adapted_runner_startup(self):
        runner = self.project / "scripts/run-checks.sh"
        runner.parent.mkdir()
        checker = runner.with_name("check-starter.sh")
        checker.write_text("#!/bin/sh\nexit 0\n")
        checker.chmod(0o755)
        calls = self.state / "started"
        runner.write_text(f'#!/bin/sh\necho started >> "{calls}"\n')
        setup = [["sh", "-c", "echo ready"]] * 2
        for history in ([{"paths": ["tests/**"]}], None):
            for steps in (setup, []):
                calls.unlink(missing_ok=True)
                runner.chmod(0o644)
                code, rows = self.legacy_rows(history, steps, "--full")
                self.assertEqual(code, 1)
                self.assertFalse(calls.exists())
                for color, detail in rows:
                    self.assertEqual(color, "red")
                    self.assertIn("startup", detail.lower())
                    self.assertNotIn("full checks", detail.lower())
                runner.chmod(0o755)
                code, rows = self.legacy_rows(history, steps, "--full")
                self.assertEqual(code, 0, rows)
                self.assertEqual(calls.read_text().splitlines(), ["started"] * 2)
                for color, detail in rows:
                    self.assertIn("full checks", detail.lower())
        calls.unlink()
        checker.write_text("#!/bin/sh\nexit 1\n")
        code, rows = self.legacy_rows([{"paths": ["tests/**"]}], [], "--upgrade")
        self.assertEqual(code, 1)
        self.assertFalse(calls.exists())
        self.assertTrue(all("validation" in message.lower() for _, message in rows))

    def test_stage_follows_the_start_mark(self):
        # A row names the stage that the table observed. Only the start mark shows that the runner
        # started. The exit status says pass or fail and nothing else.
        runner = self.project / "scripts/run-checks.sh"
        runner.parent.mkdir()
        checker = runner.with_name("check-starter.sh")
        checker.write_text("#!/bin/sh\nexit 0\n")
        checker.chmod(0o755)
        calls = self.state / "started"
        begin = f'echo started >> "{calls}"\n'
        level = 'level=full\n[ "${1-}" != --readiness ] || level=readiness\n'
        kinds = {"older": begin + "sh -c 'echo == project level: readiness'\n",
                 "readiness": "# anchor-readiness-v1\n" + begin + level + 'echo "== project level: $level"\n',
                 "reporting": "# anchor-report-v1\n# anchor-readiness-v1\n" + begin + level
                              + 'printf \'\\n%s %s\\n\' "$ANCHOR_STATUS_REPORT" "$level"\n'
                              + "sh -c 'echo == project level: none'\n"}
        history = [{"paths": ["tests/**"]}]
        ready = ["sh", "-c", "echo ready"]
        noise = ["sh", "-c", "echo '== project level: full'; echo '== project level: readiness'"]
        levels = ("full checks", "readiness checks")

        def write(kind, status=0):
            runner.write_text("#!/bin/sh\n" + kinds[kind] + f"exit {status}\n")
            runner.chmod(0o755)

        def expected(kind, args):
            return "full checks" if kind == "older" or "--full" in args else "readiness checks"

        def starts():
            found = calls.read_text().splitlines() if calls.exists() else []
            calls.unlink(missing_ok=True)
            return len(found)

        # After a recorded start, each exit status belongs to the level that ran.
        wrong = []
        for kind in kinds:
            for status in (1, 2, 125, 126, 127):
                write(kind, status)
                for versions in (None, history):
                    for steps in ([], [noise], [noise, ready]):
                        for args in ([], ["--full"]):
                            code, rows = self.legacy_rows(versions, steps, *args)
                            case = kind, status, bool(versions), len(steps), args
                            self.assertEqual((code, starts()), (1, 2), case)
                            for row, (color, detail) in zip(("computer", "container"), rows):
                                text = detail.lower()
                                if color != "red" or expected(kind, args) not in text or "startup" in text:
                                    wrong.append((*case, row, detail[:60]))
        self.assertEqual(wrong, [])

        # Without a start no row names a level. A runner that cannot start is reported as such.
        for kind in ("older", "reporting"):
            for versions in (None, history):
                for steps in ([], [ready]):
                    for fault in ("missing", "not executable"):
                        write(kind)
                        runner.unlink() if fault == "missing" else runner.chmod(0o644)
                        code, rows = self.legacy_rows(versions, steps, "--full")
                        case = kind, bool(versions), len(steps), fault
                        self.assertEqual((code, starts()), (1, 0), case)
                        for color, detail in rows:
                            self.assertEqual(color, "red", case)
                            self.assertIn("runner startup", detail.lower(), case)
                            self.assertFalse([name for name in levels if name in detail.lower()], (case, detail))
                    # After the repair the same fixture gives two green rows.
                    write(kind)
                    code, rows = self.legacy_rows(versions, steps, "--full")
                    self.assertEqual((code, starts()), (0, 2), (kind, bool(versions), len(steps), rows))
        # A failed setup command stops the container row before the runner.
        write("older")
        fail = ["sh", "-c", "echo '== project level: full'; exit 7"]
        code, rows = self.legacy_rows(None, [ready, fail], "--full")
        self.assertEqual((code, starts(), rows[0][0], rows[1][0]), (1, 1, "green", "red"))
        self.assertIn("worker setup", rows[1][1].lower())
        self.assertFalse([name for name in levels if name in rows[1][1].lower()])
        # A failed validation is its own stage.
        checker.write_text("#!/bin/sh\necho '== project level: full'\nexit 1\n")
        code, rows = self.legacy_rows(history, [], "--full")
        self.assertEqual((code, starts()), (1, 0))
        for color, detail in rows:
            self.assertIn("portable validation", detail.lower())
            self.assertFalse([name for name in levels if name in detail.lower()])
        checker.write_text("#!/bin/sh\nexit 0\n")
        # A worker that fails before the runner shows no start, whatever its exit status is.
        for kind in ("older", "reporting"):
            write(kind)
            for problem in (OSError("no engine"), subprocess.CalledProcessError(125, "docker"),
                            subprocess.CalledProcessError(1, "docker"), subprocess.CalledProcessError(2, "docker"),
                            ValueError("verify worker cleanup before retrying")):
                with patch.object(setup_status, "review_worker") as worker:
                    worker.return_value.run_container.side_effect = problem
                    color, detail = setup_status.check_container(self.project, self.runtime())
                case = kind, repr(problem)
                self.assertEqual((color, starts()), ("red", 0), case)
                self.assertIn("worker", detail.lower(), case)
                self.assertFalse([name for name in levels if name in detail.lower()], (case, detail))

        # A successful run is green at the level that ran. Level text from setup and child commands changes no label.
        for kind in kinds:
            write(kind)
            for versions in (None, history):
                for steps in ([], [noise]):
                    for args in ([], ["--upgrade"], ["--full"], ["--full", "--upgrade"]):
                        code, rows = self.legacy_rows(versions, steps, *args)
                        case = kind, bool(versions), len(steps), args
                        self.assertEqual((code, starts()), (0, 2), (case, rows))
                        for color, detail in rows:
                            self.assertEqual(color, "green", case)
                            self.assertIn(expected(kind, args), detail.lower(), case)

        # Kept limit: after the start mark each failure is reported at the level that ran.
        runner.write_text("#!/nonexistent/interpreter\n")
        runner.chmod(0o755)
        code, rows = self.legacy_rows(None, [], "--full")
        self.assertEqual(code, 1)
        self.assertIn("runner startup", rows[0][1].lower())
        self.assertIn("full checks", rows[1][1].lower())
        write("older")

        def cleanup_fails(*values):
            self.run_stages(*values)
            raise ValueError("verify worker cleanup before retrying")

        with patch.object(setup_status, "review_worker") as worker:
            worker.return_value.run_container.side_effect = cleanup_fails
            color, detail = setup_status.check_container(self.project, self.runtime())
        self.assertEqual((color, starts()), ("red", 1))
        self.assertIn("full checks", detail.lower())

    def test_full_only_runner_ignores_child_levels(self):
        runner = self.project / "scripts/run-checks.sh"
        runner.parent.mkdir()
        checker = runner.with_name("check-starter.sh")
        checker.write_text("#!/bin/sh\nexit 0\n")
        checker.chmod(0o755)
        noise = ["sh", "-c", "echo '== project level: readiness'"]
        for history in (None, [{"paths": ["tests/**"]}]):
            for args in ([], ["--upgrade"], ["--full"], ["--full", "--upgrade"]):
                for status in (1, 0):
                    runner.write_text(f"#!/bin/sh\nsh -c 'echo == project level: readiness'\nexit {status}\n")
                    runner.chmod(0o755)
                    code, rows = self.legacy_rows(history, [noise], *args)
                    self.assertEqual(code, status, rows)
                    for color, message in rows:
                        self.assertEqual(color, "red" if status else "green")
                        self.assertIn("full checks", message.lower())
                        self.assertNotIn("readiness", message.lower())

    def test_runner_level_after_setup_output(self):
        runner = self.project / "scripts/run-checks.sh"
        runner.parent.mkdir()
        template = (ROOT / "scripts/run-checks.sh").read_text()
        with patch.object(setup_status, "review_worker") as worker:
            worker.return_value.run_container.side_effect = self.run_stages
            for smoke, full, level in ((None, False, "full"), ("", False, "full"),
                                       ("true", False, "readiness"), ("true", True, "full"),
                                       ("legacy", False, "full")):
                opposite = "full" if level == "readiness" else "readiness"
                noise = ["sh", "-c", f"echo '== project level: {opposite}'"]
                for fail in (True, False):
                    command = "false" if fail else "true"
                    body = template.replace("{{TEST_COMMAND}}", command)
                    if smoke is not None:
                        body = body.replace("{{SMOKE_COMMAND}}", command if smoke else "")
                    runner.write_text("#!/bin/sh\n" + command + "\n" if smoke == "legacy" else
                                      "".join(line for line in body.splitlines(True) if "{{" not in line))
                    runner.chmod(0o755)
                    runtime = dict(self.runtime(), setup=[noise, ["sh", "-c", "echo ready"]])
                    status, detail = setup_status.check_container(self.project, runtime, full=full)
                    self.assertEqual(status, "red" if fail else "green", detail)
                    self.assertIn(level + " checks", detail.lower())
                    self.assertNotIn(opposite + " checks", detail.lower())
        runner.write_text(template.replace("{{TEST_COMMAND}}", "true"))
        checker = runner.with_name("check-starter.sh")
        checker.write_text("#!/bin/sh\necho '== project level: full'\nexit 2\n")
        checker.chmod(0o755)
        status, detail = setup_status.check_computer(full=True)
        self.assertEqual(status, "red")
        self.assertIn("validation", detail.lower())
        self.assertNotIn("full checks", detail.lower())

    def test_level_before_next_check(self):
        out = self.root / "progress.txt"
        runner = self.project / "scripts/run-checks.sh"
        runner.parent.mkdir()
        template = (ROOT / "scripts/run-checks.sh").read_text()
        def snapshot(runtime, tree, directory, checks):
            first = out.read_text().lower()
            self.assertIn("requested level: " + requested, first)
            for name in ("docker", "github login", "worker image"):
                self.assertIn(name + " — green", first)
            subprocess.run(checks[-1], cwd=tree / directory, stdout=sys.stderr,
                           stderr=sys.stderr, check=True)

        def held(**kwargs):
            text = out.read_text().lower()
            lines = [l for l in text.splitlines() if "review container —" in l]
            self.assertEqual(len(lines), 1)
            self.assertIn(level + " checks", lines[0])
            self.assertIn(verdict, lines[0])
            self.assertNotIn("setup complete", text)
            return "green", "Full checks succeeded here."

        with patch.object(setup_status, "review_worker") as worker, \
                patch.object(setup_status, "check_computer", side_effect=held), \
                patch.object(setup_status, "check_repo", return_value=("green", "Available.")), \
                patch.object(setup_status, "check_controller", return_value=("green", "Installed.")), \
                patch.object(setup_status, "check_proof", return_value=("green", "Verified.")):
            worker.return_value.run_container.side_effect = snapshot
            for options, smoke, level, verdict in [
                    ([], "true", "readiness", "green"), (["--full"], "true", "full", "green"),
                    (["--upgrade"], "", "full", "green"), ([], None, "full", "green"),
                    ([], "old", "full", "green"), (["--upgrade"], "false", "readiness", "red"),
                    (["--upgrade"], "true", "readiness", "green")]:
                requested = "full" if "--full" in options else "readiness"
                text = template.replace("{{TEST_COMMAND}}", "true")
                if smoke is not None:
                    text = text.replace("{{SMOKE_COMMAND}}", smoke)
                runner.write_text("#!/bin/sh\nexit 0\n" if smoke == "old" else
                                  "".join(l for l in text.splitlines(True) if "{{" not in l))
                runner.chmod(0o755)
                with out.open("w") as stream, contextlib.redirect_stdout(stream):
                    code = setup_status.main(["--image", IMAGE, *options])
                self.assertEqual(code, int(verdict == "red"))
                next_step = "unchanged" if "--upgrade" in options else "/anchor brief"
                self.assertEqual(out.read_text().splitlines()[-1], f"Next: {next_step}")

    def test_private_details_stay_local(self):
        private = str(self.root / "private socket")
        missing = self.root / "absent-team"
        runtime = dict(self.runtime(), socket=private)
        failed = setup_status.check_docker(runtime, None)
        self.assertIn(private, failed[0][1])
        self.assertIn(str(missing), setup_status.check_repo(missing, None)[1])
        (self.state / "login").unlink()
        out = self.root / "redirected.txt"
        def held(**kwargs):
            text = out.read_text()
            self.assertNotIn(private, text)
            self.assertIn("Start", text)
            self.assertIn("gh auth login", text)
            self.assertIn("Worker image", text)
            self.assertNotIn("Full checks succeeded", text)
            return "green", "Full checks succeeded here."

        with patch.object(setup_status, "team_repo", return_value=missing), \
                patch.object(setup_status, "check_docker", return_value=failed), \
                patch.object(setup_status, "check_container") as dispatch, \
                patch.object(setup_status, "check_computer", side_effect=held), \
                out.open("w") as stream, contextlib.redirect_stdout(stream):
            self.assertEqual(setup_status.main(["--upgrade"]), 1)
            dispatch.assert_not_called()
        report = out.read_text()
        self.assertNotIn(str(self.root), report)
        self.assertIn("/anchor setup", report)
        self.assertIn("Setup incomplete", report)
        self.assertIn("Next: unchanged", report)
        self.assertTrue(any(private in p.read_text() for p in self.temporary.rglob("*.log")))

    def test_early_missing_parts(self):
        # AC1: each missing part is red with its repair, and the others stay green.
        green = {"Docker": "green", "GitHub login": "green", "Worker image": "green"}
        code, parts, _ = self.early()
        self.assertEqual((code, self.colors(parts)), (0, green))

        (self.state / "login").unlink()
        code, parts, _ = self.early()
        self.assertEqual((code, self.colors(parts)), (1, dict(green, **{"GitHub login": "red"})))
        self.assertIn("gh auth login", parts["GitHub login"][1])
        (self.state / "login").touch()

        (self.state / "images").write_text("")
        for argv in (["--early", "--image", IMAGE], ["--early"], ["--early", "--image", "worker:latest"]):
            with self.subTest(argv=argv):
                code, parts, _ = self.show(*argv)
                self.assertEqual((code, self.colors(parts)), (1, dict(green, **{"Worker image": "red"})))
                self.assertIn("docs/workflow.md", parts["Worker image"][1])

        (self.state / "engine-default").unlink()
        code, parts, _ = self.early()
        self.assertEqual((code, self.colors(parts)), (1, dict(green, Docker="red", **{"Worker image": "red"})))
        self.assertIn("Start it", parts["Docker"][1])
        self.assertIn("Docker", parts["Worker image"][1])

        # A system folder can hold a real Docker, as on GitHub's runner. Leave only Git.
        only_git = self.root / "only-git"
        only_git.mkdir()
        (only_git / "git").symlink_to(shutil.which("git"))
        with patch.dict(os.environ, PATH=str(only_git)):
            code, parts, _ = self.early()
        self.assertEqual((code, self.colors(parts)), (1, dict.fromkeys(green, "red")))
        self.assertIn("Install", parts["Docker"][1])

    def test_other_docker_context_is_named(self):
        # AC1: the user approves the working context. The active one stays selected.
        (self.state / "engine-default").rename(self.state / "engine-other")
        code, parts, _ = self.early()
        self.assertEqual((code, parts["Docker"][0]), (1, "red"))
        self.assertIn("--context other", parts["Docker"][1])
        code, parts, _ = self.early("--context", "other")
        self.assertEqual((code, parts["Docker"][0], parts["Worker image"][0]), (0, "green", "green"))
        self.assertNotIn("context use", (self.state / "docker.log").read_text())

    def test_tool_without_an_answer(self):
        # AC1: a tool that hangs is red, and the other parts still appear.
        (self.state / "hang").touch()
        with patch.object(setup_status, "LIMIT", 0.5):
            code, parts, _ = self.early()
        self.assertEqual((code, parts["Docker"][0], parts["GitHub login"][0]), (1, "red", "green"))

    def test_unreadable_answer(self):
        # AC4: an answer that is not text cannot verify a part.
        self.assertIsNone(setup_status.ask("printf", "\\377"))

    def test_github_address_forms(self):
        # AC4: every form of a GitHub address needs the login. No other host does.
        github = ("https://github.com/a/b.git", "https://github.com/a/b", "https://github.com/a/b/",
                  "https://user@github.com/a/b.git", "https://user:SECRET@github.com/a/b.git",
                  "https://GitHub.com/A/B.git", "https://www.github.com/a/b", "git@github.com:a/b.git",
                  "github.com:a/b.git", "ssh://git@github.com/a/b.git", "ssh://git@github.com:22/a/b.git",
                  "ssh://git@ssh.github.com:443/a/b.git", "git://github.com/a/b.git")
        others = ("https://gitlab.com/a/b.git", "https://notgithub.com/a/b.git",
                  "https://github.com.example.org/a/b.git", "https://github.example.org/a/b.git",
                  "https://gitlab.com/github.com/b.git", "git@gitlab.com:github.com/b.git", "/srv/git/b.git")
        for expected, addresses in (("green", github), ("not used", others)):
            for address in addresses:
                with self.subTest(address):
                    self.assertEqual(setup_status.check_login(address)[0], expected)

    def test_early_check_changes_nothing(self):
        # AC1: the check reads the project and the tools only.
        def state():
            return {path: path.read_bytes() for path in self.root.rglob("*")
                    if path.is_file() and path.name != "docker.log"}
        before = state()
        self.early()
        self.assertEqual(state(), before)

    def test_clean_copy_contents(self):
        # AC3: the copy has what a commit of everything would hold, and nothing else.
        for repo in (self.project, self.companion()):
            with self.subTest(repo=repo.name):
                for name in ("changed", "deleted", "removed"):
                    (repo / name).write_text("old")
                (repo / ".gitignore").write_text(".venv/\n")
                commit(repo)
                git(repo, "update-ref", "refs/remotes/origin/main", "HEAD")
                (repo / "changed").write_text("new")
                (repo / "deleted").unlink()
                git(repo, "rm", "-q", "--cached", "removed")
                (repo / "removed").unlink()
                (repo / "folder with space").mkdir()
                script = repo / "folder with space/new"
                script.write_text("new")
                script.chmod(0o755)
                (repo / "link").symlink_to("changed")
                (repo / ".venv/bin").mkdir(parents=True)
                (repo / ".venv/bin/tool").touch()
                before = self.state_of(repo)
                copy = self.root / ("copy-" + repo.name)
                setup_status.clean_copy(repo, copy)
                expected = {".gitignore", "CLAUDE.md", "changed", "folder with space/new", "link"}
                found = {str(path.relative_to(copy)) for path in copy.rglob("*")
                         if not path.is_dir() and ".git" not in path.relative_to(copy).parts}
                self.assertEqual(found - {"docs/adopted-repo.md"}, expected)
                self.assertEqual((copy / "changed").read_text(), "new")
                self.assertTrue((copy / "link").is_symlink())
                self.assertTrue(os.access(copy / "folder with space/new", os.X_OK))
                self.assertEqual(git(copy, "rev-parse", "HEAD"), git(repo, "rev-parse", "HEAD"))
                self.assertEqual(git(copy, "rev-parse", "refs/remotes/origin/main"), git(repo, "rev-parse", "HEAD"))
                self.assertEqual(self.state_of(repo), before)

    def test_container_check_result(self):
        # AC3: the exit code of the project checks in the container decides.
        for team in (self.project, self.companion()):
            with self.subTest(team=team.name):
                (team / "open edit").write_text("new")
                before = self.state_of(self.project, team)
                (self.state / "docker.log").write_text("")
                self.assertEqual(setup_status.check_container(team, self.runtime())[0], "green")
                log = (self.state / "docker.log").read_text().splitlines()
                checks, = [line for line in log if "run-checks.sh" in line]
                self.assertIn("--network=none", checks)
                self.assertIn(IMAGE, checks)
                copy = self.state / "copy/tree"
                where = checks.split("-w /work/tree/")[1].split(" ")[0]
                self.assertTrue((copy / where / "CLAUDE.md").is_file())
                if team != self.project:
                    self.assertTrue((copy / where / "../team/open edit").resolve().is_file())
                (self.state / "fail").touch()
                status, text = setup_status.check_container(team, self.runtime())
                self.assertEqual(status, "red")
                self.assertIn("by name", text)
                report = Path(text.split("Read ")[1].split(".log")[0] + ".log")
                self.assertIn("checks ran", report.read_text())
                (self.state / "fail").unlink()
                self.assertEqual(self.state_of(self.project, team), before)

    def test_container_check_removes_its_copy(self):
        # AC3: a pass and a failure leave no copy of the project behind.
        setup_status.check_container(self.project, self.runtime())
        self.assertEqual(list(self.temporary.iterdir()), [])
        (self.state / "fail").touch()
        setup_status.check_container(self.project, self.runtime())
        log, = [path for path in self.temporary.rglob("*") if path.is_file()]
        self.assertEqual(log.name, "container.log")


PARTS = ("Project checks on this computer", "Project checks in the review container", "Repo", "GitHub login",
         "Docker", "Worker image", "Proof for the controller's own tests", "Installed controller")


class TableTests(Fixture, unittest.TestCase):
    """Run the complete table on an installed project."""

    def setUp(self):
        super().setUp()
        self.remote = self.root / "remote.git"
        subprocess.run(["git", "init", "-q", "--bare", self.remote], check=True)
        rewrite = f"url.{self.remote}.insteadOf"
        for repo in (self.project, self.companion()):
            git(repo, "config", rewrite, "https://github.com/acme/app.git")
            (repo / "scripts").mkdir()
            (repo / "scripts/run-checks.sh").write_text("#!/bin/sh\n[ ! -e '%s/broken' ]\n" % self.state)
            (repo / "scripts/run-checks.sh").chmod(0o755)
            commit(repo)
        self.adopted = (self.project / "docs/adopted-repo.md").read_text()
        self.source, _ = test_anchor_local.LocalTests.distribution(self)
        # The installed worker has its own limits, as a controller with a local change has.
        worker = (ROOT / "scripts/anchor_worker.py").read_text()
        (self.source / "scripts/anchor_worker.py").write_text(worker.replace("--cpus=2", "--cpus=8"))
        self.pin = commit(self.source)
        github = patch.object(local, "github_groups", side_effect=ValueError("no pass"))
        self.github = github.start()
        self.addCleanup(github.stop)

    def layout(self, companion, *, mode="local", proof=True):
        """Install the controller for a standalone project or a companion."""
        record = self.project / "docs/adopted-repo.md"
        if companion:
            record.write_text(self.adopted)
        else:
            record.unlink(missing_ok=True)
        team = self.root / "team" if companion else self.project
        home = self.root / f"user/.local/share/anchor/projects/{team.name}-{mode}"
        local.configure(home, self.project, team, self.source, self.pin, operation="adopt" if companion else "setup",
                        runtimes=[self.runtime()], mode=mode,
                        github=dict(gh=str(self.tools / "gh"), destination="https://github.com/acme/app.git"))
        if proof:
            tree = git(self.source, "rev-parse", self.pin + "^{tree}")
            local.save_proof(home, dict(version=1, tree=tree, tested=self.pin, groups=["one"], source="local"))
        return home, team

    def table(self, *argv):
        code, parts, text = self.show(*argv)
        self.assertEqual(tuple(parts), PARTS)
        for name, (status, repair) in parts.items():
            self.assertTrue(repair, name)
        red = {name for name, (status, _) in parts.items() if status == "red"}
        self.assertEqual(code, 1 if red else 0)
        self.assertIn("Setup incomplete" if red else "Setup complete", text)
        return red, parts, text.splitlines()[-1]

    def test_each_part_red(self):
        # AC4: one part is missing or failed at a time. A part that depends on it names it.
        computer, container, repo, login, docker, image, proof, controller = PARTS
        home, _ = self.layout(False)
        self.assertEqual(self.table()[0], set())

        def moved(path):
            path.rename(path.with_name("moved"))
            return lambda: path.with_name("moved").rename(path)

        def written(path, text):
            before = path.read_bytes() if path.exists() else None
            path.write_text(text)
            return lambda: path.unlink() if before is None else path.write_bytes(before)

        def origin(url):
            git(self.project, "remote", "set-url", "origin", url)
            return lambda: git(self.project, "remote", "set-url", "origin", "https://github.com/acme/app.git")

        tree = git(self.source, "rev-parse", self.pin + "^{tree}")
        tools = json.loads((home / "github.json").read_text())
        cases = {
            "broken check": (lambda: written(self.state / "broken", ""), {computer}, "run-checks.sh"),
            "container": (lambda: written(self.state / "fail", ""), {container}, "by name"),
            "repo is gone": (lambda: moved(self.remote), {repo}, "access"),
            "starter": (lambda: origin("https://github.com/jimtek/claude-starter.git"), {repo}, "own repo"),
            "login": (lambda: moved(self.state / "login"), {login}, "gh auth login"),
            "docker": (lambda: moved(self.state / "engine-default"), {docker, image, container}, "Docker"),
            "image": (lambda: written(self.state / "images", ""), {image, container}, "worker image"),
            "proof": (lambda: moved(local.proof_path(home, tree)), {proof}, "prove --run"),
            "controller": (lambda: written(home / "current", "{}"), {controller, proof}, "controller"),
            "moved tool": (lambda: written(home / "github.json", json.dumps(dict(tools, gh="/missing/gh"))),
                           {controller}, "/missing/gh"),
            "moved docker": (lambda: written(home / "runtimes.json", json.dumps(
                [dict(self.runtime(), docker="/missing/docker")])), {controller}, "/missing/docker"),
        }
        for name, (damage, expected, repair) in cases.items():
            with self.subTest(name):
                restore = damage()
                red, parts, _ = self.table()
                self.assertEqual(red, expected)
                for part in red:
                    message = parts[part][1]
                    if name in ("moved tool", "moved docker"):
                        self.assertNotIn(repair, message)
                        self.assertIn(Path(repair).name, message.lower())
                        message = setup_status.check_controller(home, self.project)[1]
                    self.assertRegex(message.lower(), "(?i)" + repair.replace("worker image", "image"))
                restore()
        # The same part was green before, so an earlier result does not count.
        self.assertEqual(self.table()[0], set())
        git(self.project, "remote", "remove", "origin")
        self.assertEqual(self.table()[0], {repo})

    def test_project_without_a_controller(self):
        # AC4: before the installation, the approved image and context come from the command.
        (self.project / "docs/adopted-repo.md").unlink()
        commit(self.project)
        red, _, _ = self.table("--image", IMAGE)
        self.assertEqual(red, set(PARTS[6:]))
        (self.state / "engine-default").rename(self.state / "engine-other")
        red, _, _ = self.table("--image", IMAGE, "--context", "other")
        self.assertEqual(red, set(PARTS[6:]))

    def test_repo_line_names_the_repair(self):
        # AC4: the repair fits the layout. An address can hold a token, so the table never shows it.
        self.layout(False)
        repo, address = PARTS[2], "https://user:SECRET@github.com/acme/app.git"
        git(self.project, "remote", "set-url", "origin", address)
        git(self.project, "config", "--add", f"url.{self.remote}.insteadOf", address)
        self.assertEqual(self.table()[0], set())
        self.remote.rename(self.root / "moved")
        _, parts, text = self.show()
        self.assertEqual(parts[repo][0], "red")
        self.assertNotIn("SECRET", text)
        (self.root / "moved").rename(self.remote)

        starter = "https://gitlab.com/acme/starter.git"
        (self.project / ".anchor").mkdir()
        (self.project / ".anchor/starter.json").write_text(json.dumps(dict(source=starter)))
        self.assertEqual(setup_status.check_repo(self.project, "https://gitlab.com/acme/app.git")[0], "green")
        self.assertIn("starter itself", setup_status.check_repo(self.project, starter)[1])

        _, team = self.layout(True)
        git(team, "remote", "remove", "origin")
        status, text = self.show()[1][repo]
        self.assertEqual(status, "red")
        self.assertIn("team", text)
        self.assertNotIn("/anchor setup", text)
        team.rename(self.root / "moved-team")
        status, text = self.show()[1][repo]
        self.assertEqual(status, "red")
        self.assertIn(str(team), setup_status.check_repo(team, None)[1])
        self.assertNotIn(str(team), text)
        self.assertIn("/anchor setup", text)

    def pending_table(self, operation):
        home, team = self.layout(True)
        adopted = self.project / "docs/adopted-repo.md"
        if operation == "adopt":
            adopted.unlink()
            commit(self.project)
            adopted.write_text(self.adopted)
        path = f"/{team}/tests/**"
        (self.project / "CLAUDE.md").write_text(f"- Next: /anchor setup\n- Test paths: {path}\n")
        settings = self.project / ".claude/settings.json"
        settings.parent.mkdir()
        settings.write_text(json.dumps(dict(permissions=dict(ask=[f"Edit({path})"]))))
        pending = home / "host-inputs/pending-status.json"
        pending.parent.mkdir(mode=0o700)
        pending.write_text(json.dumps(setup_status.pending_inputs(self.project, team, operation)))
        for change in (patch.dict(os.environ, ANCHOR_PENDING_STATUS=operation),
                       patch.object(setup_status, "check_controller", return_value=("green", "ready")),
                       patch.object(setup_status, "check_repo", return_value=("green", "ready")),
                       patch.object(setup_status, "check_proof", return_value=("green", "ready"))):
            change.start()
            self.addCleanup(change.stop)
        return pending

    def test_pending_status_gates_both_rows(self):
        pending = self.pending_table("adopt")
        original = pending.read_bytes()
        record = json.loads(original)
        with patch.object(setup_status, "check_container", return_value=("green", "ok")) as worker, \
                patch.object(setup_status, "check_computer", return_value=("green", "ok")) as computer:
            def blocked(*options):
                red, parts, last = self.table(*options)
                self.assertTrue(set(PARTS[:2]) <= red, parts)
                worker.assert_not_called()
                computer.assert_not_called()
                for name in PARTS[:2]:
                    self.assertIn("approv", parts[name][1].lower())
                    self.assertNotIn(str(self.root), parts[name][1])
                self.assertEqual(last, "Next: unchanged" if "--upgrade" in options else "Next: /anchor setup")

            blocked()
            blocked("--full", "--upgrade")
            pending.unlink()
            blocked("--full")
            pending.mkdir()
            blocked("--full")
            pending.rmdir()
            pending.write_text("{")
            blocked("--full")
            for key in ("roots", "heads", "branch", "paths", "operation"):
                pending.write_text(json.dumps(dict(record, **{key: "wrong"})))
                blocked("--full")
            pending.write_bytes(original)
            for name in record["files"]:
                path = self.project / name
                data = path.read_bytes()
                path.write_bytes(data + b"\n")
                blocked("--full")
                path.write_bytes(data)
            adopted = self.project / "docs/adopted-repo.md"
            adopted.write_text(self.adopted.replace("../team", "../other"))
            blocked("--full")
            adopted.write_text(self.adopted)
            with patch.object(setup_status, "private_home", return_value=None):
                blocked("--full")
            with patch.object(setup_status, "check_docker", return_value=(("red", "offline"), None)):
                pending.unlink()
                blocked("--full")
                pending.write_bytes(original)
            self.assertEqual(self.show("--early")[0], 0)
            worker.assert_not_called()
            computer.assert_not_called()
            self.assertEqual(self.table("--full")[0], set())
            for call in (worker, computer):
                self.assertTrue(call.call_args.kwargs["full"])

    def test_pending_status_rechecks_before_local_run(self):
        pending = self.pending_table("relocate")
        runner = self.project / "scripts/run-checks.sh"
        record, script = pending.read_bytes(), runner.read_bytes()

        def changed(*args, **kwargs):
            change()
            return "green", "ok"

        with patch.object(setup_status, "check_container", side_effect=changed) as worker, \
                patch.object(setup_status, "check_computer", return_value=("green", "ok")) as computer:
            for change in (pending.unlink, lambda: runner.write_bytes(script + b"\n"),
                           lambda: pending.write_bytes(record + b"\n")):
                self.assertEqual(self.table()[0], {PARTS[0]})
                computer.assert_not_called()
                pending.write_bytes(record)
                runner.write_bytes(script)
            worker.side_effect = None
            worker.return_value = ("red", "ordinary test failure")
            self.assertEqual(self.table()[0], {PARTS[1]})
            computer.assert_called_once_with(full=False)
            worker.return_value = ("green", "ok")
            for args in ((), ("--full",)):
                self.assertEqual(self.table(*args)[0], set())
                for call in (worker, computer):
                    self.assertEqual(call.call_args.kwargs["full"], bool(args))

    def test_local_project_environment(self):
        runner = self.project / "scripts/run-checks.sh"
        template = (ROOT / "scripts/run-checks.sh").read_text()
        marker = self.state / "observed"
        tool = self.tools / "project-tool"
        private = ("TEST_APPROVAL SESSION REGISTERED_PROJECT REGISTERED_TEAM NOTICES VALIDATOR "
                   "VALIDATOR_PIN CHECK_PLAN WORKFLOW_BASE WORKFLOW_REVISION BASE_SHA TEAM_TEST_PATHS "
                   "UPGRADE_COMMIT UPGRADE_PREVIEW REQUIRED_CHECKS").split()
        values = {"ANCHOR_" + name: "private-marker" for name in private}
        values.update(PROJECT_SETTING="chosen", ANCHOR_CHECK_JOBS="2")
        tool.write_text("""#!/usr/bin/env python3
import json, os, sys
from pathlib import Path
keys = [k for k in os.environ if k.startswith("ANCHOR_") and k not in ("ANCHOR_CHECK_JOBS", "ANCHOR_SCRIPTS")]
Path(%r).write_text(json.dumps([sorted(keys), os.getenv("PROJECT_SETTING"), os.getenv("ANCHOR_CHECK_JOBS")]))
sys.exit(int(os.getenv("PROJECT_EXIT", "0")))
""" % str(marker))
        tool.chmod(0o755)
        modern = template.replace("{{TEST_COMMAND}}", "project-tool").replace("{{SMOKE_COMMAND}}", "project-tool")
        modern = "".join(line for line in modern.splitlines(True) if "{{" not in line)

        def check(*args, failed=False):
            marker.unlink(missing_ok=True)
            with contextlib.redirect_stderr(io.StringIO()) as errors:
                code, parts, text = self.show(*args)
            self.assertEqual(json.loads(marker.read_text()), [[], "chosen", "2"])
            self.assertEqual(parts[PARTS[0]][0], "red" if failed else "green")
            self.assertEqual(code, int(failed))
            self.assertNotIn("private-marker", text + errors.getvalue())
            self.assertTrue(all(os.environ[key] == value for key, value in values.items()))

        self.layout(False, mode="authenticated")
        with patch.dict(os.environ, values):
            runner.write_text(modern)
            check()
            check("--full")
            runner.write_text(modern.replace("check smoke 'project-tool'", ""))
            check("--upgrade")
            runner.write_text("#!/bin/sh\nproject-tool\n")
            check()
            with patch.dict(os.environ, PROJECT_EXIT="1"):
                check(failed=True)
        runner.write_text(modern)
        # Install a separate companion registration for the pending call.
        (self.project / "docs/adopted-repo.md").write_text(self.adopted)
        pending = self.pending_table("relocate")
        with patch.dict(os.environ, values), \
                patch.object(setup_status, "check_container", return_value=("green", "ok")):
            check()
            self.assertTrue(pending.exists())

    def test_local_approval_history_is_checked(self):
        home, team = self.layout(True)
        saved = home / "host-inputs/approved.json"
        saved.parent.mkdir(mode=0o700)
        settings = self.project / ".claude/settings.json"
        settings.parent.mkdir()
        versions = []
        for pattern in ("old/**", "tests/**"):
            path = f"/{team}/{pattern}"
            (self.project / "CLAUDE.md").write_text(f"- Test paths: {path}\n")
            settings.write_text(json.dumps(dict(permissions=dict(ask=[f"Edit({path})"]))))
            (team / "change").write_text(pattern)
            versions.append(dict(workflow=commit(self.project), code=commit(team), paths=[pattern]))
        record = dict(roots=[str(self.project), str(team)], versions=versions)
        checker = self.project / "scripts/check-starter.sh"
        marker = self.state / "project-ran"
        checker.write_text("""#!/usr/bin/env python3
import json, os, sys
assert sys.argv[1:] == ["--portable"]
assert "ANCHOR_TEST_APPROVAL" not in os.environ
assert json.loads(os.environ["ANCHOR_PATH_HISTORY"]) == %r
""" % versions)
        checker.chmod(0o755)
        runner = self.project / "scripts/run-checks.sh"
        template = (ROOT / "scripts/run-checks.sh").read_text()
        command = 'test -z "$ANCHOR_PATH_HISTORY$ANCHOR_TEST_APPROVAL" && touch "' + str(marker) + '"'
        modern = template.replace("{{SMOKE_COMMAND}}", command)
        legacy = "#!/bin/sh\n" + command + "\n"

        def verify(data, ok):
            marker.unlink(missing_ok=True)
            if file:
                saved.write_text(json.dumps(dict(ANCHOR_TEST_APPROVAL=data)))
            with patch.dict(os.environ, ANCHOR_TEST_APPROVAL="" if file else json.dumps(data)), \
                    patch.object(setup_status, "check_container", return_value=("green", "ok")):
                code, parts, output = self.show("--upgrade")
            self.assertEqual((code, marker.exists()), (0, True) if ok else (1, False), output)
            self.assertEqual(parts[PARTS[0]][0], "green" if ok else "red")
            self.assertNotIn(str(self.root), output)

        for file in (True, False):
            saved.unlink(missing_ok=True)
            for script in (modern, legacy):
                runner.write_text(script)
                verify(record, True)
                verify(dict(record, roots=[str(team)] * 2), False)
                verify(dict(record, versions=[dict(versions[0], paths=["other/**"]), versions[1]]), False)
                verify(dict(record, versions=versions[:1]), False)
                verify(record, True)

    def pending_status_cases(self, mode):
        home, team = self.layout(True, mode=mode)
        guide = self.project / "CLAUDE.md"
        adopted = self.project / "docs/adopted-repo.md"
        settings = self.project / ".claude/settings.json"
        settings.parent.mkdir()
        path = f"/{team}/tests/**"
        calls = self.state / "local-calls"
        runner = self.project / "scripts/run-checks.sh"
        runner.write_text(f'#!/bin/sh\necho started >> "{calls}"\n')
        pending = home / "host-inputs/pending-status.json"
        pending.parent.mkdir(mode=0o700)
        for operation, options in (("adopt", ["--full"]), ("relocate", [])):
            if operation == "adopt":
                adopted.unlink()
            else:
                adopted.write_text(self.adopted.replace("../team", "../old-team"))
            commit(self.project)
            adopted.write_text(self.adopted)
            guide.write_text(f"- Next: /anchor setup\n- Test paths: {path}\n")
            settings.write_text(json.dumps(dict(permissions=dict(ask=[f"Edit({path})"]))))
            decision = json.dumps(setup_status.pending_inputs(self.project, team, operation))
            yield operation, options, pending, decision, calls, team

    def test_companion_declaration_agreement(self):
        import pr_candidate

        record = self.project / "docs/adopted-repo.md"
        failures = []
        for mode in ("local", "authenticated"):
            home, team = self.layout(True, mode=mode)
            (team / "sub").mkdir(exist_ok=True)
            alias = self.root / "alias"
            if not alias.exists():
                alias.symlink_to(team)
            declarations = [str(team), "../team\n- Code repo: ../team", "../team/sub",
                            "../alias", ".", "../other", "../team"]
            with patch.object(setup_status, "check_container", return_value=("green", "ok")) as worker, \
                    patch.object(setup_status, "check_computer", return_value=("green", "ok")) as computer, \
                    patch.object(setup_status, "check_repo", return_value=("green", "ok")), \
                    patch.object(setup_status, "check_proof", return_value=("green", "ok")), \
                    patch.object(setup_status, "check_controller", return_value=("green", "ok")):
                for value in declarations:
                    record.write_text(self.adopted.replace("../team", value))
                    commit(self.project)
                    valid = value == "../team"
                    try:
                        accepted = pr_candidate.team_repo(self.project) == team
                    except (ValueError, OSError):
                        accepted = False
                    self.assertEqual(accepted, valid)
                    for options in ([], ["--full"], ["--upgrade"]):
                        worker.reset_mock()
                        computer.reset_mock()
                        red, parts, last = self.table("--home", str(home), *options)
                        counts = (computer.call_count, worker.call_count)
                        if counts != (int(valid), int(valid and mode == "local")) or bool(red) == valid:
                            failures.append((mode, value, options, counts))
                        if mode == "authenticated" and parts[PARTS[1]][0] != "not used":
                            failures.append((mode, value, "worker should be unused"))
                        if "--upgrade" in options:
                            self.assertEqual(last, "Next: unchanged")
                def change(*args, **kwargs):
                    record.write_text(self.adopted.replace("../team", str(team)))
                    return "green", "ok"
                if mode == "local":
                    worker.side_effect = change
                    computer.reset_mock()
                    self.assertIn(PARTS[0], self.table("--home", str(home))[0])
                    computer.assert_not_called()
                    record.write_text(self.adopted)
        self.assertEqual(failures, [])

    def test_missing_legacy_companion_record(self):
        record = self.project / "docs/adopted-repo.md"
        saved = self.root / "original"
        saved.write_text(self.adopted)
        guide = self.project / "CLAUDE.md"
        original = guide.read_text()
        failures = []
        with patch.dict(os.environ), patch.object(setup_status, "check_container",
                return_value=("green", "ok")) as worker, patch.object(setup_status, "check_computer",
                return_value=("green", "ok")) as computer, patch.object(setup_status, "check_repo",
                return_value=("green", "ok")), patch.object(setup_status, "check_controller",
                return_value=("green", "ok")), patch.object(setup_status, "check_proof", return_value=("green", "ok")):
            for mode in ("local", "authenticated"):
                home, team = self.layout(True, mode=mode)
                options = ["--home", str(home)] if mode == "authenticated" else []
                for declared in (False, True):
                    guide.write_text(original + (f"- Test paths: /{team}/tests/**\n" if declared else ""))
                    if declared:
                        commit(self.project)
                    for fault in ("missing", "changed", "link", "unreadable"):
                        record.unlink(missing_ok=True)
                        if fault == "link":
                            record.symlink_to(saved)
                        elif fault == "changed":
                            record.write_text(self.adopted.replace("../team", "../other"))
                        elif fault == "unreadable":
                            record.write_bytes(b"\xff")
                        for args, selector, online in (([], "", True), (["--full"], "relocate", True),
                                                       (["--upgrade"], "", False)):
                            engine = self.state / "engine-default"
                            if online:
                                engine.touch()
                            else:
                                engine.unlink(missing_ok=True)
                            os.environ["ANCHOR_PENDING_STATUS"] = selector
                            worker.reset_mock()
                            computer.reset_mock()
                            try:
                                red, parts, last = self.table(*options, *args)
                            except UnicodeError:
                                failures.append((mode, declared, fault, "no table"))
                                continue
                            if worker.called or computer.called or PARTS[0] not in red:
                                failures.append((mode, declared, fault, args))
                            if "--upgrade" in args:
                                self.assertEqual(last, "Next: unchanged")
                            self.assertNotIn(str(self.root), parts[PARTS[0]][1])
                    record.unlink(missing_ok=True)
                    record.write_text(self.adopted)
                    (self.state / "engine-default").touch()
                guide.write_text(original)
                commit(self.project)
                os.environ.pop("ANCHOR_PENDING_STATUS", None)
                worker.reset_mock()
                computer.reset_mock()
                before = self.state_of(self.project, team)
                self.assertFalse(self.table(*options)[0])
                self.assertEqual(worker.call_count, int(mode == "local"))
                computer.assert_called_once()
                self.assertEqual(self.state_of(self.project, team), before)
                if mode == "local":
                    def remove(*args, **kwargs):
                        record.unlink()
                        return "green", "ok"
                    worker.side_effect = remove
                    computer.reset_mock()
                    self.assertIn(PARTS[0], self.table()[0])
                    computer.assert_not_called()
                    worker.side_effect = None
                    record.write_text(self.adopted)
        self.assertEqual(failures, [])

    def test_committed_record_stops_standalone_dispatch(self):
        # The commit decides who the project is. A lost working record, or a registration that
        # no longer verifies, cannot turn a companion into a standalone project.
        computer = PARTS[0]
        record = self.project / "docs/adopted-repo.md"
        guide = self.project / "CLAUDE.md"
        starts = self.state / "starts"
        (self.project / "scripts/run-checks.sh").write_text(f'#!/bin/sh\necho started >> "{starts}"\n')
        commit(self.project)
        older = guide.read_text()
        homes = self.root / "user/.local/share/anchor/projects"
        engine = self.state / "engine-default"
        commands = ([], ["--full"], ["--upgrade"], ["--full", "--upgrade"])
        given = ["--image", IMAGE]

        def run(*argv, selector=""):
            """Return the red parts, the computer row, the last line and the starts of both project rows."""
            starts.unlink(missing_ok=True)
            worker.reset_mock()
            with patch.dict(os.environ, ANCHOR_PENDING_STATUS=selector):
                red, parts, last = self.table(*argv)
            started = len(starts.read_text().splitlines()) if starts.exists() else 0
            return red, parts[computer][1], last, started, worker.return_value.run_container.call_count

        def lose(registration, home, team):
            """Make the registration stop verifying. Return the step that restores it."""
            if registration == "team moved":
                team.rename(self.root / "moved-team")
                return lambda: (self.root / "moved-team").rename(team)
            if registration == "home removed":
                home.rename(self.root / "removed-home")
                return lambda: (self.root / "removed-home").rename(home)
            return lambda: None

        failures = []
        with patch.object(setup_status, "review_worker") as worker, \
                patch.object(setup_status, "check_repo", return_value=("green", "ok")), \
                patch.object(setup_status, "check_proof", return_value=("green", "ok")), \
                patch.object(setup_status, "check_controller", return_value=("green", "ok")):
            for mode in ("local", "authenticated"):
                shutil.rmtree(homes, ignore_errors=True)
                home, team = self.layout(True, mode=mode)
                chosen = ["--home", str(home)] if mode == "authenticated" else []
                for current in (False, True):
                    if current:
                        guide.write_text(older + f"- Test paths: /{team}/tests/**\n")
                        commit(self.project)
                    record.unlink()
                    for registration in ("valid", "team moved", "home removed"):
                        restore = lose(registration, home, team)
                        options = [] if registration == "home removed" else chosen
                        for image in ([],) if registration == "valid" else ([], given):
                            for online in (True, False):
                                engine.touch() if online else engine.unlink(missing_ok=True)
                                for selector in ("", "adopt", "relocate"):
                                    for args in commands:
                                        red, repair, last, here, copy = run(*options, *image, *args, selector=selector)
                                        case = mode, current, registration, bool(image), online, selector, args
                                        if "--upgrade" in args:
                                            self.assertEqual(last, "Next: unchanged", case)
                                        if here or copy or computer not in red:
                                            failures.append((*case, here, copy))
                                            continue
                                        self.assertIn("registered files", repair, case)
                                        self.assertNotIn(str(self.root), repair, case)
                        engine.touch()
                        # The early check starts no project command in any of these states.
                        self.early(*options)
                        self.assertFalse(starts.exists(), (mode, current, registration))
                        restore()
                    record.write_text(self.adopted)
                guide.write_text(older)
                commit(self.project)
                # With the record and the registration back, the same fixture runs and changes no input.
                before = self.state_of(self.project, team)
                red, _, _, here, copy = run(*chosen)
                self.assertEqual((red, here, copy), (set(), 1, int(mode == "local")), mode)
                self.assertEqual(self.state_of(self.project, team), before)
            self.assertEqual(failures, [])

            # Kept limit: an older companion with an intact record and no registration runs its checks.
            shutil.rmtree(homes)
            for args in commands:
                self.assertEqual(run(*given, *args)[3], 1, args)
            for selector in ("adopt", "relocate"):
                self.assertEqual(run(*given, selector=selector)[3:], (0, 0), selector)

            # Kept limit: after a committed removal the commit says standalone.
            record.unlink()
            commit(self.project)
            for args in commands:
                self.assertEqual(run(*given, *args)[3], 1, args)
            # A registration that names the folder and no longer verifies does not change that.
            record.write_text(self.adopted)
            commit(self.project)
            home, team = self.layout(True)
            record.unlink()
            commit(self.project)
            restore = lose("team moved", home, team)
            self.assertEqual(run(*given)[3], 1)
            restore()
            # A registration that verifies does, and so does a full test path in the guide.
            self.assertEqual(run()[3:], (0, 0))
            shutil.rmtree(homes)
            guide.write_text(older + f"- Test paths: /{team}/tests/**\n")
            commit(self.project)
            self.assertEqual(run(*given)[3:], (0, 0))
            guide.write_text(older)
            commit(self.project)

            # A standalone project runs with and without a registration.
            self.assertEqual(run(*given)[3], 1)
            self.layout(False)
            red, _, _, here, copy = run()
            self.assertEqual((red, here, copy), (set(), 1, 1))
            # Kept limit: a registration that verifies decides, also when the commit still holds the record.
            record.write_text(self.adopted)
            commit(self.project)
            record.unlink()
            red, _, _, here, copy = run()
            self.assertEqual((red, here, copy), (set(), 1, 1))

    def test_history_decides_before_an_older_runner(self):
        # The table validates with the approved path history itself. A runner that cannot scope
        # the history starts unchanged and without it, whatever its text looks like.
        home, _ = self.layout(False)
        project = self.project
        record, verdict = self.state / "record", self.state / "verdict"
        checker = project / "scripts/check-starter.sh"
        runner = project / "scripts/run-checks.sh"
        tool = self.tools / "project-tool"
        checker.write_text(f"""#!/bin/sh
printf 'check|%s|%s\\n' "$*" "${{ANCHOR_PATH_HISTORY-none}}" >> '{record}'
[ -z "${{ANCHOR_PATH_HISTORY-}}" ] || exit "$(cat '{verdict}')"
""")
        tool.write_text(f"""#!/bin/sh
printf 'project|%s|%s|%s\\n' "${{ANCHOR_PATH_HISTORY-none}}" "${{ANCHOR_TEST_APPROVAL-none}}" "${{HOST_INPUTS-none}}" >> '{record}'
""")
        (project / "scripts/extra.sh").write_text("#!/bin/sh\nscripts/check-starter.sh --portable\n")
        for file in (checker, tool):
            file.chmod(0o755)
        started = f"""printf 'runner|%s|%s|%s\\n' "$0" "$*" "$(pwd -P)" >> '{record}'\n"""
        stock = """ANCHOR_SCRIPTS=$(cd "$(dirname "$0")" && pwd) || exit 2
if [ -f "$ANCHOR_SCRIPTS/check-starter.sh" ]; then
  status=0
  "$ANCHOR_SCRIPTS/check-starter.sh" --portable || status=$?
  [ "$status" = 0 ] || exit "$status"
fi"""
        once = "./scripts/check-starter.sh --portable || exit $?"
        # Each older form and the number of validations that the runner makes itself.
        older = {"released without a call": (":", 0),
                 "released with the stock call": (stock, 1),
                 "one line": (once, 1),
                 "continued": ("scripts/check-starter.sh \\\n  --portable || exit $?", 1),
                 "repeated": (once + "\n" + once, 2),
                 "comment that ends in a backslash": ("# see the notes \\\n" + once, 1),
                 "path in a variable": ('CHECK=./scripts/check-starter.sh\n"$CHECK" --portable || exit $?', 1),
                 "second script": ("sh scripts/extra.sh || exit $?", 1)}
        scoped = ("# anchor-private-history-v1\n" + started + "saved=${ANCHOR_PATH_HISTORY-}\nunset ANCHOR_PATH_HISTORY\n"
                  'ANCHOR_PATH_HISTORY=$saved ./scripts/check-starter.sh --portable || exit $?\nproject-tool\n')
        versions = [dict(workflow="1" * 40, code="1" * 40, paths=["tests/**"]),
                    dict(workflow="2" * 40, code="2" * 40, paths=["new-tests/**"])]
        setup = ["/bin/sh", "-c", f"""printf 'setup|%s\\n' "${{ANCHOR_PATH_HISTORY-none}}" >> '{record}'"""]

        def offline(runtime, tree, directory, checks):
            env = dict(PATH=os.environ["PATH"], HOME=str(self.root))
            if runtime.get("path_history"):
                env["ANCHOR_PATH_HISTORY"] = json.dumps(runtime["path_history"])
            for command in checks:
                subprocess.run(command, cwd=tree / directory, env=env, stdout=sys.stderr, stderr=sys.stderr, check=True)

        def computer():
            return setup_status.check_computer(full=False, home=home)

        def container():
            return setup_status.check_container(project, dict(self.runtime(), setup=[setup]), home, full=False)

        def observe(row):
            """Return the color, the text and what the checker, the runner and the project tool recorded."""
            record.unlink(missing_ok=True)
            color, text = row()
            lines = [line.split("|") for line in record.read_text().splitlines()] if record.exists() else []
            if row is container and lines[:1] == [["setup", "none"]]:
                lines = lines[1:]
            for shared in (text, getattr(text, "repair", "")):
                self.assertNotIn("new-tests", shared)
            return color, text, lines

        def history(lines):
            return [json.loads(line[2]) if line[2] != "none" else None for line in lines if line[0] == "check"]

        with patch.dict(os.environ, ANCHOR_PATH_HISTORY=json.dumps(versions), ANCHOR_TEST_APPROVAL="",
                        HOST_INPUTS="private-place"), \
                patch.object(setup_status, "review_worker") as worker:
            worker.return_value.run_container.side_effect = offline
            for name, (call, own) in older.items():
                source = "#!/bin/sh\n" + started + call + "\nproject-tool\n"
                runner.write_text(source)
                for row in (computer, container):
                    with self.subTest(form=name, row=row.__name__):
                        verdict.write_text("0")
                        color, text, lines = observe(row)
                        self.assertEqual(color, "green", text)
                        self.assertIn("Full checks", text)
                        # The table validates once with the history, and before the runner starts.
                        self.assertEqual(lines[0], ["check", "--portable", json.dumps(versions)])
                        self.assertEqual(history(lines), [versions] + [None] * own)
                        # The runner gets no argument and runs in the project folder, or in its copy.
                        kind, name, arguments, folder = lines[1]
                        self.assertEqual((kind, arguments), ("runner", ""))
                        self.assertEqual((Path(folder) / name).resolve(), Path(folder) / "scripts/run-checks.sh")
                        self.assertEqual(folder == str(project), row is computer)
                        if row is computer:
                            self.assertEqual(name, "./scripts/run-checks.sh")
                        self.assertEqual(lines[-1], ["project", "none", "none", "none"])
                        self.assertEqual(len(lines), own + 3)
                        # A refused history stops the row before the runner.
                        verdict.write_text("2")
                        color, text, lines = observe(row)
                        self.assertEqual(color, "red")
                        self.assertIn("Portable validation", text)
                        self.assertEqual(lines, [["check", "--portable", json.dumps(versions)]])
                        # The same holds for a checker that cannot start.
                        verdict.write_text("0")
                        checker.chmod(0o644)
                        color, text, lines = observe(row)
                        checker.chmod(0o755)
                        self.assertEqual((color, lines), ("red", []))
                        self.assertIn("Portable validation", text)
                        # After the repair the same fixture passes.
                        self.assertEqual(observe(row)[0], "green")
                self.assertEqual(runner.read_text(), source)

            # Without a history the table adds no validation.
            runner.write_text("#!/bin/sh\n" + started + once + "\nproject-tool\n")
            with patch.dict(os.environ, ANCHOR_PATH_HISTORY=""):
                for row in (computer, container):
                    color, text, lines = observe(row)
                    self.assertEqual((color, history(lines)), ("green", [None]), text)
                    self.assertEqual(lines[0][0], "runner")

            # A runner with the history line receives the history and scopes it itself.
            runner.write_text("#!/bin/sh\n" + scoped)
            for row in (computer, container):
                with self.subTest(form="history line", row=row.__name__):
                    verdict.write_text("0")
                    color, text, lines = observe(row)
                    self.assertEqual(color, "green", text)
                    self.assertEqual([line[0] for line in lines], ["runner", "check", "project"])
                    self.assertEqual(history(lines), [versions])
                    self.assertEqual(lines[-1], ["project", "none", "none", "none"])
                    verdict.write_text("2")
                    color, text, lines = observe(row)
                    self.assertEqual((color, [line[0] for line in lines]), ("red", ["runner", "check"]))

            # Without a checker file the table has no history. The runner starts unchanged.
            verdict.write_text("0")
            checker.unlink()
            runner.write_text("#!/bin/sh\n" + started + "project-tool\n")
            for row in (computer, container):
                color, text, lines = observe(row)
                self.assertEqual((color, [line[0] for line in lines]), ("green", ["runner", "project"]), text)

    def test_pending_status_without_selector(self):
        with patch.object(setup_status, "review_worker") as worker, \
                patch.object(setup_status, "status_base") as base, patch.dict(os.environ):
            for operation, args, pending, decision, calls, team in self.pending_status_cases("local"):
                base.return_value = git(team, "rev-parse", "HEAD")
                for online in (True, False):
                    if not online:
                        (self.state / "engine-default").unlink()
                    for selector in (None, "", "unknown", operation):
                        if selector is None:
                            os.environ.pop("ANCHOR_PENDING_STATUS", None)
                        else:
                            os.environ["ANCHOR_PENDING_STATUS"] = selector
                        for content in (None, "{}", decision):
                            if selector == operation and content == decision:
                                continue
                            pending.unlink(missing_ok=True)
                            if content is not None:
                                pending.write_text(content)
                            red, parts, _ = self.table(*args)
                            self.assertFalse(calls.exists(), (operation, online, selector))
                            self.assertTrue(set(PARTS[:2]) <= red)
                            self.assertIn("approv", parts[PARTS[0]][1].lower())
                            worker.assert_not_called()
                    pending.write_text(decision)
                    red, _, _ = self.table(*args)
                    self.assertEqual(PARTS[1] in red, not online)
                    self.assertEqual(calls.read_text().splitlines(), ["started"])
                    calls.unlink()
                    self.assertEqual(worker.return_value.run_container.call_count, int(online))
                    worker.reset_mock()
                    (self.state / "engine-default").touch()
                pending.unlink()
                os.environ.pop("ANCHOR_PENDING_STATUS")
                adopted = self.project / "docs/adopted-repo.md"
                adopted.unlink()
                self.assertIn(PARTS[0], self.table(*args)[0])
                self.assertFalse(calls.exists())
                adopted.write_text(self.adopted)

    def test_authenticated_pending_status(self):
        with patch.object(setup_status, "check_container") as worker, patch.dict(os.environ):
            for operation, args, pending, decision, calls, team in self.pending_status_cases("authenticated"):
                os.environ["ANCHOR_PENDING_STATUS"] = operation
                for valid in (False, True):
                    pending.write_text(decision if valid else "{}")
                    red, parts, last = self.table(*args)
                    self.assertEqual({k for k, v in parts.items() if v[0] == "not used"},
                                     {PARTS[1], PARTS[4], PARTS[5]})
                    self.assertEqual(red, set() if valid else {PARTS[0]})
                    self.assertEqual(calls.exists(), valid)
                    self.assertEqual(last, "Next: /anchor brief" if valid else "Next: /anchor setup")
                self.assertEqual(calls.read_text().splitlines(), ["started"])
                calls.unlink()
                pending.unlink()
                os.environ.pop("ANCHOR_PENDING_STATUS")
                revision = commit(self.project)
                record = dict(roots=[str(self.project), str(team)], versions=[
                    dict(workflow=revision, code=git(team, "rev-parse", "HEAD"), paths=["tests/**"])])
                (pending.parent / "approved.json").write_text(json.dumps(dict(ANCHOR_TEST_APPROVAL=record)))
                self.assertEqual(self.table()[0], set())
                self.assertEqual(calls.read_text().splitlines(), ["started"])
                calls.unlink()
                worker.assert_not_called()

    def test_companion_rules_bind_registered_root(self):
        home, team = self.layout(True)
        approval = home / "host-inputs/approved.json"
        approval.parent.mkdir(mode=0o700)
        base = git(team, "rev-parse", "HEAD")
        patterns = ["tests/**", "unit tests/*.py"]

        def declare(root, paths, kind, rules=None):
            (root / "CLAUDE.md").write_text("- Test paths: " + ", ".join(paths) + "\n")
            settings = root / ".claude/settings.json"
            settings.parent.mkdir(exist_ok=True)
            settings.write_text(json.dumps(dict(permissions={kind: [f"Edit({p})" for p in rules or paths]})))

        for kind in ("ask", "deny"):
            full = [f"/{team}/{p}" for p in patterns]
            for invalid in (patterns, [p[1:] for p in full], [f"/{team}-other/{p}" for p in patterns],
                            [full[0], patterns[1]]):
                declare(self.project, invalid, kind)
                for op in ("adopt", "relocate"):
                    with self.assertRaises(ValueError):
                        setup_status.pending_inputs(self.project, team, op)
            declare(self.project, full, kind, patterns)
            with self.assertRaises(ValueError):
                setup_status.tested_paths(self.project, team)
            moved = self.root / "moved team"
            declare(self.project, [f"/{moved}/{p}" for p in patterns], kind)
            self.assertEqual(setup_status.tested_paths(self.project, moved), patterns)
            with self.assertRaises(ValueError):
                setup_status.tested_paths(self.project, team)

        def revision(paths):
            declare(self.project, paths, "ask")
            return commit(self.project)

        def dispatch(approved, valid, change_copy=False):
            data = dict(roots=[str(self.project), str(team)],
                        versions=[dict(workflow=approved, code=base, paths=patterns)])
            clean = setup_status.clean_copy

            def copy(repo, target):
                clean(repo, target)
                if change_copy and repo == self.project:
                    declare(target, patterns, "deny")

            for file in (True, False):
                if file:
                    approval.write_text(json.dumps(dict(ANCHOR_TEST_APPROVAL=data)))
                else:
                    approval.unlink()
                with patch.dict(os.environ, ANCHOR_TEST_APPROVAL="" if file else json.dumps(data)), \
                        patch.object(setup_status, "clean_copy", side_effect=copy), \
                        patch.object(setup_status, "status_base", return_value=base), \
                        patch.object(setup_status, "review_worker") as worker:
                    result, _ = setup_status.check_container(team, self.runtime(), home)
                    self.assertEqual(result, "green" if valid else "red")
                    if valid:
                        call = worker.return_value.run_container.call_args
                        self.assertEqual(call.args[0]["test_paths"], patterns)
                    else:
                        worker.assert_not_called()

        relative = revision(patterns)
        approved = revision(full)
        dispatch(relative, False)
        dispatch(approved, True)
        declare(self.project, patterns, "deny")
        dispatch(approved, False)
        commit(self.project)
        declare(self.project, full, "deny")
        dispatch(approved, False)
        commit(self.project)
        dispatch(approved, False, change_copy=True)
        dispatch(approved, True)

    def test_status_branch_matches_host_approval(self):
        shutil.copy2(ROOT / "scripts/anchor_git.py", self.source / "scripts/anchor_git.py")
        self.pin = commit(self.source)
        home, team = self.layout(True)
        for root in (self.project, team):
            git(root, "config", "--unset-all", f"url.{self.remote}.insteadOf")
        main = git(team, "rev-parse", "HEAD")
        git(team, "push", "-q", self.remote, "HEAD:refs/heads/main")
        (team / "release").write_text("next")
        release = commit(team)
        git(team, "push", "-q", self.remote, "HEAD:refs/heads/release")
        (team / "feature").write_text("candidate")
        commit(team)
        (team / ".git/FETCH_HEAD").write_text("preserve\n")
        real = shutil.which("git")
        shim = self.tools / "git"
        shim.write_text(f"""#!/bin/sh
case " $* " in
  *" fetch "*|*" ls-remote "*) exec "{real}" -c "url.{self.remote}.insteadOf=https://github.com/acme/app.git" "$@" ;;
  *) exec "{real}" "$@" ;;
esac
""")
        shim.chmod(0o755)
        adopted = self.project / "docs/adopted-repo.md"
        changed = self.adopted.replace("main", "release")
        path = f"/{team}/tests/**"
        (self.project / "CLAUDE.md").write_text(f"- Test paths: {path}\n")
        (self.project / ".claude").mkdir()
        (self.project / ".claude/settings.json").write_text(json.dumps(
            dict(permissions=dict(ask=[f"Edit({path})"]))))
        approved = commit(self.project)
        private = home / "host-inputs/approved.json"
        private.parent.mkdir(mode=0o700)
        clean = setup_status.clean_copy

        def check(revision, expected=None, change_copy=False):
            decision = dict(roots=[str(self.project), str(team)],
                            versions=[dict(workflow=revision, code=main, paths=["tests/**"])])

            def copy(repo, target):
                clean(repo, target)
                if change_copy and repo == self.project:
                    (target / "docs/adopted-repo.md").write_text(changed)

            for file in (True, False):
                if file:
                    private.write_text(json.dumps(dict(ANCHOR_TEST_APPROVAL=decision)))
                else:
                    private.unlink()
                before = self.state_of(self.project, team)
                log = self.state / "docker.log"
                log.write_text("")
                with patch.dict(os.environ, ANCHOR_TEST_APPROVAL="" if file else json.dumps(decision)), \
                        patch.object(setup_status, "clean_copy", side_effect=copy), \
                        patch.object(setup_status, "status_base", wraps=setup_status.status_base) as fetch:
                    status, detail = setup_status.check_container(team, self.runtime(), home)
                self.assertEqual(self.state_of(self.project, team), before)
                self.assertEqual((team / ".git/FETCH_HEAD").read_text(), "preserve\n")
                if expected is None:
                    fetch.assert_not_called()
                    self.assertEqual(status, "red")
                    self.assertEqual(log.read_text(), "")
                else:
                    self.assertEqual(status, "green", detail)
                    target = self.state / "copy/tree/team"
                    self.assertEqual(git(target, "rev-parse", "refs/anchor/base"), expected)
                    self.assertEqual(git(target, "cat-file", "-t", expected), "commit")

        adopted.write_text(changed)
        next_revision = commit(self.project)
        check(approved)
        check(next_revision, release)
        adopted.write_text(self.adopted)
        commit(self.project)
        check(approved, main)
        check(approved, change_copy=True)
        for invalid in (changed, self.adopted.split("- Default branch:")[0],
                        self.adopted + "- Default branch: release\n"):
            adopted.write_text(invalid)
            check(approved)
        adopted.write_text(self.adopted)
        check(approved, main)

    def test_host_input_location_stays_private(self):
        runner = self.project / "scripts/run-checks.sh"
        observed = self.state / "host-input-observed"
        marker = str(self.root / "private-input-marker")
        probe = self.tools / "observe-project"
        probe.write_text("""#!/usr/bin/env python3
import os, sys
with open(%r, "a") as stream:
    print("HOST_INPUTS" in os.environ, os.getenv("PROJECT_SETTING"), os.getenv("ANCHOR_CHECK_JOBS"), file=stream)
if "HOST_INPUTS" in os.environ:
    print("unexpected private-input-marker", file=sys.stderr)
sys.exit(int(os.getenv("FAIL_PROJECT", "0")))
""" % str(observed))
        probe.chmod(0o755)
        template = (ROOT / "scripts/run-checks.sh").read_text()

        def configure(smoke):
            text = template.replace("{{TEST_COMMAND}}", "observe-project")
            if smoke is not None:
                text = text.replace("{{SMOKE_COMMAND}}", smoke)
            runner.write_text("".join(line for line in text.splitlines(True) if "{{" not in line))

        def verify(*args, failed=False):
            observed.write_text("")
            with patch.dict(os.environ, FAIL_PROJECT=str(int(failed))), \
                    contextlib.redirect_stderr(io.StringIO()) as stderr:
                status, parts, output = self.show(*args)
            self.assertNotIn("private-input-marker", output + stderr.getvalue())
            self.assertEqual(os.environ["HOST_INPUTS"], marker)
            self.assertEqual(set(observed.read_text().splitlines()), {"False chosen 2"})
            self.assertEqual(status, int(failed), output)
            self.assertEqual(parts[PARTS[0]][0], "red" if failed else "green")

        with patch.dict(os.environ, HOST_INPUTS=marker, PROJECT_SETTING="chosen", ANCHOR_CHECK_JOBS="2"):
            self.layout(False, mode="authenticated")
            configure("observe-project")
            verify()
            verify("--full")
            verify("--upgrade", failed=True)
            verify("--upgrade")
            for smoke in ("", None):
                configure(smoke)
                verify()
            runner.write_text("#!/bin/sh\nobserve-project\n")
            verify("--upgrade")
            configure("observe-project")
            (runner.parent / "test_anchor_local.py").write_text(probe.read_text())
            for args in ([], ["--controller"]):
                observed.write_text("")
                direct = subprocess.run([runner, *args], capture_output=True, text=True)
                self.assertEqual(direct.returncode, 0, direct.stderr)
                self.assertNotIn("private-input-marker", direct.stdout + direct.stderr)
                self.assertEqual(set(observed.read_text().splitlines()), {"False chosen 2"})

            pending = self.pending_table("adopt")
            with patch.object(setup_status, "check_container", return_value=("green", "ok")):
                verify("--full")
                team = self.root / "team"
                record = dict(roots=[str(self.project), str(team)], versions=[
                    dict(workflow=commit(self.project), code=git(team, "rev-parse", "HEAD"), paths=["tests/**"])])
                pending.unlink()
                (pending.parent / "approved.json").write_text(json.dumps(dict(ANCHOR_TEST_APPROVAL=record)))
                os.environ.pop("ANCHOR_PENDING_STATUS")
                verify()

    def test_relocation_keeps_prior_boundaries(self):
        from test_pr_candidate import path_history_fixture

        project = self.project
        old = self.root / "team"
        approval = path_history_fixture(project, old)
        team = old.rename(self.root / "moved")
        approval["roots"][1] = str(team)
        for name in ("CLAUDE.md", ".claude/settings.json", "docs/adopted-repo.md"):
            file = project / name
            file.write_text(file.read_text().replace(str(old), str(team)).replace("../team", "../moved"))
        home = self.root / "user/.local/share/anchor/projects/moved"
        local.configure(home, project, team, self.source, self.pin, operation="adopt",
                        runtimes=[self.runtime()], mode="local",
                        github=dict(gh=str(self.tools / "gh"), destination="https://github.com/acme/app.git"))
        private = home / "host-inputs"
        private.mkdir(mode=0o700)
        pending = private / "pending-status.json"
        pending.write_text(json.dumps(setup_status.pending_inputs(project, team, "relocate")))
        saved = private / "approved.json"
        versions = approval["versions"]
        calls = []

        def offline(runtime, tree, directory, checks):
            self.assertEqual(runtime.get("path_history"), versions)
            env = dict(PATH=os.environ["PATH"], HOME=str(self.root),
                       ANCHOR_PATH_HISTORY=json.dumps(runtime["path_history"]),
                       ANCHOR_TEAM_TEST_PATHS="\n".join(runtime["test_paths"]))
            for cmd in checks:
                out = subprocess.check_output(cmd, cwd=tree / directory, text=True, env=env)
                self.assertIn("Portable workflow validation passed", out)
                self.assertIn("project-ran", out)
                print(out, file=sys.stderr)
                calls.append("worker")

        original = setup_status.run_local
        def observe(command, registered, stream, report):
            self.assertEqual(setup_status.status_history(registered, team), versions)
            result = original(command, registered, stream, report)
            calls.append("local")
            return result

        with patch.dict(os.environ, ANCHOR_PENDING_STATUS="relocate", ANCHOR_TEST_APPROVAL=""), \
                patch.object(setup_status, "check_proof", return_value=("green", "ok")), \
                patch.object(setup_status, "check_controller", return_value=("green", "ok")), \
                patch.object(setup_status, "check_repo", return_value=("green", "ok")), \
                patch.object(setup_status, "status_base", return_value=versions[0]["code"]), \
                patch.object(setup_status, "run_local", side_effect=observe), \
                patch.object(setup_status, "review_worker") as worker:
            worker.return_value.run_container.side_effect = offline
            for source in ("file", "environment"):
                for record in (approval, dict(approval, roots=["wrong", "roots"]),
                               dict(approval, versions=[dict(versions[0], paths=["**"]), versions[1]]),
                               None, approval):
                    saved.unlink(missing_ok=True)
                    os.environ["ANCHOR_TEST_APPROVAL"] = ""
                    if source == "file" and record:
                        saved.write_text(json.dumps(dict(ANCHOR_TEST_APPROVAL=record)))
                    elif record:
                        os.environ["ANCHOR_TEST_APPROVAL"] = json.dumps(record)
                    calls.clear()
                    red = self.table()[0]
                    if record == approval:
                        self.assertFalse(red)
                        self.assertEqual(calls, ["worker", "local"])
                    else:
                        self.assertTrue(set(PARTS[:2]) <= red)
                        self.assertFalse(calls)

    def test_status_checks_real_path_history(self):
        from test_pr_candidate import path_history_fixture, legacy_history_runner
        for companion in (False, True):
            home, team = self.layout(companion)
            project = self.project
            record = path_history_fixture(project, team)
            private = home / "host-inputs/approved.json"
            private.parent.mkdir(mode=0o700)
            marker = self.state / "project-results"
            runner = project / "scripts/run-checks.sh"
            modern = runner.read_text()

            def offline(runtime, tree, directory, checks):
                env = dict(PATH=os.environ["PATH"], HOME=str(self.root))
                if runtime.get("path_history"):
                    env["ANCHOR_PATH_HISTORY"] = json.dumps(runtime["path_history"])
                if runtime.get("test_paths"):
                    env["ANCHOR_TEAM_TEST_PATHS"] = "\n".join(runtime["test_paths"])
                for cmd in checks:
                    result = subprocess.run(cmd, cwd=tree / directory, capture_output=True, text=True, env=env)
                    print(result.stdout, file=sys.stderr)
                    if result.returncode:
                        raise subprocess.CalledProcessError(result.returncode, cmd)
                    if "project-ran" in result.stdout:
                        marker.write_text("ran")

            def exercise(decision, ok):
                marker.unlink(missing_ok=True)
                if file:
                    private.write_text(json.dumps(dict(ANCHOR_TEST_APPROVAL=decision)))
                with patch.dict(os.environ, ANCHOR_TEST_APPROVAL="" if file else json.dumps(decision),
                                ANCHOR_PATH_HISTORY=""), \
                        patch.object(setup_status, "status_base", return_value=record["versions"][0]["code"]), \
                        patch.object(setup_status, "review_worker") as worker:
                    worker.return_value.run_container.side_effect = offline
                    with tempfile.TemporaryFile(mode="w+") as stream:
                        try:
                            passed = setup_status.run_local(setup_status.project_command(project, False), home, stream)
                        except (ValueError, subprocess.SubprocessError):
                            passed = False
                        stream.seek(0)
                        output = stream.read()
                    # An older runner validates by itself without the history. In a standalone project
                    # with changed test paths that validation refuses, as it does without the table.
                    older_standalone = script != modern and not companion
                    self.assertEqual(passed, ok and not older_standalone, output)
                    self.assertEqual("project-ran" in output, ok and not older_standalone)
                    if ok:
                        self.assertEqual(output.count("Portable workflow validation passed"),
                                         2 if script != modern and companion else 1)
                        result, detail = setup_status.check_container(team, self.runtime(), home, full=False)
                        self.assertEqual(result, "red" if older_standalone else "green", detail)
                        self.assertEqual(marker.exists(), not older_standalone)

            for file in (True, False):
                private.unlink(missing_ok=True)
                for script in (modern, legacy_history_runner()):
                    runner.write_text(script)
                    exercise(record, True)
                    exercise(dict(record, versions=record["versions"][:1]), False)
                    exercise(dict(record, roots=["wrong", "roots"]), False)
                    self.assertEqual(runner.read_text(), script)
            runner.write_text(modern)

    def pending_layout(self, operation):
        import hashlib

        home, team = self.layout(True)
        adoption = self.project / "docs/adopted-repo.md"
        guide = self.project / "CLAUDE.md"
        settings = self.project / ".claude/settings.json"
        settings.parent.mkdir()
        path = f"/{team}/tests/**"

        def declare(pattern):
            guide.write_text(f"- Test paths: \u0060{pattern}\u0060\n")
            settings.write_text(json.dumps({"permissions": {"ask": [f"Edit({pattern})"]}}))

        if operation == "adopt":
            adoption.unlink()
        else:
            adoption.write_text(self.adopted.replace("../team", "../old-team"))
            declare(f"/{self.root}/old-team/tests/**")
        start = commit(self.project)
        adoption.write_text(self.adopted)
        declare(path)
        tip = git(team, "rev-parse", "HEAD")
        private = home / "host-inputs"
        private.mkdir(mode=0o700)
        pending = private / "pending-status.json"
        record = dict(operation=operation, roots=[str(self.project), str(team)],
                      heads=[start, tip], branch="main", paths=["tests/**"],
                      files={str(p.relative_to(self.project)): hashlib.sha256(p.read_bytes()).hexdigest()
                             for p in (guide, settings, adoption, self.project / "scripts/run-checks.sh")})
        args = ["--full"] if operation == "adopt" else []
        log = self.state / "docker.log"

        def authorize(data):
            pending.write_text(json.dumps(data))
            pending.chmod(0o600)

        def refuse():
            log.write_text("")
            self.assertEqual(setup_status.check_container(team, self.runtime(), home, full=bool(args))[0], "red")
            self.assertEqual(log.read_text(), "")

        with patch.object(setup_status, "status_base", create=True, return_value=tip), \
                patch.dict(os.environ, ANCHOR_PENDING_STATUS=operation, ANCHOR_TEST_APPROVAL=""):
            authorize(record)
            self.assertEqual(self.table(*args)[0], set())
            self.assertIn("ANCHOR_TEAM_TEST_PATHS=tests/**", log.read_text())
            copy = self.state / "copy/tree"
            self.assertEqual(git(copy / "team", "rev-parse", "refs/anchor/base"), tip)
            self.assertFalse(list(copy.rglob("pending-status.json")))
            self.assertNotIn("ANCHOR_PENDING_STATUS", log.read_text())
            pending.unlink()
            refuse()
            fake = self.project / "pending-status.json"
            fake.write_text(json.dumps(record))
            refuse()
            fake.unlink()
            for key, value in (("roots", [str(team)] * 2), ("heads", [start, "0" * 40]),
                               ("branch", "other"), ("paths", ["other/**"]), ("operation", "other")):
                authorize(dict(record, **{key: value}))
                refuse()
            authorize(record)
            with patch.dict(os.environ, ANCHOR_PENDING_STATUS=""):
                refuse()
            for file in (guide, settings, adoption, self.project / "scripts/run-checks.sh"):
                old = file.read_bytes()
                file.write_bytes(old.replace(b"tests/", b"private/") if b"tests/" in old else old + b"\n")
                refuse()
                file.write_bytes(old)
            real = setup_status.clean_copy
            def changed(repo, target):
                real(repo, target)
                if repo == self.project:
                    (target / "CLAUDE.md").write_text("- Test paths: other/**\n")
            with patch.object(setup_status, "clean_copy", changed):
                refuse()
            self.assertEqual(self.table(*args)[0], set())
            new = commit(self.project)
            refuse()
            pending.unlink()
            saved = dict(roots=record["roots"], versions=[dict(workflow=new, code=tip, paths=record["paths"])])
            (private / "approved.json").write_text(json.dumps(dict(ANCHOR_TEST_APPROVAL=saved)))
            with patch.dict(os.environ, ANCHOR_PENDING_STATUS=""):
                self.assertEqual(self.table()[0], set())

    def test_pending_adoption_before_commit(self):
        self.pending_layout("adopt")

    def test_pending_relocation_before_commit(self):
        self.pending_layout("relocate")

    def test_established_mapping_requires_protections(self):
        home, team = self.layout(True)
        base = git(team, "rev-parse", "HEAD")
        private = home / "host-inputs"
        private.mkdir(mode=0o700)
        saved = private / "approved.json"
        guide = self.project / "CLAUDE.md"
        settings = self.project / ".claude/settings.json"
        settings.parent.mkdir()
        path = f"/{team}/tests/**"
        declaration = f"- Test paths: {path}\n"
        log = self.state / "docker.log"

        def rule(key, pattern=path):
            settings.write_text(json.dumps(dict(permissions={key: [f"Edit({pattern})"]})))

        def check(revision, valid):
            decision = dict(roots=[str(self.project), str(team)],
                            versions=[dict(workflow=revision, code=base, paths=["tests/**"])])
            for file in (True, False):
                if file:
                    saved.write_text(json.dumps(dict(ANCHOR_TEST_APPROVAL=decision)))
                    saved.chmod(0o600)
                else:
                    saved.unlink()
                for full in (False, True):
                    log.write_text("")
                    with patch.dict(os.environ, ANCHOR_TEST_APPROVAL="" if file else json.dumps(decision)), \
                            patch.object(setup_status, "status_base", return_value=base) as lookup:
                        status, message = setup_status.check_container(team, self.runtime(), home, full=full)
                    self.assertEqual(status, "green" if valid else "red", message)
                    if valid:
                        lookup.assert_called_once()
                        self.assertIn("ANCHOR_TEAM_TEST_PATHS=tests/**", log.read_text())
                    else:
                        self.assertIn("companion", message.lower())
                        self.assertEqual(log.read_text(), "")

        guide.write_text(declaration)
        rule("ask", "other/**")
        invalid = commit(self.project)
        rule("ask")
        approved = commit(self.project)
        check(invalid, False)  # A later commit cannot supply a missing rule at approval.
        check(approved, True)
        rule("allow")
        commit(self.project)
        rule("deny")
        check(approved, False)  # The worktree alone has the repair.
        commit(self.project)
        check(approved, True)
        guide.write_text("# Paths removed\n")
        commit(self.project)
        check(approved, False)
        guide.write_text(declaration)
        commit(self.project)
        rule("ask", "wrong/**")
        check(approved, False)
        rule("deny")
        original = setup_status.clean_copy
        def strip(repo, target):
            original(repo, target)
            if repo == self.project:
                (target / ".claude/settings.json").write_text("{}")
        with patch.object(setup_status, "clean_copy", strip):
            check(approved, False)
        check(approved, True)

    def test_status_fetch_preserves_originals(self):
        # Use the installed policy. Route only the test URL to the local bare remote.
        shutil.copy2(ROOT / "scripts/anchor_git.py", self.source / "scripts/anchor_git.py")
        self.pin = commit(self.source)
        home, team = self.layout(True)
        for repo in (self.project, team):
            git(repo, "config", "--unset-all", f"url.{self.remote}.insteadOf")
        tip = git(team, "rev-parse", "HEAD")
        git(team, "push", "-q", self.remote, "HEAD:refs/heads/main")
        git(team, "update-ref", "refs/remotes/origin/main", tip)
        (team / "candidate").write_text("branch")
        candidate = commit(team)
        (team / ".git/FETCH_HEAD").write_text("preserve\n")
        path = f"/{team}/tests/**"
        (self.project / "CLAUDE.md").write_text(f"- Test paths: {path}\n")
        (self.project / ".claude").mkdir()
        (self.project / ".claude/settings.json").write_text(json.dumps(
            {"permissions": {"ask": [f"Edit({path})"]}}))
        approval = dict(roots=[str(self.project), str(team)], versions=[
            dict(workflow=commit(self.project), code=tip, paths=["tests/**"])])
        private = home / "host-inputs"
        private.mkdir(mode=0o700)
        (private / "approved.json").write_text(json.dumps(dict(ANCHOR_TEST_APPROVAL=approval)))
        upstream = self.root / "upstream"
        git(self.root, "clone", "-q", "-b", "main", self.remote, upstream)
        git(upstream, "config", "user.name", "Test")
        git(upstream, "config", "user.email", "test@example.invalid")
        real = shutil.which("git")
        move = self.state / "move"
        shim = self.tools / "git"
        shim.write_text(f"""#!/bin/sh
set -e
case " $* " in
  *" fetch "*|*" ls-remote "*)
    "{real}" -c "url.{self.remote}.insteadOf=https://github.com/acme/app.git" "$@"
    case " $* " in
      *" fetch "*" refs/heads/main "*)
        if [ -f "{move}" ]; then
          "{real}" -C "{self.remote}" update-ref refs/heads/main "$(cat "{move}")"
          "{real}" -C "{team}" update-ref refs/heads/concurrent "{candidate}"
        fi ;;
    esac ;;
  *) exec "{real}" "$@" ;;
esac
""")
        shim.chmod(0o755)

        def state():
            return self.state_of(self.project, team), (team / ".git/FETCH_HEAD").read_bytes()

        def check(expected=None, concurrent=False):
            before = state()
            log = self.state / "docker.log"
            log.write_text("")
            result, detail = setup_status.check_container(team, self.runtime(), home)
            if concurrent:
                self.assertEqual(git(team, "rev-parse", "refs/heads/concurrent"), candidate)
                git(team, "update-ref", "-d", "refs/heads/concurrent", candidate)
            self.assertEqual(state(), before)
            if expected is None:
                self.assertEqual(result, "red")
                self.assertEqual(log.read_text(), "")
            else:
                self.assertEqual(result, "green", detail)
                copy = self.state / "copy/tree/team"
                self.assertEqual(git(copy, "rev-parse", "refs/anchor/base"), expected)
                self.assertEqual(git(copy, "cat-file", "-t", expected), "commit")
                self.assertEqual(git(copy, "rev-parse", "HEAD"), candidate)
                self.assertEqual(git(copy, "remote"), "")

        check(tip)
        (upstream / "advanced").write_text("advanced")
        advanced = commit(upstream)
        git(upstream, "push", "-q", "origin", "main")
        check(advanced)
        move.write_text(tip)
        check(concurrent=True)
        move.unlink()
        git(self.remote, "update-ref", "-d", "refs/heads/main")
        check()
        git(self.remote, "update-ref", "refs/heads/main", advanced)
        missing = self.root / "offline"
        self.remote.rename(missing)
        check()
        missing.rename(self.remote)
        check(advanced)

    def test_companion_mapping_and_base(self):
        home, team = self.layout(True)
        path = f"/{team}/tests/**"
        guide = self.project / "CLAUDE.md"
        guide.write_text(f"- Test paths: \u0060{path}\u0060\n")
        settings = self.project / ".claude/settings.json"
        settings.parent.mkdir()
        settings.write_text(json.dumps({"permissions": {"ask": [f"Edit({path})"]}}))
        revision = commit(self.project)
        base = git(team, "rev-parse", "HEAD")
        (team / "feature").write_text("new")
        commit(team)
        record = dict(roots=[str(self.project), str(team)],
                      versions=[dict(workflow=revision, code=base, paths=["tests/**"])])
        private = home / "host-inputs"
        private.mkdir(mode=0o700)
        approval = private / "approved.json"

        def approve(data):
            approval.write_text(json.dumps({"ANCHOR_TEST_APPROVAL": data}))
            approval.chmod(0o600)

        def check(color):
            before = self.state_of(self.project, team)
            result, message = setup_status.check_container(team, self.runtime(), home)
            self.assertEqual(result, color, message)
            self.assertEqual(self.state_of(self.project, team), before)
            if color == "red":
                self.assertIn("companion", message.lower())

        with patch.object(setup_status, "status_base", return_value=base) as lookup, \
                patch.dict(os.environ, {"ANCHOR_TEST_APPROVAL": "", "ANCHOR_TEAM_TEST_PATHS": "wrong"}):
            approve(record)
            check("green")
            lookup.assert_called_once_with((home, self.project, team), "main", unittest.mock.ANY)
            self.assertNotEqual(lookup.call_args.args[2], team)
            self.assertIn("ANCHOR_TEAM_TEST_PATHS=tests/**", (self.state / "docker.log").read_text())
            snapshot = self.state / "copy/tree/team"
            self.assertEqual(git(snapshot, "rev-parse", "refs/anchor/base"), base)
            self.assertNotIn("refs/anchor/base", git(team, "for-each-ref"))
            (self.state / "docker.log").write_text("")
            approval.unlink()
            for tip in (None, base):
                lookup.return_value = tip
                check("red")
            approve(record)
            lookup.return_value = None
            check("red")
            lookup.return_value = base
            for bad in (dict(record, roots=[str(team)] * 2),
                        dict(record, versions=[dict(record["versions"][0], workflow="0" * 40)]),
                        dict(record, versions=[dict(record["versions"][0], paths=["other/**"])])):
                approve(bad)
                check("red")
            approve(record)
            original = guide.read_text()
            guide.write_text(original.replace("tests/", "private/"))
            check("red")
            guide.write_text(original)
            copy = setup_status.clean_copy

            def race(repo, target):
                copy(repo, target)
                if repo == team:
                    guide.write_text(original.replace("tests/", "other/"))

            with patch.object(setup_status, "clean_copy", race):
                self.assertEqual(setup_status.check_container(team, self.runtime(), home)[0], "red")
            self.assertEqual((self.state / "docker.log").read_text(), "")
            guide.write_text(original)
            check("green")

    def test_table_levels(self):
        self.layout(False)
        runner = self.project / "scripts/run-checks.sh"
        legacy = runner.read_text()
        template = (ROOT / "scripts/run-checks.sh").read_text()
        marker = self.state / "commands"
        seen = []

        def run_copy(runtime, tree, directory, checks):
            seen.append(checks[-1])
            subprocess.run(checks[-1], cwd=tree / directory, stdout=sys.stderr,
                           stderr=sys.stderr, check=True)

        def configure(smoke, test="true"):
            script = template.replace("{{TEST_COMMAND}}", f"echo test >> {marker} && {test}")
            if smoke is not None:
                script = script.replace("{{SMOKE_COMMAND}}", smoke)
            runner.write_text("".join(l for l in script.splitlines(True) if "{{" not in l))

        def check(args, level, red, calls):
            marker.write_text("")
            before = self.state_of(self.project)
            failed, parts, last = self.table(*args)
            self.assertEqual(failed, set(PARTS[:2]) if red else set())
            self.assertEqual(self.state_of(self.project), before)
            for row in PARTS[:2]:
                self.assertIn(level, parts[row][1].lower())
            self.assertEqual(marker.read_text().splitlines(), calls)
            if "--upgrade" in args:
                self.assertEqual(last, "Next: unchanged")

        with patch.object(setup_status, "review_worker") as worker:
            worker.return_value.run_container.side_effect = run_copy
            configure(f"echo smoke >> {marker}", "exit 9")
            self.assertEqual(len(self.show("--early")[1]), 3)
            self.assertFalse(seen)
            check([], "readiness", False, ["smoke"] * 2)
            check(["--upgrade"], "readiness", False, ["smoke"] * 2)
            for args in (["--full"], ["--full", "--upgrade"]):
                check(args, "full", True, ["test", "smoke"] * 2)
            configure("exit 1")
            check([], "readiness", True, [])
            for smoke in (None, ""):
                configure(smoke)
                check([], "full", False, ["test"] * 2)
                configure(smoke, "exit 9")
                check(["--upgrade"], "full", True, ["test"] * 2)
            runner.write_text(legacy)
            check([], "full", False, [])
            self.assertEqual(seen[-1][-1:], ["./scripts/run-checks.sh"])
            (self.state / "broken").touch()
            check([], "full", True, [])
            (self.state / "broken").unlink()
            check([], "full", False, [])

    def test_upgrade_keeps_custom_checks(self):
        skills = ROOT / ".claude/skills/anchor"
        def commands(text):
            return [s.split() for s in re.findall(r"\x60python3 scripts/setup_status\.py([^\x60]*)\x60", text)]

        def action(name):
            return (skills / "actions" / (name + ".md")).read_text()

        upgrade, = commands(action("upgrade").split("8. Install the controller")[1])
        self.assertEqual(upgrade, ["--upgrade"])
        runner = self.project / "scripts/run-checks.sh"
        tool = self.tools / "project-lint"
        tool.write_text("#!/bin/sh\nexit 0\n")
        tool.chmod(0o755)
        available = False
        def isolated(runtime, tree, directory, checks):
            path = str(self.tools) + os.pathsep + os.defpath if available else os.defpath
            subprocess.run(checks[-1], cwd=tree / directory, env=dict(os.environ, PATH=path),
                           stdout=sys.stderr, stderr=sys.stderr, check=True)

        for name in ("setup", "adopt"):
            home, team = self.layout(name == "adopt")
            intro, final = action(name).split("\n10. ", 1)
            repeat = commands(intro)[0]
            first, = commands(final.split("\n11. ")[0])
            template = (ROOT / "scripts/run-checks.sh").read_text()
            if team != self.project:
                template = template.replace('cd "$(dirname "$0")/.."', 'cd "$(dirname "$0")/../../team"')
            custom = (template.replace("{{TEST_COMMAND}}", "true").replace("{{LINT_COMMAND}}", "project-lint")
                      .replace("{{BUILD_COMMAND}}", "true").replace("{{SMOKE_COMMAND}}", "true"))
            runner.write_text(custom)
            with patch.object(setup_status, "review_worker") as worker:
                worker.return_value.run_container.side_effect = isolated
                available = False
                self.assertEqual(self.table(*first)[0], {PARTS[1]}, name)
                available = True
                self.assertEqual(self.table(*first)[0], set())
                available = False
                self.assertEqual(self.table(*repeat)[0], set())
                current = (home / "current").read_bytes()
                args = home, self.project, team, self.source, self.pin
                with patch.object(local, "install", side_effect=InterruptedError), self.assertRaises(InterruptedError):
                    local.configure(*args, operation="upgrade", runtimes=[self.runtime()])
                self.assertEqual((home / "current").read_bytes(), current)
                self.assertEqual(local.configure(*args, operation="upgrade",
                                                 runtimes=[self.runtime()])["pin"], self.pin)
                self.assertEqual(self.table(*upgrade)[0], set())
                self.assertEqual(runner.read_text(), custom)
                runner.write_text(custom.replace("check smoke 'true'", ""))
                self.assertEqual(self.table(*upgrade)[0], {PARTS[1]})
                runner.write_text(custom.replace("check smoke 'true'", "check smoke 'false'"))
                self.assertEqual(self.table(*upgrade)[0], set(PARTS[:2]))
                runner.write_text(custom)
                self.assertEqual(self.table(*upgrade)[0], set())

        help_section = (skills / "help.md").read_text().split("## setup / kickoff")[1].split("\n## ")[0]
        examples = commands(help_section)
        self.assertIn([], examples)
        self.assertIn(["--full"], examples)
        with patch.object(setup_status, "review_worker") as worker:
            worker.return_value.run_container.side_effect = isolated
            for args in examples:
                self.assertEqual(self.table(*args)[0], {PARTS[1]} if "--full" in args else set())

    def test_table_shows_what_the_controller_uses(self):
        # AC4: after the installation, an option cannot turn a part green. An early check can try other values.
        self.layout(False)
        (self.state / "engine-default").rename(self.state / "engine-other")
        red, _, _ = self.table("--context", "other", "--image", IMAGE)
        self.assertEqual(red, {PARTS[1], PARTS[4], PARTS[5]})
        code, parts, _ = self.show("--early", "--context", "other")
        self.assertEqual((code, set(self.colors(parts).values())), (0, {"green"}))

    def test_status_uses_registered_cpu_budget(self):
        home, _ = self.layout(True)
        file = home / "runtimes.json"
        log = self.state / "docker.log"
        active = (home / "current").read_bytes()
        for cpus in (3, 8, 2):
            file.write_text(json.dumps([dict(self.runtime(), cpus=cpus)]))
            log.write_text("")
            with patch.dict(os.environ, ANCHOR_CHECK_JOBS="1", ANCHOR_CPUS="17"):
                self.assertFalse(self.table("--upgrade")[0])
            runs = [line.split() for line in log.read_text().splitlines() if "--cpus=" in line]
            self.assertTrue(runs)
            for run in runs:
                self.assertIn(f"--cpus={cpus}", run)
                self.assertIn("--network=none", run)
            self.assertEqual((home / "current").read_bytes(), active)

    def test_container_uses_the_installed_worker(self):
        # AC3, AC4: the container has the limits of a review. Before the installation, the project's copy has them.
        def limits():
            log = self.state / "docker.log"
            checks = [line for line in log.read_text().splitlines() if "run-checks.sh" in line]
            log.write_text("")
            return {word for line in checks for word in line.split() if word.startswith("--cpus")}

        (self.project / "docs/adopted-repo.md").unlink()
        commit(self.project)
        self.table("--image", IMAGE)
        self.assertEqual(limits(), {"--cpus=2"})
        (self.project / "docs/adopted-repo.md").write_text(self.adopted)
        commit(self.project)
        for companion in (False, True):
            with self.subTest(companion=companion):
                self.layout(companion)
                self.assertEqual(self.table()[0], set())
                self.assertEqual(limits(), {"--cpus=8"})

    def test_proof_on_github_counts(self):
        # AC4, AC6: an older installation has no saved proof. The table looks and saves nothing.
        home, _ = self.layout(True, proof=False)
        self.assertEqual(self.table()[0], {PARTS[6]})
        self.github.side_effect = None
        self.assertEqual(self.table()[0], set())
        self.assertEqual(self.github.call_args.args[2], "https://github.com/jimtek/claude-starter.git")
        self.assertFalse(local.proof_path(home, "x").parent.exists())

    def test_parts_not_used(self):
        # AC4: only these parts can be "not used", and they do not make the setup incomplete.
        self.layout(False, mode="authenticated")
        (self.state / "engine-default").unlink()
        red, parts, _ = self.table()
        self.assertEqual(red, set())
        self.assertEqual({name for name, (status, _) in parts.items() if status == "not used"},
                         {PARTS[1], PARTS[4], PARTS[5]})
        (self.state / "engine-default").touch()
        self.layout(True)
        team = self.root / "team"
        git(team, "remote", "set-url", "origin", "https://gitlab.com/acme/app.git")
        git(team, "config", f"url.{self.remote}.insteadOf", "https://gitlab.com/acme/app.git")
        (self.state / "login").unlink()
        red, parts, _ = self.table()
        self.assertEqual(red, set())
        self.assertEqual({name for name, (status, _) in parts.items() if status == "not used"}, {PARTS[3]})

    def test_result_and_next_line(self):
        # AC5: the value agrees with the table and keeps work in progress.
        self.layout(False)
        guide = self.project / "CLAUDE.md"
        cases = [("/anchor setup", (), "/anchor brief", "/anchor setup"),
                 ("/anchor setup ../team", (), "/anchor brief", "/anchor setup"),
                 ("/anchor build T2", (), "unchanged", "unchanged"),
                 ("/anchor build T2", ("--upgrade",), "unchanged", "unchanged"),
                 ("/anchor setup", ("--upgrade",), "unchanged", "unchanged")]
        for line, argv, green, red in cases:
            guide.write_text(f"## Current work\n- Next: {line}\n")
            with self.subTest(line=line, argv=argv):
                self.assertEqual(self.table(*argv)[2], "Next: " + green)
                (self.state / "login").unlink()
                self.assertEqual(self.table(*argv)[2], "Next: " + red)
                (self.state / "login").touch()

    def test_table_changes_no_project_file(self):
        # AC4: in both layouts, after a pass and after a failure.
        for companion in (False, True):
            _, team = self.layout(companion)
            with self.subTest(companion=companion):
                before = self.state_of(self.project, team)
                self.table()
                (self.state / "fail").touch()
                (self.state / "broken").touch()
                self.table()
                (self.state / "fail").unlink()
                (self.state / "broken").unlink()
                self.assertEqual(self.state_of(self.project, team), before)


class InstructionTests(unittest.TestCase):
    def read(self, name):
        return ROOT.joinpath(".claude/skills/anchor", name).read_text()

    def test_help_names_goal_limit(self):
        # AC7: the limit is in the text before the sections, so each reader sees it.
        introduction = self.read("help.md").split("\n## ")[0]
        self.assertIn("Only a command that you type can start `/anchor`. A `/goal` cannot start it.", introduction)

    def test_setup_actions_name_the_commands(self):
        # AC1, AC5: the early check comes first, then the numbered installation, then the table.
        for name, change, action in (("setup.md", "\n1. Interview me", "setup"),
                                     ("adopt.md", "\n1. Check that the path", "adopt"),
                                     ("upgrade.md", "\n2. Identify the upstream", "upgrade")):
            with self.subTest(name):
                text = self.read("actions/" + name)
                self.assertNotIn("--controller", text)
                early = text.index("scripts/setup_status.py --early")
                self.assertLess(early, text.index(change))
                install = re.search(r"(?m)^[0-9]+[.] Install the controller", text)
                self.assertTrue(install)
                step = text[install.start():]
                self.assertLess(step.index("`prove`"), step.index(f"`{action}`"))
                self.assertLess(step.index(f"`{action}`"), step.index("python3 scripts/setup_status.py"))
                self.assertIn("Setup incomplete", step)
                self.assertNotIn("/anchor brief <first feature>` again", step)
        for name in ("setup.md", "adopt.md"):
            # Without an installation, the table knows the approved image and context only from its options.
            table = self.read("actions/" + name).split("\n10. ")[1].split("\n11. ")[0]
            self.assertIn("`--image`", table)
            self.assertIn("`--context`", table)
            self.assertNotRegex(self.read("actions/" + name), r'"Next:" in\s+CLAUDE.md\s+to `/anchor brief <')
        # The checker reads the approval of a project from a commit. Without a repo it refuses the approval.
        setup = " ".join(self.read("actions/setup.md").split())
        self.assertNotIn("commit once it passes", setup)
        self.assertRegex(setup, "Commit on this branch, then run `scripts/check-starter.sh`")
        self.assertRegex(setup, "If I say no, .*cannot be approved until the repo exists")
        guide = ROOT.joinpath("docs/workflow.md").read_text()
        for heading in ("### Setup status", "### Build a worker image"):
            self.assertIn("\n" + heading + "\n", guide)

    def test_setup_says_what_a_no_and_a_red_part_do(self):
        # AC2, AC5: these two instructions have no live proof, so keep them in the steps that need them.
        setup = " ".join(self.read("actions/setup.md").split())
        repo = setup.split(" 8. ")[1].split(" 9. ")[0]
        self.assertIn("If I say no, create and push nothing.", repo)
        self.assertIn("Offer to push and open a PR, and name each red part in its text.", setup.split(" 11. ")[1])

    def test_setup_says_how_to_commit_a_repair(self):
        # AC3, AC5: the checker refuses a separate repair commit after the approval of SPEC.md.
        setup = " ".join(self.read("actions/setup.md").split())
        self.assertIn("Repair after the approval", setup)
        rule = setup.split("Repair after the approval", 1)[1].split("Before the interview:")[0]
        before, after = rule.split("After the merge", 1)
        self.assertRegex(before, "Before the merge.* one commit on a new branch from `main`")
        self.assertRegex(after, "setup task .*`Tests: scripts/run-checks.sh`")
        last = setup.split(" 11. ")[1]
        self.assertNotIn("correct the setup and commit again", last)
        self.assertEqual(last.count("“Repair after the approval”"), 2)


if __name__ == "__main__":
    unittest.main()
