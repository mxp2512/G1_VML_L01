terraform {
  required_version = ">= 1.5.0"
  required_providers {
    google = {
      source  = "hashicorp/google"
      version = "~> 5.0"
    }
  }
}

provider "google" {
  project = var.project_id
  region  = var.region
  zone    = var.zone
}

resource "google_compute_network" "vfl_vpc" {
  name                    = "vfl-smart-agro-vpc"
  auto_create_subnetworks = false
}

resource "google_compute_subnetwork" "vfl_subnet" {
  name          = "vfl-agro-subnet"
  ip_cidr_range = "10.20.0.0/16"
  region        = var.region
  network       = google_compute_network.vfl_vpc.id
}

resource "google_container_cluster" "vfl_gke_cluster" {
  name                = "vfl-gke-cluster"
  location            = var.zone
  network             = google_compute_network.vfl_vpc.name
  subnetwork          = google_compute_subnetwork.vfl_subnet.name
  initial_node_count  = 2
  deletion_protection = false

  node_config {
    machine_type = var.machine_type
    disk_size_gb = 30
    oauth_scopes = [
      "https://www.googleapis.com/auth/cloud-platform"
    ]
  }
}

resource "google_cloud_run_v2_service" "vfl_faas_worker" {
  name     = "vfl-faas-telemetry-worker"
  location = var.region

  template {
    scaling {
      min_instance_count = 0
      max_instance_count = 10
    }
    containers {
      image = var.container_image
      ports {
        container_port = 8080
      }
      resources {
        limits = {
          cpu    = "1"
          memory = "256Mi"
        }
      }
    }
  }
}
