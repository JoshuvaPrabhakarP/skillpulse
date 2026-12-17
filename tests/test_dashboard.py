"""The dashboard must only ask for metrics the API really exports, or a panel is silently empty."""
import json
import re
from pathlib import Path

from api.metrics import Metrics

DASH = Path("deploy/monitoring/grafana/dashboards/skillpulse.json")


def exported_names():
    names = set()
    for fam in Metrics().registry.collect():
        if fam.type == "counter":
            names.add(f"{fam.name}_total")
        elif fam.type == "histogram":
            names |= {f"{fam.name}_bucket", f"{fam.name}_count", f"{fam.name}_sum"}
        else:
            names.add(fam.name)
    return names


def exprs():
    return [t["expr"] for p in json.loads(DASH.read_text())["panels"] for t in p["targets"]]


def test_every_metric_in_every_dashboard_query_is_exported_by_the_api():
    used = {m for e in exprs() for m in re.findall(r"skillpulse_[a-z_]+", e)}
    assert used and used <= exported_names(), sorted(used - exported_names())


def test_the_dashboard_is_well_formed_and_every_panel_has_a_query_and_a_place():
    d = json.loads(DASH.read_text())
    ids = [p["id"] for p in d["panels"]]
    assert d["uid"] == "skillpulse-api" and len(ids) == len(set(ids)) >= 8
    assert all(p["targets"] and p["gridPos"]["w"] > 0 for p in d["panels"])
    assert all(p["datasource"]["uid"] == "prometheus" for p in d["panels"])
