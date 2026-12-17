# The cloud side of SkillPulse is only the serving layer: a Kubernetes cluster running Elasticsearch and the API, a
# registry for the image, and a fixed public address. The batch pipeline (Kafka, Spark, Airflow, Snowflake, dbt) stays local.

# Turning the services on here makes this file reproducible on a brand-new project. disable_on_destroy = false keeps
# `terraform destroy` from switching APIs off for anything else in the project.
resource "google_project_service" "apis" {
  for_each = toset([
    "container.googleapis.com",
    "compute.googleapis.com",
    "artifactregistry.googleapis.com",
    "secretmanager.googleapis.com",
  ])
  service            = each.value
  disable_on_destroy = false
}

resource "google_artifact_registry_repository" "images" {
  repository_id = "skillpulse"
  location      = var.region
  format        = "DOCKER"
  description   = "SkillPulse container images"
  depends_on    = [google_project_service.apis]
}

# The identity the cluster's machines run as. A new project's default machine identity has no permissions, so pulling our own
# image from the registry failed; this one has exactly what nodes need (read images, write logs and metrics) and nothing else.
resource "google_service_account" "nodes" {
  account_id   = "skillpulse-nodes"
  display_name = "SkillPulse GKE nodes"
  depends_on   = [google_project_service.apis]
}

resource "google_artifact_registry_repository_iam_member" "nodes_can_pull" {
  repository = google_artifact_registry_repository.images.name
  location   = google_artifact_registry_repository.images.location
  role       = "roles/artifactregistry.reader"
  member     = "serviceAccount:${google_service_account.nodes.email}"
}

resource "google_project_iam_member" "nodes" {
  for_each = toset([
    "roles/logging.logWriter",
    "roles/monitoring.metricWriter",
    "roles/monitoring.viewer",
    "roles/stackdriver.resourceMetadata.writer",
    "roles/autoscaling.metricsWriter",
  ])
  project = var.project_id
  role    = each.value
  member  = "serviceAccount:${google_service_account.nodes.email}"
}

# Autopilot: Google manages the nodes and bills per pod request, so there is no idle node pool to pay for.
# The cluster is the part that costs money by the hour, so it can be switched off while everything else (address, registry,
# node identity) stays: terraform apply -var cluster_enabled=false  /  =true.
moved {
  from = google_container_cluster.main
  to   = google_container_cluster.main[0]
}

resource "google_container_cluster" "main" {
  count               = var.cluster_enabled ? 1 : 0
  name                = var.cluster_name
  location            = var.region
  enable_autopilot    = true
  deletion_protection = false # a demo cluster: `terraform destroy` must be able to remove it
  release_channel {
    channel = "REGULAR"
  }
  cluster_autoscaling {
    auto_provisioning_defaults {
      service_account = google_service_account.nodes.email
      oauth_scopes    = ["https://www.googleapis.com/auth/cloud-platform"]
    }
  }
  depends_on = [
    google_project_service.apis,
    google_artifact_registry_repository_iam_member.nodes_can_pull,
    google_project_iam_member.nodes,
  ]
}

# A static global address, so the URL survives deleting and recreating the cluster.
resource "google_compute_global_address" "ingress" {
  name       = "skillpulse-ip"
  depends_on = [google_project_service.apis]
}
