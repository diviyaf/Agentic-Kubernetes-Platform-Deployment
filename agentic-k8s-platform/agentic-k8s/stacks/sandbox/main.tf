# A pretend cloud built from Terraform's own no-op resource. It shows real plans, applies and drift without an account.
terraform { required_version = ">= 1.10" }

resource "terraform_data" "network" { input = { cidr = var.network_cidr, zones = var.zones } }

resource "terraform_data" "cluster" {
  input = { name = var.name, version = var.kubernetes_version, private = var.private_endpoint, network = terraform_data.network.id }
}

resource "terraform_data" "pool" {
  for_each = var.node_pools
  input    = merge(each.value, { cluster = terraform_data.cluster.id })
}

resource "terraform_data" "bucket" {
  for_each = var.buckets
  input    = "${var.name}-${each.key}-${local.suffix}"
}
