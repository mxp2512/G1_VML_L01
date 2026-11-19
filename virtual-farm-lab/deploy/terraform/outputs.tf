output "gke_cluster_name" {
  value = google_container_cluster.vfl_gke_cluster.name
}

output "gke_endpoint" {
  value     = google_container_cluster.vfl_gke_cluster.endpoint
  sensitive = true
}

output "cloud_run_faas_url" {
  value = google_cloud_run_v2_service.vfl_faas_worker.uri
}
