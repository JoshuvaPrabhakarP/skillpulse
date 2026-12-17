#!/usr/bin/env bash
# DELETE EVERYTHING, including the public address and the image: the URL will be different next time. For a normal
# pause use deploy/stop.sh instead. Remove everything that costs money. Kubernetes first (it created the load balancer and the disk, which Terraform does not
# track), then the cluster, registry and address.
set -euo pipefail
cd "$(dirname "$0")/.."
eval "$(terraform -chdir=deploy/terraform output -raw get_credentials)" || true
kubectl delete namespace skillpulse --ignore-not-found --wait=true --timeout=600s || true
sleep 60                                    # give Google time to remove the load balancer pieces the Ingress created
terraform -chdir=deploy/terraform destroy "$@"
