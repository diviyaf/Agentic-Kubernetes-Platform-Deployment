# The contract. Every cloud stack takes exactly these inputs and returns the same outputs (see each outputs.tf).
# akp writes the values from the platform spec, so do not edit tfvars by hand.

variable "name" { type = string }
variable "region" { type = string }
variable "account" { type = string }
variable "admins" { type = string } # who administers the cluster; empty means nobody is named
variable "kubernetes_version" { type = string }
variable "private_endpoint" { type = bool }
variable "allowed_cidrs" { type = list(string) }
variable "network_cidr" { type = string }
variable "pod_cidr" { type = string }
variable "service_cidr" { type = string }
variable "zones" { type = number }
variable "registries" { type = set(string) }
variable "buckets" { type = set(string) }
variable "deletion_protection" { type = bool }
variable "tags" { type = map(string) }

variable "node_pools" {
  type = map(object({
    system       = bool
    machine_type = string
    vcpu         = number
    memory_gb    = number
    min          = number
    max          = number
    spot         = bool
    disk_gb      = number
    labels       = map(string)
    taints       = list(object({ key = string, value = string, effect = string }))
  }))
}

locals {
  # Bucket names are global on every cloud, so a short fingerprint of the account keeps them unique.
  log_days = 365 # audit and flow logs
  suffix   = substr(md5("${var.account}/${var.name}"), 0, 6)
}
