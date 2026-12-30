mock_provider "google" {
  mock_data "google_project" { defaults = { number = "123456789" } }
  mock_data "google_compute_zones" { defaults = { names = ["a", "b", "c", "f"] } }
}
run "secure" {
  command = plan
  assert {
    condition     = google_container_cluster.main.private_cluster_config[0].enable_private_nodes && google_container_cluster.main.private_cluster_config[0].enable_private_endpoint
    error_message = "Nodes and the API must be private"
  }
  assert {
    condition     = alltrue([for p in google_container_node_pool.pool : p.node_config[0].workload_metadata_config[0].mode == "GKE_METADATA" && p.node_config[0].shielded_instance_config[0].enable_secure_boot])
    error_message = "Nodes need workload identity and secure boot"
  }
  assert {
    condition     = alltrue([for b in google_storage_bucket.main : b.public_access_prevention == "enforced" && !b.force_destroy])
    error_message = "Buckets must not be public or easy to destroy"
  }
  assert {
    condition     = google_container_cluster.main.deletion_protection && length(google_container_cluster.main.node_locations) == 3
    error_message = "Production needs deletion protection and three zones"
  }
  assert {
    condition     = anytrue([for t in google_container_node_pool.pool["batch"].node_config[0].taint : t.key == "akp.dev/spot"])
    error_message = "Spot pools need a taint"
  }
}
