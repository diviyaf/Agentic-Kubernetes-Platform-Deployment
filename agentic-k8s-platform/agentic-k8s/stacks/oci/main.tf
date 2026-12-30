terraform {
  required_version = ">= 1.12" # first version with the oci state backend
  required_providers {
    oci = { source = "oracle/oci", version = "~> 10.1" }
  }
}

provider "oci" { region = var.region }

data "oci_identity_availability_domains" "up" { compartment_id = var.account }
data "oci_objectstorage_namespace" "main" { compartment_id = var.account }

data "oci_core_services" "all" {
  filter {
    name   = "name"
    values = ["All .* Services In Oracle Services Network"]
    regex  = true
  }
}

data "oci_containerengine_node_pool_option" "images" {
  node_pool_option_id   = "all"
  compartment_id        = var.account
  node_pool_k8s_version = var.kubernetes_version
  node_pool_os_arch     = "X86_64"
}

locals {
  # Many regions have one availability domain. OKE then spreads nodes over its three fault domains.
  zones   = slice(data.oci_identity_availability_domains.up.availability_domains[*].name, 0, min(var.zones, length(data.oci_identity_availability_domains.up.availability_domains)))
  version = trimprefix(var.kubernetes_version, "v")
  image   = [for s in data.oci_containerengine_node_pool_option.images.sources : s.image_id if strcontains(s.source_name, "OKE-${local.version}-") && !strcontains(s.source_name, "GPU") && !strcontains(s.source_name, "aarch64")][0]
  subnets = {
    api   = { cidr = cidrsubnet(var.network_cidr, 12, 4080), public = !var.private_endpoint }
    lb    = { cidr = cidrsubnet(var.network_cidr, 8, 192), public = true }
    nodes = { cidr = cidrsubnet(var.network_cidr, 4, 8), public = false }
    pods  = { cidr = cidrsubnet(var.network_cidr, 1, 0), public = false } # pods use network addresses here
  }
}

# ---- network ----
resource "oci_core_vcn" "main" {
  compartment_id = var.account
  display_name   = var.name
  cidr_blocks    = [var.network_cidr]
  dns_label      = "akp${local.suffix}"
  freeform_tags  = var.tags
}

resource "oci_core_internet_gateway" "main" {
  compartment_id = var.account
  vcn_id         = oci_core_vcn.main.id
  freeform_tags  = var.tags
}

resource "oci_core_nat_gateway" "main" {
  compartment_id = var.account
  vcn_id         = oci_core_vcn.main.id
  freeform_tags  = var.tags
}

resource "oci_core_service_gateway" "main" {
  compartment_id = var.account
  vcn_id         = oci_core_vcn.main.id
  freeform_tags  = var.tags
  services { service_id = data.oci_core_services.all.services[0].id }
}

resource "oci_core_route_table" "public" {
  compartment_id = var.account
  vcn_id         = oci_core_vcn.main.id
  freeform_tags  = var.tags
  route_rules {
    destination       = "0.0.0.0/0"
    network_entity_id = oci_core_internet_gateway.main.id
  }
}

resource "oci_core_route_table" "private" {
  compartment_id = var.account
  vcn_id         = oci_core_vcn.main.id
  freeform_tags  = var.tags
  route_rules {
    destination       = "0.0.0.0/0"
    network_entity_id = oci_core_nat_gateway.main.id
  }
  route_rules {
    destination       = data.oci_core_services.all.services[0].cidr_block
    destination_type  = "SERVICE_CIDR_BLOCK"
    network_entity_id = oci_core_service_gateway.main.id
  }
}

resource "oci_core_security_list" "none" { # rules live in the security groups below
  compartment_id = var.account
  vcn_id         = oci_core_vcn.main.id
  freeform_tags  = var.tags
}

resource "oci_core_subnet" "main" {
  for_each                   = local.subnets
  compartment_id             = var.account
  vcn_id                     = oci_core_vcn.main.id
  display_name               = "${var.name}-${each.key}"
  dns_label                  = each.key
  cidr_block                 = each.value.cidr
  prohibit_public_ip_on_vnic = !each.value.public
  route_table_id             = each.value.public ? oci_core_route_table.public.id : oci_core_route_table.private.id
  security_list_ids          = [oci_core_security_list.none.id]
  freeform_tags              = var.tags
}

resource "oci_core_network_security_group" "main" {
  for_each       = toset(["cluster", "lb"])
  compartment_id = var.account
  vcn_id         = oci_core_vcn.main.id
  display_name   = "${var.name}-${each.key}"
  freeform_tags  = var.tags
}

