#!/usr/bin/env bash
# One command that checks the whole system and prints PASS / FAIL per check.
#   deploy/check.sh            quick checks (about 1 minute): live site, cluster, monitoring, CI, repository, cost
#   deploy/check.sh --tests    also run the full test suite (about 90 seconds more)
#   deploy/check.sh --chat     also ask the live chat one question (costs a fraction of a cent)
set -uo pipefail
cd "$(dirname "$0")/.."
TESTS=0; CHAT=0
for a in "$@"; do [ "$a" = "--tests" ] && TESTS=1; [ "$a" = "--chat" ] && CHAT=1; done
PASS=0; FAIL=0
ok()   { printf "  \033[32mPASS\033[0m  %s\n" "$1"; PASS=$((PASS+1)); }
bad()  { printf "  \033[31mFAIL\033[0m  %s\n" "$1"; FAIL=$((FAIL+1)); }
note() { printf "  ....  %s\n" "$1"; }
check() { if eval "$2" >/dev/null 2>&1; then ok "$1"; else bad "$1"; fi; }
section() { printf "\n\033[1m%s\033[0m\n" "$1"; }

PROJECT=$(gcloud config get-value project 2>/dev/null)
IP=$(terraform -chdir=deploy/terraform output -raw ingress_ip 2>/dev/null)
U="https://skillpulse.${IP}.nip.io"
STATUS=$(gcloud container clusters describe skillpulse --region us-central1 --project "$PROJECT" --format='value(status)' 2>/dev/null)

section "1. The live site ($U)"
if [ "$STATUS" != "RUNNING" ]; then
  note "the cluster is not running (status: ${STATUS:-none}): the live site is stopped. Start it with deploy/start.sh"
else
  check "health endpoint answers" "curl -sf -m 15 $U/health | grep -q ok"
  check "explorer page loads over HTTPS" "curl -sf -m 15 $U/explorer | grep -q 'Skills in these postings'"
  check "chat page loads" "curl -sf -m 15 $U/chat | grep -q 'What I looked up'"
  check "plain HTTP redirects to HTTPS" "[ \"\$(curl -s -m 15 -o /dev/null -w '%{http_code}' http://skillpulse.${IP}.nip.io/health)\" = 301 ]"
  check "search returns postings for a real query" "curl -sf -m 30 '$U/explore?role=data%20engineer' | python3 -c 'import sys,json; d=json.load(sys.stdin); sys.exit(0 if d[\"matched\"]>100 and d[\"skills\"] else 1)'"
  check "all 123,849 postings are in the index (sum over the 16 role families)" "curl -sf -m 30 $U/roles | python3 -c 'import sys,json; d=json.load(sys.stdin); sys.exit(0 if len(d)==16 and sum(r[\"postings\"] for r in d)==123849 else 1)'"
  check "an unknown role is a clean 404, not a crash" "[ \"\$(curl -s -m 15 -o /dev/null -w '%{http_code}' $U/roles/nope/functions)\" = 404 ]"
  check "metrics are NOT public (/metrics is 404)" "[ \"\$(curl -s -m 15 -o /dev/null -w '%{http_code}' $U/metrics)\" = 404 ]"
  check "the metrics port is unreachable from the Internet" "! curl -s -m 5 -o /dev/null ${U}:9100/metrics"
  if [ $CHAT = 1 ]; then
    check "the chat answers a question from its tools" "curl -sf -m 90 -X POST $U/ask -H 'Content-Type: application/json' -d '{\"question\":\"How many Data Engineering postings are there?\"}' | python3 -c 'import sys,json; d=json.load(sys.stdin); sys.exit(0 if d[\"answer\"] and d[\"tools\"] else 1)'"
  fi

  section "2. The cluster"
  eval "$(terraform -chdir=deploy/terraform output -raw get_credentials)" >/dev/null 2>&1
  PODS=$(kubectl -n skillpulse get pods --no-headers 2>/dev/null)
  check "all 5 pods are Running and Ready (search, API, Prometheus, Grafana, Tempo)" "[ \$(echo \"$PODS\" | grep -c ' 1/1 .*Running') -eq 5 ]"
  check "no pod has restarted more than twice" "! echo \"$PODS\" | awk '{print \$4}' | grep -qE '^([3-9]|[1-9][0-9])$'"
  check "the managed HTTPS certificate is Active" "kubectl -n skillpulse get managedcertificate skillpulse-cert -o jsonpath='{.status.certificateStatus}' | grep -q Active"
  check "the model key is stored as a cluster Secret (not in the manifests)" "kubectl -n skillpulse get secret skillpulse-secrets >/dev/null && ! grep -rq 'TOGETHER_API_KEY=.\\+' deploy/k8s"

  section "3. Monitoring (private tunnels, opened and closed by this script)"
  kubectl -n skillpulse port-forward svc/prometheus 19090:9090 >/dev/null 2>&1 & P1=$!
  kubectl -n skillpulse port-forward svc/tempo 13200:3200 >/dev/null 2>&1 & P2=$!
  kubectl -n skillpulse port-forward svc/grafana 13000:3000 >/dev/null 2>&1 & P3=$!
  sleep 6
  check "Prometheus is scraping the API (target up)" "curl -sf localhost:19090/api/v1/targets | python3 -c 'import sys,json; t=json.load(sys.stdin)[\"data\"][\"activeTargets\"]; sys.exit(0 if t and all(x[\"health\"]==\"up\" for x in t) else 1)'"
  check "request metrics exist (skillpulse_http_requests_total)" "curl -sf -G localhost:19090/api/v1/query --data-urlencode 'query=skillpulse_http_requests_total' | python3 -c 'import sys,json; sys.exit(0 if json.load(sys.stdin)[\"data\"][\"result\"] else 1)'"
  check "Tempo is ready" "curl -sf localhost:13200/ready | grep -q ready"
  PW=$(kubectl -n skillpulse get secret grafana-admin -o jsonpath='{.data.password}' 2>/dev/null | base64 -d)
  check "Grafana has the SkillPulse API dashboard" "curl -sf -u admin:'$PW' 'localhost:13000/api/search?query=SkillPulse' | grep -q skillpulse-api"
  check "Grafana has the Prometheus and Tempo data sources" "curl -sf -u admin:'$PW' localhost:13000/api/datasources | python3 -c 'import sys,json; n={x[\"type\"] for x in json.load(sys.stdin)}; sys.exit(0 if {\"prometheus\",\"tempo\"}<=n else 1)'"
  unset PW
  kill $P1 $P2 $P3 2>/dev/null; wait $P1 $P2 $P3 2>/dev/null

  section "4. Cloud cost"
  CT=$(gcloud container clusters describe skillpulse --region us-central1 --project "$PROJECT" --format='value(createTime)')
  python3 - "$CT" <<'PY'
