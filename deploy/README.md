# Deploying SkillPulse to Google Cloud (GKE)

Only the **serving layer** runs in the cloud: Elasticsearch (the postings index) and the API (REST endpoints, explorer, chat,
agent and MCP server). The batch pipeline (Kafka, Spark, Airflow, Snowflake, dbt) stays local; its output reaches the cloud as
a copy of the Elasticsearch index, so **no warehouse credentials ever enter the cluster**.

## What gets created (`deploy/terraform`)
| Resource | Why |
|---|---|
| GKE Autopilot cluster | Google manages the nodes and bills per pod, so there is no idle node pool |
| Artifact Registry repository | holds the API image |
| Global static IP | the URL survives deleting and recreating the cluster |
| Project services | Kubernetes Engine, Compute, Artifact Registry, Secret Manager (already enabled; Terraform adopts them) |

Kubernetes (`deploy/k8s`): Elasticsearch (one node, 10 GB disk, reachable only from the API through a network policy), the API
(one replica: the rate limiter and the spending cap live in the process), and a public HTTPS entry point with a Google-managed
certificate for `skillpulse.<ip>.nip.io`.

## Cost
Running, about **$0.14 an hour: roughly $3.40 a day** with the monitoring pods (Elasticsearch pod about $0.06/h, API pod about
$0.03/h, load balancer about $0.025/h, disk about $1 a month; Autopilot's cluster fee is covered by the monthly free-tier credit;
the cost figure comes from `deploy/check.sh`, which meters the real cluster). The $300 trial credit
covers about three and a half months of continuous running, or far longer if the cluster only exists around demos.
`deploy/stop.sh` ends the hourly cost (leaving about 25 cents a day for the reserved address and the stored image); `deploy/teardown.sh` removes everything.

## Steps
```bash
cd deploy/terraform
terraform init
terraform apply -var project_id=YOUR_PROJECT_ID        # review the plan first: 7 resources, takes about 10 minutes
cd ../..
deploy/deploy.sh                                       # builds and pushes the image, creates the secret, applies the manifests
deploy/load_data.sh                                    # copies the local postings index into the cluster
```
The first run prints the address (`https://skillpulse.<ip>.nip.io`). The managed certificate can take 15 to 60 minutes to
become active; until then HTTPS shows a certificate error.

## Checking everything
```bash
deploy/check.sh            # about a minute: live site, cluster, monitoring, CI, repository, cost
deploy/check.sh --tests    # plus the full test suite (about 90 seconds more)
deploy/check.sh --chat     # plus one real chat question (a fraction of a cent)
```
It prints PASS or FAIL for each check and exits with an error if any fails.

## Looking at the dashboards
Prometheus, Grafana and Tempo are internal; reach them through a tunnel:
```bash
kubectl -n skillpulse port-forward svc/grafana 3000:3000        # then http://localhost:3000, user admin
kubectl -n skillpulse get secret grafana-admin -o jsonpath='{.data.password}' | base64 -d; echo
```
Dashboard: SkillPulse, SkillPulse API. Traces: Explore, data source Tempo, search `service.name = skillpulse-api`.
They add about $0.08 an hour (three small pods); metrics and traces live in memory and are lost when the pods restart.

## Stop and start (the everyday commands)
```bash
deploy/stop.sh      # ends the hourly cost; keeps the address, the registry and the node identity (about 25 cents a day)
deploy/start.sh     # recreates the cluster, redeploys and reloads the data: about 20 minutes, same URL
deploy/teardown.sh  # deletes EVERYTHING, including the address: the URL changes next time
```
`start.sh` needs your local Elasticsearch running (`docker compose up -d elasticsearch`), because the postings are copied from it.
The cluster is a Terraform switch (`cluster_enabled`), so stopping never touches the address, the registry or the permissions.

## Lessons from the first deployment
- A new project's default machine identity has **no permissions**, so the cluster could not even pull our own image
  (`ImagePullBackOff`, "failed to fetch oauth token"). Terraform now creates a dedicated identity for the nodes with only what
  they need (read images, write logs and metrics).
- That identity must be set **when the cluster is created**: Autopilot reuses the machine template of an existing node pool, so
  changing it later did not reach the running machines and the cluster had to be recreated (4 minutes; nothing was lost
  because no data was loaded yet).
- Loading the postings through a port-forward took 7 minutes for 123,849 documents; the managed HTTPS certificate was active
  within minutes, not the 15 to 60 the documentation warns about.

## Safety notes
- The model key is read from `.env` into a cluster Secret by `deploy.sh`; it is not in Terraform state or in git.
- The public chat costs real money per question, so it is limited to 6 questions a minute per visitor (the visitor's address is
  read from the load balancer's header, counting from the trusted end so it cannot be forged) and stops at `AGENT_BUDGET_USD`
  ($2.00 per pod lifetime).
- Elasticsearch has no authentication; it is protected by the network policy and is never exposed publicly.