locals {
  rules = merge(
    { for g in ["cluster", "lb"] : "${g}-out" => { group = g, direction = "EGRESS", peer = "0.0.0.0/0", port = null } },
    { cluster-internal = { group = "cluster", direction = "INGRESS", peer = var.network_cidr, port = null } },
    { for p in [80, 443] : "lb-${p}" => { group = "lb", direction = "INGRESS", peer = "0.0.0.0/0", port = p } },
    { for c in var.private_endpoint ? [] : var.allowed_cidrs : "api-${c}" => { group = "cluster", direction = "INGRESS", peer = c, port = 6443 } },
  )
}

resource "oci_core_network_security_group_security_rule" "main" {
  for_each                  = local.rules
  network_security_group_id = oci_core_network_security_group.main[each.value.group].id
  direction                 = each.value.direction
  protocol                  = each.value.port == null ? "all" : "6"
  source                    = each.value.direction == "INGRESS" ? each.value.peer : null
  source_type               = each.value.direction == "INGRESS" ? "CIDR_BLOCK" : null
  destination               = each.value.direction == "EGRESS" ? each.value.peer : null
  destination_type          = each.value.direction == "EGRESS" ? "CIDR_BLOCK" : null
  dynamic "tcp_options" {
    for_each = each.value.port == null ? [] : [each.value.port]
    content {
      destination_port_range {
        min = tcp_options.value
        max = tcp_options.value
      }
    }
  }
}

# ---- a customer key for Kubernetes secrets and files, and flow logs ----
resource "oci_kms_vault" "main" {
  compartment_id = var.account
  display_name   = var.name
  vault_type     = "DEFAULT"
  freeform_tags  = var.tags
}

resource "oci_kms_key" "main" {
  compartment_id      = var.account
  display_name        = var.name
  management_endpoint = oci_kms_vault.main.management_endpoint
  protection_mode     = "HSM"
  freeform_tags       = var.tags
  key_shape {
    algorithm = "AES"
    length    = 32
  }
}

resource "oci_identity_policy" "key" {
  compartment_id = var.account
  name           = "${var.name}-key"
  description    = "Lets this cluster and Object Storage use the key"
  freeform_tags  = var.tags
  statements = [
    "Allow any-user to use keys in compartment id ${var.account} where ALL {request.principal.type='cluster', target.key.id='${oci_kms_key.main.id}'}",
    "Allow service objectstorage-${var.region} to use keys in compartment id ${var.account} where target.key.id='${oci_kms_key.main.id}'",
  ]
}

resource "oci_logging_log_group" "main" {
  compartment_id = var.account
  display_name   = var.name
  freeform_tags  = var.tags
}

resource "oci_logging_log" "flow" {
  for_each           = local.subnets
  display_name       = "${var.name}-flow-${each.key}"
  log_group_id       = oci_logging_log_group.main.id
  log_type           = "SERVICE"
  is_enabled         = true
  retention_duration = 180 # the longest OCI keeps them
  freeform_tags      = var.tags
  configuration {
    compartment_id = var.account
    source {
      source_type = "OCISERVICE"
      service     = "flowlogs"
      resource    = oci_core_subnet.main[each.key].id
      category    = "all"
    }
  }
}

# ---- cluster ----
resource "oci_containerengine_cluster" "main" {
  compartment_id     = var.account
  vcn_id             = oci_core_vcn.main.id
  name               = var.name
  kubernetes_version = var.kubernetes_version
  type               = "ENHANCED_CLUSTER"
  kms_key_id         = oci_kms_key.main.id
  freeform_tags      = var.tags
  cluster_pod_network_options { cni_type = "OCI_VCN_IP_NATIVE" }
  endpoint_config {
    is_public_ip_enabled = !var.private_endpoint
    subnet_id            = oci_core_subnet.main["api"].id
    nsg_ids              = [oci_core_network_security_group.main["cluster"].id]
  }
  options {
    service_lb_subnet_ids = [oci_core_subnet.main["lb"].id]
    kubernetes_network_config { services_cidr = var.service_cidr }
  }
  depends_on = [oci_identity_policy.key]
}

resource "oci_identity_policy" "admins" {
  count          = var.admins == "" ? 0 : 1
  compartment_id = var.account
  name           = "${var.name}-admins"
  description    = "The one group that administers this cluster"
  freeform_tags  = var.tags
  statements     = ["Allow group id ${var.admins} to manage clusters in compartment id ${var.account} where target.cluster.id='${oci_containerengine_cluster.main.id}'"]
}

