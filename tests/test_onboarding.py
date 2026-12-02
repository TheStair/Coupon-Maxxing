import tempfile
import unittest
from pathlib import Path
from unittest import mock

from coupon_maxxing import cli, config


class OnboardingTests(unittest.TestCase):
    def test_fresh_install_starts_at_kroger_app(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.object(config, "DATA", Path(d)), \
                mock.patch.object(config, "ROOT", Path(d)):
            st = cli.onboarding_state({}, {}, {}, {})
        self.assertFalse(st["complete"])
        self.assertEqual(st["next"], "kroger_app")

    def test_questionnaire_is_last_required_step(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.object(config, "DATA", Path(d)), \
                mock.patch.object(config, "ROOT", Path(d)):
            (Path(d) / "bookmarklets").mkdir()
            (Path(d) / "bookmarklets" / "clip-and-export.bookmarklet.txt").write_text("x")
            env = {"KROGER_CLIENT_ID": "a", "KROGER_CLIENT_SECRET": "b"}
            st = cli.onboarding_state(env, {"location_id": "1"}, {"user": {}}, {"imported_at": "now"})
            self.assertEqual(st["next"], "household")
            (Path(d) / "household.json").write_text('{"onboarded_at": "2026-12-01"}')
            self.assertTrue(cli.onboarding_state(env, {"location_id": "1"}, {"user": {}},
                                                 {"imported_at": "now"})["complete"])


if __name__ == "__main__":
    unittest.main()
