# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0
"""Exercise demo account password delivery through the CLI."""

from copy import deepcopy

import test_demo_users as base


class DemoUsersShowOnceRegressionTest(base.DemoUsersTest):
    def test_regression_show_once_displays_each_new_password_only_on_terminal(self):
        result, terminal = self.run_interactively("--show-once")

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stderr, "")
        self.assertCountEqual(
            result.stdout.splitlines(),
            [f"{username}: created with role {role}" for username, role in base.EXPECTED.items()],
        )
        self.assertEqual(len(self.state.users), len(base.EXPECTED))
        self.assertEqual(len(terminal), len(base.EXPECTED))
        for username, role in base.EXPECTED.items():
            user = self.user_by_name(username)
            self.assertEqual(user["attributes"], {"tenant_id": ["demo-tenant"]})
            self.assertEqual(self.state.roles[user["id"]], [role])
            password = self.state.passwords[user["id"]]
            self.assertTrue(base.policy_compliant(password, username), "password policy violation")
            self.assertEqual(terminal.count(f"{username}\t{password}"), 1, username)
        self.assertFalse(self.password_file.exists())

    def test_regression_show_once_rerun_leaves_accounts_unchanged(self):
        first, _ = self.run_interactively("--show-once")
        self.assertEqual(first.returncode, 0, first.stderr)
        self.assertEqual(len(self.state.users), len(base.EXPECTED))
        users, roles, passwords = deepcopy(
            (self.state.users, self.state.roles, self.state.passwords)
        )
        self.state.calls.clear()

        result, terminal = self.run_interactively("--show-once")

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(terminal, "rerun displayed terminal output")
        self.assertEqual(self.mutating_calls(), [])
        self.assertEqual(self.state.users, users)
        self.assertEqual(self.state.roles, roles)
        self.assertTrue(self.state.passwords == passwords, "rerun changed passwords")
        self.assertFalse(self.password_file.exists())

    def test_regression_show_once_without_terminal_leaves_keycloak_untouched(self):
        result = self.run_script("--show-once")

        self.assertNotEqual(result.returncode, 0)
        self.assertIn("--show-once requires a controlling terminal", result.stderr)
        self.assertEqual(result.stdout, "")
        self.assertEqual(self.mutating_calls(), [])
        self.assertEqual(self.state.users, {})
        self.assertFalse(self.password_file.exists())

    def test_regression_default_mode_saves_passwords_without_displaying_them(self):
        result, terminal = self.run_interactively()

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(terminal, "default mode displayed terminal output")
        self.saved_passwords(result, *base.EXPECTED)


def load_tests(loader, _tests, _pattern):
    # The base module runs its own tests. Inherit only its fixture for this suite.
    case = DemoUsersShowOnceRegressionTest
    return loader.suiteClass(
        case(name) for name in loader.getTestCaseNames(case) if name in vars(case)
    )
