variable "project_id" {
  description = "Google Cloud project that will hold everything (deleting the project removes it all)"
  type        = string
}

variable "region" {
  description = "Region for the cluster, registry and address"
  type        = string
  default     = "us-central1"
}

variable "cluster_name" {
  type    = string
  default = "skillpulse"
}