resource "oci_containerengine_node_pool" "pool" {
  for_each           = var.node_pools
  compartment_id     = var.account
  cluster_id         = oci_containerengine_cluster.main.id
  name               = each.key
  kubernetes_version = var.kubernetes_version
  node_shape         = each.value.machine_type
  freeform_tags      = var.tags

  node_shape_config {
    ocpus         = each.value.vcpu / 2 # one OCPU is two vCPU
    memory_in_gbs = each.value.memory_gb
  }
  node_source_details {
    source_type             = "IMAGE"
    image_id                = local.image
    boot_volume_size_in_gbs = each.value.disk_gb
  }
  # Node pools have no taint setting, so the kubelet registers them.
  node_metadata = length(each.value.taints) == 0 ? {} : { user_data = base64encode(<<-EOT
    #!/bin/bash
    curl --fail -H "Authorization: Bearer Oracle" -L0 http://169.254.169.254/opc/v2/instance/metadata/oke_init_script | base64 --decode > /var/run/oke-init.sh
    bash /var/run/oke-init.sh --kubelet-extra-args "--register-with-taints=${join(",", [for t in each.value.taints : "${t.key}=${t.value}:${t.effect}"])}"
  EOT
  ) }
  dynamic "initial_node_labels" {
    for_each = each.value.labels
    content {
      key   = initial_node_labels.key
      value = initial_node_labels.value
    }
  }
  node_config_details {
    size                                = each.value.min
    is_pv_encryption_in_transit_enabled = true
    nsg_ids                             = [oci_core_network_security_group.main["cluster"].id]
    dynamic "placement_configs" {
      for_each = local.zones
      content {
        availability_domain = placement_configs.value
        subnet_id           = oci_core_subnet.main["nodes"].id
        dynamic "preemptible_node_config" {
          for_each = each.value.spot ? [1] : []
          content {
            preemption_action { type = "TERMINATE" }
          }
        }
      }
    }
    node_pool_pod_network_option_details {
      cni_type       = "OCI_VCN_IP_NATIVE"
      pod_subnet_ids = [oci_core_subnet.main["pods"].id]
      pod_nsg_ids    = [oci_core_network_security_group.main["cluster"].id]
    }
  }
  lifecycle { ignore_changes = [node_config_details[0].size] } # the autoscaler owns this
}

resource "oci_identity_policy" "autoscaler" {
  compartment_id = var.account
  name           = "${var.name}-autoscaler"
  description    = "Lets the cluster autoscaler resize node pools"
  freeform_tags  = var.tags
  statements = [for verb in ["manage cluster-node-pools", "manage instance-family", "use subnets", "read virtual-network-family", "use vnics", "inspect compartments"] :
    "Allow any-user to ${verb} in compartment id ${var.account} where ALL {request.principal.type='workload', request.principal.namespace='kube-system', request.principal.service_account='cluster-autoscaler', request.principal.cluster_id='${oci_containerengine_cluster.main.id}'}"
  ]
}

resource "oci_containerengine_addon" "autoscaler" {
  cluster_id                       = oci_containerengine_cluster.main.id
  addon_name                       = "ClusterAutoscaler"
  remove_addon_resources_on_delete = true
  configurations {
    key   = "authType"
    value = "workload"
  }
  configurations {
    key   = "nodes"
    value = join(", ", [for k, p in var.node_pools : "${p.min}:${p.max}:${oci_containerengine_node_pool.pool[k].id}"])
  }
  depends_on = [oci_identity_policy.autoscaler]
}

# ---- images and files ----
resource "oci_artifacts_container_repository" "main" {
  for_each       = var.registries
  compartment_id = var.account
  display_name   = "${var.name}/${each.key}"
  is_immutable   = true
}

resource "oci_vulnerability_scanning_container_scan_recipe" "main" {
  compartment_id = var.account
  display_name   = var.name
  freeform_tags  = var.tags
  scan_settings { scan_level = "STANDARD" }
}

resource "oci_vulnerability_scanning_container_scan_target" "main" {
  count                    = length(var.registries) > 0 ? 1 : 0
  compartment_id           = var.account
  display_name             = var.name
  container_scan_recipe_id = oci_vulnerability_scanning_container_scan_recipe.main.id
  freeform_tags            = var.tags
  target_registry {
    compartment_id = var.account
    type           = "OCIR"
    repositories   = [for r in oci_artifacts_container_repository.main : r.display_name]
  }
}

resource "oci_objectstorage_bucket" "main" {
  for_each       = var.buckets
  compartment_id = var.account
  namespace      = data.oci_objectstorage_namespace.main.namespace
  name           = "${var.name}-${each.key}-${local.suffix}"
  versioning     = "Enabled"
  access_type    = "NoPublicAccess"
  kms_key_id     = oci_kms_key.main.id
  depends_on     = [oci_identity_policy.key]
  freeform_tags  = var.tags
}
