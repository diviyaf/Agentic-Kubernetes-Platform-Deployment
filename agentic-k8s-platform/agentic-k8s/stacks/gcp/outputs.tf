output "cluster_name" { value = google_container_cluster.main.name }
output "cluster_endpoint" { value = google_container_cluster.main.endpoint }
output "network_id" { value = google_compute_network.main.id }
output "registries" { value = { for k, r in google_artifact_registry_repository.main : k => "${var.region}-docker.pkg.dev/${var.account}/${r.repository_id}" } }
output "buckets" { value = { for k, b in google_storage_bucket.main : k => b.name } }
output "connect" { value = "gcloud container clusters get-credentials ${var.name} --region ${var.region} --project ${var.account}" }
