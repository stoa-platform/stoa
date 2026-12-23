# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0
"""CAB-3309 render contracts for the opt-in Envoy and Connect pair."""

import shutil
import subprocess
import unittest
from pathlib import Path

import yaml

CHART = Path(__file__).resolve().parents[1]
FIXTURE = CHART / "tests/values-envoy.yaml"
VALUES = ("-f", str(FIXTURE))
NAME = "stoa-platform-envoy-connect"
CP_URL = "https://stoa-control-plane-api.stoa-system.svc.cluster.local:443"


def template(*args, release="stoa-platform"):
    return subprocess.run(
        ["helm", "template", release, str(CHART), "--namespace", "stoa-system", *args],
        capture_output=True, text=True,
    )


def render(*args):
    result = template(*VALUES, *args)
    if result.returncode:
        raise AssertionError(result.stderr)
    return {(d["kind"], d["metadata"]["name"]): d for d in yaml.safe_load_all(result.stdout)
            if d and d["metadata"]["name"].startswith(NAME)}


def bootstrap(objects):
    config, = [d for (kind, _), d in objects.items() if kind == "ConfigMap"]
    return yaml.safe_load(config["data"]["envoy.yaml"])


def named(items):
    return {item["name"]: item for item in items}


def socket(cluster):
    endpoints, = cluster["load_assignment"]["endpoints"]
    host, = endpoints["lb_endpoints"]
    return host["endpoint"]["address"]["socket_address"]


class EnvoyConnectTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.objects = render()
        cls.spec = cls.objects["StatefulSet", NAME]["spec"]
        cls.pod = cls.spec["template"]["spec"]
        cls.containers = named(cls.pod["containers"])
        cls.env = named(cls.containers["stoa-connect"]["env"])
        cls.config = bootstrap(cls.objects)
        cls.clusters = named(cls.config["static_resources"]["clusters"])
        cls.listeners = named(cls.config["static_resources"]["listeners"])

    def test_strict_opt_in(self):
        default = template()
        self.assertEqual(default.returncode, 0, default.stderr)
        self.assertFalse("envoy-connect" in default.stdout)
        self.assertFalse("templates/envoy-" in default.stdout)
        self.assertEqual(render("--set", "envoyConnect.enabled=false"), {})
        result = template(*VALUES, "--set-string", "envoyConnect.enabled=false")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("envoyConnect.enabled", result.stderr)

    def test_lint(self):
        for args in ((), VALUES):
            subprocess.run(["helm", "lint", str(CHART), *args], check=True, stdout=subprocess.PIPE)

    def test_ha(self):
        self.assertEqual(self.spec["replicas"], 2)
        self.assertEqual(self.spec["podManagementPolicy"], "Parallel")
        self.assertEqual(self.env["POD_NAME"]["valueFrom"]["fieldRef"]["fieldPath"], "metadata.name")
        selector = self.spec["selector"]["matchLabels"]
        self.assertLessEqual(selector.items(), self.spec["template"]["metadata"]["labels"].items())
        pdb = self.objects["PodDisruptionBudget", NAME]["spec"]
        self.assertEqual(pdb["minAvailable"], 1)
        self.assertEqual(pdb["selector"]["matchLabels"], selector)
        term, = self.pod["affinity"]["podAntiAffinity"]["preferredDuringSchedulingIgnoredDuringExecution"]
        self.assertEqual(term["podAffinityTerm"]["topologyKey"], "kubernetes.io/hostname")
        self.assertEqual(term["podAffinityTerm"]["labelSelector"]["matchLabels"], selector)
        for (kind, _), obj in self.objects.items():
            if kind == "Service":
                self.assertEqual(obj["spec"]["selector"], selector)
        self.assertEqual(self.objects["Service", self.spec["serviceName"]]["spec"]["clusterIP"], "None")

    def test_connect_registration(self):
        secret = self.env["STOA_GATEWAY_API_KEY"]
        self.assertNotIn("value", secret)
        self.assertEqual(secret["valueFrom"], {"secretKeyRef": {
            "name": "connect-registration", "key": "gateway-api-key", "optional": False,
        }})
        self.assertEqual(self.env["STOA_CONTROL_PLANE_URL"]["value"], CP_URL)
        self.assertEqual(self.env["STOA_GATEWAY_TYPE"]["value"], "envoy")
        self.assertEqual(self.env["STOA_CONNECT_PORT"]["value"], "8090")
        self.assertEqual(self.env["STOA_ENVOY_AUTH_ADDRESS"]["value"],
                         "authorization.stoa-system.svc.cluster.local:9001")
        self.assertEqual(self.env["STOA_TARGET_GATEWAY_URL"]["value"], f"http://{NAME}.stoa-system:80")
        self.assertNotIn("Secret", {kind for kind, _ in self.objects})

    def test_ext_authz_identity_and_shared_trust(self):
        self.assertEqual(self.env["STOA_ENVOY_AUTH_TLS"]["value"], "true")
        self.assertEqual(self.env["STOA_ENVOY_AUTH_SNI"]["value"], "auth.example.test")
        self.assertNotIn("STOA_ENVOY_AUTH_ADDR", self.env)
        self.assertNotIn("authorization", self.clusters)  # Owned by CDS.
        ca = named(self.pod["volumes"])["auth-ca"]["secret"]
        self.assertEqual(ca["secretName"], "authorization-roots")
        self.assertEqual(ca["items"], [{"key": "bundle.pem", "path": "ca.crt"}])
        for container in self.containers.values():
            mount = named(container["volumeMounts"])["auth-ca"]
            self.assertTrue(mount["readOnly"])
            self.assertEqual(mount["mountPath"] + "/ca.crt", self.env["STOA_ENVOY_AUTH_CA_FILE"]["value"])

    def test_rejects_http_control_plane_url(self):
        result = template(*VALUES, "--set-string", "envoyConnect.connect.controlPlaneUrl=http://control-plane:80")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("https://", result.stderr)

    def test_ingress_relay(self):
        relay = self.listeners["ingress_relay"]
        self.assertEqual(relay["address"]["socket_address"], {"address": "0.0.0.0", "port_value": 8080})
        proxy, = relay["filter_chains"][0]["filters"]
        self.assertEqual(proxy["name"], "envoy.filters.network.tcp_proxy")
        target = self.clusters[proxy["typed_config"]["cluster"]]
        self.assertEqual(socket(target), {"address": "127.0.0.1", "port_value": 10000})

    def test_admin_allowlist(self):
        admin = self.config["admin"]["address"]["socket_address"]
        self.assertEqual(admin, {"address": "127.0.0.1", "port_value": 9901})
        self.assertEqual(socket(self.clusters["envoy_admin"]), admin)
        metrics = self.listeners["envoy_metrics"]
        self.assertEqual(metrics["address"]["socket_address"], {"address": "0.0.0.0", "port_value": 9902})
        chain, = metrics["filter_chains"]
        hcm, = chain["filters"]
        host, = hcm["typed_config"]["route_config"]["virtual_hosts"]
        ready, stats, deny = host["routes"]
        for rule, path in ((ready, "/ready"), (stats, "/stats/prometheus")):
            self.assertEqual(rule["match"], {"path": path, "headers": [
                {"name": ":method", "string_match": {"exact": "GET"}}]})
            self.assertEqual(rule["route"], {"cluster": "envoy_admin"})
        self.assertEqual(deny, {"match": {"prefix": "/"}, "direct_response": {"status": 404}})

    def test_sotw_ads_and_tls(self):
        dynamic = self.config["dynamic_resources"]
        for resource in ("lds_config", "cds_config"):
            self.assertEqual(dynamic[resource], {"ads": {}, "resource_api_version": "V3"})
        ads = dynamic["ads_config"]
        self.assertEqual((ads["api_type"], ads["transport_api_version"]), ("GRPC", "V3"))
        cluster = self.clusters[ads["grpc_services"][0]["envoy_grpc"]["cluster_name"]]
        self.assertEqual(socket(cluster), {"address": "127.0.0.1", "port_value": 18000})
        self.assertEqual(self.env["STOA_ENVOY_ADS_ADDR"]["value"], "127.0.0.1:18000")
        options = cluster["typed_extension_protocol_options"]["envoy.extensions.upstreams.http.v3.HttpProtocolOptions"]
        self.assertEqual(options["explicit_http_config"], {"http2_protocol_options": {}})
        tls = cluster["transport_socket"]["typed_config"]["common_tls_context"]
        self.assertEqual(tls["tls_params"]["tls_minimum_protocol_version"], "TLSv1_3")
        cert, = tls["tls_certificates"]
        validation = tls["validation_context"]
        node = self.config["node"]["id"]
        self.assertEqual(node, self.env["STOA_ENVOY_NODE_URI"]["value"])
        self.assertEqual(validation["match_typed_subject_alt_names"], [
            {"san_type": "URI", "matcher": {"exact": node}}])
        self.assertEqual(named(self.pod["volumes"])["tls"]["secret"]["secretName"], "envoy-ads-tls")
        for field, key, file in ((cert["certificate_chain"], "TLS_CERT", "tls.crt"),
                                 (cert["private_key"], "TLS_KEY", "tls.key"),
                                 (validation["trusted_ca"], "CLIENT_CA", "ca.crt")):
            self.assertEqual(field["filename"], self.env["STOA_ENVOY_" + key]["value"])
            for container in self.containers.values():
                mount = named(container["volumeMounts"])["tls"]
                self.assertTrue(mount["readOnly"])
                self.assertEqual(field["filename"], mount["mountPath"] + "/" + file)

    def test_ipv6_and_rollout(self):
        changed = render("--set", "envoyConnect.connect.adsListenAddr=[::1]:18001",
                         "--set", "envoyConnect.connect.adsPort=18001")
        clusters = named(bootstrap(changed)["static_resources"]["clusters"])
        self.assertIn({"address": "::1", "port_value": 18001}, [socket(c) for c in clusters.values()])

        def checksum(objects):
            pod = objects["StatefulSet", NAME]["spec"]["template"]
            return pod["metadata"]["annotations"]["checksum/envoy-bootstrap"]

        self.assertRegex(checksum(self.objects), r"^[a-f0-9]{64}$")
        self.assertNotEqual(checksum(changed), checksum(self.objects))

    def test_security_and_probes(self):
        for obj in [self.pod, *self.containers.values()]:
            ctx = obj["securityContext"]
            self.assertTrue(ctx["runAsNonRoot"])
            self.assertEqual(ctx["seccompProfile"]["type"], "RuntimeDefault")
        for name, port, ready, live in (("envoy", "envoy-metrics", "/ready", "/ready"),
                                        ("stoa-connect", "connect-metrics", "/readyz", "/healthz")):
            container = self.containers[name]
            self.assertRegex(container["image"], r"@sha256:[0-9a-f]{64}$")
            ctx = container["securityContext"]
            self.assertFalse(ctx["privileged"])
            self.assertFalse(ctx["allowPrivilegeEscalation"])
            self.assertTrue(ctx["readOnlyRootFilesystem"])
            self.assertEqual(ctx["capabilities"]["drop"], ["ALL"])
            self.assertEqual(container["readinessProbe"]["httpGet"], {"path": ready, "port": port})
            self.assertEqual(container["livenessProbe"]["httpGet"], {"path": live, "port": port})

    def test_monitoring_policy(self):
        self.assertEqual(self.env["STOA_WEBHOOK_ADDR"]["value"], "")
        self.assertNotIn("STOA_WEBHOOK_SECRET", self.env)
        self.assertEqual(self.containers["stoa-connect"]["ports"],
                         [{"name": "connect-metrics", "containerPort": 8090}])
        policy = self.objects["NetworkPolicy", NAME]["spec"]
        self.assertEqual(policy["podSelector"], self.spec["selector"])
        self.assertEqual(policy["policyTypes"], ["Ingress"])
        ingress, metrics = policy["ingress"]
        self.assertEqual(ingress, {"ports": [{"port": 8080, "protocol": "TCP"}]})
        self.assertEqual(metrics["from"], [{
            "namespaceSelector": {"matchLabels": {"kubernetes.io/metadata.name": "stoa-monitoring"}},
            "podSelector": {"matchLabels": {"app.kubernetes.io/name": "prometheus"}},
        }])
        self.assertEqual(metrics["ports"], [{"port": p, "protocol": "TCP"} for p in (8090, 9902)])

    def test_custom_collector_scope(self):
        objects = render("--set", "networkPolicy.monitoringNamespace=ops,networkPolicy.prometheusPodLabels.team=sre",
                         "--set", "envoyConnect.serviceMonitor.enabled=false")
        rule = objects["NetworkPolicy", NAME]["spec"]["ingress"][1]
        peer, = rule["from"]
        self.assertEqual(peer["namespaceSelector"]["matchLabels"], {"kubernetes.io/metadata.name": "ops"})
        self.assertEqual(peer["podSelector"]["matchLabels"], {"app.kubernetes.io/name": "prometheus", "team": "sre"})

    def test_monitoring(self):
        objects = render("--set", "global.clusterName=west,global.environment=qa")
        service = objects["Service", NAME + "-metrics"]
        monitor = objects["ServiceMonitor", NAME]["spec"]
        selector = monitor["selector"]["matchLabels"]
        self.assertLessEqual(selector.items(), service["metadata"]["labels"].items())
        ports = named(service["spec"]["ports"])
        paths = {"connect-metrics": "/metrics", "envoy-metrics": "/stats/prometheus"}
        self.assertEqual(set(ports), set(paths))
        self.assertEqual({e["port"]: e["path"] for e in monitor["endpoints"]}, paths)
        for endpoint in monitor["endpoints"]:
            labels = {r["targetLabel"]: r["replacement"] for r in endpoint["metricRelabelings"]}
            self.assertEqual((labels["cluster"], labels["environment"]), ("west", "qa"))
            port = endpoint["port"]
            self.assertEqual(ports[port]["targetPort"], port)
        self.assertNotIn(("ServiceMonitor", NAME), render("--set", "envoyConnect.serviceMonitor.enabled=false"))

    def test_metrics_and_probe_port_overrides(self):
        objects = render("--set", "envoyConnect.connect.metricsPort=9100,envoyConnect.envoy.metricsPort=9101")
        pod = objects["StatefulSet", NAME]["spec"]["template"]["spec"]
        ports = named(objects["Service", NAME + "-metrics"]["spec"]["ports"])
        containers = named(pod["containers"])
        env = named(containers["stoa-connect"]["env"])
        self.assertEqual(env["STOA_CONNECT_PORT"]["value"], "9100")
        metrics_rule = objects["NetworkPolicy", NAME]["spec"]["ingress"][1]
        self.assertEqual({p["port"] for p in metrics_rule["ports"]}, {9100, 9101})
        metrics = named(bootstrap(objects)["static_resources"]["listeners"])["envoy_metrics"]
        self.assertEqual(metrics["address"]["socket_address"]["port_value"], 9101)
        for name, port in (("stoa-connect", 9100), ("envoy", 9101)):
            container = containers[name]
            key = container["readinessProbe"]["httpGet"]["port"]
            self.assertEqual(ports[key]["port"], port)
            self.assertEqual(named(container["ports"])[key]["containerPort"], port)

    def test_fail_closed(self):
        bad = ["connect.controlPlaneUrl=", "connect.controlPlaneSecret.name=",
               "connect.controlPlaneSecret.key=", "connect.controlPlaneSecret=null",
               "connect.adsListenAddr=0.0.0.0:18000", "connect.adsListenAddr=127.0.0.1:18001",
               "connect.gatewayMode=kong", "connect.controlPlaneUrl=invalid", "metricsService.enabled=false",
               "service.port=0", "pdb.minAvailable=0", "envoy.authAddress=auth:65536",
               "envoy.nodeUri=", "envoy.authAddress=", "envoy.tlsSecretName=",
               "envoy.image.digest=", "connect.image.digest=", "replicaCount=1", "pdb.minAvailable=2"]
        for field in ("envoy.ingressPort", "envoy.listenerPort", "envoy.adminPort",
                      "envoy.metricsPort", "connect.adsPort", "connect.metricsPort"):
            bad.extend(f"{field}={value}" for value in (0, 65536, 8090 if field != "connect.metricsPort" else 8080))
        for setting in bad:
            with self.subTest(setting=setting):
                result = template(*VALUES, "--set", "envoyConnect." + setting)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("execution error", result.stderr)

    @unittest.skipUnless(shutil.which("kubeconform"), "kubeconform not installed")
    def test_kubeconform(self):
        subprocess.run(["kubeconform", "-strict", "-skip", "ServiceMonitor", "-summary"],
                       input=yaml.safe_dump_all(self.objects.values()), text=True, check=True)


if __name__ == "__main__":
    unittest.main()
