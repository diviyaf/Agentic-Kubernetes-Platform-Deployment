terraform {
  required_version = ">= 1.10"
  required_providers {
    google = { source = "hashicorp/google", version = "~> 8.12" }
  }
}

provider "google" {
  project        = var.account
  region         = var.region
  default_labels = local.labels
}

data "google_project" "main" { project_id = var.account }

data "google_compute_zones" "up" {
  region = var.region
  status = "UP"
}

locals {
  labels = { for k, v in var.tags : k => lower(replace(v, "/[^a-zA-Z0-9_-]/", "-")) }
  zones  = slice(sort(data.google_compute_zones.up.names), 0, var.zones)
}

resource "google_compute_network" "main" {
  name                    = var.name
  auto_create_subnetworks = false
}

resource "google_compute_subnetwork" "nodes" {
  name                     = "${var.name}-nodes"
  network                  = google_compute_network.main.id
  region                   = var.region
  ip_cidr_range            = cidrsubnet(var.network_cidr, 2, 0)
  private_ip_google_access = true
  log_config {
    aggregation_interval = "INTERVAL_5_SEC"
    flow_sampling        = 1
    metadata             = "INCLUDE_ALL_METADATA"
  }
  secondary_ip_range {
    range_name    = "pods"
    ip_cidr_range = var.pod_cidr
  }
  secondary_ip_range {
    range_name    = "services"
    ip_cidr_range = var.service_cidr
  }
}

resource "google_compute_router" "main" {
  name    = var.name
  network = google_compute_network.main.id
  region  = var.region
}

resource "google_compute_router_nat" "main" {
  name                               = var.name
  router                             = google_compute_router.main.name
  region                             = var.region
  nat_ip_allocate_option             = "AUTO_ONLY"
  source_subnetwork_ip_ranges_to_nat = "ALL_SUBNETWORKS_ALL_IP_RANGES"
}

# ---- a customer key for Kubernetes secrets and disks ----
resource "google_project_service" "needed" {
  for_each           = toset(["cloudkms.googleapis.com", "containerscanning.googleapis.com", "containersecurity.googleapis.com"])
  service            = each.key
  disable_on_destroy = false
}

resource "google_kms_key_ring" "main" {
  name       = var.name
  location   = var.region
  depends_on = [google_project_service.needed]
}

resource "google_kms_crypto_key" "main" {
  name            = "cluster"
  key_ring        = google_kms_key_ring.main.id
  rotation_period = "7776000s" # 90 days
}

resource "google_kms_crypto_key_iam_member" "use" {
  for_each      = toset(["container-engine-robot", "compute-system"]) # Google's own agents for GKE and for disks
  crypto_key_id = google_kms_crypto_key.main.id
  role          = "roles/cloudkms.cryptoKeyEncrypterDecrypter"
  member        = "serviceAccount:service-${data.google_project.main.number}@${each.key}.iam.gserviceaccount.com"
}

resource "google_service_account" "node" {
  account_id   = "akp-${local.suffix}-node"
  display_name = "${var.name} nodes"
}

resource "google_project_iam_member" "node" {
  project = var.account
  role    = "roles/container.defaultNodeServiceAccount"
  member  = "serviceAccount:${google_service_account.node.email}"
}

