"""Regression coverage for Dependabot root directory validation."""

import unittest

from check_action_pins import update_path_enabled


def weekly_updates(**paths):
    entry = {"package-ecosystem": "github-actions", "schedule": {"interval": "weekly"}, **paths}
    return {"updates": [entry]}


class DependabotDirectoriesTests(unittest.TestCase):
    def test_regression_cab_3211_rejects_scalar_directories(self):
        for value in ("/other", "/"):
            with self.subTest(directories=value):
                self.assertFalse(update_path_enabled(weekly_updates(directories=value)))

    def test_regression_cab_3211_requires_root_in_directories_list(self):
        self.assertFalse(update_path_enabled(weekly_updates(directories=["/other"])))
        self.assertTrue(update_path_enabled(weekly_updates(directories=["/"])))

    def test_regression_cab_3211_accepts_singular_root_directory(self):
        self.assertTrue(update_path_enabled(weekly_updates(directory="/")))


if __name__ == "__main__":
    unittest.main()
