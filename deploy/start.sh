#!/usr/bin/env bash
# START again after stop.sh: recreate the cluster, deploy the app, and reload the postings from your local Elasticsearch.
set -euo pipefail
cd "$(dirname "$0")/.."
PROJECT=$(gcloud config get-value project 2>/dev/null)
curl -sf localhost:9200/_cluster/health >/dev/null || { echo "Your local Elasticsearch must be running first: docker compose up -d elasticsearch"; exit 1; }
terraform -chdir=deploy/terraform apply -var "project_id=${PROJECT}" -var cluster_enabled=true "$@"
deploy/deploy.sh
deploy/load_data.sh
IP=$(terraform -chdir=deploy/terraform output -raw ingress_ip)
echo
echo "Running again: https://skillpulse.${IP}.nip.io/explorer   (the certificate can need a few minutes after a fresh start)"
echo "The meter is running (about \$2.60 a day). Stop it with: deploy/stop.sh"