resource "google_container_cluster" "main" {
  name                        = var.name
  location                    = var.region # a regional control plane
  node_locations              = local.zones
  network                     = google_compute_network.main.id
  subnetwork                  = google_compute_subnetwork.nodes.id
  min_master_version          = var.kubernetes_version
  datapath_provider           = "ADVANCED_DATAPATH" # enforces network policies
  enable_shielded_nodes       = true
  enable_intranode_visibility = true
  remove_default_node_pool    = true
  initial_node_count          = 1
  deletion_protection         = var.deletion_protection

  release_channel { channel = "REGULAR" }
  database_encryption {
    state    = "ENCRYPTED"
    key_name = google_kms_crypto_key.main.id
  }
  logging_config { enable_components = ["SYSTEM_COMPONENTS", "WORKLOADS", "APISERVER", "CONTROLLER_MANAGER", "SCHEDULER"] }
  monitoring_config { enable_components = ["SYSTEM_COMPONENTS"] }
  security_posture_config {
    mode               = "BASIC"
    vulnerability_mode = "VULNERABILITY_BASIC"
  }
  master_auth {
    client_certificate_config { issue_client_certificate = false }
  }
  dynamic "authenticator_groups_config" {
    for_each = var.admins == "" ? [] : [var.admins]
    content { security_group = authenticator_groups_config.value }
  }
  workload_identity_config { workload_pool = "${var.account}.svc.id.goog" }
  gateway_api_config { channel = "CHANNEL_STANDARD" }
  ip_allocation_policy {
    cluster_secondary_range_name  = "pods"
    services_secondary_range_name = "services"
  }
  private_cluster_config {
    enable_private_nodes    = true
    enable_private_endpoint = var.private_endpoint
  }
  master_authorized_networks_config {
    dynamic "cidr_blocks" {
      for_each = var.private_endpoint ? [var.network_cidr] : var.allowed_cidrs
      content { cidr_block = cidr_blocks.value }
    }
  }
  node_config { # the first pool, deleted at once
    service_account   = google_service_account.node.email
    image_type        = "COS_CONTAINERD"
    boot_disk_kms_key = google_kms_crypto_key.main.id
    workload_metadata_config { mode = "GKE_METADATA" }
    shielded_instance_config {
      enable_secure_boot          = true
      enable_integrity_monitoring = true
    }
  }
  lifecycle { ignore_changes = [node_config, min_master_version] } # the release channel upgrades it
  depends_on = [google_kms_crypto_key_iam_member.use]
}

resource "google_project_iam_member" "admins" { # lets the groups fetch credentials; Kubernetes RBAC decides the rest
  count   = var.admins == "" ? 0 : 1
  project = var.account
  role    = "roles/container.clusterViewer"
  member  = "group:${var.admins}"
}

resource "google_container_node_pool" "pool" {
  for_each       = var.node_pools
  name           = each.key
  cluster        = google_container_cluster.main.id
  node_locations = local.zones

  # Totals across zones, so min and max mean the same as on the other clouds.
  initial_node_count = ceil(each.value.min / var.zones)
  autoscaling {
    total_min_node_count = each.value.min
    total_max_node_count = each.value.max
    location_policy      = each.value.spot ? "ANY" : "BALANCED"
  }
  management {
    auto_repair  = true
    auto_upgrade = true
  }
  node_config {
    machine_type      = each.value.machine_type
    image_type        = "COS_CONTAINERD"
    boot_disk_kms_key = google_kms_crypto_key.main.id
    spot              = each.value.spot
    disk_size_gb      = each.value.disk_gb
    disk_type         = "pd-balanced"
    service_account   = google_service_account.node.email
    oauth_scopes      = ["https://www.googleapis.com/auth/cloud-platform"]
    labels            = each.value.labels
    dynamic "taint" {
      for_each = each.value.taints
      content {
        key    = taint.value.key
        value  = taint.value.value
        effect = { NoSchedule = "NO_SCHEDULE", PreferNoSchedule = "PREFER_NO_SCHEDULE", NoExecute = "NO_EXECUTE" }[taint.value.effect]
      }
    }
    workload_metadata_config { mode = "GKE_METADATA" }
    shielded_instance_config {
      enable_secure_boot          = true
      enable_integrity_monitoring = true
    }
    kubelet_config { insecure_kubelet_readonly_port_enabled = "FALSE" }
  }
  lifecycle { ignore_changes = [initial_node_count] }
  depends_on = [google_project_iam_member.node]
}

resource "google_artifact_registry_repository" "main" {
  for_each      = var.registries
  repository_id = "${var.name}-${each.key}"
  location      = var.region
  format        = "DOCKER"
  docker_config { immutable_tags = true }
  vulnerability_scanning_config { enablement_config = "INHERITED" }
  depends_on = [google_project_service.needed]
}

resource "google_artifact_registry_repository_iam_member" "pull" {
  for_each   = var.registries
  repository = google_artifact_registry_repository.main[each.key].name
  location   = var.region
  role       = "roles/artifactregistry.reader"
  member     = "serviceAccount:${google_service_account.node.email}"
}

resource "google_storage_bucket" "main" {
  for_each                    = var.buckets
  name                        = "${var.name}-${each.key}-${local.suffix}"
  location                    = var.region
  uniform_bucket_level_access = true
  public_access_prevention    = "enforced"
  force_destroy               = !var.deletion_protection
  versioning { enabled = true }
}
