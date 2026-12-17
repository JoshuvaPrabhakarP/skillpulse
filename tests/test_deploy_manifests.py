"""Static checks on the Kubernetes manifests: wiring mistakes (a selector that matches nothing) otherwise show up only
after a slow, billable deployment."""
import re
from pathlib import Path

import yaml

K8S = Path("deploy/k8s")


def docs():
    out = []
    for f in sorted(K8S.glob("*.yaml")):
        text = re.sub(r"\$\{[A-Z_]+\}", "placeholder", f.read_text())      # ${IMAGE}, ${HOST}, ${STATIC_IP_NAME} are filled in at deploy time
        out += [d for d in yaml.safe_load_all(text) if d]
    return out


def by_kind(kind):
    return [d for d in docs() if d["kind"] == kind]


def test_every_manifest_parses_and_lives_in_the_skillpulse_namespace():
    for d in docs():
        assert d["kind"] == "Namespace" or d["metadata"]["namespace"] == "skillpulse", d["metadata"]["name"]


def test_services_and_policies_select_pods_that_actually_exist():
    labels = [d["spec"]["template"]["metadata"]["labels"] for d in by_kind("Deployment") + by_kind("StatefulSet")]
    for svc in by_kind("Service"):
        assert any(svc["spec"]["selector"].items() <= l.items() for l in labels), svc["metadata"]["name"]
    for pol in by_kind("NetworkPolicy"):
        assert any(pol["spec"]["podSelector"]["matchLabels"].items() <= l.items() for l in labels)
        for rule in pol["spec"]["ingress"]:
            for src in rule["from"]:
                assert any(src["podSelector"]["matchLabels"].items() <= l.items() for l in labels)


def test_the_api_cannot_leak_secrets_and_runs_unprivileged_with_probes_and_limits():
    api = next(d for d in by_kind("Deployment") if d["metadata"]["name"] == "skillpulse-api")
    pod = api["spec"]["template"]["spec"]
    c = pod["containers"][0]
    assert pod["securityContext"]["runAsNonRoot"] is True and pod["securityContext"]["runAsUser"] == 10001
    key = next(e for e in c["env"] if e["name"] == "TOGETHER_API_KEY")
    assert "value" not in key and key["valueFrom"]["secretKeyRef"]["name"] == "skillpulse-secrets"
    assert c["readinessProbe"] and c["livenessProbe"] and c["resources"]["requests"] == c["resources"]["limits"]
    assert not c["image"].endswith(":latest")
    assert any(e["name"] == "TRUSTED_PROXY_HOPS" and e["value"] == "2" for e in c["env"])


def test_elasticsearch_has_storage_a_heap_smaller_than_its_memory_and_is_not_public():
    es = by_kind("StatefulSet")[0]
    c = es["spec"]["template"]["spec"]["containers"][0]
    heap = next(e["value"] for e in c["env"] if e["name"] == "ES_JAVA_OPTS")
    heap_gi = int(re.search(r"-Xmx(\d+)g", heap).group(1))
    mem_gi = int(c["resources"]["requests"]["memory"].rstrip("Gi"))
    assert heap_gi * 2 <= mem_gi                                      # the JVM heap must leave room for off-heap memory
    assert es["spec"]["volumeClaimTemplates"][0]["spec"]["resources"]["requests"]["storage"]
    assert not by_kind("Ingress")[0]["spec"]["rules"][0]["http"]["paths"][0]["backend"]["service"]["name"] == "elasticsearch"


def test_the_public_entry_point_serves_https_for_the_api_only():
    ing = by_kind("Ingress")[0]
    assert ing["spec"]["rules"][0]["http"]["paths"][0]["backend"]["service"]["name"] == "api"
    assert by_kind("FrontendConfig")[0]["spec"]["redirectToHttps"]["enabled"] is True
    assert ing["metadata"]["annotations"]["networking.gke.io/managed-certificates"] == by_kind("ManagedCertificate")[0]["metadata"]["name"]


def test_monitoring_is_internal_only_and_reads_its_password_and_config_from_the_cluster():
    services = {d["metadata"]["name"]: d for d in by_kind("Service")}
    assert {"prometheus", "grafana", "api-metrics"} <= set(services)
    assert not any(d["spec"].get("type") in ("LoadBalancer", "NodePort") for d in services.values())
    ingress_backends = [p["backend"]["service"]["name"] for r in by_kind("Ingress")[0]["spec"]["rules"] for p in r["http"]["paths"]]
    assert ingress_backends == ["api"]                                 # only the API is public: not Grafana, Prometheus or the metrics port
    graf = next(d for d in by_kind("Deployment") if d["metadata"]["name"] == "grafana")["spec"]["template"]["spec"]
    pw = next(e for e in graf["containers"][0]["env"] if e["name"] == "GF_SECURITY_ADMIN_PASSWORD")
    assert "value" not in pw and pw["valueFrom"]["secretKeyRef"]["name"] == "grafana-admin"
    assert graf["securityContext"]["runAsNonRoot"] is True


def test_the_api_pod_publishes_its_metrics_port_only_through_the_internal_service():
    api = next(d for d in by_kind("Deployment") if d["metadata"]["name"] == "skillpulse-api")["spec"]["template"]["spec"]["containers"][0]
    assert any(p["containerPort"] == 9100 for p in api["ports"]) and any(e["name"] == "METRICS_PORT" and e["value"] == "9100" for e in api["env"])
    public = next(d for d in by_kind("Service") if d["metadata"]["name"] == "api")
    assert all(p["targetPort"] != 9100 for p in public["spec"]["ports"])


def test_tracing_is_wired_to_an_internal_store_and_never_exposed():
    api = next(d for d in by_kind("Deployment") if d["metadata"]["name"] == "skillpulse-api")["spec"]["template"]["spec"]["containers"][0]
    assert any(e["name"] == "OTEL_EXPORTER_OTLP_ENDPOINT" and e["value"] == "http://tempo:4318" for e in api["env"])
    tempo = next(d for d in by_kind("Service") if d["metadata"]["name"] == "tempo")
    assert tempo["spec"].get("type", "ClusterIP") == "ClusterIP"
    tempo_pod = next(d for d in by_kind("Deployment") if d["metadata"]["name"] == "tempo")["spec"]["template"]["spec"]
    assert tempo_pod["securityContext"]["runAsNonRoot"] is True
