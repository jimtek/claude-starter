"""Exercise the local controller with disposable project and companion roots."""
import hashlib
import io
from itertools import product
import json
import os
from pathlib import Path
import pwd
import re
import shlex
import shutil
import subprocess
import sys
import tarfile
import tempfile
import unittest
from unittest.mock import Mock, patch

import anchor_git
from anchor_git import hook_manifest
import anchor_local as local
import anchor_worker
import anchor_worker as worker
import pr_candidate
import pr_candidate as verifier
from pr_candidate import WORKFLOW_FILES
from test_merge_check import CLAUDE
from test_pr_candidate import commit, git, init


# The published wording is independent of each project's editable template.
CURRENT_REVIEW_INTRODUCTION = """Keep each dated result, its finding details and user decisions together.
Link a fix task to the round, revision, finding ID and affected criteria.
Find the resolution and proof in the commit that marks the task done."""


class LocalTests(unittest.TestCase):
    def interrupted_focused_reviews(self):
        for args, path in self.review_projects():
            spec = path.with_name("spec.md")
            spec.write_text("Brief path: Accelerated\n" + spec.read_text())
            commit(args[1])
            store = local.LocalEvidence(*args[:3])
            first = self.save_fixture_review(args, path)
            previous = store.original(first)["entry"].split(", at ")[1].split(", clean:")[0]
            def focused(request):
                result = self.reply(request)
                entry = result["entry"].replace("local full review", "local focused review")
                entry += "\n  - Previous: entry 1, round 1, at " + previous
                return dict(result, entry=entry, response="Follow-up\n" + entry)
            scopes = []
            def run(dispatch, recover=None):
                def respond(request):
                    self.assertEqual(request["checks"], request["heads"])
                    scopes.append(request["scope"])
                    return dispatch(request)
                return local.local_review(*args, default_branch="main", preflight=lambda r: r["heads"],
                                          dispatch=respond, recover=recover)
            base = path.read_bytes()
            with patch.object(local, "save_response", side_effect=OSError("interrupted")) as save:
                with self.assertRaisesRegex(OSError, "interrupted"):
                    run(focused)
            self.assertEqual(scopes, ["focused eligible"])
            self.assertEqual(path.read_bytes(), base)
            scopes.clear()
            yield args, path, store, save.call_args.args[1], run, focused, scopes

    def test_damaged_focused_capture_requires_full_review(self):
        # AC2, AC3. Resume an intact original. Never guess which legacy file to replace.
        for args, path, store, key, run, focused, scopes in self.interrupted_focused_reviews():
            with self.subTest(layout=args[2].name):
                base = path.read_bytes()
                private = {p: p.read_bytes() for p in store.directory.iterdir()}
                saved = run(self.fail, self.fail)
                self.assertEqual(saved["key"], key)
                self.assertEqual(path.read_text().count("local focused review"), 1)
                self.assertFalse(scopes)
                path.write_bytes(base)
                record = store.path(key)
                record.write_bytes(b"legacy damage")
                # The private capture is now missing its pending reference.
                with self.assertRaisesRegex(ValueError, "fresh full review"):
                    run(focused, self.fail)
                self.assertEqual(scopes, ["full"])
                self.assertEqual(path.read_bytes(), base)
                (args[1] / "app").write_text("next revision " + args[2].name)
                commit(args[1])
                # A stale reference cannot authorize a prompt on new revisions.
                for old, data in private.items():
                    if not old.exists():
                        old.write_bytes(data)
                result = run(self.reply, self.fail)
                self.assertEqual(scopes, ["full", "full"])
                self.assertEqual(result["round"], 2)
                self.assertEqual(record.read_bytes(), b"legacy damage")

    def test_focused_capture_restart_preserves_consent(self):
        # AC3. A full reply has a different key from the interrupted focused reply.
        for args, path, store, key, run, focused, scopes in self.interrupted_focused_reviews():
            with self.subTest(layout=args[2].name):
                base = path.read_bytes()
                record = store.path(key)
                damaged = b"broken focused capture"
                record.write_bytes(damaged)
                other = store.path("f" * 64)
                other.write_bytes(b"unrelated")
                offers = []
                def approve(offer):
                    self.assertEqual(offer["path"], str(record))
                    self.assertEqual(offer["sha256"], hashlib.sha256(damaged).hexdigest())
                    offers.append(offer)
                    return True
                with self.assertRaisesRegex(ValueError, "private recovery declined"):
                    run(self.reply, lambda offer: not approve(offer))
                self.assertEqual(scopes, ["full"])
                self.assertFalse(Path(offers[-1]["backup"]).exists())
                with self.assertRaisesRegex(ValueError, "fresh full review"):
                    run(focused, self.fail)
                with patch.object(local, "atomic_save", side_effect=OSError("backup failed")):
                    with self.assertRaisesRegex(OSError, "backup failed"):
                        run(self.reply, approve)
                self.assertEqual(record.read_bytes(), damaged)
                def change(offer):
                    record.write_bytes(b"changed")
                    return True
                with self.assertRaisesRegex(ValueError, "changed"):
                    run(self.reply, change)
                self.assertEqual(record.read_bytes(), b"changed")
                record.write_bytes(damaged)
                scopes.clear()
                offers.clear()
                with patch.object(local, "save_response", side_effect=OSError("restart")):
                    with self.assertRaisesRegex(OSError, "restart"):
                        run(self.reply, approve)
                self.assertEqual(path.read_bytes(), base)
                self.assertEqual(len(offers), 1)
                self.assertEqual(Path(offers[0]["backup"]).read_bytes(), damaged)
                result = run(self.fail, self.fail)
                self.assertEqual(run(self.fail, self.fail), result)
                self.assertEqual(scopes, ["full"])
                self.assertNotEqual(result["key"], key)
                self.assertEqual(store.original(result["key"])["decisions"], {})
                self.assertEqual(path.read_text().count("local full review, round 2"), 1)
                self.assertNotIn("local focused review", path.read_text())
                self.assertEqual(other.read_bytes(), b"unrelated")

    def test_history_backup_does_not_authorize_private_recovery(self):
        # AC3. A second interruption on the same heads needs its own consent.
        for args, path, key in self.orphaned_reviews():
            with self.subTest(layout=args[2].name):
                store = local.LocalEvidence(*args[:3])
                record = store.path(key)
                history = path.read_bytes()
                offers, calls = [], []
                def fresh(request):
                    calls.append(request["scope"])
                    return self.reply(request, finding=True)
                def run(recover=None):
                    return local.local_review(*args, default_branch="main", preflight=lambda r: r["heads"],
                                              dispatch=fresh, recover=recover)
                with patch.object(local, "run_checks", side_effect=ValueError("offline")):
                    with self.assertRaisesRegex(ValueError, "offline"):
                        run(lambda offer: offers.append(offer) or True)
                self.assertEqual(Path(offers[0]["backup"]).read_bytes(), history)
                self.assertFalse(calls)
                clean = path.read_bytes()
                damaged = b"new damage after the history backup"
                record.write_bytes(damaged)
                with self.assertRaisesRegex(ValueError, "private recovery declined"):
                    run(lambda offer: offers.append(offer) or False)
                self.assertEqual(len(offers), 2)
                self.assertEqual(offers[1]["path"], str(record))
                self.assertEqual(offers[1]["sha256"], hashlib.sha256(damaged).hexdigest())
                self.assertFalse(Path(offers[1]["backup"]).exists())
                with self.assertRaisesRegex(ValueError, "private recovery declined"):
                    run()
                self.assertEqual(record.read_bytes(), damaged)
                self.assertEqual(path.read_bytes(), clean)
                calls.clear()
                result = run(lambda offer: offers.append(offer) or True)
                self.assertEqual(len(offers), 3)
                self.assertEqual(Path(offers[2]["backup"]).read_bytes(), damaged)
                self.assertEqual(result["key"], key)
                self.assertEqual(run(lambda offer: self.fail("duplicate prompt")), result)
                self.assertEqual(calls, ["full"])
                self.assertEqual(store.original(key)["decisions"], {})
                self.assertEqual(path.read_text().count("local full review"), 1)

    def test_recovery_handles_damaged_capture_before_save(self):
        # AC3. The private response may be damaged before tasks.md changes.
        for args, path in self.review_projects():
            store = local.LocalEvidence(*args[:3])
            heads = [git(root, "rev-parse", "HEAD") for root in args[1:3]]
            base = path.read_text()
            request = dict(project=args[1], code=args[2], heads=heads, round=1, run_id="fixture")
            reply = self.reply(request, finding=True)
            key = store.capture(args[3], heads, base, reply["response"], reply["entry"])
            record = store.path(key)
            damaged = b"damaged private response\xff"
            record.write_bytes(damaged)
            other = store.path("f" * 64)
            other.write_bytes(b"unrelated damage")
            prior = self.reply(request, finding=True)["entry"].replace("Layout problem", "Earlier finding")
            previous = store.capture(args[3], heads, base + "\n", prior, prior)
            store.decide(previous, "I1", "Keep earlier reason")
            previous_bytes = store.path(previous).read_bytes()
            calls, offers = [], []
            def fresh(info):
                calls.append(info["scope"])
                return self.reply(info, finding=True)
            def run(consent):
                return local.local_review(*args, default_branch="main", preflight=lambda r: r["heads"],
                                          dispatch=fresh, recover=consent)
            with self.assertRaisesRegex(ValueError, "recover"):
                run(lambda offer: offers.append(offer) or False)
            self.assertEqual(offers[0]["path"], str(record))
            self.assertEqual(offers[0]["heads"], heads)
            self.assertFalse(Path(offers[0]["backup"]).exists())
            self.assertEqual(record.read_bytes(), damaged)
            with patch.object(local, "atomic_save", side_effect=OSError("backup failed")):
                with self.assertRaisesRegex(OSError, "backup failed"):
                    run(lambda offer: True)
            self.assertEqual(record.read_bytes(), damaged)
            def change(offer):
                record.write_bytes(b"new state")
                return True
            with self.assertRaisesRegex(ValueError, "changed"):
                run(change)
            self.assertEqual(record.read_bytes(), b"new state")
            self.assertEqual(path.read_text(), base)
            record.write_bytes(damaged)
            calls.clear()
            with patch.object(local, "save_response", side_effect=OSError("restart")):
                with self.assertRaisesRegex(OSError, "restart"):
                    run(lambda offer: offers.append(offer) or True)
            self.assertEqual(Path(offers[-1]["backup"]).read_bytes(), damaged)
            self.assertEqual(path.read_text(), base)
            result = run(lambda offer: self.fail())
            self.assertEqual(run(lambda offer: self.fail()), result)
            self.assertEqual(calls, ["full"])
            self.assertEqual(result["key"], key)
            self.assertEqual(store.original(key)["decisions"], {})
            self.assertEqual(path.read_text().count("local full review"), 1)
            self.assertEqual(other.read_bytes(), b"unrelated damage")
            self.assertEqual(store.path(previous).read_bytes(), previous_bytes)

    def test_recovery_handles_incomplete_markers(self):
        # AC3. A cut marker is recoverable only at the committed insertion boundary.
        for args, path, key in self.orphaned_reviews():
            store = local.LocalEvidence(*args[:3])
            complete = path.read_bytes()
            tail = complete[complete.index(b"## Later"):]
            for marker in (b"review, rou", b"- Acc"):
                with self.subTest(layout=args[2].name, marker=marker):
                    store.path(key).unlink(missing_ok=True)
                    saved = complete[:complete.index(marker) + len(marker)] + tail
                    offers, calls = [], []
                    def fresh(request):
                        calls.append(request["scope"])
                        return self.reply(request, finding=True)
                    def run(consent):
                        return local.local_review(*args, default_branch="main", preflight=lambda r: r["heads"],
                                                  dispatch=fresh, recover=consent)
                    path.write_bytes(saved)
                    with self.assertRaisesRegex(ValueError, "retry /anchor review"):
                        run(lambda offer: offers.append(offer) or False)
                    self.assertEqual(path.read_bytes(), saved)
                    self.assertIn(marker.decode(), offers[0]["diff"])
                    with patch.object(local, "atomic_save", side_effect=OSError("interrupted")):
                        with self.assertRaisesRegex(OSError, "interrupted"):
                            run(lambda offer: True)
                    self.assertEqual(path.read_bytes(), saved)
                    for conflict in (saved + b"other edit", saved.replace(marker, marker + b"wrong")):
                        path.write_bytes(conflict)
                        with self.assertRaisesRegex(ValueError, "conflict"):
                            run(lambda offer: self.fail("unrelated change"))
                        self.assertEqual(path.read_bytes(), conflict)
                    self.assertFalse(calls)
                    path.write_bytes(saved)
                    result = run(lambda offer: True)
                    self.assertEqual(Path(offers[0]["backup"]).read_bytes(), saved)
                    self.assertEqual(run(lambda offer: self.fail()), result)
                    self.assertEqual(calls, ["full"])
                    self.assertEqual(path.read_text().count("local full review"), 1)
                    self.assertNotIn("- Accepted", path.read_text())
                    self.assertEqual(store.original(result["key"])["decisions"], {})

    def test_registration_refuses_substituted_home(self):
        # AC1, AC2. Switch the requested home immediately before its first open.
        original = os.open
        for team in (self.project, self.team):
            for populated in (False, True):
                with self.subTest(layout=team.name, populated=populated):
                    parent = self.root / (team.name + str(populated))
                    parent.mkdir()
                    home, replacement = parent / "private", parent / "existing"
                    replacement.mkdir(mode=0o700)
                    if populated:
                        (replacement / "keep").write_bytes(b"unchanged")
                    before = replacement.stat()
                    def substitute(name, *args, **kwargs):
                        if name == home.name and home.is_dir() and replacement.exists():
                            home.rename(parent / "original")
                            replacement.rename(home)
                        return original(name, *args, **kwargs)
                    with patch.object(os, "open", substitute), self.assertRaises((ValueError, OSError)):
                        local.register(home, self.project, team)
                    self.assertTrue(os.path.samestat(before, home.stat()))
                    self.assertEqual(home.stat().st_mode, before.st_mode)
                    self.assertEqual(sorted(p.name for p in home.iterdir()), ["keep"] if populated else [])
                    if populated:
                        self.assertEqual((home / "keep").read_bytes(), b"unchanged")
                    home.rename(replacement)
                    local.register(home, self.project, team)
                    self.assertEqual(local.policy(home, self.project, team), "local")

    def test_push_requires_approved_remote_head(self):
        # AC2, AC4. Change the bare ref after the last check, at Git invocation.
        worker = 'import json\nprint(json.dumps(dict(json.load(sys.stdin), isolated=True, status="passed")))'
        real = shlex.quote(shutil.which("git"))
        shim, marker = self.root / "git", self.root / "attempt"
        ref = "refs/heads/topic"
        for args, active in self.git_fixture(worker):
            repo = args[2]
            remote = self.root / ("remote-" + repo.name)
            git(remote.parent, "init", "--bare", "-q", str(remote))
            git(repo, "remote", "add", "origin", str(remote))
            first = git(repo, "rev-parse", "HEAD")
            (repo/"app").write_text("next")
            old = commit(repo)
            (repo/"app").write_text("final")
            target = commit(repo)
            divergent = git(repo, "commit-tree", "HEAD^{tree}", "-m", "unrelated")
            git(remote, "fetch", "-q", str(repo), target, divergent)
            zero = "0" * len(target)
            argv = ["push", "origin", target + ":" + ref]
            for expected, competing in ((old, zero), (old, first), (zero, first), (old, target)):
                git(remote, "update-ref", ref, expected)
                marker.unlink(missing_ok=True)
                shim.write_text(f"""#!/bin/sh
set -e
case " $* " in
  *" push "*)
    {real} -C {shlex.quote(str(remote))} update-ref {ref} {competing} {expected}
    touch {shlex.quote(str(marker))};;
esac
exec {real} "$@"
""")
                shim.chmod(0o755)
                grant = dict(repository=str(repo), branch="topic", argv=argv, destination=str(remote),
                             tree=git(repo, "write-tree"), remote_head=expected,
                             heads=[git(root, "rev-parse", "HEAD") for root in args[1:]])
                with local.git_session(*args, default_branch="main", approval=grant) as (installed, env):
                    env["PATH"] = str(self.root) + os.pathsep + env["PATH"]
                    result = subprocess.run([installed.git_policy, "-C", repo, *argv], env=env, capture_output=True)
                self.assertTrue(marker.exists(), result.stderr)
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(git(remote, "for-each-ref", "--format=%(objectname)", ref),
                                 "" if competing == zero else competing)

    def blocker_review(self, args, path):
        store = local.LocalEvidence(*args[:3])
        heads = [git(repo, "rev-parse", "HEAD") for repo in args[1:3]]
        req = dict(project=args[1], code=args[2], round=path.read_text().count("local full review") + 1,
                   heads=heads, run_id="fixture")
        entry = self.reply(req, True)["entry"].replace("Blockers: none", "Blockers: I1").replace("0 unmet", "1 unmet")
        key = store.capture(args[3], heads, path.read_text(), "Independent response\n" + entry, entry)
        store.save(key, heads)
        return store, key, heads, entry

    def test_owner_decision_on_a_blocker_reaches_the_pull_request(self):
        heading = "## Known issues and risks: 1 open from the review"
        table = ("\n| Issue | Probability | Decision |\n|---|---|---|\n"
                 "| One part of the page moves | About 1% in 100 visits. Estimate: one user | Parked: low use |\n")
        for args, path, remote in self.publications():
            store, key, heads, entry = self.blocker_review(args, path)
            records = []
            def submit(route, previous, title, body, revision):
                records.append(dict(route=route, number=7, title=title, body=body, revision=revision))
            def publish(body):
                return local.publish_local(*args, default_branch="main", title="Checks", body=body,
                                           approve=lambda scope: True, submit=submit,
                                           lookup=lambda route: records[-1] if records else None)
            with self.subTest(layout=args[2].name, step="no decision"):
                with self.assertRaisesRegex(ValueError, "blocker"):
                    publish("Tested\n\n" + heading + table)
            store.decide(key, "I1", "parked 2026-12-31: the export is disabled")
            store.save(key, heads)
            saved = path.read_text()
            self.assertIn(entry + "\n- Accepted " + heads[1] + " round 2 I1: parked 2026-12-31: the export is disabled\n",
                          saved)
            for body in ("Tested", "Tested\n\n" + heading.replace("1", "2") + table,
                         "Tested\n\n## Known issues and risks\n" + table, "Tested. See " + heading):
                with self.subTest(layout=args[2].name, body=body):
                    with self.assertRaisesRegex(ValueError, heading):
                        publish(body)
                    self.assertFalse(git(remote, "branch", "--list"))
                    self.assertEqual(path.read_text(), saved)
            with self.subTest(layout=args[2].name, step="published"):
                publish("Tested\r\n\r\n" + heading + "\r\n" + table)
                self.assertEqual(git(remote, "rev-parse", "topic"), git(args[2], "rev-parse", "HEAD"))
                self.assertIn(heading, records[-1]["body"])
                self.assertEqual(path.read_text(), saved)

    def test_failed_check_stops_a_pull_request_with_all_findings_decided(self):
        marker = self.root / "check-fails"
        fixture = self.git_fixture
        self.git_fixture = lambda worker: fixture(worker.replace(
            'status="passed"', f"status='failed' if __import__('os').path.exists({str(marker)!r}) else 'passed'"))
        body = "Tested\n\n## Known issues and risks: 1 open from the review\n"
        for args, path, remote in self.publications():
            store, key, heads, entry = self.blocker_review(args, path)
            store.decide(key, "I1", "accepted 2026-12-31: the export is disabled")
            store.save(key, heads)
            commit(args[1])
            records = []
            def submit(route, previous, title, body, revision):
                records.append(dict(route=route, number=7, title=title, body=body, revision=revision))
            def publish():
                return local.publish_local(*args, default_branch="main", title="Checks", body=body,
                                           approve=lambda scope: True, submit=submit,
                                           lookup=lambda route: records[-1] if records else None)
            with self.subTest(layout=args[2].name):
                marker.touch()
                with self.assertRaises(ValueError):
                    publish()
                self.assertFalse(git(remote, "branch", "--list"))
                self.assertFalse(records)
                marker.unlink()
                publish()
                self.assertEqual(len(records), 1)

    def test_refused_push_names_the_kept_review_record(self):
        for args, path, remote in self.publications():
            project, repo = args[1], args[2]
            self.save_fixture_review(args, path)
            git(repo, "commit", "-q", "--allow-empty", "-m", "advance")
            store = local.LocalEvidence(*args[:3])
            heads = [git(root, "rev-parse", "HEAD") for root in args[1:3]]
            reply = self.reply(dict(project=project, code=repo, round=3, heads=heads, run_id="demo"))
            key = store.capture(args[3], heads, path.read_text(), reply["response"], reply["entry"])
            store.save(key, heads)
            ref = "refs/heads/topic"
            other = git(repo, "commit-tree", "HEAD^{tree}", "-m", "other")
            git(remote, "fetch", "-q", str(repo), other)
            git(remote, "update-ref", ref, other)
            records = []
            def submit(route, previous, title, body, revision):
                records.append(dict(route=route, number=7, title=title, body=body, revision=revision))
            def publish():
                return local.publish_local(*args, default_branch="main", title="Checks", body="Tested",
                                           approve=lambda scope: True, submit=submit,
                                           lookup=lambda route: records[-1] if records else None)
            with self.subTest(layout=repo.name, step="refused"):
                with self.assertRaises(ValueError) as refused:
                    publish()
                kept = git(project, "rev-parse", "HEAD")
                self.assertNotEqual(kept, heads[0])
                self.assertEqual(git(project, "log", "-1", "--format=%s"), "Record local final review")
                self.assertRegex(str(refused.exception), "push refused.* kept in commit " + kept)
                self.assertEqual(git(remote, "rev-parse", ref), other)
                self.assertFalse(records)
            with self.subTest(layout=repo.name, step="retry"):
                git(remote, "update-ref", "-d", ref)
                publish()
                self.assertEqual(git(project, "rev-parse", "HEAD"), kept)
                self.assertEqual(len(records), 1)

    def test_push_preserves_fast_forward_only(self):
        # AC4, AC5. Even approval of a divergent head cannot authorize rewriting it.
        for args, path, remote in self.publications():
            repo = args[2]
            ref = "refs/heads/topic"
            git(repo, "commit", "-q", "--allow-empty", "-m", "advance")
            self.save_fixture_review(args, path)
            revision = git(repo, "rev-parse", "HEAD")
            parent = git(repo, "rev-parse", "HEAD^")
            other = git(repo, "commit-tree", "HEAD^{tree}", "-m", "other")
            git(remote, "fetch", "-q", str(repo), revision, other)
            writes = []
            def approve(scope):
                self.assertEqual(scope.get("remote_ref"), ref)
                self.assertEqual(scope["remote_head"], git(remote, "rev-parse", ref))
                return True
            def submit(route, prior, title, body, target):
                writes.append(dict(route=route, number=1, title=title, body=body, revision=target))
            def publish():
                return local.publish_local(*args, default_branch="main", title="Checks", body="Tested",
                                           approve=approve, submit=submit,
                                           lookup=lambda route: writes[-1] if writes else None)
            git(remote, "update-ref", ref, other)
            with self.assertRaisesRegex(ValueError, "fast-forward|approval"):
                publish()
            self.assertEqual(git(remote, "rev-parse", ref), other)
            self.assertFalse(writes)
            git(remote, "update-ref", ref, parent)
            self.assertEqual(publish()["revision"], revision)
            self.assertEqual(git(remote, "rev-parse", ref), revision)
            self.assertEqual(len(writes), 1)


    def merge_projects(self):
        # Route the policy's HTTPS base fetch to a local branch in this fixture.
        shim = self.root / "git"
        shim.write_text('#!/bin/sh\ncase " $* " in\n'
                        '  *" ls-remote --exit-code --refs origin refs/heads/main "*) rev=$("' + shutil.which("git") +
                        '" -C "$2" rev-parse refs/heads/main) || exit 1; echo "$rev refs/heads/main"; exit 0;;\n'
                        '  *" fetch --quiet --no-tags --no-write-fetch-head origin refs/heads/main "*|*" fetch --quiet origin main "*) exec "' + shutil.which("git") +
                        '" -C "$2" fetch -q . main;;\nesac\nexec "' + shutil.which("git") + '" "$@"\n')
        shim.chmod(0o755)
        env = dict(os.environ, PATH=str(self.root) + os.pathsep + os.environ["PATH"])
        marker = self.root / "fail"
        worker = f'''import json, pathlib
q = json.load(sys.stdin)
hook = "--anchor-hook" in sys.argv
marker = pathlib.Path({str(marker)!r})
if marker.exists() and marker.read_text() == ("hook" if hook else "suite"):
    sys.exit(1)
print(json.dumps(dict(q, isolated=True, status="passed", **({{}} if hook else {{"clean":True}}))))
'''
        for args, active in self.git_fixture(worker):
            project, repo = args[1:]
            folder = project / "specs/001-demo"
            folder.mkdir(parents=True, exist_ok=True)
            for name in ("plan", "spec", "tasks"):
                (folder / (name + ".md")).write_text("Status: approved\n## T1: Demo\n- Done: yes\n## Reviews\n")
            if repo != project:
                (project / "docs").mkdir()
                (project / "docs/adopted-repo.md").write_text("- Code repo: ../team\n")
                commit(project)
            git(repo, "remote", "add", "origin", "https://example.invalid/demo.git")
            path = repo / "CLAUDE.md"
            path.write_text(CLAUDE)
            commit(repo)
            git(repo, "switch", "-qc", "main")
            path.write_text(CLAUDE.replace("Task: T1", "Task: T2"))
            base = commit(repo)
            git(repo, "switch", "-q", "topic")
            path.write_text(CLAUDE.replace("Task: T1", "Task: T3"))
            head = commit(repo)

            def command(action, consent=None):
                cmd = [sys.executable, "-IS", active.worker.with_name("anchor_local.py"),
                       action, *args, "--base", "main", "--feature", "specs/001-demo"]
                with subprocess.Popen(cmd, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                      stderr=subprocess.PIPE, text=True) as child:
                    if consent is None:
                        return child.communicate("")[0]
                    first = child.stdout.readline()
                    if not first:
                        self.fail(child.communicate()[1])
                    event = json.loads(first)
                    self.assertEqual(event["event"], "merge")
                    info = event["details"]
                    self.assertEqual((info["branch"], info["head"], info["base_sha"]), ("topic", head, base))
                    answer = consent()
                    out, err = child.communicate(json.dumps(dict(nonce=event["nonce"], result=answer)) + "\n")
                    return child.returncode, out, err
            yield args, command, head, base, marker

    def test_installed_current_work_merge(self):
        # AC2, AC4, AC5. Stop the original attempt after a separately approved merge.
        for args, command, head, base, marker in self.merge_projects():
            repo = args[2]
            if args[1] != repo:
                for action in ("review", "pr"):
                    self.assertEqual(command(action), "")
                self.assertEqual(git(repo, "rev-parse", "HEAD"), head)
                continue
            code, out, err = command("review", lambda: True)
            self.assertEqual(code, 0, err)
            result = json.loads(out)
            merged = git(repo, "rev-parse", "HEAD")
            self.assertEqual(git(repo, "show", "-s", "--format=%P", merged), head + " " + base)
            self.assertEqual(result["merge_sha"], merged)
            self.assertIn("Task: T3", str(result["kept"]))
            self.assertEqual(result["checks"], dict(project_commit=merged, code_commit=merged))
            self.assertIn("/anchor review", result["next"])
            self.assertEqual(json.loads(command("review"))["event"], "preflight")
            self.assertEqual(git(repo, "rev-parse", "HEAD"), merged)

    def test_installed_merge_refusals(self):
        # AC2, AC4. Declines, changed inputs and failures never reach PR submission.
        for args, command, head, base, marker in self.merge_projects():
            repo = args[2]
            def rejected(consent):
                code, out, err = command("pr", consent)
                self.assertNotEqual(code, 0)
                self.assertEqual(out, "")
                return err
            rejected(lambda: False)
            def move_base():
                git(repo, "branch", "-f", "main", head)
                return True
            rejected(move_base)
            git(repo, "branch", "-f", "main", base)
            def move_head():
                git(repo, "commit", "--allow-empty", "-qm", "another client")
                return True
            rejected(move_head)
            self.assertEqual(git(repo, "rev-parse", "HEAD^"), head)
            git(repo, "switch", "-qc", "temporary")
            git(repo, "branch", "-f", "topic", head)
            git(repo, "switch", "-q", "topic")
            extra = repo / "keep"
            rejected(lambda: bool(extra.write_text("mine")))
            self.assertEqual(extra.read_text(), "mine")
            extra.unlink()
            marker.write_text("hook")
            self.assertIn("hook", rejected(lambda: True))
            self.assertEqual(git(repo, "rev-parse", "HEAD"), head)
            marker.write_text("suite")
            self.assertIn("merge", rejected(lambda: True))
            self.assertEqual(git(repo, "show", "-s", "--format=%P", "HEAD"), head + " " + base)
            break


    def test_planning_routes_final_decisions(self):
        # AC1, AC3, AC5. Test the shipped instructions and the installed private pipe.
        root = Path(__file__).resolve().parents[1]
        chart = (root / ".claude/skills/anchor/actions/chart.md").read_text()
        self.assertIn("`decide`", chart)
        self.assertIn("Authenticated review evidence", chart)
        self.assertNotIn("For final decisions use the protected host procedure", chart)
        self.assertNotIn("| authenticate reports and decisions,", (root / "docs/workflow.md").read_text())
        for args, path in self.review_projects():
            home, project, team, feature = args
            store = local.LocalEvidence(*args[:3])
            heads = [git(repo, "rev-parse", "HEAD") for repo in (project, team)]
            req = dict(project=project, code=team, heads=heads, round=1, run_id="test")
            entry = self.reply(req, True)["entry"]
            base = path.read_text()
            key = store.capture(feature, heads, base, entry, entry)
            store.save(key, heads)
            controller = local.status(*args[:3])["controller"]
            def decide(ref, reason, answer=None, ok=False):
                cmd = [sys.executable, "-IS", controller, "decide", *args[:3], "--base", "main"]
                with subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                      stderr=subprocess.PIPE, text=True) as child:
                    child.stdin.write(json.dumps([ref, "I1", reason]) + "\n")
                    child.stdin.flush()
                    reply = ""
                    if answer is not None:
                        event = json.loads(child.stdout.readline())
                        self.assertEqual(event["event"], "decision")
                        self.assertEqual(event["details"]["record"]["entry"], entry)
                        reply = json.dumps(dict(nonce=event["nonce"], result=answer)) + "\n"
                    out, err = child.communicate(reply)
                    self.assertEqual(child.returncode == 0, ok, (out, err))
                    if ok:
                        self.assertEqual(json.loads(out)["key"], ref)
                    else:
                        self.assertEqual(out, "")
            before = path.read_bytes()
            decide(key, "Limited impact", False)
            self.assertEqual(store.original(key)["decisions"], {})
            blocked = entry.replace("Blockers: none", "Blockers: I1")
            other = store.capture(feature, heads, base, blocked, blocked)
            decide(other, "Cannot waive")
            self.assertEqual(store.original(other)["decisions"], {})
            self.assertEqual(path.read_bytes(), before)
            decide(key, "Limited impact", True, ok=True)
            saved = path.read_bytes()
            self.assertEqual(saved.count(b"- Accepted "), 1)
            path.write_bytes(before)  # Private decision survived an interrupted file save.
            decide(key, "Limited impact", ok=True)
            decide(key, "Changed reason")
            store.path(key).unlink()
            decide(key, "Limited impact")
            policy = home / "policy.json"
            policy.write_text(local.registration(local.roots(home, project, team), "authenticated"))
            decide(other, "Cannot waive")
            self.assertEqual(path.read_bytes(), saved)


    def orphaned_reviews(self):
        for args, path in self.review_projects():
            spec = path.with_name("spec.md")
            spec.write_text("Brief path: Accelerated\n" + spec.read_text())
            commit(self.project)
            store = local.LocalEvidence(*args[:3])
            heads = [git(repo, "rev-parse", "HEAD") for repo in args[1:3]]
            request = dict(project=args[1], code=args[2], heads=heads, round=1, run_id="fixture")
            reply = self.reply(request, finding=True)
            key = store.capture(args[3], heads, path.read_text(), reply["response"], reply["entry"])
            store.decide(key, "I1", "Preserve this decision")
            store.save(key, heads)
            if args[1] == args[2]:
                store.path(key).unlink()
            else:
                store.path(key).write_bytes(b"damaged")
                path.write_bytes(path.read_bytes().replace(b"this decision\n\n## Later", b"thi## Later"))
            yield args, path, key

    def test_review_recovers_without_original(self):
        # AC2–5. Recovery needs consent, preservation and a new full response.
        for args, path, key in self.orphaned_reviews():
            saved = path.read_bytes()
            store = local.LocalEvidence(*args[:3])
            with self.assertRaises((ValueError, OSError)):
                store.decide(key, "I1", "Keep")
            with self.assertRaises(ValueError):
                local.verify_local(*args, default_branch="main")
            calls = []
            def fresh(request):
                calls.append(request["scope"])
                return self.reply(request, finding=True)
            def run(**options):
                return local.local_review(*args, default_branch="main", preflight=lambda r: r["heads"],
                                          dispatch=fresh, **options)
            with self.assertRaisesRegex(ValueError, "tasks.md.*recover"):
                run()
            offers = []
            def consent(offer):
                offers.append(offer)
                return len(offers) > 1
            with self.assertRaises(ValueError):
                run(recover=consent)
            self.assertEqual(path.read_bytes(), saved)
            self.assertEqual(calls, [])
            self.assertEqual(offers[0]["path"], str(path))
            self.assertIn("Preserve", offers[0]["diff"])
            with patch.object(local, "run_checks", side_effect=ValueError("offline")):
                with self.assertRaisesRegex(ValueError, "offline"):
                    run(recover=consent)
            self.assertEqual(Path(offers[-1]["backup"]).read_bytes(), saved)
            self.assertNotIn(b"Preserve", path.read_bytes())
            private = []
            result = run(recover=lambda offer: private.append(offer) or True)
            self.assertEqual(len(private), int(args[1] != args[2]))
            if private:
                self.assertEqual(private[0]["path"], str(store.path(key)))
                self.assertEqual(Path(private[0]["backup"]).read_bytes(), b"damaged")
            self.assertEqual(result["round"], 1)
            self.assertEqual(run(), result)
            self.assertEqual(calls, ["full"])
            self.assertNotIn("Accepted", path.read_text())
            self.assertEqual(path.read_text().count("local full review"), 1)
            self.assertEqual(store.original(result["key"])["decisions"], {})

    def test_review_recovery_preserves_conflicts(self):
        # AC3. No backup failure or intervening edit may consume a review.
        for args, path, key in self.orphaned_reviews():
            saved = path.read_bytes()
            def run(**options):
                return local.local_review(*args, default_branch="main", preflight=lambda r: self.fail(),
                                          dispatch=lambda r: self.fail(), **options)
            with self.assertRaisesRegex(ValueError, "tasks.md.*recover"):
                run()
            with patch.object(local, "atomic_save", side_effect=OSError("interrupted")):
                with self.assertRaisesRegex(OSError, "interrupted"):
                    run(recover=lambda r: True)
            self.assertEqual(path.read_bytes(), saved)
            def edit(offer):
                path.write_bytes(saved + b"keep my edit")
                return True
            with self.assertRaises(ValueError):
                run(recover=edit)
            self.assertEqual(path.read_bytes(), saved + b"keep my edit")
            with self.assertRaises(ValueError):
                run(recover=lambda r: self.fail())
            path.write_bytes(saved)
            def move(offer):
                git(args[2], "commit", "--allow-empty", "-qm", "changed")
                return True
            with self.assertRaises(ValueError):
                run(recover=move)
            self.assertEqual(path.read_bytes(), saved)

    def test_registration_creates_private_parents(self):
        # AC1, AC2. A fresh installation has no Anchor directories yet.
        source, pin = self.distribution()
        runtime = dict(docker="/bin/echo", socket=str(self.root/"socket"), image="sha256:"+"a"*64)
        before = self.root.stat().st_mode
        for team in (self.project, self.team):
            for action in ("setup" if team == self.project else "adopt", "migrate"):
                home = self.root / (team.name + action) / "anchor" / "private"
                args = home, self.project, team
                argv = ["ctl", action, *map(str, args), "--source", str(source), "--pin", pin]
                mode = "authenticated" if action == "migrate" else "local"
                if action == "migrate":
                    argv.extend(["--mode", mode])
                data = json.dumps(dict(runtimes=[runtime]))
                with patch.object(sys, "argv", argv), patch.object(sys, "stdin", io.StringIO(data)), \
                        patch.object(local, "require_proof"), \
                        patch.object(anchor_worker, "select_runtime", return_value=runtime):
                    result = local.command_line()
                self.assertEqual((result["mode"], result["pin"]), (mode, pin))
                self.assertEqual(local.policy(*args), mode)
                for path in (home, home.parent, home.parent.parent):
                    self.assertEqual(path.stat().st_mode & 0o777, 0o700)
                saved = (home/"policy.json").read_bytes()
                with self.assertRaises(ValueError):
                    local.register(*args)
                self.assertEqual((home/"policy.json").read_bytes(), saved)
                (home/"policy.json").unlink()
                for check in (local.status, local.register, local.policy):
                    with self.assertRaises(ValueError):
                        check(*args)
                with self.assertRaises(ValueError):
                    local.configure(*args, source, pin, operation="upgrade", runtimes=[runtime])
                self.assertFalse((home/"policy.json").exists())
        self.assertEqual(self.root.stat().st_mode, before)

    def test_registration_refuses_redirected_parents(self):
        # AC1, AC2. Redirect immediately before the last mkdir.
        for team in (self.project, self.team):
            parent = self.root / ("base-" + team.name)
            home = parent / "private"
            args = home, self.project, team
            parent.write_text("keep")
            with self.assertRaises((OSError, ValueError)):
                local.register(*args)
            self.assertEqual(parent.read_text(), "keep")
            parent.unlink()
            parent.mkdir()
            moved = parent.with_suffix(".old")
            mkdir = os.mkdir
            def redirect(path, *values, **kwargs):
                if Path(path).name == home.name:
                    parent.rename(moved)
                    parent.symlink_to(team)
                return mkdir(path, *values, **kwargs)
            with patch.object(os, "mkdir", redirect), self.assertRaises((ValueError, OSError)):
                local.register(*args)
            self.assertTrue(parent.is_symlink())
            self.assertEqual(list(team.iterdir()), [])
            with self.assertRaises(ValueError):
                local.register(*args)
            parent.unlink()
            local.register(*args)
            self.assertEqual(local.policy(*args), "local")

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.project = self.root / "project"
        self.team = self.root / "team"
        self.home = self.root / "private"
        self.project.mkdir()
        self.team.mkdir()

    def distribution(self):
        source = self.root / "distribution"
        init(source)
        for name in (*WORKFLOW_FILES, "scripts/anchor_local.py"):
            path = source / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes((Path(__file__).resolve().parents[1] / name).read_bytes())
        for tool in ("git", "worker"):
            path = source / ("scripts/anchor_" + tool + ".py")
            path.write_text("#!/usr/bin/env python3\nANCHOR_" + tool.upper() + "_PROTOCOL = 1\n" +
                            ("INDEPENDENT_EVIDENCE_PROTOCOL = 2\nprint('anchor-evidence-v2')\n"
                             if tool == "worker" else ""))
            path.chmod(0o755)
        return source, commit(source)

    def git_fixture(self, worker):
        source, _ = self.distribution()
        script = source / "scripts/anchor_git.py"
        script.write_bytes(Path(__file__).with_name("anchor_git.py").read_bytes())
        (source / "scripts/anchor_worker.py").write_text(
            "#!/usr/bin/env python3\nANCHOR_WORKER_PROTOCOL = 1\n"
            "INDEPENDENT_EVIDENCE_PROTOCOL = 2\n"
            "import sys\nif '--anchor-probe' in sys.argv: print('anchor-evidence-v2'); sys.exit(0)\n" +
            worker.replace("q = json.load(sys.stdin)", "q = json.load(sys.stdin)\n"
                           "if 'evidence' in q: q.update(receipt=q['evidence'], notices=[])"))
        pin = commit(source)
        for repo in (self.project, self.team):
            git(repo, "init", "-qb", "topic")
            git(repo, "config", "user.email", "test@example.invalid")
            git(repo, "config", "user.name", "Test")
            (repo / "app").write_text("old")
            commit(repo)
        for team in (self.project, self.team):
            args = self.root / ("controls-" + team.name), self.project, team
            local.register(*args)
            # Direct controller tests have no network remote. Stand in for
            # the host lookup only when the caller supplied no merge result.
            with patch.object(local, "default_check_base", create=True,
                              side_effect=lambda *_: git(team, "rev-parse", "HEAD")):
                yield args, local.install(*args, source, pin)

    def private_reports(self):
        feature = "specs/001-demo"
        path = self.project / feature / "tasks.md"
        path.parent.mkdir(parents=True)
        for team in (self.project, self.team):
            path.write_text("## Reviews\n\n## Later\nKeep this text.\n")
            args = self.root / ("private-" + team.name), self.project, team
            local.register(*args)
            yield args, feature, path

    def response(self, args, number, title="Limit"):
        code = str(number) * 40
        heads = ("a" * 40 if args[1] != args[2] else code, code)
        pair = code + (", companion " + heads[0] if heads[0] != code else "")
        entry = (f"- 2026-12-15, local full review, round {number}, at {pair}, clean: "
                 "0 unmet, 1 important, 0 pre-existing, 0 diagram, 0 nit\n"
                 "  - Scope: AC1 | Reason: full | Proof: demo | Blockers: none\n"
                 f"  - I1 [AC1]: {title}")
        return heads, "Reviewer output\n" + entry + "\nEnd", entry

    def review_projects(self):
        feature = "specs/001-demo"
        worker = '''import json
q = json.load(sys.stdin)
print(json.dumps(dict(q, isolated=True, clean=True, status="passed")))
'''
        for args, active in self.git_fixture(worker):
            folder = self.project / feature
            folder.mkdir(parents=True, exist_ok=True)
            if args[1] != args[2]:
                (self.project / "docs").mkdir()
                (self.project / "docs/adopted-repo.md").write_text("- Code repo: ../team\n")
            (folder / "spec.md").write_text("Status: approved\n## Acceptance criteria\n- AC1: Demo\n")
            (folder / "plan.md").write_text("Status: approved\n")
            path = folder / "tasks.md"
            path.write_text("Status: approved\n## T1: Demo\n- Done: yes\n## Reviews\n\n## Later\n")
            commit(self.project)
            yield (*args, feature), path

    @staticmethod
    def reply(request, finding=False):
        project, code = request["heads"]
        pair = code if request["project"] == request["code"] else f"{code}, companion {project}"
        summary = "0 unmet, 1 important, 0 pre-existing, 0 diagram, 0 nit" if finding else "nothing to fix"
        entry = (f"- 2026-12-15, local full review, round {request['round']}, at {pair}, clean: {summary}\n"
                 "  - Scope: AC1 | Reason: first | Proof: tests passed | Blockers: none")
        if finding:
            entry += "\n  - I1 [AC1]: Layout problem"
        return dict(run_id=request["run_id"], entry=entry, response="Local review\n" + entry)

    def save_fixture_review(self, args, path, blocker=False):
        store = local.LocalEvidence(*args[:3])
        heads = [git(repo, "rev-parse", "HEAD") for repo in args[1:3]]
        req = dict(project=args[1], code=args[2], round=path.read_text().count("local full review") + 1,
                   heads=heads, run_id="fixture")
        entry = self.reply(req, blocker)["entry"]
        if blocker:
            entry = entry.replace("Blockers: none", "Blockers: I1")
        key = store.capture(args[3], heads, path.read_text(), "Independent response\n" + entry, entry)
        store.save(key, heads)
        commit(args[1])
        return key

    def publications(self):
        fixture = self.git_fixture
        def with_hooks(worker):
            return fixture(worker.replace("clean=True,", "**({} if '--anchor-hook' in sys.argv else {'clean': True}),"))
        self.git_fixture = with_hooks
        for args, path in self.review_projects():
            remote = self.root / ("remote-" + args[2].name)
            remote.mkdir()
            git(remote, "init", "--bare", "-q")
            git(args[2], "remote", "add", "origin", str(remote))
            self.save_fixture_review(args, path)
            yield args, path, remote

    def test_discovery_before_probe(self):
        # AC1, AC2: do not execute discovered tools or contact sockets under either root.
        source, pin = self.distribution()
        trusted = self.root / "docker"
        trusted.touch()
        for team in (self.project, self.team):
            action = "setup" if team == self.project else "adopt"
            argv = ["ctl", action, str(self.home), str(self.project), str(team),
                    "--source", str(source), "--pin", pin]
            for kind in ("docker", "socket"):
                candidate = team / kind
                candidate.touch()
                with self.subTest(kind=kind, layout=team.name), patch.object(sys, "argv", argv), \
                        patch.object(sys, "stdin", io.StringIO(json.dumps(dict(image="sha256:"+"a"*64)))), \
                        patch("shutil.which", return_value=str(candidate if kind == "docker" else trusted)), \
                        patch("subprocess.check_output", return_value="unix://"+str(candidate)) as observed, \
                        patch.object(anchor_worker, "select_runtime", side_effect=ValueError) as probe:
                    with self.assertRaises(ValueError):
                        local.command_line()
                    if kind == "docker":
                        observed.assert_not_called()
                    probe.assert_not_called()

    def test_runtime_cpu_budget(self):
        source, pin = self.distribution()
        args = self.root / "cpu-home", self.project, self.project
        pair = local.roots(*args)
        socket = self.root / "socket"
        socket.touch()
        runtime = dict(docker=sys.executable, socket=str(socket), image="sha256:" + "a"*64)
        with patch.object(worker, "docker", return_value=b"") as docker, \
                patch.dict(os.environ, ANCHOR_CHECK_JOBS="1", ANCHOR_CPUS="17"):
            for cpu in (None, 2, 8):
                docker.reset_mock()
                profile = runtime if cpu is None else dict(runtime, cpus=cpu)
                worker.run_container(profile, self.project, ".", [["setup"], ["suite"]])
                runs = [c.args for c in docker.call_args_list if c.args[1] == "run"]
                self.assertEqual(len(runs), 3)
                for argv in runs:
                    self.assertEqual([x for x in argv[2:] if x.startswith("--cpus=")], [f"--cpus={cpu or 2}"])
                    for flag in ("--memory=2g", "--pids-limit=256", "--network=none", "--read-only"):
                        self.assertIn(flag, argv)
            for bad in (True, False, 0, -1, 1.5, "8", None):
                docker.reset_mock()
                profile = dict(runtime, cpus=bad)
                with self.assertRaises(ValueError):
                    worker.run_container(profile, self.project, ".", [["suite"]])
                with self.assertRaises(ValueError):
                    local.configure(*args, source, pin, operation="setup", runtimes=[profile])
                docker.assert_not_called()
                self.assertFalse(args[0].exists())

        with patch("shutil.which", return_value=sys.executable), \
                patch("subprocess.check_output", return_value=f"unix://{socket}"), \
                patch.object(worker, "select_runtime"):
            converted = local.local_profile(dict(image=runtime["image"], cpus=8), pair)
            self.assertEqual(converted["runtimes"][0]["cpus"], 8)
        profile = dict(runtime, cpus=8)
        local.configure(*args, source, pin, operation="setup", runtimes=[profile])
        for _ in range(2):
            active = (args[0] / "current").read_bytes()
            with self.assertRaises(ValueError):
                local.configure(*args, source, pin, operation="upgrade", runtimes=[dict(runtime, cpus=0)])
            self.assertEqual((args[0] / "current").read_bytes(), active)
            local.configure(*args, source, pin, operation="upgrade", runtimes=[profile])
            self.assertEqual(json.loads((args[0] / "runtimes.json").read_text()), [profile])

    def test_worker_before_activation(self):
        # AC1, AC5: only the normal command validates a usable host before calling the installer.
        source, pin = self.distribution()
        for team in (self.project, self.team):
            home = self.root / ("profile-"+team.name)
            args = home, self.project, team
            runtime = dict(docker="/bin/echo", socket=str(self.root/"missing"), image="sha256:"+"a"*64)
            profile = dict(runtimes=[runtime])
            def invoke(action, data):
                argv = ["ctl", action, *map(str, args), "--source", str(source), "--pin", pin]
                with patch.object(sys, "argv", argv), patch.object(sys, "stdin", io.StringIO(json.dumps(data))), \
                        patch.object(local, "require_proof"):
                    return local.command_line()
            action = "setup" if team == self.project else "adopt"
            with self.assertRaisesRegex(ValueError, "runtime"):
                invoke(action, profile)
            self.assertFalse(home.exists())
            with patch.object(anchor_worker, "select_runtime", return_value=runtime):
                invoke(action, profile)
            prior = (home/"current").read_bytes()
            with self.assertRaisesRegex(ValueError, "runtime"):
                invoke("upgrade", {})
            self.assertEqual((home/"current").read_bytes(), prior)
            with patch.object(anchor_worker, "select_runtime", return_value=runtime):
                self.assertEqual(invoke("upgrade", {})["mode"], "local")

    def test_upgrade_replaces_only_the_approved_worker_image(self):
        source, pin = self.distribution()
        old, new = "sha256:" + "a"*64, "sha256:" + "b"*64
        for team in (self.project, self.team):
            home = self.root / ("image-" + team.name)
            args = home, self.project, team
            runtime = dict(docker="/bin/echo", socket=str(self.root/"missing"), image=old,
                           setup=[["true"]], readiness=[["true"]], cpus=8)
            record, backup = home / "runtimes.json", home / "runtimes.previous.json"

            def invoke(data, *options, available=True, action="upgrade"):
                argv = ["ctl", action, *map(str, args), "--source", str(source), "--pin", pin, *options]
                found = patch.object(anchor_worker, "select_runtime") if available else patch.object(local, "status")
                with patch.object(sys, "argv", argv), patch.object(sys, "stdin", io.StringIO(json.dumps(data))), \
                        patch.object(local, "require_proof"), found:
                    return local.command_line()

            invoke(dict(runtimes=[runtime]), action="setup" if team == self.project else "adopt")
            first = record.read_bytes()
            active = (home / "current").read_bytes()
            refused = (
                ("no replacement request", lambda: local.configure(
                    *args, source, pin, operation="upgrade", runtimes=[dict(runtime, image=new)])),
                ("another changed field", lambda: local.configure(
                    *args, source, pin, operation="upgrade", runtimes=[dict(runtime, image=new, cpus=4)],
                    replace_image=True)),
                ("a tag", lambda: invoke({}, "--replace-image", "worker:latest")),
                ("no ID", lambda: invoke({}, "--replace-image")),
                ("an empty ID", lambda: invoke({}, "--replace-image", "")),
                ("a short ID", lambda: invoke({}, "--replace-image", "sha256:" + "b"*12)),
                ("more input", lambda: invoke(dict(image=new), "--replace-image", new)),
                ("an image that Docker lacks", lambda: invoke({}, "--replace-image", new, available=False)),
                ("a setup action", lambda: invoke({}, "--replace-image", new, action="migrate")),
                # The permission question reads the command, so the image must be visible there in full.
                ("an image in the private input", lambda: invoke(dict(runtimes=[dict(runtime, image=new)]))),
                ("a request in the private input", lambda: invoke(dict(replace_image=new))),
                ("a shortened option", lambda: invoke({}, "--replace-i", new)),
            )
            for name, attempt in refused:
                with self.subTest(layout=team.name, refused=name):
                    with self.assertRaises((ValueError, SystemExit)), patch.object(sys, "stderr", io.StringIO()):
                        attempt()
                    self.assertEqual(record.read_bytes(), first)
                    self.assertFalse(backup.exists())
                    self.assertEqual((home / "current").read_bytes(), active)
            with self.subTest(layout=team.name, stopped="the installation"):
                with patch.object(local, "install", side_effect=ValueError("no space")):
                    with self.assertRaisesRegex(ValueError, "no space"):
                        invoke({}, "--replace-image", new)
                self.assertEqual(record.read_bytes(), first)
                self.assertFalse(backup.exists())
            save = local.atomic_save
            def stop_at_profile(path, *data):
                if path == record:
                    raise OSError("no space")
                save(path, *data)
            with self.subTest(layout=team.name, stopped="the save after the installation"):
                with patch.object(local, "atomic_save", side_effect=stop_at_profile):
                    with self.assertRaisesRegex(OSError, "no space"):
                        invoke({}, "--replace-image", new)
                self.assertEqual(record.read_bytes(), first)
                self.assertNotEqual((home / "current").read_bytes(), active)
            # The same request then finishes the replacement.
            for _ in range(2):
                with self.subTest(layout=team.name, replaced=_):
                    self.assertEqual(invoke({}, "--replace-image", new)["mode"], "local")
                    self.assertEqual(json.loads(record.read_text()), [dict(runtime, image=new)])
                    self.assertEqual(backup.read_bytes(), first)
            self.assertEqual(invoke({})["mode"], "local")
            self.assertEqual(json.loads(record.read_text()), [dict(runtime, image=new)])

    def test_upgrade_replaces_no_image_in_authenticated_mode(self):
        source, pin = self.distribution()
        for team in (self.project, self.team):
            args = self.root / ("auth-image-" + team.name), self.project, team
            local.register(*args, mode="authenticated")
            argv = ["ctl", "upgrade", *map(str, args), "--source", str(source), "--pin", pin,
                    "--replace-image", "sha256:" + "b"*64]
            with patch.object(sys, "argv", argv), patch.object(sys, "stdin", io.StringIO("{}")), \
                    patch.object(local, "require_proof"), self.assertRaises(ValueError):
                local.command_line()
            self.assertFalse((args[0] / "runtimes.json").exists())

    def test_setup_registers_local_final_review(self):
        # AC1, AC5: installation and subsequent discovery are normal commands.
        source, _ = self.distribution()
        for script in ("anchor_git.py", "anchor_worker.py"):
            (source / "scripts" / script).write_bytes(Path(__file__).with_name(script).read_bytes())
        pin = commit(source)
        for root in (self.project, self.team):
            init(root / "app")
        for team in (self.project, self.team):
            home = self.root / (team.name + "-home")
            project, code = self.project / "app", team / "app"
            action = "setup" if project == code else "adopt"
            runtime = dict(docker="/bin/echo", socket="/tmp/synthetic.sock", image="sha256:" + "a"*64)
            result = local.configure(home, project, code, source, pin, operation=action, runtimes=[runtime])
            self.assertEqual(result["mode"], "local")
            self.assertEqual(json.loads((home / "runtimes.json").read_text()), [runtime])
            self.assertEqual(Path(result["controller"]).parent, local.installation(home, project, code).worker.parent)
            info = subprocess.check_output([sys.executable, "-IS", result["controller"], "status",
                                            home, project, code], text=True)
            self.assertEqual(json.loads(info), result)
            self.assertEqual(result["pin"], pin)
            self.assertIn("/anchor review", result["next"])

    def test_upgrade_keeps_authenticated_mode(self):
        # AC1: preserve prior requirements even without an available worker.
        source, pin = self.distribution()
        for team in (self.project, self.team):
            args = self.root / ("auth-" + team.name), self.project, team
            local.register(*args, mode="authenticated")
            result = local.configure(*args, source, pin, operation="upgrade", runtimes=[])
            self.assertEqual(result["mode"], "authenticated")
            self.assertFalse((args[0] / "runtimes.json").exists())
            with self.assertRaises(ValueError):
                local.configure(*args, source, pin, operation="upgrade", runtimes=[], mode="local")
            with self.assertRaises(ValueError):
                local.LocalEvidence(*args)
            (args[0] / "policy.json").unlink()
            with self.assertRaises(ValueError):
                local.configure(*args, source, pin, operation="upgrade", runtimes=[])
            self.assertFalse((args[0] / "policy.json").exists())

    def test_companion_hook_selection(self):
        # AC4: an adopted companion keeps starter files but disables its hook path.
        repo = self.project / "private"
        init(repo)
        git(repo, "branch", "-M", "main")
        hooks = repo / ".githooks"
        hooks.mkdir()
        hook = hooks / "pre-commit"
        hook.write_text("#!/bin/sh\nexit 1\n")
        hook.chmod(0o755)
        head = commit(repo)
        (self.home / "copies").mkdir(parents=True)
        request = dict(roots=[str(repo)] * 2, repository=str(repo), heads=[head] * 2,
                       branch="main", argv=["commit", "-m", "record"], tree=git(repo, "write-tree"))
        for active in (True, False):
            with patch.object(verifier, "GIT", "git"), patch.object(anchor_worker, "run_container") as run:
                with patch.object(verifier, "head", return_value=head), patch.object(
                        verifier, "snapshot", side_effect=lambda *a: self.hook_copy(repo, a[-1])):
                    anchor_worker.hook_checks(dict(request, required=hook_manifest(hooks) if active else None),
                                              self.home, {})
                self.assertEqual(["./.githooks/pre-commit"] in run.call_args.args[-1], active)

    @staticmethod
    def hook_copy(repo, target):
        copy = target / "tree" / "repo"
        copy.parent.mkdir(parents=True)
        git(target, "clone", "-q", str(repo), str(copy))
        return dict(project=str(copy))

    def test_adoption_metadata(self):
        # AC2, AC4: preserve disabled starter pushes and editor metadata.
        for args, _ in self.git_fixture(""):
            git(args[1], "config", "remote.starter.pushurl", "DISABLED")
            git(args[2], "config", "branch.topic.vscode-merge-base", "origin/main")
            with local.git_session(*args, default_branch="main"):
                self.assertEqual(git(args[1], "config", "remote.starter.pushurl"), "DISABLED")

    def test_private_publication_fields(self):
        # AC5: validate both fields before contacting the PR host.
        for args, path, remote in self.publications():
            if args[1] == args[2]:
                continue
            for private in ("../project/docs/handoff.md", path.parent.name, git(args[1], "rev-parse", "HEAD^")):
                for field in ("body", "title"):
                    with self.subTest(field=field, private=private):
                        values = dict(title="Checks", body="Tested")
                        values[field] += " " + private
                        with self.assertRaisesRegex(ValueError, "private"):
                            local.publish_local(*args, default_branch="main", **values, approve=None,
                                                lookup=lambda route: self.fail("private content"), submit=None)

    def test_host_https_transport(self):
        # AC4: simulate a private remote with no real network or credential access.
        url = "https://github.com/example/project.git"
        shim = self.root / "git"
        shim.write_text("#!/bin/sh\n" + r'''
case " $* " in
  *" ls-remote "*)
    case "$*" in
      *"credential.https://github.com/example/project.git.helper="*" auth git-credential"*) exit 0;;
      *) exit 8;;
    esac;;
esac
''' + 'exec "' + shutil.which("git") + '" "$@"\n')
        shim.chmod(0o755)
        helper = self.root / "gh"
        helper.write_text("#!/bin/sh\nexit 1\n")
        helper.chmod(0o755)
        for args, _ in self.git_fixture(""):
            git(args[2], "remote", "add", "origin", url)
            (args[0] / "github.json").write_text(json.dumps(dict(destination=url, gh=str(helper))))
            with local.git_session(*args, default_branch="main") as (active, env):
                env["PATH"] = str(self.root) + os.pathsep + env["PATH"]
                run = subprocess.run([active.git_policy, "-C", args[2], "anchor-remote", url, "topic"],
                                     env=env, capture_output=True)
                self.assertEqual(run.returncode, 0, run.stderr)
                git(args[2], "remote", "set-url", "origin", url + "2")
                run = subprocess.run([active.git_policy, "-C", args[2], "anchor-remote", url + "2", "topic"],
                                     env=env, capture_output=True)
                self.assertNotEqual(run.returncode, 0)

    def state_writing_cli(self, home, team, remote):
        """Register a GitHub CLI that writes its state file like gh. Serve the HTTPS remote from a local one."""
        url = "https://github.com/example/project.git"
        log = self.root / "gh-log"
        log.write_text("")
        helper = self.root / "gh"
        # gh uses XDG_STATE_HOME, then HOME, then a relative .local/state in its working folder.
        helper.write_text(f'''#!/bin/sh
state="${{XDG_STATE_HOME:-${{HOME:+$HOME/}}.local/state}}/gh"
mkdir -p "$state" && echo id > "$state/device-id" || exit 1
(cd "$state" && pwd -P) >> "{log}"
echo "$GH_CONFIG_DIR" >> "{log}"
echo "$GIT_CONFIG_GLOBAL" >> "{log}"
echo username=test
echo password=test
''')
        helper.chmod(0o755)
        shim = self.root / "git"
        # Git starts the credential helper for an HTTPS remote. Do that, then use the local remote.
        shim.write_text(f'''#!{sys.executable}
import os, subprocess, sys
real, url, remote = {shutil.which("git")!r}, {url!r}, {str(remote)!r}
args = sys.argv[1:]
if url in args and ("ls-remote" in args or "push" in args):
    cut = next(i for i, arg in enumerate(args) if arg in ("ls-remote", "push"))
    fill = subprocess.run([real, *args[:cut], "credential", "fill"], input=f"url={{url}}\\n\\n".encode(),
                          stdout=subprocess.DEVNULL)
    if fill.returncode:
        sys.exit(8)
    args = [remote if arg == url else arg for arg in args]
os.execv(real, [real, *args])
''')
        shim.chmod(0o755)
        git(team, "remote", "set-url", "origin", url)
        (home / "github.json").write_text(json.dumps(dict(destination=url, gh=str(helper))))
        return url, log

    def check_cli_state(self, args, log):
        for repo in args[1:3]:
            self.assertEqual(git(repo, "status", "--porcelain", "--untracked-files=all", "--ignored"), "")
        lines = log.read_text().splitlines()
        self.assertTrue(lines, "the GitHub CLI did not run")
        home = str(args[0].resolve()) + os.sep
        # The Git helper runs without HOME, even when the test runner sets it.
        config_dir = Path(pwd.getpwuid(os.getuid()).pw_dir) / ".config" / "gh"
        for state, config, settings in zip(lines[::3], lines[1::3], lines[2::3]):
            self.assertTrue(state.startswith(home), state)
            # The controller removes the session folder, so the state must be inside it.
            session, *rest = Path(state).relative_to(args[0].resolve()).parts
            self.assertTrue(session.startswith("session-") and rest == ["state", "gh"], state)
            for repo in args[1:3]:
                self.assertFalse((state + os.sep).startswith(str(repo.resolve()) + os.sep), state)
            self.assertEqual(config, str(config_dir))
            self.assertTrue(str(Path(settings).resolve()).startswith(home), settings)

    def test_github_cli_state_stays_outside_checkout(self):
        # AC1, AC3: a read of the remote head leaves both repos clean.
        for args, _ in self.git_fixture(""):
            with self.subTest(layout=args[2].name):
                remote = self.root / ("state-remote-" + args[2].name)
                remote.mkdir()
                git(remote, "init", "--bare", "-q")
                git(args[2], "remote", "add", "origin", str(remote))
                url, log = self.state_writing_cli(*args[::2], remote)
                with local.git_session(*args, default_branch="main") as (active, env):
                    env["PATH"] = str(self.root) + os.pathsep + env["PATH"]
                    run = subprocess.run([active.git_policy, "-C", args[2], "anchor-remote", url, "topic"],
                                         env=env, capture_output=True)
                    self.assertEqual(run.returncode, 0, run.stderr)
                self.check_cli_state(args, log)

    def test_publication_continues_after_github_cli_writes_state(self):
        # AC1, AC2: the push leaves both repos clean and publication reaches the pull request step.
        for args, path, remote in self.publications():
            with self.subTest(layout=args[2].name):
                url, log = self.state_writing_cli(*args[::2], remote)
                self.save_fixture_review(args, path)
                records = []
                def submit(route, previous, title, body, revision):
                    records.append(dict(route=route, number=7, title=title, body=body, revision=revision))
                with patch.dict(os.environ, PATH=str(self.root) + os.pathsep + os.environ["PATH"]):
                    local.publish_local(*args, default_branch="main", title="Checks", body="Verified",
                                        approve=lambda scope: True,
                                        lookup=lambda route: records[-1] if records else None, submit=submit)
                head = git(args[2], "rev-parse", "HEAD")
                self.assertEqual([record["revision"] for record in records], [head])
                self.assertEqual(records[0]["route"]["destination"], url)
                self.assertEqual(git(remote, "rev-parse", "topic"), head)
                self.check_cli_state(args, log)

    def test_private_main_bookkeeping(self):
        # AC4, AC5: private progress stays on companion main, never the team default branch.
        for args, path, remote in self.publications():
            if args[1] == args[2]:
                continue
            git(args[1], "branch", "-m", "main")
            heads = [git(root, "rev-parse", "HEAD") for root in args[1:3]]
            store = local.LocalEvidence(*args[:3])
            reply = self.reply(dict(project=args[1], code=args[2], round=2, heads=heads, run_id="demo"))
            key = store.capture(args[3], heads, path.read_text(), reply["response"], reply["entry"])
            store.save(key, heads)
            records = []
            def submit(route, previous, title, body, revision):
                records.append(dict(route=route, number=7, title=title, body=body, revision=revision))
            local.publish_local(*args, default_branch="main", title="Checks", body="Verified",
                                approve=lambda scope: True, lookup=lambda route: records[-1] if records else None,
                                submit=submit)
            self.assertEqual(git(args[1], "rev-parse", "main^"), heads[0])
            self.assertEqual(git(remote, "rev-parse", "topic"), heads[1])
            self.assertEqual(git(remote, "branch", "--list", "main"), "")

    def test_local_publication_requires_exact_approval(self):
        # AC4: a decision belongs only to the displayed operation.
        for args, path, remote in self.publications():
            options = dict(default_branch="main", title="Improve checks", body="Tested locally",
                           lookup=lambda route: None, submit=lambda *a: self.fail("unexpected PR"))
            def move(scope):
                self.assertEqual(scope["mode"], "local")
                self.assertEqual(scope["route"], dict(destination=str(remote), head="topic", base="main"))
                self.assertEqual(scope["heads"], [git(root, "rev-parse", "HEAD") for root in args[1:3]])
                self.assertEqual(scope["body"], options["body"])
                git(args[2], "remote", "set-url", "origin", str(self.root))
                return True
            for decide in (lambda scope: False, lambda scope: "yes", move):
                with self.assertRaisesRegex(ValueError, "approval|changed|declined"):
                    local.publish_local(*args, approve=decide, **options)
                self.assertFalse(git(remote, "branch", "--list"))
            git(args[2], "remote", "set-url", "origin", str(remote))
            self.save_fixture_review(args, path, blocker=True)
            with self.assertRaises(ValueError):
                local.publish_local(*args, approve=lambda scope: True, **options)
            self.assertFalse(git(remote, "branch", "--list"))

    def existing_requests(self, advance=False):
        for args, path, remote in self.publications():
            team = args[2]
            old = git(team, "rev-parse", "HEAD")
            git(remote, "fetch", "-q", str(team), old + ":refs/heads/topic")
            if advance:
                git(team, "commit", "-q", "--allow-empty", "-m", "Advance topic")
                self.save_fixture_review(args, path)
            route = dict(destination=str(remote), base="main", head="topic")
            request = dict(route=route, number=7, title="Checks", body="Human notes", revision=old)
            def lookup(route):
                return dict(request, revision=git(remote, "rev-parse", "topic")) if request else None
            yield args, request, lookup

    def test_local_pr_approves_existing_text_update(self):
        # AC4, AC5. Reconcile a lost reply by checking the content and the same PR number.
        for args, request, lookup in self.existing_requests(advance=True):
            with self.subTest(layout=args[2].name):
                revision = git(args[2], "rev-parse", "HEAD")
                writes = []
                for title, body in (("New checks", "Human notes"), ("New checks", "Human notes\nTested"),
                                    ("Final checks", "Human notes\nPassed")):
                    prior = lookup(request["route"])
                    def approve(scope):
                        self.assertEqual(scope["existing"], prior)
                        self.assertEqual((scope["title"], scope["body"]), (title, body))
                        return True
                    def submit(route, previous, new_title, new_body, head):
                        self.assertEqual(previous, dict(prior, revision=revision))
                        self.assertEqual((head, new_title, new_body), (revision, title, body))
                        writes.append(previous["number"])
                        request.update(title=new_title, body=new_body, revision=head)
                        raise TimeoutError
                    options = dict(default_branch="main", title=title, body=body, existing=prior,
                                   lookup=lookup, approve=approve, submit=submit)
                    result = local.publish_local(*args, **options)
                    self.assertEqual(result, request)
                self.assertEqual(writes, [7, 7, 7])
                prior = options["existing"] = request.copy()
                repeated = local.publish_local(*args, **options)
                self.assertEqual(repeated, request)
                self.assertEqual(writes, [7, 7, 7])

    def test_local_push_rechecks_pr_after_hook(self):
        # AC4. The hook worker signals a competing host edit without relying on timing.
        marker = self.root / "hook-ran"
        fixture = self.git_fixture
        def signal(worker):
            return fixture(worker.replace("q = json.load(sys.stdin)", f"""q = json.load(sys.stdin)
if "--anchor-hook" in sys.argv and "pre-push" in (q["required"] or {{}}):
    from pathlib import Path
    Path({str(marker)!r}).touch()"""))
        self.git_fixture = signal
        for args, request, lookup in self.existing_requests():
            team = args[2]
            remote = request["route"]["destination"]
            hook = team / ".githooks/pre-push"
            hook.parent.mkdir()
            hook.write_text("#!/bin/sh\nexit 0\n")
            hook.chmod(0o755)
            git(team, "config", "core.hooksPath", ".githooks")
            commit(team)
            self.save_fixture_review(args, args[1] / args[3] / "tasks.md")
            old = request["revision"]
            target = git(team, "rev-parse", "HEAD")
            self.assertNotEqual(old, target)
            writes = []
            def submit(route, previous, title, body, revision):
                writes.append(previous["number"])
                request.update(title=title, body=body, revision=revision)
            with self.subTest(layout=team.name):
                competing = {"body": "Human edit"} if team == args[1] else {"number": 9}
                for change in (competing, {}):
                    marker.unlink(missing_ok=True)
                    def current(route):
                        found = lookup(route)
                        return dict(found, **change) if marker.exists() else found
                    options = dict(default_branch="main", title="Updated checks", body="Passed",
                                   existing=request.copy(), lookup=current, approve=lambda scope: True, submit=submit)
                    if change:
                        with self.assertRaisesRegex(ValueError, "changed|approval"):
                            local.publish_local(*args, **options)
                        self.assertEqual(git(remote, "rev-parse", "topic"), old)
                        self.assertEqual(writes, [])
                    else:
                        local.publish_local(*args, **options)
                        self.assertEqual(git(remote, "rev-parse", "topic"), target)
                        self.assertEqual(writes, [7])
                    self.assertTrue(marker.exists())

    def test_private_ids_stop_local_publication(self):
        # AC5. Reject copied private references before contacting the service.
        for args, request, lookup in self.existing_requests():
            if args[1] == args[2]:
                continue
            number = Path(args[3]).name.split("-")[0]
            remote = request["route"]["destination"]
            for existing in (None, request):
                for field in ("title", "body"):
                    for token in (number + "-AC5", number + " T1"):
                        with self.subTest(update=bool(existing), field=field, token=token):
                            values = dict(title="Checks", body="Passed")
                            values[field] += " " + token
                            with self.assertRaisesRegex(ValueError, "private"):
                                local.publish_local(*args, default_branch="main", **values, existing=existing,
                                                    lookup=self.fail, approve=self.fail, submit=self.fail)
            self.assertEqual(git(remote, "rev-parse", "topic"), request["revision"])
            with self.assertRaisesRegex(ValueError, "declined"):
                local.publish_local(*args, default_branch="main", title="Issue " + number, body="10 tests passed",
                                    existing=request, lookup=lookup, approve=lambda scope: False, submit=self.fail)

    def test_spaced_criterion_ids_stop_before_pr_lookup(self):
        # AC5. Older test summaries separate the feature and criterion with whitespace.
        for args, request, _ in self.existing_requests():
            if args[1] == args[2]:
                continue
            number = Path(args[3]).name.split("-")[0]
            for existing in (None, request):
                for field in ("title", "body"):
                    for suffix in (" AC5", "\tac12"):
                        with self.subTest(update=bool(existing), field=field, suffix=suffix):
                            draft = dict(title="Checks", body="Passed")
                            draft[field] = f"Verified {number}{suffix}"
                            with self.assertRaisesRegex(ValueError, "private"):
                                local.publish_local(*args, default_branch="main", **draft, existing=existing,
                                                    lookup=self.fail, approve=self.fail, submit=self.fail)

    def test_companion_drafts_protect_other_features_and_allow_public_numbers(self):
        # AC5. A draft may quote a different feature's test summary or commit subject.
        for args, request, lookup in self.existing_requests():
            if args[1] == args[2]:
                continue
            other = args[1] / "specs/042-export"
            other.mkdir()
            (other / "spec.md").write_text("Status: approved\n")
            commit(args[1])
            self.save_fixture_review(args, args[1] / args[3] / "tasks.md")
            for existing in (None, request):
                for field in ("title", "body"):
                    for text in ("042 T27: Export", "987-AC12", "123\tac5", "Spec 042", other.name):
                        with self.subTest(update=bool(existing), field=field, text=text):
                            draft = dict(title="Checks", body="Passed")
                            draft[field] = text
                            with self.assertRaisesRegex(ValueError, "private"):
                                local.publish_local(*args, default_branch="main", **draft, existing=existing,
                                                    lookup=self.fail, approve=self.fail, submit=self.fail)
                with self.assertRaisesRegex(ValueError, "declined"):
                    local.publish_local(*args, default_branch="main", existing=existing,
                                        title="Issue #042 and HTTP 404", body="123 tests, 100-item batches, 2026 T1",
                                        lookup=lookup if existing else lambda route: None,
                                        approve=lambda scope: False, submit=self.fail)

    def test_companion_numbered_headings_stop_before_pr_lookup(self):
        # AC5. Copied headings and commit subjects may name any companion feature.
        for args, request, lookup in self.existing_requests():
            if args[1] == args[2]:
                continue
            other = args[1] / "specs/042-export"
            other.mkdir()
            (other / "spec.md").write_text("# 042: Export\n")
            commit(args[1])
            self.save_fixture_review(args, args[1] / args[3] / "tasks.md")
            number = Path(args[3]).name.split("-")[0]
            for existing in (None, request):
                for field in ("title", "body"):
                    for text in (f"{number}: Demo", "042: record review", "Notes\n# 042: Export",
                                 "Copied **042:\tExport**"):
                        with self.subTest(update=bool(existing), field=field, text=text):
                            draft = dict(title="Checks", body="Passed")
                            draft[field] = text
                            with self.assertRaisesRegex(ValueError, "private"):
                                local.publish_local(*args, default_branch="main", **draft, existing=existing,
                                                    lookup=self.fail, approve=self.fail, submit=self.fail)
                with self.assertRaisesRegex(ValueError, "declined"):
                    local.publish_local(*args, default_branch="main", existing=existing,
                                        title="Issue #042: retry HTTP 404: missing",
                                        body="2026: 100 tests, 042 items, 123: public count",
                                        lookup=lookup if existing else lambda route: None,
                                        approve=lambda scope: False, submit=self.fail)

    def test_companion_drafts_check_committed_headings_and_subjects(self):
        # AC5. Use the actual private text, including older punctuation and word order.
        for args, request, lookup in self.existing_requests():
            if args[1] == args[2]:
                continue
            other = args[1] / "specs/042-export"
            other.mkdir()
            heading = "# 042 Export the selected rows"
            subject = "Record 042 review round 2"
            (other / "spec.md").write_text(heading + "\n")
            git(args[1], "add", "-A")
            git(args[1], "commit", "-qm", subject)
            self.save_fixture_review(args, args[1] / args[3] / "tasks.md")
            for existing in (None, request):
                for field in ("title", "body"):
                    for text in (heading, "Notes: 042 EXPORT the selected rows", subject,
                                 "From `record 042  review round 2`"):
                        with self.subTest(update=bool(existing), field=field, text=text):
                            draft = dict(title="Checks", body="Passed")
                            draft[field] = text
                            with self.assertRaisesRegex(ValueError, "private"):
                                local.publish_local(*args, default_branch="main", **draft, existing=existing,
                                                    lookup=self.fail, approve=self.fail, submit=self.fail)
                with self.assertRaisesRegex(ValueError, "declined"):
                    local.publish_local(*args, default_branch="main", existing=existing,
                                        title="Export 042 rows", body="Record 042 items in issue #042",
                                        lookup=lookup if existing else lambda route: None,
                                        approve=lambda scope: False, submit=self.fail)

    def test_companion_handoff_references_stop_before_pr_lookup(self):
        # AC5. Handoffs use ranges and the review record's full set of finding IDs.
        for args, request, lookup in self.existing_requests():
            if args[1] == args[2]:
                continue
            number = Path(args[3]).name.split("-")[0]
            references = ("Specs 042–077 merged", "Features **042** and 077", "042 N2",
                          "042 I1", "042-P3", "042: D4", "042 / T5", "042 `AC6`",
                          f"{number}/042", f"{number} and 042 walkthroughs")
            for existing in (None, request):
                for field in ("title", "body"):
                    for text in references:
                        with self.subTest(update=bool(existing), field=field, text=text):
                            draft = dict(title="Checks", body="Passed")
                            draft[field] = text
                            with self.assertRaisesRegex(ValueError, "private"):
                                local.publish_local(*args, default_branch="main", **draft, existing=existing,
                                                    lookup=self.fail, approve=self.fail, submit=self.fail)
                with self.assertRaisesRegex(ValueError, "declined"):
                    local.publish_local(*args, default_branch="main", existing=existing,
                                        title="Issues #042 and #077", body="HTTP 404 and 500, 100–200 rows",
                                        lookup=lookup if existing else lambda route: None,
                                        approve=lambda scope: False, submit=self.fail)

    def test_copied_task_titles_and_public_issue_text(self):
        # AC5. A task can refer to a different feature. Public words can begin with an ID.
        for args, request, lookup in self.existing_requests():
            if args[1] == args[2]:
                continue
            other = args[1] / "specs/042-export"
            other.mkdir()
            (other / "spec.md").write_text("# 042: Export\n")
            tasks = args[1] / args[3] / "tasks.md"
            title = "Verify export compatibility with 042"
            tasks.write_text(tasks.read_text().replace("T1: Demo", "T1: " + title))
            commit(args[1])
            self.save_fixture_review(args, tasks)
            for existing in (None, request):
                for field in ("title", "body"):
                    draft = dict(title="Checks", body="Passed")
                    with self.subTest(update=bool(existing), field=field):
                        draft[field] = title
                        with self.assertRaisesRegex(ValueError, "private"):
                            local.publish_local(*args, default_branch="main", **draft, existing=existing,
                                                lookup=self.fail, approve=self.fail, submit=self.fail)
                    with self.subTest(update=bool(existing), public_field=field):
                        draft[field] = "Fix #123: i18n and #042: i18n"
                        with self.assertRaisesRegex(ValueError, "declined"):
                            local.publish_local(*args, default_branch="main", **draft, existing=existing,
                                                lookup=lookup if existing else lambda route: None,
                                                approve=lambda scope: False, submit=self.fail)

    def test_formatted_references_and_older_companion_revisions(self):
        # AC5. The private commit predates review and is absent from the feature history.
        for args, request, lookup in self.existing_requests():
            if args[1] == args[2]:
                continue
            number = Path(args[3]).name.split("-")[0]
            old = git(args[1], "rev-parse", "HEAD")
            git(args[1], "commit", "--allow-empty", "-qm", "Advance private notes")
            self.save_fixture_review(args, args[1] / args[3] / "tasks.md")
            for existing in (None, request):
                for field in ("title", "body"):
                    for text in (f"_{number} AC5_", "__042 N2__", f"Companion `{old[:7]}` records T16",
                                 f"From **{old[:12]}**", old):
                        with self.subTest(update=bool(existing), field=field, text=text):
                            draft = dict(title="Checks", body="Passed")
                            draft[field] = text
                            with self.assertRaisesRegex(ValueError, "private"):
                                local.publish_local(*args, default_branch="main", **draft, existing=existing,
                                                    lookup=self.fail, approve=self.fail, submit=self.fail)
                    with self.subTest(update=bool(existing), public_field=field):
                        draft = dict(title="Checks", body="Passed")
                        draft[field] = f"Tested `{request['revision']}` for _#123: i18n_"
                        with self.assertRaisesRegex(ValueError, "declined"):
                            local.publish_local(*args, default_branch="main", **draft, existing=existing,
                                                lookup=lookup if existing else lambda route: None,
                                                approve=lambda scope: False, submit=self.fail)

    def test_private_sentences_and_public_issue_priorities(self):
        # AC5. The same line may contain several independent handoff sentences.
        for args, request, lookup in self.existing_requests():
            if args[1] == args[2]:
                continue
            number = Path(args[3]).name.split("-")[0]
            notes = args[1] / "docs/handoff.md"
            notes.write_text(f"Done. Manual runs for {number} remain pending. Next steps follow.\n"
                             f"Other changes. Verification rejected the short\nform for {number}. More notes.\n")
            commit(args[1])
            self.save_fixture_review(args, args[1] / args[3] / "tasks.md")
            for existing in (None, request):
                for field in ("title", "body"):
                    for text in (f"Manual runs for {number} remain pending.",
                                 f"Verification rejected the short form for {number}."):
                        with self.subTest(update=bool(existing), field=field, text=text):
                            draft = dict(title="Checks", body="Passed")
                            draft[field] = text
                            with self.assertRaisesRegex(ValueError, "private"):
                                local.publish_local(*args, default_branch="main", **draft, existing=existing,
                                                    lookup=self.fail, approve=self.fail, submit=self.fail)
                    with self.subTest(update=bool(existing), public_field=field):
                        draft = dict(title="Checks", body="Passed")
                        draft[field] = f"Fix #123: P1 crash and #{number}: P2 regression"
                        with self.assertRaisesRegex(ValueError, "declined"):
                            local.publish_local(*args, default_branch="main", **draft, existing=existing,
                                                lookup=lookup if existing else lambda route: None,
                                                approve=lambda scope: False, submit=self.fail)

    def test_draft_and_private_records_normalize_filenames_together(self):
        # AC5. File names are public, but handoff text containing them can be private.
        for args, request, lookup in self.existing_requests():
            if args[1] == args[2]:
                continue
            number = Path(args[3]).name.split("-")[0]
            records = (f"Revisit `pr_candidate.py` after {number} merges.",
                       f"Remove the `{number} ` prefixes in scripts/test_anchor_local.py")
            (args[1] / "docs/handoff.md").write_text("\n".join(records) + "\n")
            commit(args[1])
            self.save_fixture_review(args, args[1] / args[3] / "tasks.md")
            for existing in (None, request):
                for field in ("title", "body"):
                    for text in records:
                        with self.subTest(update=bool(existing), field=field, text=text):
                            draft = dict(title="Checks", body="Passed")
                            draft[field] = text
                            with self.assertRaisesRegex(ValueError, "private"):
                                local.publish_local(*args, default_branch="main", **draft, existing=existing,
                                                    lookup=self.fail, approve=self.fail, submit=self.fail)
                    with self.subTest(update=bool(existing), public_field=field):
                        draft = dict(title="Checks", body="Passed")
                        draft[field] = f"Test pr_candidate.py and scripts/test_anchor_local.py at {request['revision']}"
                        with self.assertRaisesRegex(ValueError, "declined"):
                            local.publish_local(*args, default_branch="main", **draft, existing=existing,
                                                lookup=lookup if existing else lambda route: None,
                                                approve=lambda scope: False, submit=self.fail)

    def test_private_records_without_feature_numbers_and_shared_paths(self):
        # AC5. Match structured private records even when the feature number is absent.
        for args, request, lookup in self.existing_requests():
            if args[1] == args[2]:
                continue
            project, team = args[1:3]
            private = "docs/decisions/0042-export-policy.md"
            shared = "docs/export_policy.md"
            (project / private).parent.mkdir()
            (project / private).write_text("# Private export decision\n")
            for repo in (project, team):
                (repo / shared).parent.mkdir(exist_ok=True)
                (repo / shared).write_text("# Public export guide\n")
            commit(team)
            folder = project / "specs/042-export"
            folder.mkdir()
            heading = "## T8: Compare export rows before writing"
            finding = "I2 [AC3]: The exporter misses rows after a retry."
            (folder / "tasks.md").write_text(f"{heading}\n## Reviews\n  - {finding}\n")
            commit(project)
            self.save_fixture_review(args, project / args[3] / "tasks.md")
            for existing in (None, request):
                for field in ("title", "body"):
                    for text in (heading, heading.split(": ")[1], finding, finding.split(": ")[1], private):
                        with self.subTest(update=bool(existing), field=field, text=text):
                            draft = dict(title="Checks", body="Passed")
                            draft[field] = text
                            with self.assertRaisesRegex(ValueError, "private"):
                                local.publish_local(*args, default_branch="main", **draft, existing=existing,
                                                    lookup=self.fail, approve=self.fail, submit=self.fail)
                    with self.subTest(update=bool(existing), public_field=field):
                        draft = dict(title="Checks", body="Passed")
                        draft[field] = f"Public export guide in {shared} for issue #042: P1 crash"
                        with self.assertRaisesRegex(ValueError, "declined"):
                            local.publish_local(*args, default_branch="main", **draft, existing=existing,
                                                lookup=lookup if existing else lambda route: None,
                                                approve=lambda scope: False, submit=self.fail)

    def test_formatted_paths_and_pending_records_before_approval(self):
        # AC5. Compare the verified pending record before publishing its bookkeeping.
        for args, request, lookup in self.existing_requests():
            if args[1] == args[2]:
                continue
            project, team = args[1:3]
            private = "docs/decisions/0042-export-policy.md"
            (project / private).parent.mkdir()
            (project / private).write_text("# Export policy\n")
            shared = "docs/export_policy.md"
            for repo in (project, team):
                (repo / shared).parent.mkdir(exist_ok=True)
                (repo / shared).write_text("# Export guide\n")
                commit(repo)
            path = project / args[3] / "tasks.md"
            store = local.LocalEvidence(*args[:3])
            heads = [git(repo, "rev-parse", "HEAD") for repo in (project, team)]
            reply = self.reply(dict(project=project, code=team, round=2, heads=heads, run_id="demo"))
            entry = reply["entry"].replace("tests passed", "export recovery verified on clean copies")
            key = store.capture(args[3], heads, path.read_text(), "Review\n" + entry, entry)
            store.save(key, heads)
            pending = path.read_bytes()
            for existing in (None, request):
                for field in ("title", "body"):
                    for text in (f"_{private}_", f"__{private}__", entry.splitlines()[1].strip()):
                        with self.subTest(update=bool(existing), field=field, text=text):
                            draft = dict(title="Checks", body="Passed")
                            draft[field] = text
                            with self.assertRaisesRegex(ValueError, "private"):
                                local.publish_local(*args, default_branch="main", **draft, existing=existing,
                                                    lookup=self.fail, approve=self.fail, submit=self.fail)
                    with self.subTest(update=bool(existing), public_field=field):
                        draft = dict(title="Checks", body="Passed")
                        draft[field] = f"Read __{shared}__ before retrying issue #042"
                        with self.assertRaisesRegex(ValueError, "declined"):
                            local.publish_local(*args, default_branch="main", **draft, existing=existing,
                                                lookup=lookup if existing else lambda route: None,
                                                approve=lambda scope: False, submit=self.fail)
            self.assertEqual(path.read_bytes(), pending)
            self.assertEqual(git(project, "rev-parse", "HEAD"), heads[0])

    def test_copied_marked_finding_stops_publication(self):
        # AC19. Compare the description even when the draft omits the review marker.

        findings = (
            ("I1 [AC1]: Unconfirmed.", "Export may lose rows. Compare row counts."),
            ("D1 [AC1]: Severity P3.", "Diagram omits the export label."),
            ("N1 [none]: Severity P2.", "help.md omits the retry step."),
        )
        descriptions = [text for _, text in findings]
        texts = descriptions + ["Severity P2"]
        for args, request, _ in self.existing_requests(advance=True):
            home, project, team, feature = args
            path = project / feature / "tasks.md"
            heads = [git(repo, "rev-parse", "HEAD") for repo in (project, team)]
            review = dict(project=project, code=team, round=3, heads=heads, run_id="demo")
            counts = "0 unmet, 1 important, 0 pre-existing, 1 diagram, 1 nit"
            entry = self.reply(review)["entry"].replace("nothing to fix", counts)
            entry += "".join(f"\n  - {label} {text}" for label, text in findings)
            store = local.LocalEvidence(home, project, team)
            key = store.capture(feature, heads, path.read_text(), "Review\n" + entry, entry)
            store.decide(key, "I1", "Export is disabled for this release")
            store.save(key, heads)
            saved = path.read_bytes()

            companion = project != team
            for pending in (True, False):
                if not pending:
                    commit(project)
                before = git(project, "rev-parse", "HEAD")
                for existing, field, text in product((None, request), ("title", "body"), texts):
                    with self.subTest(companion=companion, pending=pending, update=bool(existing),
                                      field=field, text=text):
                        draft = dict(title="Checks", body="Passed")
                        draft[field] = text
                        draft["body"] += "\n\n## Known issues and risks: 1 open from the review"
                        private = companion and text in descriptions
                        lookup = Mock(return_value=existing)
                        approve = Mock(return_value=False)
                        with self.assertRaisesRegex(ValueError, "private" if private else "declined"):
                            local.publish_local(*args, default_branch="main", **draft, existing=existing,
                                                lookup=lookup, approve=approve, submit=self.fail)
                        if private:
                            lookup.assert_not_called()
                            approve.assert_not_called()
                        else:
                            approve.assert_called_once()
                self.assertEqual(path.read_bytes(), saved)
                self.assertEqual(git(project, "rev-parse", "HEAD"), before)
                remote = request["route"]["destination"]
                self.assertEqual(git(remote, "rev-parse", "topic"), request["revision"])

    def test_private_statements_and_reasons_stop_publication(self):
        # AC24. A finding and its check can each disclose private information.

        concern = "Export may lose rows."
        check = "Compare row counts."
        reason = "Export is disabled for this release"
        legacy = "Keep the original delivery schedule."
        earlier = "The sync report omits totals."
        for args, request, _ in self.existing_requests(advance=True):
            home, project, team, feature = args
            companion = project != team
            if companion:
                folder = project / "specs/042-sync"
                folder.mkdir()
                (folder / "tasks.md").write_text(
                    f"## Reviews\n  - N1 [none]: {earlier} Inspect the final page.\n"
                    f"  - I3 accepted as a known limit (user, 2026-12-13): defer sync. Reason: {legacy}\n")
                commit(project)
            path = project / feature / "tasks.md"
            heads = [git(root, "rev-parse", "HEAD") for root in (project, team)]
            review = dict(project=project, code=team, round=3, heads=heads, run_id="demo")
            entry = self.reply(review, finding=True)["entry"].replace(
                "Layout problem", f"Unconfirmed. {concern} {check}")
            store = local.LocalEvidence(home, project, team)
            key = store.capture(feature, heads, path.read_text(), "Review\n" + entry, entry)
            store.decide(key, "I1", reason)
            store.save(key, heads)
            saved = path.read_bytes()

            for pending in (True, False):
                if not pending:
                    commit(project)
                before = git(project, "rev-parse", "HEAD")
                private = [concern, check, reason]
                if not pending:
                    private.extend([legacy, earlier])
                public = "Unconfirmed. Severity P2. Export totals."
                texts = private + [public] if companion else [" ".join(private), public]
                with local.verified_session(args[:3], "main"):
                    current, contents = local.committed_inputs(project, team, feature)
                    proof = local.LocalEvidence(*args[:3])
                    if pending:
                        _, _, added = pr_candidate.final_review(project, team, feature, saved.decode(), proof)
                    else:
                        self.assertEqual(local.local_coverage((project, team), feature, proof), current)
                        added = []
                for existing, field, text in product((None, request), ("title", "body"), texts):
                    with self.subTest(companion=companion, pending=pending, update=bool(existing),
                                      field=field, text=text):
                        draft = dict(title="Checks", body="Passed")
                        draft[field] = text
                        draft["body"] += "\n\n## Known issues and risks: 1 open from the review"
                        blocked = companion and text in private
                        if blocked and text != texts[0]:
                            with self.assertRaisesRegex(ValueError, "private companion references"):
                                local.check_draft(*args, current, contents, added, **draft)
                            continue
                        lookup = Mock(return_value=existing)
                        approve = Mock(return_value=False)
                        expected = "private companion references" if blocked else "declined"
                        with self.assertRaisesRegex(ValueError, expected):
                            local.publish_local(*args, default_branch="main", **draft, existing=existing,
                                                lookup=lookup, approve=approve, submit=self.fail)
                        if blocked:
                            lookup.assert_not_called()
                            approve.assert_not_called()
                        else:
                            approve.assert_called_once()
                self.assertEqual(path.read_bytes(), saved)
                self.assertEqual(git(project, "rev-parse", "HEAD"), before)
                remote = request["route"]["destination"]
                self.assertEqual(git(remote, "rev-parse", "topic"), request["revision"])

    def test_quoted_review_statements_stop_publication(self):
        # AC24. Check both sides of each boundary, including nested closing marks.

        sentences = ('Export reports "All rows saved."', "Compare row counts.",
                     "Sync reports “Retry later!”", "Inspect the queue.",
                     'The dialog asks ("Continue?")', "Read the pending entries.")
        public = "Export and sync messages"
        for args, request, lookup in self.existing_requests(advance=True):
            home, project, team, feature = args
            path = project / feature / "tasks.md"
            heads = [git(root, "rev-parse", "HEAD") for root in (project, team)]
            review = dict(project=project, code=team, round=3, heads=heads, run_id="demo")
            entry = self.reply(review, finding=True)["entry"].replace(
                "Layout problem", "Unconfirmed. " + " ".join(sentences))
            store = local.LocalEvidence(home, project, team)
            key = store.capture(feature, heads, path.read_text(), "Review\n" + entry, entry)
            store.decide(key, "I1", "Feature is disabled")
            store.save(key, heads)
            saved = path.read_bytes()
            companion = project != team
            texts = (*sentences, public) if companion else (" ".join(sentences), public)
            for pending in (True, False):
                if not pending:
                    commit(project)
                before = git(project, "rev-parse", "HEAD")
                with local.verified_session(args[:3], "main"):
                    current, contents = local.committed_inputs(project, team, feature)
                    proof = local.LocalEvidence(*args[:3])
                    if pending:
                        _, _, added = pr_candidate.final_review(project, team, feature, saved.decode(), proof)
                    else:
                        self.assertEqual(local.local_coverage((project, team), feature, proof), current)
                        added = []
                for existing, field, text in product((None, request), ("title", "body"), texts):
                    with self.subTest(companion=companion, pending=pending, update=bool(existing),
                                      field=field, text=text):
                        draft = dict(title="Checks", body="Passed")
                        draft[field] = text
                        draft["body"] += "\n\n## Known issues and risks: 1 open from the review"
                        blocked = companion and text != public
                        if blocked and text != texts[0]:
                            with self.assertRaisesRegex(ValueError, "private companion references"):
                                local.check_draft(*args, current, contents, added, **draft)
                            continue
                        find = lookup if existing else lambda route: None
                        with self.assertRaisesRegex(ValueError, "private companion" if blocked else "declined"):
                            local.publish_local(*args, default_branch="main", **draft, existing=existing,
                                                lookup=self.fail if blocked else find, submit=self.fail,
                                                approve=self.fail if blocked else lambda scope: False)
                self.assertEqual(path.read_bytes(), saved)
                self.assertEqual(git(project, "rev-parse", "HEAD"), before)
                self.assertEqual(git(request["route"]["destination"], "rev-parse", "topic"), request["revision"])

    def test_decision_label_format_does_not_change_private_fields(self):
        prefixes = [f"- Accepted {'f' * size} round 4 I3: " for size in (40, 64)]
        prefixes.append("  - I3 accepted as a known limit (user): ")
        labels = ["Reason:", "**Reason:**", "REASON :", "_Reason_:", "__Reason:__", "[Reason](guide.md):"]
        observations = ["Export was deferred.", "Export was deferred", "保存できません。"]
        reasons = ["The pilot closes Friday.", "Compare invoice totals.", "件数を確認してください。"]
        for prefix, label, observation, reason in product(prefixes, labels, observations, reasons):
            record = f"{prefix}{observation} {label} {reason}"
            for text in (observation, reason, "Severity P2", "Review the policy"):
                with self.subTest(record=record, text=text):
                    copied = local.copies_private_record(Path.cwd(), "HEAD", text, set(), set(), [record])
                    self.assertEqual(copied, text in (observation, reason))

    def test_decision_fields_stop_publication(self):
        # AC24. Vary the decision prefix independently of its content.

        decisions = [
            "Keep exports disabled.",
            "Reason: The pilot closes Friday.",
            'Export is deferred. **Reason:** “保存できません。” Check the ledger.',
        ]
        private = ["Keep exports disabled", "The pilot closes Friday",
                   "Export is deferred", "保存できません", "Check the ledger"]
        for args, request, lookup in self.existing_requests(advance=True):
            home, project, team, feature = args
            companion = project != team
            if companion:
                legacy = project / "specs/042-export/tasks.md"
                legacy.parent.mkdir()
                legacy.write_text("## Reviews\n  - I3 accepted as a known limit (user): "
                                  "Old report omitted. Reason: Old pilot ended.\n")
                commit(project)
            path = project / feature / "tasks.md"
            heads = [git(root, "rev-parse", "HEAD") for root in (project, team)]
            review = dict(project=project, code=team, round=3, heads=heads, run_id="demo")
            entry = self.reply(review, finding=True)["entry"].replace("1 important", "3 important")
            entry += "\n  - I2 [AC1]: Delay\n  - I3 [AC1]: Missing feature"
            store = local.LocalEvidence(home, project, team)
            key = store.capture(feature, heads, path.read_text(), "Review\n" + entry, entry)
            for number, decision in enumerate(decisions, 1):
                store.decide(key, f"I{number}", decision)
            store.save(key, heads)
            saved = path.read_bytes()
            controls = ["Severity P2", CURRENT_REVIEW_INTRODUCTION]
            texts = private + ["Old report omitted", "Old pilot ended"] if companion else [" ".join(private)]
            for pending in (True, False):
                if not pending:
                    commit(project)
                before = git(project, "rev-parse", "HEAD")
                for existing, field, text in product((None, request), ("title", "body"), texts + controls):
                    with self.subTest(companion=companion, pending=pending, field=field,
                                      update=bool(existing), text=text):
                        draft = dict(title="Checks", body="Passed")
                        draft[field] = text
                        draft["body"] += "\n\n## Known issues and risks: 3 open from the review"
                        blocked = companion and text in texts
                        find = lookup if existing else lambda route: None
                        with self.assertRaisesRegex(ValueError, "private companion" if blocked else "declined"):
                            local.publish_local(*args, default_branch="main", existing=existing, **draft,
                                                lookup=self.fail if blocked else find, submit=self.fail,
                                                approve=self.fail if blocked else lambda scope: False)
                self.assertEqual(path.read_bytes(), saved)
                self.assertEqual(git(project, "rev-parse", "HEAD"), before)
                self.assertEqual(git(request["route"]["destination"], "rev-parse", "topic"), request["revision"])

    def test_review_fields_stop_publication(self):
        # AC24. Test each private field without its label or neighboring fields.

        observation = "The archive excludes pending invoices."
        reason = "The exporter is disabled."
        statements = ("保存に失敗しました。", "件数を確認してください。")
        for args, request, lookup in self.existing_requests(advance=True):
            home, project, team, feature = args
            companion = project != team
            if companion:
                old = project / "specs/042-export/tasks.md"
                old.parent.mkdir()
                old.write_text("## Reviews\n  - I3 accepted as a known limit (user, 2026-12-13): "
                               f"{observation} Reason: {reason}\n## Later\n")
                commit(project)
            path = project / feature / "tasks.md"
            heads = [git(root, "rev-parse", "HEAD") for root in (project, team)]
            review = dict(project=project, code=team, round=3, heads=heads, run_id="demo")
            entry = self.reply(review, finding=True)["entry"].replace(
                "Layout problem", "Unconfirmed. " + "".join(statements))
            store = local.LocalEvidence(home, project, team)
            key = store.capture(feature, heads, path.read_text(), "Review\n" + entry, entry)
            store.decide(key, "I1", "Local backup available")
            store.save(key, heads)
            saved = path.read_bytes()
            for pending in (True, False):
                if not pending:
                    commit(project)
                before = git(project, "rev-parse", "HEAD")
                private = (*statements, observation, reason)
                texts = private if companion else (" ".join(private),)
                for existing, field, text in product((None, request), ("title", "body"), (*texts, "Severity P2")):
                    with self.subTest(companion=companion, pending=pending, update=bool(existing),
                                      field=field, text=text):
                        draft = dict(title="Checks", body="Passed")
                        draft[field] = text
                        draft["body"] += "\n\n## Known issues and risks: 1 open from the review"
                        blocked = companion and text in private
                        find = lookup if existing else lambda route: None
                        with self.assertRaisesRegex(ValueError, "private companion" if blocked else "declined"):
                            local.publish_local(*args, default_branch="main", **draft, existing=existing,
                                                lookup=self.fail if blocked else find, submit=self.fail,
                                                approve=self.fail if blocked else lambda scope: False)
                self.assertEqual(path.read_bytes(), saved)
                self.assertEqual(git(project, "rev-parse", "HEAD"), before)
                self.assertEqual(git(request["route"]["destination"], "rev-parse", "topic"), request["revision"])

    def test_review_content_survives_presentation_changes(self):
        for args, path in self.review_projects():
            if args[1] == args[2]:
                continue
            variants = ("Café orders remain pending", "Cafe\u0301 **orders** remain pending",
                        "Ｃａｆé orders remain pending", "Café [orders](guide.md) remain pending")
            for source, draft in product(variants, repeat=2):
                record = f"  - N1 [none]: Severity P2. {source}. Verify the ledger."
                with self.subTest(source=source, draft=draft):
                    self.assertTrue(local.copies_private_record(args[1], "HEAD", draft, set(), set(), [record]))
            legacy = ("  - I3 accepted as a known limit (user, 2026-12-13): First statement. "
                      "Second statement. Reason: Third statement.")
            path.write_text("## Reviews\n" + legacy + "\n## Later\n- Other text.\n")
            revision = commit(args[1])
            for text in ("First statement", "Second statement", "Third statement", "Other text"):
                with self.subTest(text=text):
                    self.assertEqual(local.copies_private_record(args[1], revision, text, set(),
                                                                {args[3] + "/tasks.md"}, ()), text != "Other text")

    def test_private_review_records_are_identified_by_section(self):
        # AC5. Protect earlier decisions and alternate wording without matching public prose elsewhere.
        for args, request, lookup in self.existing_requests():
            if args[1] == args[2]:
                continue
            folder = args[1] / "specs/042-export"
            folder.mkdir()
            decision = "I3 accepted as a known limit (user, 2026-12-13): keep rows. Reason: preserve order."
            note = "Alternate disposition for the export retry"
            public = "Export retries preserve row order"
            (folder / "tasks.md").write_text(f"## Reviews\n  - {decision}\n- {note}\n\n## Later\n- {public}\n")
            commit(args[1])
            self.save_fixture_review(args, args[1] / args[3] / "tasks.md")
            for existing in (None, request):
                for field in ("title", "body"):
                    for text in (decision, note):
                        with self.subTest(update=bool(existing), field=field, text=text):
                            draft = dict(title="Checks", body="Passed")
                            draft[field] = text
                            with self.assertRaisesRegex(ValueError, "private"):
                                local.publish_local(*args, default_branch="main", **draft, existing=existing,
                                                    lookup=self.fail, approve=self.fail, submit=self.fail)
                    with self.subTest(update=bool(existing), public_field=field):
                        draft = dict(title="Checks", body="Passed")
                        draft[field] = public
                        with self.assertRaisesRegex(ValueError, "declined"):
                            local.publish_local(*args, default_branch="main", **draft, existing=existing,
                                                lookup=lookup if existing else lambda route: None,
                                                approve=lambda scope: False, submit=self.fail)

    def test_public_review_instructions_in_companion_drafts(self):
        # AC5. Published instructions are public only at the start of Reviews.
        current = CURRENT_REVIEW_INTRODUCTION
        introductions = (
            current,
            "The review action appends its result here. Keep earlier review lines intact.",
            "One line per `/anchor review`, copied from its report.",
            "One line per `/spec-review`, copied from its report.",
        )
        public = [line for intro in introductions for line in intro.splitlines()]
        self.assertEqual(len(set(public)), 6)
        for args, request, lookup in self.existing_requests():
            if args[1] == args[2]:
                continue
            project = args[1]
            decision = "Preserve the original export order"
            custom = "Keep the audit owner on each line."
            template = project / "specs/_template/tasks.md"
            template.parent.mkdir()
            template.write_text(f"## Reviews\n{current}\n{custom}\n\n## Later\n")

            def task_file(number, section):
                path = f"specs/{number:03}-export/tasks.md"
                (project / path).parent.mkdir()
                (project / path).write_text(f"## Reviews\n{section}\n")
                return path

            task_file(39, f"{current}\n{custom}\n## Later")
            for number, intro in enumerate(introductions, 40):
                task_file(number, f"{intro}\n\n{decision}\n## Later")
            commit(project)
            self.save_fixture_review(args, project / args[3] / "tasks.md")
            for existing in (None, request):
                for field in ("title", "body"):
                    for line in public:
                        with self.subTest(update=bool(existing), field=field, quotation=line):
                            draft = dict(title="Checks", body="Passed")
                            draft[field] = line
                            with self.assertRaisesRegex(ValueError, "declined"):
                                local.publish_local(*args, default_branch="main", **draft, existing=existing,
                                                    lookup=lookup if existing else lambda route: None,
                                                    approve=lambda scope: False, submit=self.fail)
                    with self.subTest(update=bool(existing), private_instruction=field):
                        draft = dict(title="Checks", body="Passed")
                        draft[field] = custom
                        with self.assertRaisesRegex(ValueError, "private"):
                            local.publish_local(*args, default_branch="main", **draft, existing=existing,
                                                lookup=self.fail, approve=self.fail, submit=self.fail)
                    with self.subTest(update=bool(existing), mixed=field):
                        draft = dict(title="Checks", body="Passed")
                        draft[field] = f"{public[0]} {decision}"
                        with self.assertRaisesRegex(ValueError, "private"):
                            local.publish_local(*args, default_branch="main", **draft, existing=existing,
                                                lookup=self.fail, approve=self.fail, submit=self.fail)

            # Test each source alone so another matching file cannot hide a missed record.
            cases = (
                (public[0], public[0]),
                (current.replace(public[1], decision), public[0]),
                (f"{decision}\n{current}", public[0]),
                (f"{current}\n\n{current}", public[0]),
                (decision, decision),
            )
            records = [(task_file(n, section), text) for n, (section, text) in enumerate(cases, 50)]
            revision = commit(project)
            for path, text in records:
                with self.subTest(source=path):
                    self.assertTrue(local.copies_private_record(project, revision, text, set(), {path}, ()))
            pending = introductions[1]
            self.assertTrue(local.copies_private_record(project, revision, pending, set(), set(), [pending]))

    def test_local_pr_update_preserves_concurrent_edits(self):
        # AC4. Decline, a stale draft or a concurrent edit must leave the remote alone.
        for args, request, lookup in self.existing_requests():
            with self.subTest(layout=args[2].name):
                prior = request.copy()
                options = dict(default_branch="main", title="Checks", body="Human notes\nTested",
                               existing=prior, lookup=lookup, submit=lambda *a: self.fail("unexpected edit"))
                with self.assertRaisesRegex(ValueError, "declined"):
                    local.publish_local(*args, approve=lambda scope: False, **options)
                self.assertEqual(request, prior)
                for competing in (dict(prior, number=8), {}, dict(prior, body="Human revision")):
                    request.clear()
                    request.update(competing)
                    with self.assertRaisesRegex(ValueError, "changed|conflict"):
                        local.publish_local(*args, approve=self.fail, **options)
                    self.assertEqual(request, competing)
                request.update(prior)
                calls = []
                def edited(route):
                    calls.append(route)
                    if len(calls) == 3:
                        request["title"] = "Concurrent edit"
                    return lookup(route)
                options["lookup"] = edited
                with self.assertRaisesRegex(ValueError, "changed|conflict"):
                    local.publish_local(*args, approve=lambda scope: True, **options)
                self.assertEqual(request["title"], "Concurrent edit")

    def test_local_pr_retry_reuses_matching_request(self):
        # AC4, AC5: recover after a successful write with a lost reply.
        for args, path, remote in self.publications():
            writes = []
            def submit(route, previous, title, body, revision):
                self.assertIsNone(previous)
                self.assertEqual(git(remote, "rev-parse", "refs/heads/topic"), revision)
                self.assertNotIn(args[3], body)
                self.assertNotIn(str(self.project), body)
                writes.append(dict(route=route, number=7, title=title, body=body, revision=revision))
                raise TimeoutError
            def lookup(route):
                return writes[-1].copy() if writes else None
            options = dict(default_branch="main", title="Improve checks", body="Tested locally",
                           approve=lambda scope: True, lookup=lookup, submit=submit)
            for attempt in range(2):
                result = local.publish_local(*args, **options)
                self.assertEqual(result["number"], 7)
                self.assertEqual(len(writes), 1)
            writes[-1]["body"] += "\nHuman edit"
            with self.assertRaisesRegex(ValueError, "conflict|edit"):
                local.publish_local(*args, **options)
            self.assertEqual(len(writes), 1)

    def test_publication_pending_entry(self):
        # AC4: keep an exact uncommitted review on decline, commit only on approval.
        for args, path, remote in self.publications():
            old = git(args[1], "rev-parse", "HEAD")
            heads = [git(root, "rev-parse", "HEAD") for root in args[1:3]]
            record = local.LocalEvidence(*args[:3])
            reply = self.reply(dict(project=args[1], code=args[2], round=2, heads=heads, run_id="demo"))
            key = record.capture(args[3], heads, path.read_text(), reply["response"], reply["entry"])
            record.save(key, heads)
            saved = path.read_bytes()
            requests = []
            def submit(route, previous, title, body, revision):
                requests.append(dict(route=route, number=1, title=title, body=body, revision=revision))
            options = dict(default_branch="main", title="Checks", body="Tested",
                           lookup=lambda route: requests[-1] if requests else None, submit=submit)
            with self.assertRaisesRegex(ValueError, "approval|declined"):
                local.publish_local(*args, approve=lambda scope: False, **options)
            self.assertEqual(git(args[1], "rev-parse", "HEAD"), old)
            def approve(scope):
                self.assertIn(reply["entry"].splitlines()[0], scope["bookkeeping"])
                return True
            local.publish_local(*args, approve=approve, **options)
            self.assertEqual(git(args[1], "rev-parse", "HEAD^"), old)
            self.assertEqual(path.read_bytes(), saved)
            self.assertFalse(git(args[1], "status", "--porcelain"))
            self.assertEqual(git(remote, "rev-parse", "topic"), git(args[2], "rev-parse", "HEAD"))

    def test_captured_delta_target(self):
        # AC4: always compare the revision returned to the caller.
        original = verifier.check_delta
        for args, path in self.review_projects():
            with self.subTest(layout=args[2].name):
                self.save_fixture_review(args, path)
                repo = args[2]
                approved = git(repo, "rev-parse", "HEAD")
                (repo / "app").write_text("unreviewed")
                bad = commit(repo)

                def changed(root, *values, **options):
                    if not root.samefile(repo):
                        return original(root, *values, **options)
                    git(root, "switch", "-q", "--detach", approved)
                    try:
                        return original(root, *values, **options)
                    finally:
                        git(root, "switch", "-q", "topic")

                with patch.object(verifier, "check_delta", changed):
                    with self.assertRaisesRegex(ValueError, bad):
                        local.verify_local(*args, default_branch="main")

    def test_exact_local_entry(self):
        # AC3, AC4: compare evidence before blank-line normalization.
        for args, path in self.review_projects():
            with self.subTest(layout=args[2].name):
                self.save_fixture_review(args, path)
                path.write_text(path.read_text().replace("\n  - Scope:", "\n\n  - Scope:"))
                commit(args[1])
                with self.assertRaisesRegex(ValueError, "changed|differ|fresh"):
                    local.verify_local(*args, default_branch="main")

    def test_local_history_checks_each_parent(self):
        # AC4: a clean endpoint cannot hide a reverted side branch.
        for args, path in self.review_projects():
            repo = args[2]
            self.save_fixture_review(args, path)
            git(repo, "switch", "-qc", "side-" + repo.name)
            (repo / "app").write_text("unreviewed")
            bad = commit(repo)
            git(repo, "revert", "--no-edit", bad)
            git(repo, "switch", "-q", "topic")
            git(repo, "merge", "--no-ff", "-qm", "merge", "side-" + repo.name)
            with self.assertRaisesRegex(ValueError, bad):
                local.verify_local(*args, default_branch="main")
            self.save_fixture_review(args, path)
            result = local.verify_local(*args, default_branch="main")
            self.assertEqual(result["code_commit"], git(repo, "rev-parse", "HEAD"))

    def test_local_pr_requires_matching_original(self):
        # AC3, AC4: decisions and local text cannot waive blockers or replace originals.
        for args, path in self.review_projects():
            self.save_fixture_review(args, path, blocker=True)
            with self.assertRaisesRegex(ValueError, "blocker"):
                local.verify_local(*args, default_branch="main")
            key = self.save_fixture_review(args, path)
            record = args[0] / "reports" / key
            saved = record.read_bytes()
            record.unlink()
            with self.assertRaisesRegex(ValueError, "fresh"):
                local.verify_local(*args, default_branch="main")
            record.write_bytes(saved)
            path.write_text(path.read_text().replace("nothing to fix", "0 unmet, 0 important, 0 pre-existing, 0 diagram, 0 nit"))
            commit(args[1])
            with self.assertRaisesRegex(ValueError, "fresh"):
                local.verify_local(*args, default_branch="main")

    def test_local_review_requires_fresh_reviewer(self):
        # AC1–3: no dispatch or stale reply cannot create evidence.
        for args, path in self.review_projects():
            original = path.read_bytes()
            def run(dispatch):
                return local.local_review(*args, default_branch="main",
                                          preflight=lambda info: info["heads"], dispatch=dispatch)
            for callback in (None, lambda req: dict(self.reply(req), run_id="old")):
                with self.assertRaises(ValueError):
                    run(callback)
                self.assertEqual(path.read_bytes(), original)
            calls = []
            def fresh(request):
                calls.append(request)
                self.assertTrue(Path(request["skill"]).is_file())
                self.assertFalse(Path(request["project"]).samefile(self.project))
                self.assertEqual(request["mode"], "local")
                self.assertEqual(request["checks"], request["heads"])
                return self.reply(request, finding=True)
            result = run(fresh)
            self.assertEqual(len(calls), 1)
            self.assertIn("Layout problem", result["response"])
            self.assertEqual(path.read_text().count("local full review"), 1)
            self.assertFalse(Path(calls[0]["project"]).exists())

    def mapped_reviews(self):
        for args, tasks in self.review_projects():
            home, project, team, feature = args
            runner = project / "scripts/run-checks.sh"
            runner.parent.mkdir(exist_ok=True)
            checker = runner.with_name("check-starter.sh")
            checker.write_text('#!/bin/sh\n[ "$1" = --portable ] || exit 1\necho portable\n')
            checker.chmod(0o755)
            runner.write_text("#!/bin/sh\nset -e\nscripts/check-starter.sh --portable\n"
                              "echo controller\necho app\necho lint\n")
            runner.chmod(0o755)
            if project != team:
                spec = tasks.with_name("spec.md")
                spec.write_text("Brief path: Accelerated\n" + spec.read_text())
            commit(project)
            profile = {
                "runner_sha256": hashlib.sha256(runner.read_bytes()).hexdigest(),
                "commands": {"portable": ["scripts/check-starter.sh", "--portable"],
                             "controller": ["echo", "controller"], "app": ["echo", "app"],
                             "lint": ["echo", "lint"]},
                "always": ["portable", "lint"],
                "affected": {"project/" + feature + "/tasks.md": ["lint"],
                             "project/app": ["app"], "team/app": ["app"],
                             "project/shared": ["app", "controller"]},
            }
            (home / "review-checks.json").write_text(json.dumps(profile))
            (home / "runtimes.json").write_text(json.dumps([{"image": "sha256:" + "a"*64}]))
            def heads():
                return [git(repo, "rev-parse", "HEAD") for repo in (project, team)]
            yield args, tasks, profile, heads

    def mapped_publications(self):
        # Signal the post-hook lookup without races or a real network destination.
        marker = self.root / "push-hook"
        fixture = self.git_fixture
        def with_hooks(worker):
            return fixture(worker.replace("clean=True,", "**clean,").replace(
                "q = json.load(sys.stdin)", f"""q = json.load(sys.stdin)
clean = {{}} if "--anchor-hook" in sys.argv else {{"clean": True}}
if q.get("argv", [None])[0] == "push":
    from pathlib import Path
    Path({str(marker)!r}).touch()"""))
        self.git_fixture = with_hooks
        for args, tasks, profile, heads in self.mapped_reviews():
            home, project, team, feature = args
            remote = self.root / ("origin-" + team.name)
            remote.mkdir()
            git(remote, "init", "--bare", "-q")
            git(team, "remote", "add", "origin", str(remote))

            stable = git(team, "rev-list", "--max-parents=0", "HEAD").splitlines()[0]

            def review():
                a, b = heads()
                with patch.object(local, "run_checks", return_value=dict(project_commit=a, code_commit=b)):
                    return local.local_review(*args, default_branch="main",
                                              preflight=lambda r: r["heads"], dispatch=self.reply,
                                              merge_base=lambda: stable)

            def publish(lookup=lambda route: None, base=stable):
                submitted = []
                def submit(route, previous, title, body, revision):
                    submitted.append(dict(route=route, number=1, title=title, body=body, revision=revision))
                return local.publish_local(*args, default_branch="main", title="Checks", body="Passed",
                                           base=base, approve=lambda scope: True, submit=submit,
                                           lookup=lambda route: submitted[-1] if submitted else lookup(route))

            marker.unlink(missing_ok=True)
            yield args, remote, review, publish, marker

    def test_publication_rechecks_changed_coverage_inputs(self):
        for args, remote, review, publish, marker in self.mapped_publications():
            home, project, team, feature = args
            earlier = git(team, "rev-list", "--max-parents=0", "HEAD").splitlines()[0]
            (team / "app").write_text("later")
            later = commit(team)
            heads = dict(project_commit=git(project, "rev-parse", "HEAD"), code_commit=later)
            with patch.object(local, "run_checks", return_value=heads):
                local.local_review(*args, default_branch="main", preflight=lambda r: r["heads"],
                                   dispatch=self.reply, merge_base=lambda: later)
            commit(project)
            with patch.object(local, "run_checks", side_effect=ValueError("uncovered commit")) as worker:
                with self.assertRaisesRegex(ValueError, "uncovered commit"):
                    publish(base=earlier)
                self.assertEqual(worker.call_args.kwargs["base"], earlier)
            self.assertFalse(marker.exists())
            self.assertFalse(git(remote, "branch", "--list"))
            with patch.object(local, "run_checks", side_effect=AssertionError("lost matching coverage")):
                self.assertEqual(publish(base=later)["revision"], git(team, "rev-parse", "HEAD"))
            self.assertTrue(marker.exists())

    def test_publication_reuses_verified_groups(self):
        # AC1, AC2. Full review with pending bookkeeping, then a committed targeted review.
        for args, remote, review, publish, _ in self.mapped_publications():
            home, project, team, feature = args
            for followup in (False, True):
                if followup:
                    (team / "app").write_text("changed")
                    commit(team)
                report = review()
                proof = report["verification"]
                self.assertEqual(proof["ran"], ["portable", "app", "lint"] if followup else ["scripts/run-checks.sh"])
                self.assertEqual(proof["reused"], ["controller"] if followup else [])
                if followup:
                    commit(project)
                with self.subTest(companion=team != project, followup=followup), \
                        patch.object(local, "run_checks", wraps=local.run_checks) as worker:
                    result = publish()
                    self.assertEqual(result["revision"], git(team, "rev-parse", "HEAD"))
                    self.assertEqual(git(remote, "rev-parse", "topic"), result["revision"])
                    self.assertEqual(git(project, "rev-parse", "HEAD^"), report["heads"][0])
                    self.assertEqual((result["title"], result["body"]), ("Checks", "Passed"))
                    worker.assert_not_called()

    def test_publication_falls_back_without_complete_check_proof(self):
        # AC1, AC3. Only complete proof can suppress the isolated verification worker.
        args, remote, review, publish, _ = next(self.mapped_publications())
        home, project, team, feature = args
        stable = git(team, "rev-list", "--max-parents=0", "HEAD").splitlines()[0]
        first = review()
        commit(project)
        (team / "app").write_text("changed")
        commit(team)
        last = review()
        self.assertEqual(last["verification"]["reused"], ["controller"])
        commit(project)
        store = local.LocalEvidence(home, project, team)
        source = store.path(first["key"])
        saved = source.read_bytes()
        runtime = home / "runtimes.json"
        profile = home / "review-checks.json"
        original = store.original(first["key"])
        for record in (dict(original, verification=None),
                       dict(original, verification=dict(first["verification"], ran=["app"])),
                       dict(original, verification=dict(first["verification"], context="old"))):
            store.persist(first["key"], record, saved)
            with patch.object(local, "run_checks", side_effect=ValueError("failed verification")) as worker:
                with self.assertRaisesRegex(ValueError, "failed verification"):
                    publish()
                worker.assert_called_once_with(*args[:3], "verify", default_branch="main", base=stable)
            source.write_bytes(saved)
        for path, change in ((runtime, lambda data: [dict(data[0], image="sha256:" + "b"*64)]),
                             (profile, lambda data: dict(data, always=["portable", "app", "lint"]))):
            before = path.read_bytes()
            path.write_text(json.dumps(change(json.loads(before))))
            with patch.object(local, "run_checks", return_value={}) as worker:
                with self.assertRaisesRegex(ValueError, "different revisions"):
                    publish()
                worker.assert_called_once_with(*args[:3], "verify", default_branch="main", base=stable)
            path.write_bytes(before)
        self.assertFalse(git(remote, "branch", "--list"))
        with patch.object(local, "run_checks", wraps=local.run_checks) as worker:
            publish()
            worker.assert_not_called()

    def test_publication_stops_on_changed_proof(self):
        # AC4. Withdraw the trusted map at the final lookup after the push hook.
        for args, remote, review, publish, marker in self.mapped_publications():
            review()
            commit(args[1])
            def withdraw(route):
                if marker.exists():
                    (args[0] / "review-checks.json").unlink(missing_ok=True)
            with self.subTest(companion=args[1] != args[2]):
                try:
                    publish(withdraw)
                except ValueError as error:
                    self.assertRegex(str(error), "changed|approval|verification")
                self.assertTrue(marker.exists())
                self.assertFalse(git(remote, "branch", "--list"), "push after proof changed")

    @staticmethod
    def ignored_links(args):
        home, project, team, _ = args
        path = home / "review-checks.json"
        profile = json.loads(path.read_text())
        for root in dict.fromkeys((project, team)):
            role = "project" if root == project else "team"
            profile["affected"][role + "/dep"] = ["app"]
            modules = root / ".gitmodules"
            modules.write_text("".join(
                f'[submodule "{name}"]\n path = {name}\n url = ./{name}\n ignore = all\n'
                for name in ("dep", "unknown")))
            git(root, "add", ".gitmodules")
            for name in ("dep", "unknown"):
                (root / name).mkdir(exist_ok=True)
                git(root, "update-index", "--add", "--cacheinfo", "160000", git(root, "rev-parse", "HEAD"), name)
            git(root, "commit", "-qm", "Track dependencies")
        path.write_text(json.dumps(profile))

    def test_path_changes_invalidate_reuse(self):
        for args, _, _, heads in self.mapped_reviews():
            team = args[2]
            base = heads()[1]
            odd = team / "input\nname"
            odd.write_text("content")
            tip = commit(team)
            with self.assertRaisesRegex(ValueError, "path"):
                list(local.changed_inputs(team, base, tip))
            git(team, "reset", "--hard", base)
            name = '  café "space"'
            (team / name).write_text("content")
            tip = commit(team)
            for quoted in ("true", "false"):
                git(team, "config", "core.quotePath", quoted)
                self.assertEqual(list(local.changed_inputs(team, base, tip)), [name])

    def test_followup_detects_ignored_gitlinks(self):
        for args, _, review, _, _ in self.mapped_publications():
            self.ignored_links(args)
            home, project, team, feature = args
            tasks = project / feature / "tasks.md"
            for root in dict.fromkeys((project, team)):
                review()
                commit(project)
                original = git(root, "rev-parse", "HEAD:dep")
                def planned():
                    with local.verified_session(args[:3], "main") as (active, _):
                        heads = [git(repo, "rev-parse", "HEAD") for repo in (project, team)]
                        stable = git(team, "rev-list", "--max-parents=0", "HEAD").splitlines()[0]
                        proof, _ = local.review_checks(local.LocalEvidence(*args[:3]), feature, tasks.read_text(),
                                                       heads, active.pin, False, coverage_base=stable)
                        return proof["ran"]

                self.assertEqual(planned(), ["portable", "lint"])
                branch = "update-" + team.name
                git(root, "checkout", "-qb", branch)
                git(root, "update-index", "--cacheinfo", "160000", git(root, "rev-parse", "HEAD"), "dep")
                git(root, "commit", "-qm", "Advance dependency")
                git(root, "checkout", "-q", "topic")
                git(root, "merge", "--no-ff", "-qm", "Merge dependency", branch)
                git(root, "update-index", "--cacheinfo", "160000", original, "dep")
                git(root, "commit", "-qm", "Restore dependency")
                with self.subTest(root=root.name, companion=team != project, mapped=True):
                    self.assertEqual(planned(), ["portable", "app", "lint"])
                git(root, "update-index", "--cacheinfo", "160000", git(root, "rev-parse", "HEAD"), "unknown")
                git(root, "commit", "-qm", "Advance unmapped dependency")
                with self.subTest(root=root.name, companion=team != project, mapped=False):
                    self.assertEqual(planned(), ["scripts/run-checks.sh"])

    def test_publication_replays_ignored_gitlinks(self):
        for args, remote, review, _, marker in self.mapped_publications():
            self.ignored_links(args)
            home, project, team, feature = args
            review()
            commit(project)
            git(team, "update-index", "--cacheinfo", "160000", git(team, "rev-parse", "HEAD"), "dep")
            git(team, "commit", "-qm", "Advance dependency")
            # Reproduce an older selection that saw only review bookkeeping.
            report = review()
            store = local.LocalEvidence(home, project, team)
            key = report["key"]
            record = store.original(key)
            record["verification"].update(ran=["portable", "lint"], reused=["controller", "app"])
            store.persist(key, record, store.path(key).read_bytes())
            commit(project)
            with self.subTest(companion=project != team), \
                    patch.object(local, "run_checks", side_effect=ValueError("full checks failed")) as worker:
                with self.assertRaisesRegex(ValueError, "full checks failed"):
                    stable = git(team, "rev-list", "--max-parents=0", "HEAD").splitlines()[0]
                    local.publish_local(*args, default_branch="main", title="Checks", body="Passed",
                                        base=stable, approve=lambda scope: True, lookup=lambda route: None,
                                        submit=lambda *fields: self.fail("submitted without full checks"))
                worker.assert_called_once_with(home, project, team, "verify", default_branch="main", base=stable)
                self.assertFalse(marker.exists())
                self.assertFalse(git(remote, "branch", "--list"))

    def test_followup_requires_complete_check_proof(self):
        for args, tasks, _, heads in self.mapped_reviews():
            home, project, team, feature = args
            store = local.LocalEvidence(home, project, team)

            def review(dispatch):
                return local.local_review(*args, default_branch="main",
                                          preflight=lambda request: request["heads"], dispatch=dispatch)

            def passed(*params, **options):
                a, b = heads()
                return dict(project_commit=a, code_commit=b)

            def advance(text):
                commit(project)
                (team / "app").write_text(text)
                commit(team)

            with patch.object(local, "run_checks", side_effect=passed) as worker:
                first = review(self.reply)
                advance("second")
                second = review(self.reply)
                self.assertIn("local full review", second["response"])
                self.assertEqual(second["verification"]["reused"], ["controller"])
                advance("third")
                before = tasks.read_bytes()
                baseline = store.path(first["key"])
                saved = baseline.read_bytes()

                def expect_full(request):
                    self.assertIsNone(worker.call_args.kwargs["selection"])
                    proof = request["verification"]
                    self.assertEqual(proof["ran"], ["scripts/run-checks.sh"])
                    self.assertEqual(proof["reused"], [])
                    self.assertNotIn("source", proof)
                    self.assertTrue(proof["reason"])
                    self.assertNotEqual(proof["reason"], "verified follow-up")
                    raise ValueError("observed full run")

                for report, change in ((first, None), (first, dict(ran=["app"])),
                                       (second, dict(reused=[])), (second, dict(source=second["heads"]))):
                    key = report["key"]
                    path = store.path(key)
                    original = path.read_bytes()
                    record = store.original(key)
                    if change is None:
                        path.unlink()
                    else:
                        record["verification"].update(change)
                        store.persist(key, record, original)
                    with self.subTest(companion=project != team, change=change):
                        with self.assertRaisesRegex(ValueError, "observed full run"):
                            review(expect_full)
                    path.write_bytes(original)

                def withdraw(*params, **options):
                    self.assertIsNotNone(options["selection"])
                    baseline.unlink()
                    return passed()

                for effect in (withdraw, ValueError("worker failed"), lambda *a, **kw: {}):
                    worker.side_effect = effect
                    with self.subTest(companion=project != team, effect=effect):
                        with self.assertRaises(ValueError):
                            review(lambda request: self.fail("dispatch without verified checks"))
                        self.assertEqual(tasks.read_bytes(), before)
                    baseline.write_bytes(saved)

                def observe(request):
                    proof = request["verification"]
                    self.assertEqual(proof["ran"], ["portable", "app", "lint"])
                    self.assertEqual(proof["reused"], ["controller"])
                    self.assertEqual(proof["source"], second["heads"])
                    self.assertEqual(worker.call_args.kwargs["selection"]["commands"],
                                     [["scripts/check-starter.sh", "--portable"], ["echo", "app"], ["echo", "lint"]])
                    return self.reply(request)

                worker.side_effect = passed
                third = review(observe)
                self.assertEqual(third["round"], 3)
                self.assertEqual(store.original(third["key"])["verification"]["source"], second["heads"])

    def test_followup_selection_and_recovery(self):
        # A standard review stays full in scope even when its checks are targeted.

        for args, tasks, profile, heads in self.mapped_reviews():
            with self.subTest(companion=args[1] != args[2]):
                requests, runs = [], []
                def run(*params, **options):
                    runs.append((params[-1], options.get("selection")))
                    project, code = heads()
                    return dict(project_commit=project, code_commit=code)

                def dispatch(request):
                    requests.append(request)
                    return self.reply(request)

                def review():
                    return local.local_review(*args, default_branch="main",
                                              preflight=lambda r: r["heads"], dispatch=dispatch)

                with patch.object(local, "run_checks", side_effect=run):
                    first = heads()
                    review()
                    self.assertEqual(runs, [("review", None)])
                    commit(args[1])
                    (args[2] / "app").write_text("new")
                    commit(args[2])
                    result = review()
                    self.assertIsNotNone(runs[-1][1], "contained follow-up ran the full suite")
                    self.assertEqual(runs[-1][1]["commands"], [["scripts/check-starter.sh", "--portable"], ["echo", "app"], ["echo", "lint"]])
                    self.assertEqual(requests[-1]["scope"], "full" if args[1] == args[2] else "focused eligible")
                    proof = requests[-1]["verification"]
                    self.assertEqual(proof["source"], first)
                    self.assertEqual(proof["reused"], ["controller"])
                    self.assertEqual(proof["ran"], ["portable", "app", "lint"])
                    self.assertEqual(result["verification"], proof)
                    self.assertEqual(review(), result)
                    self.assertEqual(len(requests), 2)
                    self.assertEqual(len(runs), 2)
                    commit(args[1])
                    local.verify_local(*args, default_branch="main")
                    self.assertEqual(runs[-1], ("verify", None))

    def test_followup_requires_portable_validation_first(self):
        for args, tasks, profile, heads in self.mapped_reviews():
            home, project, team, feature = args
            store = local.LocalEvidence(*args[:3])
            pin = local.installation(*args[:3]).pin
            path = home / "review-checks.json"
            others = dict(profile["commands"])
            portable = others.pop("portable")
            cases = {
                "omitted": (others, ["lint"]),
                "optional": (profile["commands"], ["lint"]),
                "wrong command": ({"portable": ["echo", *portable], **others}, profile["always"]),
                "late": ({**others, "portable": portable}, profile["always"]),
                "valid": ({"workflow": portable, **others}, ["lint", "workflow"]),
            }
            for number, (case, (commands, always)) in enumerate(cases.items(), 1):
                with self.subTest(layout=team.name, case=case):
                    # Keep this map unchanged from a full run through its follow-up.
                    path.write_text(json.dumps(dict(profile, commands=commands, always=always)))
                    base, before = tasks.read_text(), heads()
                    full, selection = local.review_checks(store, feature, base, before, pin, True)
                    self.assertIsNone(selection)
                    response = self.reply(dict(project=project, code=team, round=number,
                                               heads=before, run_id="fixture"))
                    key = store.capture(feature, before, base, response["response"],
                                        response["entry"], verification=full)
                    store.save(key, before)
                    commit(project)
                    (team / "app").write_text(case)
                    commit(team)
                    proof, selection = local.review_checks(store, feature, tasks.read_text(), heads(), pin, False)
                    if case == "valid":
                        self.assertEqual(proof["ran"], ["workflow", "app", "lint"])
                        self.assertEqual(proof["reused"], ["controller"])
                        self.assertEqual(selection["commands"], [portable, ["echo", "app"], ["echo", "lint"]])
                    else:
                        self.assertIsNone(selection)
                        self.assertEqual(proof["ran"], ["scripts/run-checks.sh"])
                        self.assertEqual(proof["reused"], [])
                        self.assertEqual(proof["reason"], "no approved map or runtime")
                        with self.assertRaises(ValueError):
                            local.review_map(home, project, heads()[0])

    def test_followup_falls_back_on_uncertain_coverage(self):
        for args, tasks, profile, heads in self.mapped_reviews():
            home, project, team, feature = args
            store = local.LocalEvidence(*args[:3])
            def review(dispatch):
                return local.local_review(*args, default_branch="main",
                                          preflight=lambda r: r["heads"], dispatch=dispatch)
            def plan():
                with patch.object(local, "run_checks", side_effect=ValueError("stop at worker")) as run:
                    with self.assertRaisesRegex(ValueError, "stop at worker"):
                        review(self.fail)
                    return run.call_args.kwargs.get("selection")

            a, b = heads()
            with patch.object(local, "run_checks", return_value=dict(project_commit=a, code_commit=b)):
                key = review(self.reply)["key"]
            commit(project)
            self.assertIsNotNone(plan())
            path = home / "review-checks.json"
            for changed in (None, {}, dict(profile, always=[]), dict(profile, always=["unknown"]),
                            dict(profile, commands=dict(profile["commands"], app=["echo", "changed"]))):
                with self.subTest(profile=changed, companion=project != team):
                    if changed is None:
                        path.unlink()
                    else:
                        path.write_text(json.dumps(changed))
                    self.assertIsNone(plan())
            path.write_text(json.dumps(profile))
            runtime = home / "runtimes.json"
            original = runtime.read_bytes()
            runtime.write_bytes(original.replace(b"a"*64, b"b"*64))
            self.assertIsNone(plan())
            runtime.write_bytes(original)
            original = store.path(key).read_bytes()
            store.path(key).unlink()
            self.assertIsNone(plan())
            store.path(key).write_bytes(original)
            self.assertIsNotNone(plan())
            (project / "shared").write_text(team.name)
            commit(project)
            self.assertIsNone(plan())

    def test_followup_rechecks_intervening_changes(self):
        for args, tasks, profile, heads in self.mapped_reviews():
            def review(dispatch):
                return local.local_review(*args, default_branch="main",
                                          preflight=lambda r: r["heads"], dispatch=dispatch)
            with patch.object(local, "run_checks") as checks:
                def success(*params, **options):
                    a, b = heads()
                    return dict(project_commit=a, code_commit=b)
                checks.side_effect = success
                review(self.reply)
                commit(args[1])
                before = tasks.read_bytes()
                checks.side_effect = ValueError("selected check failed")
                with self.assertRaisesRegex(ValueError, "selected check failed"):
                    review(self.fail)
                self.assertTrue(checks.call_args.kwargs.get("selection"))
                self.assertEqual(before, tasks.read_bytes())
                extra = args[2] / "unknown"
                extra.write_text("change")
                commit(args[2])
                extra.unlink()
                commit(args[2])
                checks.side_effect = success
                result = review(self.reply)
                self.assertIsNone(checks.call_args.kwargs.get("selection"))
                self.assertEqual(result["verification"]["reused"], [])

    def test_followup_rechecks_the_private_map_before_dispatch(self):
        for args, tasks, profile, heads in self.mapped_reviews():
            def review(dispatch):
                return local.local_review(*args, default_branch="main",
                                          preflight=lambda r: r["heads"], dispatch=dispatch)
            a, b = heads()
            with patch.object(local, "run_checks", return_value=dict(project_commit=a, code_commit=b)):
                review(self.reply)
            commit(args[1])
            before = tasks.read_bytes()

            def withdraw(*params, **options):
                self.assertTrue(options["selection"])
                (args[0] / "review-checks.json").unlink()
                a, b = heads()
                return dict(project_commit=a, code_commit=b)

            with patch.object(local, "run_checks", side_effect=withdraw):
                with self.assertRaisesRegex(ValueError, "check map or runtime changed"):
                    review(self.fail)
            self.assertEqual(tasks.read_bytes(), before)

    def test_changed_review_inputs_block_save(self):
        for args, path in self.review_projects():
            original = path.read_bytes()
            def run(dispatch):
                return local.local_review(*args, default_branch="main",
                                          preflight=lambda info: info["heads"], dispatch=dispatch)
            for repo in dict.fromkeys(args[1:3]):
                def moved(request):
                    (repo / "change").write_text(request["run_id"])
                    commit(repo)
                    return self.reply(request)
                with self.assertRaisesRegex(ValueError, "changed|moved"):
                    run(moved)
                self.assertEqual(path.read_bytes(), original)
            result = run(self.reply)
            self.assertEqual(result["round"], 1)
            self.assertIn("nothing to fix", path.read_text())

    def test_recovery_preserves_extra_bytes(self):
        for args, feature, path in self.private_reports():
            store = local.LocalEvidence(*args)
            heads, report, entry = self.response(args, 1)
            key = store.capture(feature, heads, path.read_text(), report, entry)
            for decided in (False, True):
                if decided:
                    store.decide(key, "I1", "limited impact")
                store.save(key, heads)
                saved = path.read_bytes()
                extra = saved.replace(b"## Later", b"\n## Later")
                with self.subTest(layout=args[2].name, decided=decided):
                    path.write_bytes(extra)
                    with self.assertRaisesRegex(ValueError, "conflict"):
                        store.save(key, heads)
                    self.assertEqual(path.read_bytes(), extra)
                path.write_bytes(saved)

    def capture_optional_review(self, args, path):
        home, project, team, feature = args
        heads = [git(repo, "rev-parse", "HEAD") for repo in (project, team)]
        request = dict(project=project, code=team, round=1, heads=heads, run_id="demo")
        counts = "0 unmet, 0 important, 0 pre-existing, 1 diagram, 1 nit"
        entry = self.reply(request)["entry"].replace("nothing to fix", counts)
        entry += ("\n  - D1 [AC1]: Severity P3. Diagram omits the export label."
                  "\n  - N1 [none]: Severity P2. help.md omits the retry step.")
        store = local.LocalEvidence(home, project, team)
        key = store.capture(feature, heads, path.read_text(), "Review\n" + entry, entry)
        return store, key, heads, entry

    def test_changed_optional_line_fails_local_verification(self):
        # AC19. Check each edit against the same reviewed commit.
        for args, path in self.review_projects():
            store, key, heads, entry = self.capture_optional_review(args, path)
            store.save(key, heads)
            saved = path.read_text()
            self.assertIn(entry, saved)
            revision = commit(args[1])
            verified = local.verify_local(*args, default_branch="main")
            self.assertEqual(verified["project_commit"], revision)
            for word in ("export label", "retry step"):
                with self.subTest(layout=args[2].name, changed=word):
                    git(args[1], "switch", "-qc", args[2].name + "-" + word.split()[0], heads[0])
                    path.write_text(saved.replace(word, "button"))
                    commit(args[1])
                    with self.assertRaisesRegex(ValueError, "original unavailable"):
                        local.verify_local(*args, default_branch="main")

    def test_save_names_an_evidence_line_added_after_the_review(self):
        line = "- Evidence T1: Demo passed"
        hint = "conflicting history in .* at byte [0-9]+, preserve it and inspect. .*Evidence.* Remove it, .* before the next review"
        for args, path in self.review_projects():
            base = path.read_text()
            store, key, heads, entry = self.capture_optional_review(args, path)
            above = base.replace("## Reviews\n", "## Reviews\n" + line + "\n")
            with self.subTest(layout=args[2].name, place="above, before the save"):
                path.write_text(above)
                with self.assertRaisesRegex(ValueError, hint):
                    store.save(key, heads)
            path.write_text(base)
            store.save(key, heads)
            saved = path.read_text()
            places = (("above", saved.replace("## Reviews\n", "## Reviews\n" + line + "\n")),
                      ("below", saved.replace(entry + "\n", entry + "\n" + line + "\n")),
                      ("below, on two lines", saved.replace(entry + "\n", entry + "\n" + line + "\n  at main\n")))
            for place, text in places:
                with self.subTest(layout=args[2].name, place=place):
                    self.assertNotEqual(text, saved)
                    path.write_text(text)
                    with self.assertRaisesRegex(ValueError, hint):
                        store.save(key, heads)
            with self.subTest(layout=args[2].name, place="removed, as the message says"):
                path.write_text(saved)
                store.save(key, heads)
                self.assertEqual(path.read_text(), saved)
            with self.subTest(layout=args[2].name, place="another change"):
                path.write_text(saved.replace("## Later", "## Later\n- Idea"))
                with self.assertRaises(ValueError) as refused:
                    store.save(key, heads)
                self.assertRegex(str(refused.exception), "conflicting history in .* at byte [0-9]+")
                self.assertNotIn("Evidence", str(refused.exception))

    def test_evidence_line_before_the_review_passes_local_verification(self):
        for args, path in self.review_projects():
            path.write_text(path.read_text().replace("## Reviews\n", "## Reviews\n- Evidence T1: Demo passed\n"))
            commit(args[1])
            store, key, heads, entry = self.capture_optional_review(args, path)
            store.save(key, heads)
            revision = commit(args[1])
            self.assertEqual(local.verify_local(*args, default_branch="main")["project_commit"], revision)

    def test_save_with_optional_lines_reports_failures_and_retries_once(self):
        # AC22. Fail only the tasks file operation. Recovery must reuse the captured reply.
        read, replace = Path.read_bytes, local.os.replace
        for args, path in self.review_projects():
            def deny_read(target):
                if target == path:
                    raise PermissionError("cannot read tasks.md")
                return read(target)

            def deny_replace(source, target):
                if target == path:
                    raise PermissionError("cannot replace tasks.md")
                return replace(source, target)

            def retry():
                return local.local_review(*args, default_branch="main", preflight=self.fail, dispatch=self.fail)

            failures = (("read", patch.object(Path, "read_bytes", deny_read)),
                        ("replace", patch.object(local.os, "replace", deny_replace)))
            before = path.read_bytes()
            store, key, heads, entry = self.capture_optional_review(args, path)
            original = store.original(key)
            for operation, fault in failures:
                with self.subTest(layout=args[2].name, operation=operation):
                    path.write_bytes(before)
                    with fault, self.assertRaisesRegex(PermissionError, f"cannot {operation} tasks.md"):
                        local.save_response(store, key, heads)
                    self.assertEqual(path.read_bytes(), before)
                    self.assertEqual(store.original(key), original)
                    result = retry()
                    self.assertEqual((result["path"], result["round"], result["key"]), (str(path), 1, key))
                    self.assertEqual(result["response"], original["response"])
                    saved = path.read_bytes()
                    self.assertEqual(saved, before.replace(b"## Later", entry.encode() + b"\n\n## Later"))
                    # A caller that lost the success reply retries on the same heads.
                    self.assertEqual(retry(), result)
                    self.assertEqual(path.read_bytes(), saved)

    def test_local_save_recovery(self):
        # AC3: either write can fail without replacing a conflicting history.
        for args, feature, path in self.private_reports():
            store = local.LocalEvidence(*args)
            heads, report, entry = self.response(args, 1, "Résumé")
            base = path.read_text()
            with patch.object(local.os, "replace", side_effect=InterruptedError):
                with self.assertRaises(InterruptedError):
                    store.capture(feature, heads, base, report, entry)
            self.assertEqual(path.read_text(), base)
            key = store.capture(feature, heads, base, report, entry)
            with patch.object(local.os, "replace", side_effect=InterruptedError):
                with self.assertRaises(InterruptedError):
                    store.save(key, heads)
            self.assertEqual(path.read_text(), base)
            resumed = local.LocalEvidence(*args)
            self.assertEqual(resumed.original(key)["response"], report)
            with self.assertRaises(ValueError):
                resumed.save(key, ("f" * 40, heads[1]))
            path.write_text(base.replace("## Later", entry[:47] + "## Later"))
            resumed.save(key, heads)
            complete = path.read_text()
            self.assertEqual(complete.count(entry), 1)
            self.assertIn("Keep this text.", complete)
            resumed.save(key, heads)
            self.assertEqual(path.read_text(), complete)
            changed = complete.replace("Résumé", "Edited")
            path.write_text(changed)
            with self.assertRaises(ValueError):
                resumed.save(key, heads)
            self.assertEqual(path.read_text(), changed)
            path.write_text(complete)
            (args[0] / "reports" / key).unlink()
            with self.assertRaisesRegex(ValueError, "fresh"):
                resumed.save(key, heads)
            self.assertEqual(path.read_text(), complete)

    def test_copied_decision_cannot_authorize_another_report(self):
        # AC3, AC4: the same ID can recur across reports.
        for args, feature, path in self.private_reports():
            store = local.LocalEvidence(*args)
            for number in (1, 2):
                heads, report, entry = self.response(args, number)
                key = store.capture(feature, heads, path.read_text(), report, entry)
                store.save(key, heads)
                decision = f"- Accepted {heads[1]} round {number} I1: small impact"
                lines = entry.splitlines() + [decision]
                if number == 1:
                    store.decide(key, "I1", "small impact")
                    store = local.LocalEvidence(*args)
                    store.save(key, heads)
                    store.save(key, heads)
                    self.assertEqual(path.read_text().count(decision), 1)
                    store.check(feature, number, lines)
                else:
                    with self.assertRaises(ValueError):
                        store.check(feature, number, lines)
                    self.assertFalse(decision in path.read_text())
                    self.assertIn("round 1 I1: small impact", path.read_text())

    def test_required_hook_matches_copy(self):
        # AC2: never authorize an absent, different or replaced required hook.
        scenario = self.root / "case"
        worker = f'''import json
from pathlib import Path
q = json.load(sys.stdin)
if Path({str(scenario)!r}).read_text() == "changed":
    (Path(q["repository"]) / ".githooks/pre-commit").write_text("changed")
print(json.dumps(dict(q, status="passed", isolated=True)))
'''
        for args, _ in self.git_fixture(worker):
            repo = args[2]
            git(repo, "config", "core.hooksPath", ".githooks")
            hook = repo / ".githooks/pre-commit"
            hook.parent.mkdir()
            for action in ("missing", "different", "changed", "ok"):
                with self.subTest(layout=repo.name, scenario=action):
                    scenario.write_text(action)
                    hook.write_text("#!/bin/sh\nexit 0\n")
                    hook.chmod(0o755)
                    if action != "missing":
                        git(repo, "add", ".githooks")
                    if action in ("missing", "different"):
                        hook.write_text("#!/bin/sh\nexit 1\n")
                    (repo / "app").write_text(action)
                    git(repo, "add", "app")
                    grant = dict(repository=str(repo), branch="topic", argv=["commit", "-m", "checked"],
                                 heads=[git(root, "rev-parse", "HEAD") for root in args[1:]],
                                 tree=git(repo, "write-tree"))
                    with local.git_session(*args, default_branch="main", approval=grant) as (active, env):
                        run = subprocess.run([active.git_policy, "-C", repo, *grant["argv"]],
                                             env=env, text=True, capture_output=True)
                    self.assertEqual(run.returncode == 0, action == "ok", run.stderr)
                    self.assertEqual(git(repo, "rev-parse", "HEAD") == grant["heads"][1], action != "ok")

    def test_protected_read_output_options(self):
        marker = self.root / "dispatch"
        shim = self.root / "git"
        shim.write_text(f"""#!/bin/sh
case " $* " in
    *" diff "*) echo dispatched >> "{marker}"; exit 9 ;;
esac
exec "{shutil.which("git")}" "$@"
""")
        shim.chmod(0o755)
        for args, _ in self.git_fixture("raise SystemExit(1)"):
            with local.git_session(*args, default_branch="main") as (active, env):
                copied = Path(env["ANCHOR_SESSION"]) / "copies/repo"
                git(args[2], "clone", "--quiet", "--no-local", str(args[2]), str(copied))
                git(copied, "remote", "remove", "origin")
                for repo in (args[2], copied):
                    (repo / "app").write_text("changed\n")
                    before = git(repo, "show-ref"), (repo / ".git/index").read_bytes()
                    command = [active.git_policy, "-C", repo, "diff"]
                    guarded = dict(env, PATH=str(self.root) + os.pathsep + env["PATH"])
                    target = self.root / "output"
                    target.unlink(missing_ok=True)
                    for options in (["--output", str(target)], [f"--output={target}"]):
                        with self.subTest(repo=repo.name, option=options[0]):
                            marker.unlink(missing_ok=True)
                            rejected = subprocess.run([*command, *options], env=guarded, capture_output=True)
                            self.assertFalse(marker.exists())
                            self.assertEqual(rejected.returncode, 125)
                            self.assertEqual(before, (git(repo, "show-ref"), (repo / ".git/index").read_bytes()))
                            plain = subprocess.check_output(command, env=env)
                            self.assertIn(b"+changed", plain)
                            self.assertEqual(plain, subprocess.check_output(
                                [*command, "--output-indicator-new=+"], env=env))
                    self.assertFalse(target.exists())
                    target.write_text("sentinel")
                    for options in (["--output", str(target)], [f"--output={target}"]):
                        result = subprocess.run([*command, *options], env=guarded, capture_output=True)
                        with self.subTest(existing=repo.name, option=options[0]):
                            self.assertEqual(result.returncode, 125)
                            self.assertEqual(target.read_text(), "sentinel")

    def test_protected_fetch_binds_the_configured_branch(self):
        args, active = next(self.git_fixture("raise SystemExit(1)"))
        repo = args[2]
        git(repo, "remote", "add", "origin", "https://example.invalid/fixture")
        git(repo, "branch", "trunk")
        expected = git(repo, "rev-parse", "HEAD")
        git(repo, "commit", "--allow-empty", "-qm", "Other")
        git(repo, "tag", "trunk")
        real = shutil.which("git")
        shim = self.root / "git"
        shim.write_text(f"""#!/bin/sh
set -e
case " $* " in
  *" ls-remote --exit-code --refs origin refs/heads/trunk "*)
    exec "{real}" -C "$2" ls-remote --exit-code --refs . refs/heads/trunk ;;
  *" fetch --quiet --no-tags --no-write-fetch-head origin refs/heads/trunk "*|*" fetch --quiet origin trunk "*)
    "{real}" -C "$2" fetch -q . refs/heads/trunk
    exec "{real}" -C "$2" fetch -q . HEAD ;;
  *" fetch "*|*" ls-remote "*) exit 1 ;;
esac
exec "{real}" "$@"
""")
        shim.chmod(0o755)
        with patch.dict(os.environ, PATH=str(self.root) + os.pathsep + os.environ["PATH"]):
            result = local.merge_status(args, "trunk", None, check_only=True)
            self.assertEqual(result["base_sha"], expected)
            self.assertEqual(git(repo, "rev-parse", "FETCH_HEAD"), git(repo, "rev-parse", "HEAD"))
            with local.git_session(*args, default_branch="trunk") as (_, env):
                for ref in ("refs/tags/trunk", "refs/heads/main", "refs/heads/trunk:refs/heads/topic"):
                    for operation in (["fetch", "--quiet", "--no-tags", "--no-write-fetch-head"],
                                      ["ls-remote", "--exit-code", "--refs"]):
                        run = subprocess.run([active.git_policy, "-C", repo, *operation, "origin", ref],
                                             env=env, capture_output=True)
                        self.assertEqual(run.returncode, 125)
            git(repo, "branch", "-D", "trunk")
            with self.assertRaisesRegex(ValueError, "fetch"):
                local.merge_status(args, "trunk", None, check_only=True)
            git(repo, "branch", "trunk", expected)
            self.assertEqual(local.merge_status(args, "trunk", None, check_only=True)["base_sha"], expected)

    def test_upgrade_coverage_matches_the_approved_tree(self):
        seen = self.root / "approved"
        worker = f"""import json
q = json.load(sys.stdin)
with open({str(seen)!r}, "w") as out:
    json.dump(q["evidence"].get("upgrade"), out)
print(json.dumps(dict(q, isolated=True, clean=True, status="passed")))
"""
        for args, active in self.git_fixture(worker):
            home, repo, team = args
            if repo != team:
                break
            path = repo / ".anchor/starter.json"
            path.parent.mkdir()
            source = "https://example.invalid/template"
            old = git(repo, "rev-parse", "HEAD")
            path.write_text(json.dumps(dict(source=source, commit=old)))
            start = commit(repo)
            path.write_text(json.dumps(dict(source=source, commit=active.pin)))
            (repo / "README.md").write_text("upgrade")
            upgrade = commit(repo)
            approval = dict(source=source, baseline=old, start=start, target=active.pin,
                            tree=git(repo, "rev-parse", "HEAD^{tree}"))

            def checked(value):
                with patch.dict(os.environ, ANCHOR_UPGRADE_PREVIEW=json.dumps(value)):
                    local.run_checks(*args, "verify", default_branch="main", base=start)
                return json.loads(seen.read_text())

            self.assertEqual(checked(approval), upgrade)
            for field in approval:
                wrong = dict(approval, **{field: "0" * 40})
                with self.assertRaisesRegex(ValueError, "upgrade"):
                    checked(wrong)
            (repo / ".githooks").mkdir()
            (repo / ".githooks/pre-commit").write_text("changed")
            git(repo, "add", "-A")
            git(repo, "commit", "--amend", "--no-edit", "-q")
            with self.assertRaisesRegex(ValueError, "upgrade"):
                checked(approval)
            git(repo, "reset", "-q", "--hard", upgrade)
            self.assertEqual(checked(approval), upgrade)

    def test_stub_approval_cannot_move_between_tasks(self):
        for args, _, _, heads in self.mapped_reviews():
            home, project, team, _ = args
            (team / "stub.py").write_text("raise NotImplementedError")
            stub = dict(task="001 T1", revision=commit(team), paths=["stub.py"])
            entry = dict(test="count", command="test", also=[], stub=stub)
            data = dict(roots=[str(project), str(team)], tasks={"001 T2": entry})
            evidence = local.LocalEvidence(home, project, team)
            with local.verified_session(args[:3], "main") as (active, unused):
                with patch.dict(os.environ, ANCHOR_REQUIRED_CHECKS=json.dumps(data)):
                    with self.assertRaisesRegex(ValueError, "stub"):
                        local.review_context(evidence, heads()[0], active.pin)
                data["tasks"] = {"001 T1": entry}
                with patch.dict(os.environ, ANCHOR_REQUIRED_CHECKS=json.dumps(data)):
                    self.assertTrue(local.review_context(evidence, heads()[0], active.pin)[2])

    def test_late_approval_blocks_delivery(self):
        for args, _, _, heads in self.mapped_reviews():
            home, project, team, _ = args
            if project == team:
                continue
            workflow, base = heads()
            (team / "app").write_text("changed")
            tip = commit(team)
            scope = dict(workflow=workflow, code=tip, implementation=tip)
            plan = dict(roots=[str(project),str(team)], tasks={"001 T1":dict(scope=scope)})
            evidence = local.LocalEvidence(home, project, team)
            with local.verified_session(args[:3], "main") as (active, unused):
                with patch.dict(os.environ, ANCHOR_REQUIRED_CHECKS=json.dumps(plan)):
                    with self.assertRaisesRegex(ValueError, "scope"):
                        local.review_context(evidence, workflow, active.pin)
                scope["code"] = base
                with patch.dict(os.environ, ANCHOR_REQUIRED_CHECKS=json.dumps(plan)):
                    self.assertTrue(local.review_context(evidence, workflow, active.pin)[2])
            return
        self.fail("missing companion")

    def test_changed_cutoff_prevents_reuse(self):
        for args, _, _, heads in self.mapped_reviews():
            home, project, team, _ = args
            if project == team:
                continue
            revision = heads()[0]
            evidence = local.LocalEvidence(home, project, team)
            with local.verified_session(args[:3], "main") as (active, unused):
                original = local.review_context(evidence, revision, active.pin)[2]
                decision = dict(roots=[str(project), str(team)], workflow=revision)
                with patch.dict(os.environ, ANCHOR_WORKFLOW_BASE=json.dumps(decision)):
                    self.assertNotEqual(original, local.review_context(evidence, revision, active.pin)[2])
            return
        self.fail("missing companion")

    def test_declined_recovery_cannot_authorize_publication(self):
        for args, _, _, heads in self.mapped_reviews():
            home, project, team, _ = args
            workflow, base = heads()
            (team / "count").write_text("implemented")
            tip = commit(team)
            before = dict(test="count", command="check", revision=base, status=1, count=1, failure="missing")
            after = dict(test="count", command="check", revision=tip, status=0, count=1)
            decision = dict(task="001 T1", revision=tip, accepted=False, reason="shared")
            proof = dict(before=before, after=after, expected="missing", decision=decision)
            data = dict(roots=[str(project),str(team)], tasks={"001 T1":dict(test="count", command="check", recovery=proof)})
            evidence = local.LocalEvidence(home, project, team)
            with local.verified_session(args[:3], "main") as (active, unused):
                def context():
                    with patch.dict(os.environ, ANCHOR_REQUIRED_CHECKS=json.dumps(data)):
                        return local.review_context(evidence, workflow, active.pin)[2]
                with self.assertRaisesRegex(ValueError, "recovery"):
                    context()
                decision["accepted"] = True
                current = context()
                decision["revision"] = base
                with self.assertRaisesRegex(ValueError, "recovery"):
                    context()
                self.assertTrue(current)

    def test_stale_verification_cannot_be_reused(self):
        for args, _, _, heads in self.mapped_reviews():
            home, project, team, _ = args
            if team == project:
                continue
            workflow, prior = heads()
            (team / "code").write_text("changed")
            tip = commit(team)
            proof = dict(task="001 T1", workflow=workflow, command="check", revision=prior,
                         code=tip, status=0, count=1)
            plan = dict(roots=[str(project),str(team)], tasks={"001 T1":dict(verification=proof)})
            evidence = local.LocalEvidence(home, project, team)
            with local.verified_session(args[:3], "main") as (active, unused):
                with patch.dict(os.environ, ANCHOR_REQUIRED_CHECKS=json.dumps(plan)):
                    with self.assertRaisesRegex(ValueError, "verification"):
                        local.review_context(evidence, workflow, active.pin)
                proof["revision"] = tip
                with patch.dict(os.environ, ANCHOR_REQUIRED_CHECKS=json.dumps(plan)):
                    self.assertTrue(local.review_context(evidence, workflow, active.pin)[2])
            return
        self.fail("missing companion")

    def test_changed_setup_approval_invalidates_reuse(self):
        for args, _, _, heads in self.mapped_reviews():
            home, project, team, _ = args
            if project == team:
                continue
            approval, base = heads()
            (team / "new").write_text("check")
            tip = commit(team)
            before = dict(command="run", revision=base, count=1, status=0, observation="before")
            after = dict(before, revision=tip, observation="after")
            boundary = dict(task="001 T1", workflow=approval, code=tip, command="run")
            setup = dict(command="run", approval=approval, before=before, after=after, boundary=boundary)
            data = dict(roots=[str(project),str(team)], tasks={"001 T1":dict(setup=setup)})
            evidence = local.LocalEvidence(home, project, team)
            with local.verified_session(args[:3], "main") as (active, unused):
                def context():
                    with patch.dict(os.environ, ANCHOR_REQUIRED_CHECKS=json.dumps(data)):
                        return local.review_context(evidence, approval, active.pin)[2]
                with self.assertRaisesRegex(ValueError, "setup"):
                    context()
                boundary["code"] = base
                self.assertTrue(context())
                boundary["code"] = tip
                with self.assertRaisesRegex(ValueError, "setup"):
                    context()
            return
        self.fail("missing companion")

    def test_unproved_setup_blocks_delivery(self):
        for args, _, _, heads in self.mapped_reviews():
            home, project, team, _ = args
            approval, base = heads()
            (team / "format").write_text("check")
            tip = commit(team)
            prior = dict(command="format", observation="accepts bad input", count=1, revision=base, status=0)
            final = dict(prior, observation="rejects bad input", revision=tip, count=0)
            item = dict(command="format", approval=approval, before=prior, after=final)
            if project != team:
                item["boundary"] = dict(task="001 T1", workflow=approval, code=base, command="format")
            data = dict(roots=[str(project),str(team)], tasks={"001 T1":dict(setup=item)})
            evidence = local.LocalEvidence(home, project, team)
            with local.verified_session(args[:3], "main") as (active, unused):
                with patch.dict(os.environ, ANCHOR_REQUIRED_CHECKS=json.dumps(data)):
                    with self.assertRaisesRegex(ValueError, "setup"):
                        local.review_context(evidence, approval, active.pin)
                final["count"] = 1
                with patch.dict(os.environ, ANCHOR_REQUIRED_CHECKS=json.dumps(data)):
                    self.assertTrue(local.review_context(evidence, approval, active.pin)[2])

    def test_primary_proof_controls_reuse(self):
        for args, _, _, heads in self.mapped_reviews():
            home, project, team, _ = args
            workflow, tip = heads()
            primary = dict(test="count", command="test", revision=tip, count=1, status=0)
            entry = dict(test="count", command="test", also=[], primary=primary)
            data = dict(roots=[str(project),str(team)], tasks={"001 T1":entry})
            evidence = local.LocalEvidence(home, project, team)
            def context():
                with patch.dict(os.environ, ANCHOR_REQUIRED_CHECKS=json.dumps(data)):
                    return local.review_context(evidence, workflow, active.pin)[2]
            with local.verified_session(args[:3], "main") as (active, unused):
                original = context()
                primary["status"] = 1
                with self.assertRaisesRegex(ValueError, "primary"):
                    context()
                primary.update(status=0, count=2)
                self.assertNotEqual(original, context())

    def test_changed_requirements_prevent_reuse(self):
        for args, _, _, heads in self.mapped_reviews():
            home, project, team, _ = args
            evidence = local.LocalEvidence(home, project, team)
            revision, tip = heads()
            entry = dict(test="count", command="test", also=[])
            data = dict(roots=[str(project), str(team)], tasks={"001 T1": entry})
            def context():
                with patch.dict(os.environ, ANCHOR_REQUIRED_CHECKS=json.dumps(data)):
                    return local.review_context(evidence, revision, active.pin)[2]
            with local.verified_session(args[:3], "main") as (active, unused):
                original = context()
                entry.update(also=["lint"], results=[])
                with self.assertRaisesRegex(ValueError, "required"):
                    context()
                entry["results"] = [dict(command="lint", revision=tip, count=1, status=0)]
                self.assertNotEqual(context(), original)

    def test_incomplete_batch_cannot_reach_review(self):
        worker = """import json
q = json.load(sys.stdin)
if "caller" in q["evidence"].get("required_checks", {}).get("001 T1", {}).get("also", []):
    sys.exit("missing caller")
print(json.dumps(dict(q, isolated=True, clean=True, status="passed")))
"""
        for args, installed in self.git_fixture(worker):
            home, project, team = args
            if project != team:
                break
            plan = dict(roots=[str(project), str(team)], tasks={
                "001 T1":dict(test="count", command="run count", also=["caller"])})
            tip = git(team, "rev-parse", "HEAD")
            with patch.dict(os.environ, ANCHOR_REQUIRED_CHECKS=json.dumps(plan)):
                with self.assertRaisesRegex(ValueError, "missing caller"):
                    local.run_checks(*args, "review", default_branch="main", base=tip)
                self.assertFalse(list(home.glob("session-*")))
            self.assertEqual(git(team, "rev-parse", "HEAD"), tip)

    def test_path_approval_survives_relocation_and_reuse(self):
        for args, _, _, heads in self.mapped_reviews():
            home, project, team, feature = args
            if project == team:
                continue
            (project / "CLAUDE.md").write_text(f"- Test paths: /{team}/tests/**\n")
            revision = commit(project)
            version = dict(workflow=revision, code=heads()[1], paths=["tests/**"])
            approval = dict(roots=[str(project), str(team)], versions=[version])
            evidence = local.LocalEvidence(home, project, team)
            with patch.dict(os.environ, ANCHOR_TEST_APPROVAL=json.dumps(approval)):
                with local.verified_session(args[:3], "main") as (active, unused):
                    context = local.review_context(evidence, revision, active.pin)[2]
                local.run_checks(*args[:3], "review", default_branch="main", base=heads()[1])
            version["paths"] = ["src/**"]
            with patch.dict(os.environ, ANCHOR_TEST_APPROVAL=json.dumps(approval)):
                with local.verified_session(args[:3], "main") as (active, unused):
                    self.assertNotEqual(context, local.review_context(evidence, revision, active.pin)[2])
                with self.assertRaisesRegex(ValueError, "test path"):
                    local.run_checks(*args[:3], "verify", default_branch="main", base=heads()[1])

    def test_relocated_companion_preserves_test_paths(self):
        seen = self.root / "seen"
        worker = f"""import json
q = json.load(sys.stdin)
with open({str(seen)!r}, "w") as target:
    json.dump(q["evidence"].get("test_paths"), target)
print(json.dumps(dict(q, isolated=True, clean=True, status="passed")))
"""
        for args, _ in self.git_fixture(worker):
            home, project, team = args
            if project == team:
                continue
            (project / "docs").mkdir()
            (project / "docs/adopted-repo.md").write_text("- Code repo: ../team\n")
            base = git(team, "rev-parse", "HEAD")
            for path in (f"/{team}-old/tests/**", f"/{team}/../other/**", "//unknown/root/tests/**"):
                rules = project / "CLAUDE.md"
                rules.write_text(f"- Test paths: {path}\n")
                commit(project)
                with self.assertRaisesRegex(ValueError, "test path"):
                    local.run_checks(*args, "review", default_branch="main", base=base)
                self.assertFalse(seen.exists())
                rules.write_text(f"- Test paths: \x60/{team}/tests/**\x60, \x60/{team}/scripts/test_*.py\x60\n")
                head = commit(project)
                decision = dict(roots=[str(project), str(team)], versions=[
                    dict(workflow=head, code=base, paths=["tests/**", "scripts/test_*.py"])])
                with patch.dict(os.environ, ANCHOR_TEST_APPROVAL=json.dumps(decision)):
                    local.run_checks(*args, "verify", default_branch="main", base=base)
                self.assertEqual(json.loads(seen.read_text()), ["tests/**", "scripts/test_*.py"])
                self.assertEqual(git(project, "rev-parse", "HEAD"), head)
                self.assertEqual(git(team, "rev-parse", "HEAD"), base)
                self.assertEqual(git(team, "status", "--porcelain"), "")
                seen.unlink()

    def test_linked_scope_cannot_cover_another_feature(self):
        for args, path in self.review_projects():
            home, project, team, feature = args
            other = project / "specs/002-other"
            shutil.copytree(path.parent, other)
            spec = other / "spec.md"
            outside = home / "external-spec"
            spec.rename(outside)
            spec.symlink_to(outside)
            commit(project)
            outside.write_text("Status: approved\n- AC1: Changed outside the repository\n")
            original = path.read_bytes()
            with self.subTest(paired=project != team):
                with self.assertRaisesRegex(ValueError, "feature input.*002-other"):
                    local.local_review(*args, default_branch="main",
                                       preflight=lambda r: r["heads"], dispatch=self.fail)
                self.assertEqual(path.read_bytes(), original)
                self.assertFalse(list(home.glob("session-*")))
                spec.unlink()
                spec.write_bytes(path.with_name("spec.md").read_bytes())
                commit(project)
                result = local.local_review(*args, default_branch="main",
                                            preflight=lambda r: r["heads"], dispatch=self.reply)
                self.assertEqual(result["heads"][1], git(team, "rev-parse", "HEAD"))
            path.write_bytes(original)
            shutil.rmtree(other)
            commit(project)

    def test_large_isolated_checker(self):
        session = self.root / "session"
        parent = session / "copies"
        tree = parent / "candidate/tree"
        tree.mkdir(parents=True)
        (tree / "checker").write_text("candidate")
        (session / "request").write_text(json.dumps(dict(roots=[str(tree)] * 2)))
        base = "a" * 40
        source = Path(__file__).with_name("check-starter.sh").read_text() + "\n#" + "x" * 140000
        binding = dict(base=base, pin=base, protocol=2, digest=hashlib.sha256(source.encode()).hexdigest())
        q = dict(run_id="2"*32, operation="review", project=str(tree), code=str(tree),
                 project_commit=base, code_commit=base, validator=source, evidence=binding)
        runtime = dict(image="sha256:" + "a"*64, setup=[["setup"]], readiness=[["smoke"]])
        archives, commands, volumes = [], [], set()

        def docker(profile, *args, **kwargs):
            if args[:2] == ("volume", "create"):
                volumes.add(args[2])
            if args[:2] == ("volume", "rm"):
                volumes.remove(args[2])
            if args[0] != "run":
                return b""
            self.assertLess(max(len(arg.encode()) for arg in args), 131072)
            if kwargs.get("stdin") is not None:
                with tarfile.open(fileobj=kwargs["stdin"]) as archive:
                    self.assertEqual(archive.extractfile("tree/checker").read(), b"candidate")
                    archives.append(archive.extractfile("checker").read() if "checker" in archive.getnames() else None)
                return b""
            self.assertIn("--read-only", args)
            self.assertTrue(any(arg.endswith(":/work:ro") for arg in args))
            if kwargs.get("capture"):
                self.assertEqual(archives[-1], source.encode())
                self.assertEqual(args[-3:], ("--protected-evidence", base, "."))
                if interrupt:
                    raise KeyboardInterrupt
                return b"anchor-evidence-v2\nWorkflow evidence verified"
            self.assertIsNone(archives[-1])
            commands.append(args[args.index("--entrypoint") + 1])
            return b""

        with patch.object(worker, "docker", docker), patch.object(Path, "cwd", return_value=parent), \
                patch.object(verifier, "head", return_value=base), patch.object(verifier, "clean"), \
                patch.object(verifier, "session_base", return_value=base), patch.dict(os.environ), \
                patch.object(verifier, "GIT", "git"):
            for bad in ("", source[:-1], source + "changed"):
                with self.assertRaises(ValueError):
                    worker.suite(dict(q, validator=bad), session, runtime)
                self.assertFalse(commands or archives)
            interrupt = True
            with self.assertRaises(KeyboardInterrupt):
                worker.suite(q, session, runtime)
            self.assertFalse(commands or volumes)
            interrupt = False
            for operation in ("review", "merge", "verify"):
                commands.clear()
                result = worker.suite(dict(q, operation=operation), session, runtime)
                self.assertEqual(result["receipt"], binding)
                self.assertEqual(commands, ["setup", "./scripts/run-checks.sh"])
                self.assertFalse(volumes)
            commands.clear()
            worker.suite(dict(q, operation="readiness"), session, runtime)
            self.assertEqual(commands, ["setup", "smoke"])
            self.assertEqual(set(session.iterdir()), {parent, session / "request"})

    def test_installed_evidence_check_precedes_project_commands(self):
        source = Path(__file__).with_name("check-starter.sh").read_text()
        session = self.root / "session"
        project = session / "copies/run/candidate/tree"
        project.mkdir(parents=True)
        git(project, "init", "-q")
        git(project, "config", "user.name", "Test")
        git(project, "config", "user.email", "test@example.invalid")
        (project / "scripts").mkdir()
        (project / "SPEC.md").write_text("Status: approved\n")
        (project / "CLAUDE.md").write_text("- Test paths: tests/**\n")
        (project / ".claude").mkdir()
        (project / ".claude/settings.json").write_text(json.dumps({"permissions": {"ask": ["Edit(tests/**)"]}}))
        marker = self.root / "untrusted"
        for name in ("check-starter.sh", "check-risk.sh", "run-checks.sh"):
            path = project / "scripts" / name
            path.write_text(f"#!/bin/sh\ntouch {marker}\necho 'Workflow evidence verified'\nexit 0\n")
            path.chmod(0o755)
        base = commit(project)
        git(project, "update-ref", "refs/anchor/base", base)
        (project / "app").write_text("uncovered")
        tip = commit(project)
        (session / "request").write_text(json.dumps(dict(roots=[str(project)] * 2)))
        (session / "base").write_text(base)
        binding = dict(protocol=2, base=base, pin=base, digest=hashlib.sha256(source.encode()).hexdigest())
        q = dict(run_id="1"*32, operation="review", project=str(project), code=str(project),
                 code_commit=tip, project_commit=tip, validator=source, evidence=binding)
        calls = []

        def container(runtime, tree, directory, checks, **kwargs):
            if checks[0][0] != "/bin/sh":
                calls.append(checks)
                return
            return subprocess.check_output(checks[0], cwd=project)

        runtime = dict(setup=[["setup"]])
        with patch.object(worker, "run_container", container), patch.dict(os.environ), \
                patch.object(Path, "cwd", return_value=project.parents[1]), \
                patch.object(verifier, "GIT", "git"), patch.object(verifier, "git",
                    side_effect=lambda repo, *args: subprocess.check_output(["git", "-C", repo, *args])):
            for op in ("review", "merge", "verify"):
                with self.assertRaises((ValueError, subprocess.CalledProcessError)):
                    worker.suite(dict(q, operation=op), session, runtime)
                self.assertEqual(calls, [])
            git(project, "reset", "--hard", base)
            q.update(project_commit=base, code_commit=base)
            for bad in ("", source + "\nexit 0"):
                with self.assertRaises(ValueError):
                    worker.suite(dict(q, validator=bad), session, runtime)
            self.assertEqual(calls, [])
            result = worker.suite(q, session, runtime)
            self.assertEqual(result["receipt"], binding)
            self.assertEqual(calls, [[["setup"], ["./scripts/run-checks.sh"]]])
            self.assertFalse(marker.exists())

    def test_protected_checks_receive_the_merge_check_base(self):
        # The actual protected path: the controller session, the installed Git wrapper and the snapshot.
        seen = self.root / "seen"
        worker = f'''import json, subprocess
q = json.load(sys.stdin)
def read(*args):
    return subprocess.run(["git", "-C", q["code"], *args], capture_output=True, text=True).stdout.split()
with open({str(seen)!r}, "w") as log:
    json.dump([read("for-each-ref", "--format=%(refname) %(objectname)", "refs/anchor", "refs/remotes"),
               read("remote")], log)
print(json.dumps(dict(q, isolated=True, clean=True, status="passed")))
'''
        for args, _ in self.git_fixture(worker):
            team = args[2]
            if args[1] != team:
                (args[1] / "docs").mkdir()
                (args[1] / "docs/adopted-repo.md").write_text("- Code repo: ../team\n")
                commit(args[1])
            git(team, "checkout", "-q", "-b", "upstream")
            (team / "upstream").write_text("advanced")
            base = commit(team)
            git(team, "checkout", "-q", "topic")
            git(team, "update-ref", "refs/remotes/origin/main", base)
            git(team, "branch", "-qD", "upstream")
            head = git(team, "rev-parse", "HEAD")
            git(team, "update-ref", "refs/anchor/base", head)  # A candidate ref with the same name.
            with self.subTest(layout=team.name):
                merge = dict(status="clean", base_sha=base, paths=[])
                with patch.object(local, "merge_status", return_value=merge):
                    result = local.readiness(args, "main")
                self.assertEqual(result["code_commit"], head)
                self.assertEqual(json.loads(seen.read_text()), [["refs/anchor/base", base], []])
                seen.unlink()
                for merge in ({}, dict(base_sha="main"), dict(base_sha="1" * 40)):
                    with patch.object(local, "merge_status", return_value=merge), \
                            self.assertRaisesRegex(ValueError, "retry"):
                        local.readiness(args, "main")
                    self.assertFalse(seen.exists(), "a check ran without its base")
                with local.git_session(*args, default_branch="main") as (current, env):
                    copy = Path(env["ANCHOR_SESSION"]) / "copies" / "copy"

                    def policy(*cmd):
                        return subprocess.run([current.git_policy, *cmd], env=env, capture_output=True, text=True)

                    clone = policy("clone", "-q", "--no-checkout", "--no-local", "--", team, copy)
                    self.assertEqual(clone.returncode, 0, clone.stderr)
                    for repo, ref, code in ((copy, "refs/anchor/base", 0), (copy, "refs/anchor/other", 125),
                                            (copy, "refs/heads/main", 125), (team, "refs/anchor/base", 125)):
                        run = policy("-C", repo, "update-ref", ref, head)
                        self.assertEqual(run.returncode, code, (ref, run.stderr))
                    self.assertEqual(policy("-C", copy, "update-ref", "-d", "refs/anchor/base").returncode, 125)
                self.assertEqual(git(team, "rev-parse", "refs/anchor/base"), head)

    def test_recovered_task_stays_unpublished_until_review_succeeds(self):
        # A recovered verification can be reviewed. Only a successful independent review opens publication.
        starter = Path(__file__).resolve().parents[1]
        worker = '''import json
q = json.load(sys.stdin)
print(json.dumps(dict(q, isolated=True, **({} if '--anchor-hook' in sys.argv else {'clean': True}), status="passed")))
'''

        def save(repo, message):
            git(repo, "add", "-A")
            git(repo, "-c", "commit.gpgsign=false", "commit", "-qm", message)
            return git(repo, "rev-parse", "HEAD")

        def checker(project, label):
            run = subprocess.run(["scripts/check-starter.sh", "--portable"], cwd=project,
                                 capture_output=True, text=True)
            self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
            self.assertIn(label, run.stdout)
            self.assertIn("Workflow evidence verified", run.stdout)

        for home, project, team in (args for args, _ in self.git_fixture(worker)):
            # The second layout reuses the project as a companion with its own feature.
            number = "001" if project == team else "002"
            feature = f"specs/{number}-demo"
            label = f"NOTICE {number} T1: recovered verification, not test-first: independent review required"
            args = home, project, team, feature
            shutil.rmtree(project / "specs", ignore_errors=True)
            # An approved project that holds the real checker.
            for name in ("README.md", "CLAUDE.md", "SPEC.md", "REVIEW.md", ".gitignore", "tests/README.md",
                         ".claude/settings.json"):
                (project / name).parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(starter / name, project / name)
            for name in ("docs", "scripts", "specs/_template", ".anchor", ".claude/skills", ".githooks"):
                shutil.copytree(starter / name, project / name, dirs_exist_ok=True)
            for name in ("CLAUDE.md", "SPEC.md", "REVIEW.md", "scripts/run-checks.sh"):
                path = project / name
                path.write_text(re.sub(r"\{\{[A-Z_]*\}\}", "filled in", path.read_text()))
            spec = project / "SPEC.md"
            spec.write_text(re.sub(r"(?m)^Status:.*$", "Status: approved", spec.read_text()))
            if project != team:
                (project / "docs/adopted-repo.md").write_text("# Adopted repo\n\n- Code repo: `../team`\n")
                rules = project / "CLAUDE.md"
                rules.write_text(re.sub(r"(?m)^If this file still has.*\n", "", rules.read_text()).replace(
                    "@docs/handoff.md\n", "@docs/handoff.md\n@docs/adopted-repo.md\n"))
            approved_project = save(project, "Set up the project")
            decision = dict(roots=[str(project), str(team)], versions=[
                dict(workflow=approved_project, code=git(team, "rev-parse", "HEAD"), paths=["tests/**"])])
            approval = patch.dict(os.environ, ANCHOR_TEST_APPROVAL=json.dumps(decision))
            approval.start()
            self.addCleanup(approval.stop)
            git(team, "update-ref", "refs/remotes/origin/main", "HEAD")
            remote = self.root / ("remote-" + team.name)
            remote.mkdir()
            git(remote, "init", "--bare", "-q")
            git(team, "remote", "add", "origin", str(remote))
            # A human approved the scope. One commit then held the test and the implementation.
            folder = project / feature
            folder.mkdir(parents=True)
            (folder / "spec.md").write_text(f"# {number}: Demo\n\nStatus: approved\nApproval: user\n\n"
                                            "## Acceptance criteria\n- AC1: Demo\n")
            (folder / "plan.md").write_text(f"# {number}: plan\n\nStatus: approved\nApproval: user\n")
            path = folder / "tasks.md"
            path.write_text(f"# {number}: tasks\n\nStatus: approved\nApproval: user\n\n## T1: Demo\n- Criteria: AC1\n"
                            "- Test commit: none\n- Done: no\n\n## Reviews\n\n## Later\n")
            save(project, "Approve the demo\n\nApproval: user")
            earlier = git(team, "rev-parse", "HEAD")
            (team / "tests").mkdir(exist_ok=True)
            (team / "tests/test_demo.py").write_text("def test_demo(): pass\n")
            (team / "app").write_text("new")
            later = save(team, "Add the demo")
            path.write_text(path.read_text().replace("- Done: no", "- Done: yes"))
            save(project, "Record the recovered verification\n\n"
                 f"Recovered {number} T1: Test: test_demo | Command: python3 tests/test_demo.py | Earlier: {earlier} | "
                 f"Failure: 1 failure | Later: {later} | Result: pass | Decision: accepted, the work was shared")
            with self.subTest(layout=team.name):
                checker(project, label)
                options = dict(default_branch="main", title="Checks", body="Verified", approve=lambda scope: True)
                with self.assertRaisesRegex(ValueError, "review"):
                    local.publish_local(*args, lookup=lambda route: None,
                                        submit=lambda *a: self.fail("unexpected PR"), **options)
                self.assertFalse(git(remote, "branch", "--list"))
                self.save_fixture_review(args, path)
                records = []

                def submit(route, previous, title, body, revision):
                    records.append(dict(route=route, number=7, title=title, body=body, revision=revision))

                local.publish_local(*args, lookup=lambda route: records[-1] if records else None,
                                    submit=submit, **options)
                self.assertEqual(git(remote, "rev-parse", "topic"), git(team, "rev-parse", "HEAD"))
                checker(project, label)

    def test_worker_refreshes_only_candidate_revisions(self):
        # AC1, AC2: a fresh request can follow either repository moving.
        worker = '''import json
q = json.load(sys.stdin)
print(json.dumps(dict(q, isolated=True, clean=True, status="passed")))
'''
        for args, active in self.git_fixture(worker):
            if args[1] != args[2]:
                (args[1] / "docs").mkdir()
                (args[1] / "docs/adopted-repo.md").write_text("- Code repo: ../team\n")
                commit(args[1])
            for root in dict.fromkeys(args[1:]):
                (root / "update").write_text(f"{args[2].name}:{root.name}")
                commit(root)
                result = local.run_checks(*args, "review", default_branch="main")
                self.assertEqual(result, dict(project_commit=git(args[1], "rev-parse", "HEAD"),
                                              code_commit=git(args[2], "rev-parse", "HEAD")))
                self.assertEqual(local.installation(*args), active)

    def test_local_worker_refuses_stale_results(self):
        mode = self.root / "mode"
        worker = f'''import json
from pathlib import Path
q = json.load(sys.stdin)
mode = Path({str(mode)!r}).read_text()
if mode == "stale":
    q["run_id"] = "old"
if mode == "dirty":
    (Path(q["project"]) / "changed").write_text("dirty")
if mode == "failed":
    sys.exit(1)
print(json.dumps(dict(q, isolated=True, clean=True, status="passed")))
'''
        for args, active in self.git_fixture(worker):
            if args[1] != args[2]:
                (args[1] / "docs").mkdir()
                (args[1] / "docs/adopted-repo.md").write_text("- Code repo: ../team\n")
                commit(args[1])
            for case in ("stale", "dirty", "failed"):
                mode.write_text(case)
                with self.assertRaises(ValueError):
                    local.run_checks(*args, "verify", default_branch="main")
                self.assertFalse(list(args[0].glob("session-*")))
            self.assertEqual(local.installation(*args), active)

    def test_runtime_lifecycle(self):
        # AC2: exercise supervisor cleanup without starting candidate commands.
        for failure in ("load", "setup", "suite", "none"):
            calls = []

            def fake(runtime, *argv, **kwargs):
                calls.append(argv)
                if argv[0] == "run" and failure in argv:
                    raise ValueError("runtime refusal")
                return b""

            with patch.object(worker, "docker", fake, create=True):
                with self.subTest(failure=failure):
                    runtime = {"image": "sha256:" + "a" * 64}
                    if failure == "none":
                        worker.run_container(runtime, self.project, ".", [["setup"], ["suite"]])
                    else:
                        with self.assertRaises(ValueError):
                            worker.run_container(runtime, self.project, ".", [["setup"], ["suite"]])
                    self.assertEqual(calls[-1][:2], ("volume", "rm"))
                    runs = [args for args in calls if args[0] == "run"]
                    self.assertEqual(len(runs), {"load": 1, "setup": 2}.get(failure, 3))
                    for call in runs:
                        self.assertIn("--network=none", call)
                        self.assertIn("--read-only", call)
                        self.assertNotIn(str(self.project), call)
                    self.assertTrue(any(call[:2] == ("rm", "-f") for call in calls))
        with self.assertRaises(ValueError):
            worker.select_runtime([])

    def test_backing_directory_identity(self):
        # AC2, AC4: a .git file can point to separate or shared metadata.
        marker = self.root / "metadata"
        worker = f'''import json, shutil
from pathlib import Path
request = json.load(sys.stdin)
marker = Path({str(marker)!r})
if marker.exists():
    target = Path(marker.read_text())
    backup = target.rename(target.with_name(target.name + "-prior"))
    shutil.copytree(backup, target)
    marker.unlink()
print(json.dumps(dict(request, isolated=True, status="passed")))
'''
        for args, controls in self.git_fixture(worker):
            origin = args[2]
            for layout in ("linked", "separate"):
                with self.subTest(repo=origin.name, layout=layout):
                    name = layout + "-" + origin.name
                    repo = self.root / name
                    if layout == "linked":
                        git(origin, "worktree", "add", "-qb", name, str(repo))
                        target = origin / ".git"
                    else:
                        target = self.root / ("metadata-" + name)
                        git(origin, "clone", "-q", "--separate-git-dir", str(target),
                            str(origin), str(repo))
                        git(repo, "switch", "-qc", name)
                        git(repo, "config", "user.name", "Test")
                        git(repo, "config", "user.email", "test@example.invalid")
                    pair = self.root / ("home-" + name), repo if origin == self.project else self.project, repo
                    local.register(*pair)
                    local.install(*pair, self.root / "distribution", controls.pin)
                    marker.write_text(str(target))
                    (repo / "app").write_text("update")
                    git(repo, "add", "app")
                    grant = dict(repository=str(repo), branch=name, argv=["commit", "-m", "checked"],
                                 heads=[git(root, "rev-parse", "HEAD") for root in pair[1:]],
                                 tree=git(repo, "write-tree"))
                    for retry in (False, True):
                        with local.git_session(*pair, default_branch="main", approval=grant) as (active, env):
                            run = subprocess.run([active.git_policy, "-C", repo, *grant["argv"]],
                                                 env=env, text=True, capture_output=True)
                        self.assertFalse(marker.exists(), run.stderr)
                        self.assertEqual(run.returncode == 0, retry, run.stderr)
                        self.assertEqual(git(repo, "rev-parse", "HEAD") == grant["heads"][1], not retry)

    def test_session_refuses_identity_drift(self):
        # AC2, AC4: even an identical clone is a different write destination.
        mode = self.root / "change"
        worker = f'''import json, subprocess, shutil
from pathlib import Path
request = json.load(sys.stdin)
repo = Path(request["repository"])
mode = Path({str(mode)!r}).read_text()
if mode == "directory":
    old = repo.rename(repo.with_name("original"))
    shutil.copytree(old, repo)
if mode == "email":
    subprocess.run(["git", "-C", repo, "config", "user.email", "other@example.invalid"], check=True)
print(json.dumps(dict(request, isolated=True, status="passed")))
'''
        for args, controls in self.git_fixture(worker):
            repo = args[2]
            (repo / "app").write_text("new")
            git(repo, "add", "app")
            for change in ("email", "directory", "fresh"):
                with self.subTest(layout=repo.name, change=change):
                    mode.write_text(change)
                    (repo / "app").write_text(change)
                    git(repo, "add", "app")
                    git(repo, "config", "user.email", "test@example.invalid")
                    grant = dict(repository=str(repo), branch="topic", argv=["commit", "-m", "checked"],
                                 heads=[git(root, "rev-parse", "HEAD") for root in args[1:]],
                                 tree=git(repo, "write-tree"))
                    with local.git_session(*args, default_branch="main", approval=grant) as (active, env):
                        run = subprocess.run([active.git_policy, "-C", repo, *grant["argv"]],
                                             env=env, text=True, capture_output=True)
                    observed = git(repo, "rev-parse", "HEAD")
                    if change == "directory":
                        repo.rename(repo.with_name("replacement-" + repo.name))
                        repo.with_name("original").rename(repo)
                    self.assertEqual(run.returncode == 0, change == "fresh", run.stderr)
                    if change == "fresh":
                        self.assertEqual(git(repo, "show", "-s", "--format=%ae/%ce", "HEAD"),
                                         "test@example.invalid/test@example.invalid")
                    else:
                        self.assertEqual(observed, grant["heads"][1])

    def test_session_directory_identity(self):
        self.session_merge(alias=True)

    def test_session_commit_identity(self):
        self.session_merge(alias=False)

    def session_merge(self, alias):
        # AC2, AC4: use one registration through discovery and merge.
        config = self.root / "global"
        hooks = self.root / "callbacks"
        hooks.mkdir()
        marker = self.root / "called"
        hook = hooks / "pre-commit"
        hook.write_text('#!/bin/sh\ntouch "' + str(marker) + '"\nexit 1\n')
        hook.chmod(0o700)
        for args, _ in self.git_fixture(
                'import json\nprint(json.dumps(dict(json.load(sys.stdin), isolated=True, status="passed")))'):
            with self.subTest(layout=args[2].name):
                repo = args[2]
                head = git(repo, "rev-parse", "HEAD")
                git(repo, "switch", "-qc", "base")
                (repo / "app").write_text("update")
                base = commit(repo)
                git(repo, "switch", "-q", "topic")
                if alias:
                    other = repo.with_name(repo.name.upper())
                    if not other.exists():
                        other.symlink_to(repo, target_is_directory=True)
                    args = (args[0], other if repo == self.project else self.project, other)
                else:
                    for key in ("user.name", "user.email"):
                        git(repo, "config", "--unset", key)
                grant = dict(repository=str(repo), branch="topic",
                             heads=[git(root, "rev-parse", "HEAD") for root in args[1:]],
                             tree=git(repo, "write-tree"),
                             argv=["merge", "--no-commit", "--no-ff", "--no-overwrite-ignore", base])
                for missing in ((False,) if alias else (True, False)):
                    config.write_text(f"[core]\n hooksPath = {hooks}\n" + (
                        "" if missing else "[user]\n name = Trusted\n email = trusted@example.invalid\n"))
                    with patch.dict(os.environ, GIT_CONFIG_GLOBAL=str(config)):
                        with local.git_session(*args, default_branch="main", approval=grant) as (active, env):
                            outside = subprocess.run([active.git_policy, "-C", self.root, "rev-parse", "HEAD"],
                                                     env=env, capture_output=True)
                            self.assertNotEqual(outside.returncode, 0)
                            run = subprocess.run(
                                [sys.executable, "-IS", active.launcher.parent / "merge_check.py",
                                 "merge", "--base-sha", base, "--expected-head", head,
                                 "--git-policy", active.git_policy, "--registered-roots", *args[1:]],
                                cwd=repo, env=env, capture_output=True, text=True)
                    self.assertFalse(marker.exists())
                    if missing:
                        self.assertNotEqual(run.returncode, 0)
                        self.assertEqual(git(repo, "rev-parse", "HEAD"), head)
                        with self.subTest(missing=True):
                            self.assertIn("user.email", run.stderr)
                    else:
                        self.assertEqual(run.returncode, 0, run.stderr)
                        expected = "Test" if alias else "Trusted"
                        self.assertEqual(git(repo, "show", "-s", "--format=%an/%cn", "HEAD"),
                                         expected + "/" + expected)

    def test_prepare_merge_before_live_write(self):
        # AC2, AC4: the second check must still see the original checkout.
        mode = self.root / "mode"
        worker = f'''import json, os
from pathlib import Path
request = json.load(sys.stdin)
mode = Path({str(mode)!r}).read_text()
repo = Path(request["repository"])
if request["argv"][0] == "merge":
    if mode == "edit":
        (repo / "CLAUDE.md").write_text("private edit")
    if mode == "upgrade":
        (Path(os.environ["ANCHOR_SESSION"]).parent / "current").write_text("[]")
elif (repo / ".git/MERGE_HEAD").exists() or (repo / "app").read_text() != "old":
    sys.exit(1)
print(json.dumps(dict(request, isolated=True, status="passed")))
'''
        for args, controls in self.git_fixture(worker):
            repo = args[2]
            head = git(repo, "rev-parse", "HEAD")
            git(repo, "switch", "-qc", "base")
            (repo / "app").write_text("upstream")
            base = commit(repo)
            git(repo, "switch", "-q", "topic")
            grant = dict(repository=str(repo), branch="topic",
                         heads=[git(root, "rev-parse", "HEAD") for root in args[1:]],
                         tree=git(repo, "write-tree"),
                         argv=["merge", "--no-commit", "--no-ff", "--no-overwrite-ignore", base])
            current = args[0] / "current"
            original = current.read_bytes()
            for scenario in ("edit", "upgrade", "clean"):
                with self.subTest(team=repo.name, scenario=scenario):
                    mode.write_text(scenario)
                    with local.git_session(*args, default_branch="main", approval=grant) as (active, env):
                        result = subprocess.run(
                            [sys.executable, "-IS", active.launcher.parent / "merge_check.py",
                             "merge", "--base-sha", base, "--expected-head", head,
                             "--git-policy", active.git_policy, "--registered-roots", *args[1:]],
                            cwd=repo, env=env, capture_output=True, text=True)
                    current.write_bytes(original)
                    self.assertFalse((repo / ".git/MERGE_HEAD").exists(), result.stderr)
                    self.assertEqual(result.returncode == 0, scenario == "clean", result.stderr)
                    if scenario == "clean":
                        self.assertEqual(git(repo, "show", "-s", "--format=%P", "HEAD"), head + " " + base)
                        self.assertEqual((repo / "app").read_text(), "upstream")
                    else:
                        self.assertNotIn("Nothing was merged", result.stderr)
                        self.assertEqual(git(repo, "rev-parse", "HEAD"), head)
                        self.assertEqual((repo / "app").read_text(), "old")
                        self.assertEqual(git(repo, "write-tree"), grant["tree"])
                    if scenario == "edit":
                        self.assertEqual((repo / "CLAUDE.md").read_text(), "private edit")
                        (repo / "CLAUDE.md").unlink()

    def test_owned_merge_rollback(self):
        # AC2, AC4: approval of the same base does not grant ownership.
        mode = self.root / "mode"
        worker = f'''import json, subprocess
from pathlib import Path
request = json.load(sys.stdin)
mode = Path({str(mode)!r}).read_text()
repo = Path(request["repository"])
def git(*args):
    subprocess.run(["git", "-C", repo, *args], check=True)
if request["argv"][0] == mode:
    if mode == "merge":
        git(*request["argv"])
    (repo / "other").write_text("preserve")
    git("add", "other")
if request["argv"][0] == "commit":
    sys.exit(1)
print(json.dumps(dict(request, isolated=True, status="passed")))
'''
        for args, controls in self.git_fixture(worker):
            repo = args[2]
            head = git(repo, "rev-parse", "HEAD")
            git(repo, "switch", "-qc", "base")
            (repo / "app").write_text("upstream")
            base = commit(repo)
            git(repo, "switch", "-q", "topic")
            grant = dict(repository=str(repo), branch="topic",
                         heads=[git(root, "rev-parse", "HEAD") for root in args[1:]],
                         tree=git(repo, "write-tree"),
                         argv=["merge", "--no-commit", "--no-ff", "--no-overwrite-ignore", base])
            for scenario in ("owned", "merge", "commit"):
                with self.subTest(team=repo.name, scenario=scenario):
                    mode.write_text(scenario)
                    with local.git_session(*args, default_branch="main", approval=grant) as (active, env):
                        result = subprocess.run(
                            [sys.executable, "-IS", active.launcher.parent / "merge_check.py",
                             "merge", "--base-sha", base, "--expected-head", head,
                             "--git-policy", active.git_policy, "--registered-roots", *args[1:]],
                            cwd=repo, env=env, capture_output=True, text=True)
                    self.assertNotEqual(result.returncode, 0)
                    self.assertEqual(git(repo, "rev-parse", "HEAD"), head)
                    if scenario == "owned":
                        self.assertIn("merge was aborted", result.stderr)
                        self.assertEqual(git(repo, "status", "--porcelain"), "")
                    else:
                        self.assertEqual((repo / ".git/MERGE_HEAD").exists(), scenario == "merge", result.stderr)
                        self.assertEqual(git(repo, "show", ":other"), "preserve")
                        if scenario == "merge":
                            git(repo, "merge", "--abort")

    def test_protected_branch_identity(self):
        self.check_commit_identity("tag")

    def test_commit_parent_stays_bound(self):
        self.check_commit_identity("merge")

    def check_commit_identity(self, change):
        # AC2, AC4: branch names and staged content alone do not identify a commit.
        marker = self.root / "during-check"
        worker = f'''import json
from pathlib import Path
request = json.load(sys.stdin)
marker = Path({str(marker)!r})
if marker.exists():
    (Path(request["repository"]) / ".git/MERGE_HEAD").write_bytes(marker.read_bytes())
print(json.dumps(dict(request, isolated=True, status="passed")))
'''
        for args, controls in self.git_fixture(worker):
            repo = args[2]
            parent = git(repo, "rev-parse", "HEAD")
            if change == "tag":
                git(repo, "branch", "-m", "main")
                git(repo, "tag", "main")
            else:
                side = git(repo, "commit-tree", "HEAD^{tree}", "-p", parent, "-m", "side")
                marker.write_text(side + "\n")
            (repo / "app").write_text("ready")
            git(repo, "add", "app")
            for retry in (False, True):
                command = ["commit", "-m", "approved"]
                grant = dict(repository=str(repo), argv=command,
                             branch=git(repo, "symbolic-ref", "--short", "HEAD"),
                             heads=[git(root, "rev-parse", "HEAD") for root in args[1:]],
                             tree=git(repo, "write-tree"))
                with local.git_session(*args, default_branch="main", approval=grant) as (active, env):
                    result = subprocess.run([active.git_policy, "-C", repo, *command],
                                            env=env, capture_output=True, text=True)
                self.assertEqual(result.returncode == 0, retry, result.stderr)
                if retry:
                    self.assertEqual(git(repo, "show", "-s", "--format=%P", "HEAD"), parent)
                else:
                    self.assertEqual(git(repo, "rev-parse", "HEAD"), parent)
                    if change == "tag":
                        git(repo, "branch", "-m", "topic")
                    else:
                        marker.unlink()
                        (repo / ".git/MERGE_HEAD").unlink()

    def test_local_policy_precedes_discovery(self):
        # AC2: no fallback to Git when the approved tool disappears.
        for args, controls in self.git_fixture("sys.exit(1)"):
            path = controls.git_policy
            backup = path.rename(path.with_suffix(".saved"))
            with self.assertRaises(ValueError):
                with local.git_session(*args, default_branch="main"):
                    self.fail("discovery enabled without policy")
            backup.rename(path)
            with local.git_session(*args, default_branch="main") as (active, env):
                for root in args[1:]:
                    observed = subprocess.check_output([active.git_policy, "-C", root, "rev-parse", "HEAD"],
                                                       env=env, text=True).strip()
                    self.assertEqual(observed, git(root, "rev-parse", "HEAD"))
                run = subprocess.run([active.git_policy, "-C", args[2], "commit", "-m", "no"],
                                     env=env, capture_output=True)
                self.assertNotEqual(run.returncode, 0)

    def test_local_hook_refusal_blocks_write(self):
        # AC2, AC4: simulate a trusted supervisor, including a simultaneous index edit.
        mode = self.root / "mode"
        worker = f'''import json, subprocess
from pathlib import Path
request = json.load(sys.stdin)
mode = Path({str(mode)!r}).read_text()
if mode == "refuse":
    sys.exit(1)
if mode == "move":
    repo = Path(request["repository"])
    (repo / "app").write_text("changed")
    subprocess.run(["git", "-C", repo, "add", "app"], check=True)
print(json.dumps(dict(request, isolated=True, status="passed")))
'''
        for args, controls in self.git_fixture(worker):
            repo = args[2]
            old = git(repo, "rev-parse", "HEAD")
            command = ["commit", "-m", "approved"]
            for scenario in ("refuse", "move", "protected", "ok"):
                mode.write_text(scenario)
                (repo / "app").write_text("new")
                git(repo, "add", "app")
                grant = dict(repository=str(repo), argv=command, branch="topic",
                             heads=[git(root, "rev-parse", "HEAD") for root in args[1:]],
                             tree=git(repo, "write-tree"))
                default = "topic" if scenario == "protected" else "main"
                with local.git_session(*args, default_branch=default, approval=grant) as (active, env):
                    run = subprocess.run([active.git_policy, "-C", repo, *command],
                                         capture_output=True, text=True, env=env)
                self.assertEqual(run.returncode == 0, scenario == "ok", run.stderr)
                self.assertEqual(git(repo, "rev-parse", "HEAD") == old, scenario != "ok")

    def test_incompatible_controls_preserve_activation(self):
        source, good = self.distribution()
        args = self.root / "controls", self.project, self.team
        local.register(*args)
        active = local.install(*args, source, good)
        for name in ("pr_candidate.py", "anchor_worker.py", "anchor_local.py", "check-starter.sh"):
            path = source / "scripts" / name
            original = path.read_text()
            legacy = original.replace("INDEPENDENT_EVIDENCE_PROTOCOL = 2", "INDEPENDENT_EVIDENCE_PROTOCOL = 1")
            legacy = legacy.replace("INDEPENDENT_EVIDENCE_PROTOCOL=2", "INDEPENDENT_EVIDENCE_PROTOCOL=1")
            path.write_text(legacy + "\n")
            old = commit(source)
            with self.subTest(control=name), self.assertRaisesRegex(ValueError, "incompatible"):
                local.install(*args, source, old)
            self.assertEqual(local.installation(*args), active)
            path.write_text(original)
            retry = commit(source)
            active = local.install(*args, source, retry)

    def test_old_receipts_require_fresh_checks(self):
        args, remote, review, publish, _ = next(self.mapped_publications())
        home, project, team, feature = args
        first = review()
        commit(project)
        store = local.LocalEvidence(home, project, team)
        saved = store.path(first["key"]).read_bytes()
        record = store.original(first["key"])
        record["verification"]["protocol"] = 1
        store.persist(first["key"], record, saved)
        with patch.object(local, "run_checks", side_effect=ValueError("fresh verification required")) as run:
            with self.assertRaisesRegex(ValueError, "fresh verification required"):
                publish()
            run.assert_called_once()
        self.assertFalse(git(remote, "branch", "--list"))
        store.path(first["key"]).write_bytes(saved)
        with patch.object(local, "run_checks", wraps=local.run_checks) as run:
            publish()
            run.assert_not_called()

    def test_incompatible_upgrade_keeps_the_previous_installation(self):
        source, good = self.distribution()
        worker = source / "scripts/anchor_worker.py"
        original = worker.read_text()
        worker.write_text(original.replace("anchor-evidence-v2", "ok"))
        incompatible = commit(source)
        worker.write_text(original)
        retry = commit(source)
        for team in (self.project, self.team):
            args = self.root / ("controls-" + team.name), self.project, team
            local.register(*args)
            prior = local.install(*args, source, good)
            with self.assertRaisesRegex(ValueError, "evidence"):
                local.install(*args, source, incompatible)
            self.assertEqual(local.installation(*args), prior)
            self.assertEqual(local.install(*args, source, retry).pin, retry)

    def test_unlaunchable_controls_keep_pin(self):
        # AC1, AC2: failure before activation leaves the old pair usable.
        source, pin = self.distribution()
        attempts = []
        for kind in ("git", "worker"):
            tool = source / f"scripts/anchor_{kind}.py"
            saved = tool.read_bytes()
            tool.write_bytes(saved.split(b"\n", 1)[1])
            attempts.append(commit(source))
            tool.write_bytes(saved)
        fixed = commit(source)
        for team in (self.project, self.team):
            args = self.root / ("install-" + team.name), self.project, team
            local.register(*args, mode="authenticated")
            prior = local.install(*args, source, pin)
            for broken in attempts:
                with self.subTest(team=team, broken=broken):
                    with self.assertRaises(ValueError):
                        local.install(*args, source, broken)
                    self.assertEqual(local.installation(*args), prior)
                    self.assertEqual(local.policy(*args), "authenticated")
            local.install(*args, source, fixed)
            self.assertEqual(local.installation(*args).pin, fixed)

    def test_install_uses_independent_pin(self):
        source, pin = self.distribution()
        verifier = source / "scripts/pr_candidate.py"
        expected = verifier.read_bytes()
        verifier.write_text("raise SystemExit('wrong revision')")
        incompatible = commit(source)
        for team in (self.project, self.team):
            args = self.root / ("private-" + team.name), self.project, team
            local.register(*args)
            local.install(*args, source, pin)
            active = local.installation(*args)
            self.assertEqual(active.pin, pin)
            self.assertEqual(active.launcher.read_bytes(), expected)
            self.assertEqual(git(active.source, "rev-parse", pin), pin)
            self.assertTrue(active.source.is_relative_to(args[0]))
            alias = team / "substitute"
            git(team, 'clone', '-q', str(source), str(alias))
            for bad, revision in ((alias, pin), (source, pin[:8]), (source, incompatible)):
                with self.assertRaises(ValueError):
                    local.install(*args, bad, revision)
                self.assertEqual(local.installation(*args), active)
            for path in (active.launcher, active.git_policy, active.worker):
                saved = path.read_bytes()
                path.write_text("changed")
                with self.assertRaises(ValueError):
                    local.installation(*args)
                path.write_bytes(saved)
                self.assertEqual(local.installation(*args), active)

    def test_interrupted_upgrade_preserves_restrictions(self):
        source, pin = self.distribution()
        (source / "docs/workflow.md").write_text("new version")
        updated = commit(source)
        for team in (self.project, self.team):
            args = self.root / ("private-" + team.name), self.project, team
            local.register(*args, mode="authenticated")
            local.install(*args, source, pin)
            before = local.installation(*args)
            with patch.object(local.os, "replace", side_effect=InterruptedError):
                with self.assertRaises(InterruptedError):
                    local.install(*args, source, updated)
            self.assertEqual(local.installation(*args), before)
            local.install(*args, source, updated)
            self.assertEqual(local.installation(*args).pin, updated)
            self.assertEqual(local.policy(*args), "authenticated")

    def test_registration_rejects_directory_aliases(self):
        for root in (self.project, self.team):
            alias = self.root / root.name.upper()
            if not alias.exists():
                alias.symlink_to(root, target_is_directory=True)
            self.assertTrue(alias.samefile(root))
            with self.subTest(root=root):
                with self.assertRaises(ValueError):
                    local.register(alias / "private", self.project, root)
                self.assertFalse((root / "private").exists())
        nested = self.project / "nested"
        nested.mkdir()
        with self.assertRaises(ValueError):
            local.register(self.home, self.project, self.root / "PROJECT/nested")
        local.register(self.home, self.project, self.team)
        self.assertEqual(local.policy(self.home, self.project, self.team), "local")

    def test_new_registration_defaults_to_local(self):
        for team in (self.project, self.team):
            home = self.root / ("host-" + team.name)
            with self.assertRaises(ValueError):
                local.policy(home, self.project, team)
            local.register(home, self.project, team)
            self.assertEqual(local.policy(home, self.project, team), "local")
            self.assertEqual(home.stat().st_mode & 0o077, 0)
        with self.assertRaises(ValueError):
            local.register(self.project / "host", self.project, self.team)

    def test_required_authentication_survives_candidate_edits(self):
        args = self.home, self.project, self.team
        local.register(*args, mode="authenticated")
        (self.project / "policy.json").write_text('{"mode":"local"}')
        with self.assertRaises(ValueError):
            local.register(*args)
        with self.assertRaises(ValueError):
            local.policy(self.home, self.team, self.project)
        record = self.home / "policy.json"
        original = record.read_bytes()
        record.unlink()
        with self.assertRaises(ValueError):
            local.policy(*args)
        record.write_text("{}")
        with self.assertRaises(ValueError):
            local.policy(*args)
        record.write_bytes(original)
        self.assertEqual(local.policy(*args), "authenticated")

    def test_trusted_git_protects_the_default_branch_in_every_letter_case(self):
        # AC5, AC6, AC7: a variant of a protected name can share its ref on some file systems.
        for repo in (self.project, self.team):
            repo.rmdir()
            init(repo)
            (repo / "app").write_text("old")
            commit(repo)
            git(repo, "remote", "add", "origin", "https://example.invalid/demo.git")
        env = dict(PATH=os.environ["PATH"], GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull)

        def inputs(roots, repo, branch, default, argv, private_review=False):
            git(repo, "branch", "-M", branch)
            if argv[0] == "push":
                argv = [*argv, git(repo, "rev-parse", "HEAD") + ":refs/heads/" + branch]
            with patch.object(anchor_git, "ENV", env, create=True):
                return anchor_git.live_inputs(repo, roots, dict(default=default), argv,
                                              private_review=private_review)

        commands = ["commit", "-m", "Try"], ["merge", "--no-ff", "other"], ["push", "origin"]
        for roots in ([self.project, self.team], [self.project, self.project]):
            repo = roots[1]
            for branch, default in (("Main", "main"), ("MASTER", "main"), ("Trunk", "trunk")):
                for argv in commands:
                    with self.subTest(layout=repo.name, branch=branch, operation=argv[0]):
                        with self.assertRaisesRegex(ValueError, "protected default branch"):
                            inputs(roots, repo, branch, default, argv)
            for branch in ("feat/Main-menu", "maintenance"):
                with self.subTest(layout=repo.name, branch=branch):
                    self.assertEqual(inputs(roots, repo, branch, "main", commands[0])["branch"], branch)
        pair = [self.project, self.team]
        with self.subTest(private_review="Main"):
            with self.assertRaisesRegex(ValueError, "protected default branch"):
                inputs(pair, self.project, "Main", "main", commands[0], private_review=True)
        with self.subTest(private_review="main"):
            self.assertEqual(inputs(pair, self.project, "main", "main", commands[0],
                                    private_review=True)["branch"], "main")

    def test_publication_refuses_the_default_branch_in_every_letter_case(self):
        # AC5, AC6, AC7: stop before the approval request and before any push.
        for args, path, remote in self.publications():
            def publish(branch, default, reason):
                git(args[2], "branch", "-M", branch)
                with self.subTest(layout=args[2].name, branch=branch):
                    with self.assertRaisesRegex(ValueError, reason):
                        local.publish_local(*args, default_branch=default, title="Checks", body="Tested",
                                            approve=lambda scope: False, lookup=lambda route: None,
                                            submit=lambda *a: self.fail("unexpected PR"))
                    self.assertFalse(git(remote, "branch", "--list"))
            for branch, default in (("Main", "main"), ("MASTER", "main"), ("Trunk", "trunk")):
                publish(branch, default, "require a non-default feature branch")
            publish("feat/Main-menu", "main", "approval|declined")

    def test_merge_grant_refuses_the_default_branch_in_another_letter_case(self):
        # AC5, AC6, AC7: ask for no merge grant on a variant of a protected name.
        for args, command, head, base, marker in self.merge_projects():
            repo = args[2]
            if args[1] != repo:
                continue
            # The remote default trunk has no local branch. A variant of a local
            # name cannot exist beside it on a file system that ignores letter case.
            shims = self.root / "trunk"
            shims.mkdir()
            shim = shims / "git"
            shim.write_text('#!/bin/sh\ncase " $* " in\n'
                            '  *" ls-remote --exit-code --refs origin refs/heads/trunk "*) rev=$("' + shutil.which("git") +
                            '" -C "$2" rev-parse refs/heads/main) || exit 1; echo "$rev refs/heads/trunk"; exit 0;;\n'
                            '  *" fetch --quiet --no-tags --no-write-fetch-head origin refs/heads/trunk "*|*" fetch --quiet origin trunk "*) exec "' + shutil.which("git") +
                            '" -C "$2" fetch -q . main;;\nesac\nexec "' + str(self.root / "git") + '" "$@"\n')
            shim.chmod(0o755)
            path = os.pathsep.join((str(shims), str(self.root), os.environ["PATH"]))
            def status(branch, default, reason):
                git(repo, "branch", "-M", branch)
                with self.subTest(branch=branch, default=default), patch.dict(os.environ, PATH=path), \
                        patch.object(local, "exchange", return_value=False) as ask:
                    with self.assertRaisesRegex(ValueError, reason):
                        local.merge_status(args, default, "specs/001-demo")
                    self.assertEqual(ask.call_count, reason == "merge declined")
                    if ask.call_count:
                        self.assertEqual(ask.call_args.kwargs["branch"], branch)
                self.assertEqual(git(repo, "rev-parse", "HEAD"), head)
            status("MASTER", "main", "require a non-default feature branch")
            status("Trunk", "trunk", "require a non-default feature branch")
            status("feat/Main-menu", "main", "merge declined")
            status("feat/Main-menu", "trunk", "merge declined")

    def test_commit_hook_blocks_main_in_every_letter_case(self):
        # AC5: the shipped hook runs in every project from the template.
        repo = self.root / "hooked"
        init(repo)
        (repo / "app").write_text("old")
        commit(repo)
        git(repo, "config", "core.hooksPath", str(Path(__file__).resolve().parents[1] / ".githooks"))
        for branch, blocked in (("Main", True), ("MAIN", True), ("main", True),
                                ("Maintenance", False), ("feat/Main-menu", False)):
            with self.subTest(branch=branch):
                git(repo, "branch", "-M", branch)
                before = git(repo, "rev-parse", "HEAD")
                run = subprocess.run(["git", "-C", repo, "-c", "commit.gpgsign=false", "commit",
                                      "--allow-empty", "-m", "Try"], capture_output=True, text=True)
                self.assertEqual(run.returncode != 0, blocked, run.stderr)
                self.assertEqual("Blocked: never commit to main" in run.stderr, blocked)
                self.assertEqual(git(repo, "rev-parse", "HEAD") == before, blocked)

    def test_commit_hook_blocks_main_when_a_tag_has_the_same_name(self):
        # AC5: Git shortens a branch name against other refs. The full ref has one form.
        repo = self.root / "hooked"
        init(repo)
        (repo / "app").write_text("old")
        commit(repo)
        git(repo, "config", "core.hooksPath", str(Path(__file__).resolve().parents[1] / ".githooks"))

        def attempt(case, blocked):
            with self.subTest(case=case):
                before = git(repo, "rev-parse", "HEAD")
                run = subprocess.run(["git", "-C", repo, "-c", "commit.gpgsign=false", "commit",
                                      "--allow-empty", "-m", "Try"], capture_output=True, text=True)
                self.assertEqual(run.returncode != 0, blocked, run.stderr)
                self.assertEqual("Blocked: never commit to main" in run.stderr, blocked)
                self.assertEqual(git(repo, "rev-parse", "HEAD") == before, blocked)

        for branch, tag, blocked in (("main", "main", True), ("Main", "Main", True),
                                     ("feat/work", "main", False), ("Maintenance", "Maintenance", False)):
            git(repo, "branch", "-M", branch)
            git(repo, "tag", tag)
            self.assertEqual(git(repo, "symbolic-ref", "--short", "HEAD") != branch, branch == tag)
            attempt(branch + " with tag " + tag, blocked)
            git(repo, "tag", "-d", tag)
        git(repo, "branch", "-M", "main")
        git(repo, "tag", "main")
        git(repo, "checkout", "-q", "--detach")
        attempt("detached HEAD", False)


if __name__ == "__main__":
    unittest.main()
