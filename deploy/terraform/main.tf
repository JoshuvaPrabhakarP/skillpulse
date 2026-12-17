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

# Autopilot: Google manages the nodes and bills per pod request, so there is no idle node pool to pay for.
resource "google_container_cluster" "main" {
  name                = var.cluster_name
  location            = var.region
  enable_autopilot    = true
  deletion_protection = false # a demo cluster: `terraform destroy` must be able to remove it
  release_channel {
    channel = "REGULAR"
  }
  depends_on = [google_project_service.apis]
}

# A static global address, so the URL survives deleting and recreating the cluster.
resource "google_compute_global_address" "ingress" {
  name       = "skillpulse-ip"
  depends_on = [google_project_service.apis]
}
