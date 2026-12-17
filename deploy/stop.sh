#!/usr/bin/env bash
# STOP the hourly cost. Removes the app, the search disk and the cluster. KEEPS the public address, the image registry and the
# node identity, so the same URL works when you start again (keeping them costs about 25 cents a day).
set -euo pipefail
cd "$(dirname "$0")/.."
PROJECT=$(gcloud config get-value project 2>/dev/null)
eval "$(terraform -chdir=deploy/terraform output -raw get_credentials)" || true
# Kubernetes made the load balancer and the disk, so it must delete them: Terraform does not know about them.
kubectl delete namespace skillpulse --ignore-not-found --wait=true --timeout=600s || true
sleep 60                                    # let Google remove the load balancer pieces
terraform -chdir=deploy/terraform apply -var "project_id=${PROJECT}" -var cluster_enabled=false "$@"
echo
echo "Stopped. The hourly cost has ended. Start again with: deploy/start.sh   (same address, about 20 minutes)"
