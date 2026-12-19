# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0
"""Offline checks for the tenant claim tools."""

import io
import json
import os
import unittest
from unittest.mock import patch

import tenant_claim_behaviour as behaviour
import tenant_claim_preapply as preapply


class InspectionTests(unittest.TestCase):
    def setUp(self):
        self.attribute = {
            "name": "tenant_id",
            "multivalued": False,
            "permissions": {"view": ["admin"], "edit": ["admin"]},
        }
        self.profile = {"attributes": [self.attribute]}
        self.routes = {"users/profile": self.profile, "groups/count?top=false": {"count": 5}}
        # Simulate a server that caps every page at one result, even for children.
        for parent, children in [
            ("", "ab"),
            ("a", "cd"),
            ("d", "e"),
            ("b", ""),
            ("c", ""),
            ("e", ""),
        ]:
            path = "groups"
            if parent:
                path += "/" + parent
                self.routes[path] = {"id": parent, "attributes": {}, "subGroupCount": len(children)}
                path += "/children"
            for index, name in enumerate(children):
                self.routes[f"{path}?first={index}&max=100"] = [{"id": name, "subGroups": []}]
            self.routes[f"{path}?first={len(children)}&max=100"] = []

    def inspect(self):
        return preapply.inspect_realm(self.routes.__getitem__, 5)

    def test_reads_all_pages_and_details(self):
        remaining = self.routes.copy()
        preapply.inspect_realm(remaining.pop, 5)
        self.assertFalse(remaining)
        for policy in ("ADMIN_VIEW", "ADMIN_EDIT"):
            self.profile["unmanagedAttributePolicy"] = policy
            self.inspect()

    def test_empty_assignment_at_any_depth_blocks_apply(self):
        for group in "abcde":
            with (
                self.subTest(group=group),
                patch.dict(self.routes["groups/" + group]["attributes"], tenant_id=[]),
                self.assertRaises(preapply.GroupAssignment),
            ):
                self.inspect()

    def test_partial_or_malformed_inventory_blocks_apply(self):
        for path, value in [
            ("groups/count?top=false", {"count": 4}),
            ("groups?first=1&max=100", []),
            ("groups/a/children?first=1&max=100", []),
            ("groups/a/children?first=1&max=100", [{"id": "a"}]),
            ("groups?first=1&max=100", [{"id": "a"}]),
            ("groups?first=0&max=100", [{"id": ".."}]),
            ("groups?first=0&max=100", {}),
            ("groups/e", {"id": "e", "subGroupCount": 0}),
            ("groups/e", {"id": "e", "attributes": {}}),
            ("groups/e", dict(self.routes["groups/e"], id="a")),
        ]:
            with (
                self.subTest(path=path),
                patch.dict(self.routes, {path: value}),
                self.assertRaises(ValueError),
            ):
                self.inspect()
        with self.assertRaises(ValueError):
            preapply.inspect_realm(self.routes.__getitem__, 6)

    def test_profile_requires_one_admin_only_scalar(self):
        attr = self.attribute
        for attrs in ([], [attr, attr], [dict(attr, multivalued=0)], [{}]):
            with patch.dict(self.profile, attributes=attrs), self.assertRaises(ValueError):
                self.inspect()
        for role in ("view", "edit"):
            with (
                patch.dict(attr["permissions"], {role: ["admin", "user"]}),
                self.assertRaises(ValueError),
            ):
                self.inspect()
        for policy in ("ENABLED", "unknown", False):
            with (
                patch.dict(self.profile, unmanagedAttributePolicy=policy),
                self.assertRaises(ValueError),
            ):
                self.inspect()

    @patch("tenant_claim_preapply.HTTPSConnection")
    def test_cli_only_sends_get_and_stops_on_redirect_or_error(self, connect):
        conn = connect.return_value
        response = conn.getresponse.return_value
        response.read.side_effect = lambda: json.dumps(
            self.routes[conn.request.call_args.args[1].removeprefix("/admin/realms/check/")]
        ).encode()
        for status in (200, 302, 403, 500):
            conn.reset_mock()
            response.status = status
            with (
                patch("sys.stdin", io.StringIO("synthetic")),
                patch("sys.stdout", new_callable=io.StringIO) as out,
                patch("sys.stderr", new_callable=io.StringIO) as err,
            ):
                result = preapply.main(["https://example.test", "check", "--expected-groups", "5"])
            self.assertEqual(result, int(status != 200))
            self.assertNotIn("synthetic", out.getvalue() + err.getvalue())
            self.assertTrue(all(call.args[0] == "GET" for call in conn.request.call_args_list))
            if status != 200:
                self.assertEqual(conn.request.call_count, 1)

    @patch("tenant_claim_preapply.HTTPSConnection")
    def test_transport_failure_and_malformed_json_are_redacted(self, connect):
        response = connect.return_value.getresponse.return_value
        response.status = 200
        response.read.side_effect = [OSError("private"), b"private"]
        for _ in range(2):
            with (
                patch("sys.stdin", io.StringIO("synthetic")),
                patch("sys.stderr", new_callable=io.StringIO) as err,
            ):
                self.assertEqual(
                    preapply.main(["https://example.test", "check", "--expected-groups", "5"]), 1
                )
            self.assertNotIn("private", err.getvalue())


@patch.dict(os.environ, DOCKER_HOST="")
class BehaviourTests(unittest.TestCase):
    def test_each_output_must_match_including_absence(self):
        for expected, wrong in [(None, None), ("direct-value", ["direct-value"])]:
            for index in range(3):
                outputs = [{} if expected is None else {"tenant_id": expected} for _ in range(3)]
                outputs[index]["tenant_id"] = wrong
                with self.assertRaises(RuntimeError):
                    behaviour.check_claims(outputs, expected)

    @patch("tenant_claim_behaviour.docker")
    def test_remote_context_never_starts_a_container(self, docker):
        docker.side_effect = ["remote", '[{"Endpoints":{"docker":{"Host":"ssh://example.test"}}}]']
        with self.assertRaises(RuntimeError):
            behaviour.main()
        self.assertEqual(docker.call_count, 2)

    @patch("tenant_claim_behaviour.docker")
    def test_unexpected_binding_cleans_up_without_sending_requests(self, docker):
        docker.side_effect = [
            "local",
            '[{"Endpoints":{"docker":{"Host":"unix:///docker.sock"}}}]',
            "fixture-id",
            '{"8080/tcp":[{"HostIp":"0.0.0.0","HostPort":"8080"}]}',
            "fixture-id",
        ]
        with patch("tenant_claim_behaviour.request") as request, self.assertRaises(RuntimeError):
            behaviour.main()
        request.assert_not_called()
        docker.assert_called_with("rm", "--force", "fixture-id", context="local")


if __name__ == "__main__":
    unittest.main()
