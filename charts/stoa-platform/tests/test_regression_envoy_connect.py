# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0
"""CAB-3309 regression coverage for Envoy and Connect deployment contracts."""

import unittest

import yaml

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
            env = named(connect["env"])
            self.assertEqual(env["POD_NAME"]["valueFrom"], {"fieldRef": {"fieldPath": "metadata.name"}})
            self.assertLess(list(env).index("POD_NAME"), list(env).index("STOA_INSTANCE_NAME"))
            hostname = env["STOA_INSTANCE_NAME"]["value"]
            for ordinal in range(2):
                pod = f"{NAME}-{ordinal}"
                self.assertEqual(hostname.replace("$(POD_NAME)", pod),
                                 f"{pod}.{spec['serviceName']}.stoa-system.svc.cluster.local")

    def test_registration_is_scoped_to_namespace(self):
        objects = render("--namespace", "green")
        spec = objects["StatefulSet", NAME]["spec"]
        connect = named(spec["template"]["spec"]["containers"])["stoa-connect"]
        env = named(connect["env"])
        self.assertEqual(env["STOA_INSTANCE_NAME"]["value"], f"$(POD_NAME).{NAME}-headless.green.svc.cluster.local")
        self.assertEqual(env["STOA_ENVIRONMENT"]["value"], "dev")

    def test_long_release_names_do_not_collapse_to_one_deployment(self):
        hosts = set()
        for suffix in ("blue", "green"):
            result = template(*VALUES, release="stoa-platform-" + "a" * 30 + "-" + suffix)
            self.assertEqual(result.returncode, 0, result.stderr)
            sts, = [obj for obj in yaml.safe_load_all(result.stdout) if obj and obj["kind"] == "StatefulSet"]
            self.assertLessEqual(len(sts["spec"]["serviceName"]), 63)
            connect = named(sts["spec"]["template"]["spec"]["containers"])["stoa-connect"]
            hosts.add(named(connect["env"])["STOA_INSTANCE_NAME"]["value"])
        self.assertEqual(len(hosts), 2)

    def test_no_cleartext_or_unverified_auth_and_no_health_fallback(self):
        for setting in ("envoy.authTLS.enabled=false", "envoy.authTLS=null", "envoy.authTLS.serverName=",
                        "envoy.authTLS.serverName=*.test", "envoy.authTLS.serverName=host:9001",
                        "envoy.authTLS.caSecretName=", "envoy.authTLS.caKey=",
                        "connect.probes.readinessPath=/health", "connect.probes.livenessPath=/readyz"):
            with self.subTest(setting=setting):
                result = template(*VALUES, "--set", "envoyConnect." + setting)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("envoyConnect.", result.stderr)

    def test_metrics_policy_cannot_be_bypassed_by_disabling_services(self):
        objects = render("--set", "envoyConnect.metricsService.enabled=false,envoyConnect.serviceMonitor.enabled=false")
        self.assertNotIn(("Service", NAME + "-metrics"), objects)
        self.assertEqual(objects["NetworkPolicy", NAME]["spec"]["ingress"],
                         [{"ports": [{"port": 8080, "protocol": "TCP"}]}])
        for setting in ("monitoringNamespace=", "prometheusPodLabels=null"):
            result = template(*VALUES, "--set", "networkPolicy." + setting)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn(setting.split("=")[0], result.stderr)


if __name__ == "__main__":
    unittest.main()
