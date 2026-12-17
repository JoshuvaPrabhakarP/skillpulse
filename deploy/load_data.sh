#!/usr/bin/env bash
# Copy the local postings index into the cluster's Elasticsearch through a port-forward (no warehouse credentials needed).
set -euo pipefail
cd "$(dirname "$0")/.."
eval "$(terraform -chdir=deploy/terraform output -raw get_credentials)"
kubectl -n skillpulse port-forward svc/elasticsearch 9201:9200 >/dev/null &
PF=$!
trap 'kill $PF 2>/dev/null' EXIT
for i in $(seq 1 30); do curl -sf localhost:9201/_cluster/health >/dev/null && break; sleep 2; done
.venv/bin/python -m search.copy_index --from "${LOCAL_ES:-http://localhost:9200}" --to http://localhost:9201 --recreate
