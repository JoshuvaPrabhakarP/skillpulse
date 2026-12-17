output "cluster_name" {
  value = google_container_cluster.main.name
}

output "region" {
  value = var.region
}

output "image_repository" {
  description = "Where the API image is pushed"
  value       = "${var.region}-docker.pkg.dev/${var.project_id}/${google_artifact_registry_repository.images.repository_id}"
}

output "ingress_ip" {
  value = google_compute_global_address.ingress.address
}

output "ingress_ip_name" {
  value = google_compute_global_address.ingress.name
}

output "get_credentials" {
  value = "gcloud container clusters get-credentials ${google_container_cluster.main.name} --region ${var.region} --project ${var.project_id}"
}
