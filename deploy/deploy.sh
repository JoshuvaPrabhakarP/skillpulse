#!/usr/bin/env bash
# Build and push the API image, then (re)deploy the Kubernetes manifests. Safe to re-run.
# Prerequisite: `terraform apply` has created the cluster, registry and address (see deploy/README.md).
set -euo pipefail
cd "$(dirname "$0")/.."
TF="terraform -chdir=deploy/terraform"

REGION=$($TF output -raw region)
REPO=$($TF output -raw image_repository)
IP=$($TF output -raw ingress_ip)
STATIC_IP_NAME=$($TF output -raw ingress_ip_name)
TAG=$(git rev-parse --short HEAD)$(git diff --quiet || echo "-dirty")
IMAGE="$REPO/api:$TAG"
HOST="skillpulse.${IP}.nip.io"            # nip.io resolves this name to the IP, so the managed certificate can validate

gcloud auth configure-docker "${REGION}-docker.pkg.dev" --quiet
docker build -t "$IMAGE" .
docker push "$IMAGE"

eval "$($TF output -raw get_credentials)"
kubectl apply -f deploy/k8s/00-namespace.yaml

# The model key comes from .env and goes straight into a cluster Secret: it never touches Terraform state or git.
kubectl -n skillpulse create secret generic skillpulse-secrets \
  --from-literal=TOGETHER_API_KEY="$(grep '^TOGETHER_API_KEY=' .env | cut -d= -f2-)" \
  --dry-run=client -o yaml | kubectl apply -f -

export IMAGE HOST STATIC_IP_NAME
for f in deploy/k8s/*.yaml; do
  envsubst '${IMAGE} ${HOST} ${STATIC_IP_NAME}' < "$f" | kubectl apply -f -
done

kubectl -n skillpulse rollout status statefulset/elasticsearch --timeout=900s
kubectl -n skillpulse rollout status deployment/skillpulse-api --timeout=900s
echo
echo "Deployed ${IMAGE}"
echo "Address: https://${HOST}   (the certificate can take 15-60 minutes the first time; http://${IP} works meanwhile only after the redirect rule settles)"
echo "Next: deploy/load_data.sh to copy the postings index into the cluster."
