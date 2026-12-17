# Demo video script (about 6 minutes)

Record with the cluster running. On Windows, **Win+G** opens the Xbox Game Bar, whose Capture widget records a browser window
(microphone on). Keep the browser zoom at 110-125% so text is readable. Do one dry run first.

## Before you hit record
```bash
cd ~/skillpulse
kubectl -n skillpulse port-forward svc/grafana 3000:3000 &       # leave running; Grafana at http://localhost:3000
kubectl -n skillpulse get secret grafana-admin -o jsonpath='{.data.password}' | base64 -d; echo   # the password; user is admin
# make the dashboard graphs move (about 1 minute of light traffic):
for i in $(seq 1 40); do curl -s -o /dev/null "https://skillpulse.8.233.85.150.nip.io/explore?role=data%20engineer&salary_min=100000"; sleep 1; done
```
Open these tabs: the explorer, the chat, Grafana (dashboard "SkillPulse API"), the GitHub repo's Actions tab, `docs/architecture.html`.

## Shot list and what to say
| Time | On screen | Say (in your own words) |
|---|---|---|
| 0:00 | Title / the repo README | "SkillPulse is a job-market intelligence platform. 124,000 LinkedIn postings, from a Kafka stream to a live, monitored web app on Google Cloud." |
| 0:30 | `docs/architecture.html` | One sentence per box: Kafka and Spark build a data lake; a quality gate guards the load into Snowflake; dbt models it; Elasticsearch serves it; an agent answers questions; Airflow runs it daily and every step is safe to re-run. |
| 1:15 | Explorer: type `machine learning engineer`, salary 60000 to 150000 | "I pick a role and a salary range and see the matching postings on the left and the skills they ask for on the right." Click `PyTorch` to filter. |
| 2:15 | Chat: "What skills do data engineer postings ask for most?" then expand "What I looked up" | "Every number comes from a tool lookup, and they are listed under the answer." |
| 2:55 | Chat: "How have data engineer salaries changed over two years?" | "It refuses: the data is a four-week snapshot. Knowing what it cannot answer is part of the design." |
| 3:25 | Grafana, dashboard SkillPulse API | Point at requests per second, response time by page, cache hit ratio, the chat's cost. "These move as I use the app." |
| 4:10 | Grafana, Explore, data source Tempo, search `service.name = skillpulse-api`, open a `POST /ask` trace | "One chat question as a timeline: two model calls, a tool lookup, and what each cost." |
| 4:50 | GitHub, Actions tab, then `deploy/terraform/main.tf` | "Every push runs the tests and builds the container. The cloud is described in Terraform: cluster, registry and a fixed address." |
| 5:20 | README metrics table | Read two or three honest numbers (retrieval, agent, tests). "What is not done yet: the accuracy of the skill extraction, which needs my hand-labeled set." |
| 5:50 | Back to the explorer | One-line close. |

## After recording
Stop the cloud meter: `deploy/stop.sh` (the address and everything else keep; `deploy/start.sh` brings it back in about 20 minutes).