import sys, datetime as d
t = d.datetime.fromisoformat(sys.argv[1].replace("Z", "+00:00")); h = (d.datetime.now(d.timezone.utc) - t).total_seconds() / 3600
print(f"  ....  this cluster has run {h:.1f} h: about ${h*0.14:.2f} spent on it (about $0.14 an hour, $3.40 a day); free credit: $300")
PY
  check "Terraform matches reality (no drift)" "terraform -chdir=deploy/terraform plan -input=false -detailed-exitcode -var project_id=$PROJECT"
fi

section "5. Code, CI and repository"
CI=$(gh run list --branch main --limit 1 --json status,conclusion --jq '.[0] | "\(.status) \(.conclusion)"' 2>/dev/null)
case "$CI" in
  "completed success") ok "latest CI run on main is green" ;;
  completed*)          bad "latest CI run on main is green (it ended: $CI)" ;;
  *)                   note "CI is still running for the latest commit: run this check again in a few minutes" ;;
esac
check "everything is committed" "[ -z \"\$(git status --porcelain)\" ]"
check "local main equals GitHub main (nothing unpushed)" "[ \"\$(git rev-parse HEAD)\" = \"\$(git rev-parse origin/main)\" ]"
check "the repository is private" "[ \"\$(gh repo view --json visibility --jq .visibility)\" = PRIVATE ]"
check "no secrets in files git would publish" "! git ls-files -co --exclude-standard | xargs grep -lE 'BEGIN (RSA |EC )?PRIVATE KEY|TOGETHER_API_KEY=[A-Za-z0-9]{20,}' 2>/dev/null | grep -q ."
check "no AI-assistance wording in files git would publish" "! git ls-files -co --exclude-standard | xargs grep -liE 'cl[a]ude|anthrop[i]c|ai[- ]assiste[d]|co-author[e]d' 2>/dev/null | grep -q ."
check "no AI-assistance wording in the commit history" "[ \$(git log --format=%B | grep -ciE 'cl[a]ude|anthrop[i]c|co-author[e]d') -eq 0 ]"
if [ $TESTS = 1 ]; then
  section "6. Test suite"
  # judge by pytest's exit status: its last output line can be shutdown noise from the Spark bridge, not the summary
  FULL=$(.venv/bin/pytest -q 2>&1) && TESTS_OK=1 || TESTS_OK=0
  echo "  ....  $(echo "$FULL" | grep -E '[0-9]+ (passed|failed)' | tail -1)"
  check "all tests pass" "[ $TESTS_OK = 1 ]"
fi

printf "\n\033[1mResult: %d passed, %d failed\033[0m\n" $PASS $FAIL
[ $FAIL -eq 0 ]
