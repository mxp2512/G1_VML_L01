variable "project_id" {
  type    = string
  default = "virtual-farm-lab-gcp-2026"
}

variable "region" {
  type    = string
  default = "asia-southeast1"
}

variable "zone" {
  type    = string
  default = "asia-southeast1-a"
}

variable "machine_type" {
  type    = string
  default = "e2-standard-2"
}

variable "container_image" {
  type    = string
  default = "gcr.io/virtual-farm-lab-gcp-2026/vfl-app:2.0.0"
}
