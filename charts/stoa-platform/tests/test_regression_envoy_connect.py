# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0
"""CAB-3309 regression coverage for the three rejected deployment designs."""

import unittest

if __package__:
    from .test_envoy_connect import NAME, VALUES, bootstrap, named, render, socket, template
else:  # unittest discover from this directory
    from test_envoy_connect import NAME, VALUES, bootstrap, named, render, socket, template


class EnvoyRegressions(unittest.TestCase):
    def test_regression_v1_service_reaches_loopback_lds_via_tcp(self):
        objects = render("--set", "envoyConnect.envoy.ingressPort=9080,envoyConnect.envoy.listenerPort=10001")
        service, = objects["Service", NAME]["spec"]["ports"]
        self.assertEqual(service["targetPort"], 9080)
        static = bootstrap(objects)["static_resources"]
        relay = named(static["listeners"])["ingress_relay"]
        self.assertEqual(relay["address"]["socket_address"], {"address": "0.0.0.0", "port_value": 9080})
        proxy, = relay["filter_chains"][0]["filters"]
        self.assertEqual(proxy["name"], "envoy.filters.network.tcp_proxy")
        cluster = named(static["clusters"])[proxy["typed_config"]["cluster"]]
        self.assertEqual(socket(cluster), {"address": "127.0.0.1", "port_value": 10001})
        pod = objects["StatefulSet", NAME]["spec"]["template"]["spec"]
        env = named(named(pod["containers"])["stoa-connect"]["env"])
        self.assertEqual(env["STOA_ENVOY_LISTENER_PORT"]["value"], "10001")

    def test_regression_v2_no_anonymous_registration_or_public_ads(self):
        for setting in ("controlPlaneUrl= ", "controlPlaneSecret.name= ", "controlPlaneSecret.key= ",
                        "adsListenAddr=[::]:18000", "adsListenAddr=localhost:18000"):
            with self.subTest(setting=setting):
                result = template(*VALUES, "--set-string", "envoyConnect.connect." + setting)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(setting.split("=")[0], result.stderr)

    def test_regression_v3_stable_registration_per_ordinal(self):
        for args in ((), ("--is-upgrade",)):
            objects = render(*args)
            self.assertNotIn(("Deployment", NAME), objects)
            spec = objects["StatefulSet", NAME]["spec"]
            self.assertEqual((spec["replicas"], spec["podManagementPolicy"]), (2, "Parallel"))
            self.assertEqual(spec["serviceName"], NAME + "-headless")
            connect = named(spec["template"]["spec"]["containers"])["stoa-connect"]
            instance = named(connect["env"])["STOA_INSTANCE_NAME"]
            self.assertEqual(instance["valueFrom"], {"fieldRef": {"fieldPath": "metadata.name"}})


if __name__ == "__main__":
    unittest.main()
