"""Rule-based skill finder: a dictionary of known skills plus aliases.

It plays two roles: the baseline the LLM extractor has to beat, and the optional suggestion
list in the labeling tool's dev set. It is deliberately precision-first: ambiguous words
("Go", "R", "Spark", "Swift", the verb "excel") are not matched at all, because a baseline
that cheats with noisy matches would make the LLM look better than it is.
"""
import re

# One skill per line: Canonical | alias | alias ...     A leading '!' makes the match case-sensitive
# (for names that are also ordinary English words, e.g. React, Rust, Hive, Ruby).
_RAW = """
Python | py3
Java
JavaScript | ecmascript
TypeScript
!Ruby
!Scala
!Kotlin
!Rust
PHP
Perl
MATLAB
!SAS
C++
C#
Golang
SQL | t-sql | tsql
PL/SQL | plsql
NoSQL
HTML | html5
CSS | css3
Bash | shell scripting
PowerShell
!React | reactjs | react.js
!Angular | angularjs
Vue.js | vuejs | vue js
Node.js | nodejs | node js
Django
Flask
FastAPI
Spring Boot
.NET | dotnet
ASP.NET
Ruby on Rails
TensorFlow
PyTorch
Scikit-Learn | scikit learn | sklearn
Keras
Pandas
NumPy
Hugging Face | huggingface
LangChain
OpenCV
XGBoost
Apache Spark | pyspark | spark sql
Hadoop
!Hive | apache hive
Apache Kafka | kafka
Apache Airflow | airflow
dbt | data build tool
Apache Flink | flink
Snowflake
Databricks
Redshift
BigQuery
Tableau
Power BI | powerbi
Looker
!Excel | microsoft excel | ms excel
Informatica
Talend
Alteryx
AWS | amazon web services
Azure | microsoft azure
GCP | google cloud platform | google cloud
Docker
Kubernetes | k8s
Terraform
Ansible
Jenkins
GitLab
GitHub Actions
CI/CD | cicd | ci-cd
!Git
Linux
Unix
VMware
Splunk
Datadog
Prometheus
Grafana
Elasticsearch
Kibana
Redis
MongoDB
PostgreSQL | postgres
MySQL
SQL Server | mssql | ms sql
Oracle Database | oracle db
DynamoDB
Cassandra
Neo4j
SQLite
REST API | restful api | rest apis | restful apis
GraphQL
Microservices | micro-services
Agile
Scrum
Kanban
Jira
Confluence
Machine Learning | ml models
Deep Learning
NLP | natural language processing
LLM | llms | large language models
Generative AI | genai | gen ai
Computer Vision
MLOps
ETL
Data Warehousing | data warehouse
Data Modeling | data modelling
Data Visualization | data visualisation
A/B Testing | ab testing
Selenium
Cypress
Playwright
JUnit
TestNG
Postman
Appium
JMeter
Cucumber
Black Box Testing | black-box testing
Regression Testing
Unit Testing
Integration Testing
Performance Testing
API Testing
Manual Testing
Test Automation | automation testing | automated testing
Test Plans | test plan
SIEM
Penetration Testing | pen testing | pentesting
NIST
ISO 27001
SOC 2
CISSP
Security+
Salesforce
SAP
Workday
ServiceNow
QuickBooks
Microsoft Office | ms office | office 365
PowerPoint
Photoshop
AutoCAD
SolidWorks
HIPAA
GAAP
!SOX
OSHA
!BLS
!ACLS
!PALS
!CPR
!CNA
!CDL
PMP
CPA
Six Sigma | lean six sigma
ICD-10 | icd10
Forklift | forklift operation
Epic EHR | epic emr
"""

# words that, directly after a match, show it is ordinary English ("Excel in a team"), not the tool
_NOT_FOLLOWED_BY = {"Excel": r"\s+(?:in|at|as|with|and\s+(?:grow|thrive))\b"}

_LEFT, _RIGHT = r"(?<![A-Za-z0-9_])", r"(?![A-Za-z0-9_])"


def _alias_pattern(alias):
    return r"\s+".join(re.escape(part) for part in alias.split())


def _build():
    entries = []
    for line in _RAW.strip().splitlines():
        names = [n.strip() for n in line.split("|")]
        sensitive = names[0].startswith("!")
        canonical = names[0].lstrip("!")
        aliases = sorted({canonical, *names[1:]}, key=len, reverse=True)
        body = "|".join(_alias_pattern(a) for a in aliases)
        tail = _NOT_FOLLOWED_BY.get(canonical)
        pattern = f"{_LEFT}(?:{body}){_RIGHT}" + (f"(?!{tail})" if tail else "")
        entries.append((canonical, re.compile(pattern, 0 if sensitive else re.IGNORECASE)))
    return entries


_ENTRIES = _build()


def _alias_map():
    out = {}
    for line in _RAW.strip().splitlines():
        names = [n.strip() for n in line.split("|")]
        canonical = names[0].lstrip("!")
        for alias in {canonical, *names[1:]}:
            out[alias.casefold()] = canonical
    return out


ALIASES = _alias_map()   # "k8s" -> "Kubernetes": lets scoring treat spellings of one skill as equal


def find_skills(text):
    """Canonical skill names found in `text`, in order of first appearance, no duplicates.

    Longest match wins: "SQL" inside "SQL Server" (or "Spark SQL") is not reported separately.
    """
    spans = [(m.start(), m.end(), canonical) for canonical, pattern in _ENTRIES for m in pattern.finditer(text)]
    kept = [(a, b, c) for a, b, c in spans
            if not any((x <= a and b <= y) and (y - x) > (b - a) for x, y, _ in spans)]
    first = {}
    for a, _, canonical in sorted(kept):
        first.setdefault(canonical, a)
    return sorted(first, key=first.get)
