"""Exercise the local controller with disposable project and companion roots."""
import tempfile
import unittest
from pathlib import Path

import anchor_local as local


class LocalTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.project = self.root / "project"
        self.team = self.root / "team"
        self.home = self.root / "private"
        self.project.mkdir()
        self.team.mkdir()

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


if __name__ == "__main__":
    unittest.main()
