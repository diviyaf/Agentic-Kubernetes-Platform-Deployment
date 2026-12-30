terraform {
  required_version = ">= 1.10"
  required_providers {
    azurerm = { source = "hashicorp/azurerm", version = "~> 5.16" }
    azapi   = { source = "azure/azapi", version = "~> 2.14" }
  }
}

provider "azurerm" {
  subscription_id     = var.account
  storage_use_azuread = true
  features {}
}

provider "azapi" { subscription_id = var.account }

data "azurerm_client_config" "me" {}

locals {
  zones   = slice(["1", "2", "3"], 0, var.zones)
  compact = replace(var.name, "-", "")
  system  = one([for k, p in var.node_pools : k if p.system])
  others  = { for k, p in var.node_pools : k => p if !p.system }
}

resource "azurerm_resource_group" "main" {
  name     = var.name
  location = var.region
  tags     = var.tags
}

resource "azurerm_virtual_network" "main" {
  name                = var.name
  location            = azurerm_resource_group.main.location
  resource_group_name = azurerm_resource_group.main.name
  address_space       = [var.network_cidr]
  tags                = var.tags
}

resource "azurerm_subnet" "nodes" {
  name                 = "nodes"
  resource_group_name  = azurerm_resource_group.main.name
  virtual_network_name = azurerm_virtual_network.main.name
  address_prefixes     = [cidrsubnet(var.network_cidr, 2, 0)]
  service_endpoint { service = "Microsoft.Storage" }
}

resource "azurerm_network_security_group" "nodes" { # the default rules refuse everything else from the internet
  name                = "${var.name}-nodes"
  location            = azurerm_resource_group.main.location
  resource_group_name = azurerm_resource_group.main.name
  tags                = var.tags
}

resource "azurerm_network_security_rule" "web" {
  name                        = "web-to-load-balancers"
  resource_group_name         = azurerm_resource_group.main.name
  network_security_group_name = azurerm_network_security_group.nodes.name
  priority                    = 200
  direction                   = "Inbound"
  access                      = "Allow"
  protocol                    = "Tcp"
  source_address_prefix       = "Internet"
  source_port_range           = "*"
  destination_address_prefix  = "*"
  destination_port_ranges     = ["80", "443"]
}

resource "azurerm_subnet_network_security_group_association" "nodes" {
  subnet_id                 = azurerm_subnet.nodes.id
  network_security_group_id = azurerm_network_security_group.nodes.id
}

resource "azurerm_user_assigned_identity" "cluster" {
  name                = "${var.name}-cluster"
  location            = azurerm_resource_group.main.location
  resource_group_name = azurerm_resource_group.main.name
  tags                = var.tags
}

resource "azurerm_user_assigned_identity" "node" { # nodes can pull images, and nothing more
  name                = "${var.name}-node"
  location            = azurerm_resource_group.main.location
  resource_group_name = azurerm_resource_group.main.name
  tags                = var.tags
}

resource "azurerm_role_assignment" "assign_node_identity" {
  scope                = azurerm_user_assigned_identity.node.id
  role_definition_name = "Managed Identity Operator"
  principal_id         = azurerm_user_assigned_identity.cluster.principal_id
}

resource "azurerm_role_assignment" "network" {
  scope                = azurerm_subnet.nodes.id
  role_definition_name = "Network Contributor"
  principal_id         = azurerm_user_assigned_identity.cluster.principal_id
}

# ---- a customer key for Kubernetes secrets, and a place for audit logs ----
resource "azurerm_key_vault" "main" {
  name                       = "akp-${local.suffix}"
  location                   = azurerm_resource_group.main.location
  resource_group_name        = azurerm_resource_group.main.name
  tenant_id                  = data.azurerm_client_config.me.tenant_id
  sku_name                   = "premium"
  rbac_authorization_enabled = true
  purge_protection_enabled   = true # losing this key would lose every secret in the cluster
  soft_delete_retention_days = 90
  tags                       = var.tags
}

resource "azurerm_role_assignment" "vault" {
  scope                = azurerm_key_vault.main.id
  role_definition_name = "Key Vault Crypto User"
  principal_id         = azurerm_user_assigned_identity.cluster.principal_id
}

# Made through the management API, so whoever deploys never gets rights to use the key.
resource "azapi_resource" "secrets_key" {
  type                   = "Microsoft.KeyVault/vaults/keys@2023-07-01"
  name                   = "kubernetes-secrets"
  parent_id              = azurerm_key_vault.main.id
  body                   = { properties = { kty = "RSA-HSM", keySize = 3072, keyOps = ["encrypt", "decrypt", "wrapKey", "unwrapKey"] } }
  response_export_values = ["properties.keyUriWithVersion"]
}

resource "azurerm_log_analytics_workspace" "main" {
  name                = var.name
  location            = azurerm_resource_group.main.location
  resource_group_name = azurerm_resource_group.main.name
  sku                 = "PerGB2018"
  retention_in_days   = local.log_days
  tags                = var.tags
}

resource "azurerm_monitor_diagnostic_setting" "cluster" {
  name                           = "control-plane"
  target_resource_id             = azurerm_kubernetes_cluster.main.id
  log_analytics_workspace_id     = azurerm_log_analytics_workspace.main.id
  log_analytics_destination_type = "Dedicated"
  dynamic "enabled_log" {
    for_each = toset(["kube-apiserver", "kube-audit", "kube-audit-admin", "kube-controller-manager", "kube-scheduler", "cluster-autoscaler", "guard"])
    content { category = enabled_log.value }
  }
}

resource "azurerm_kubernetes_cluster" "main" {
  name                      = var.name
  location                  = azurerm_resource_group.main.location
  resource_group_name       = azurerm_resource_group.main.name
  dns_prefix                = var.name
  kubernetes_version        = var.kubernetes_version
  sku_tier                  = "Standard" # has an uptime commitment
  private_cluster_enabled   = var.private_endpoint
  local_account_disabled    = true # people sign in with Entra ID
  oidc_issuer_enabled       = true
  workload_identity_enabled = true
  node_os_upgrade_channel   = "NodeImage"
  tags                      = var.tags

  azure_active_directory_role_based_access_control {
    azure_rbac_enabled = true
    tenant_id          = data.azurerm_client_config.me.tenant_id
  }
  identity {
    type         = "UserAssigned"
    identity_ids = [azurerm_user_assigned_identity.cluster.id]
  }
  kubelet_identity {
    user_assigned_identity_id = azurerm_user_assigned_identity.node.id
    client_id                 = azurerm_user_assigned_identity.node.client_id
    object_id                 = azurerm_user_assigned_identity.node.principal_id
  }
  key_management_service {
    key_vault_key_id         = azapi_resource.secrets_key.output.properties.keyUriWithVersion
    key_vault_network_access = "Public" # reached by identity only; the vault holds no other secret
  }
  node_provisioning_profile { mode = "Manual" }
  network_profile {
    network_plugin      = "azure"
    network_plugin_mode = "overlay"
    network_data_plane  = "cilium"
    network_policy      = "cilium"
    pod_cidr            = var.pod_cidr
    service_cidr        = var.service_cidr
    dns_service_ip      = cidrhost(var.service_cidr, 10)
  }
  dynamic "api_server_access_profile" {
    for_each = var.private_endpoint ? [] : [1]
    content { authorized_ip_ranges = var.allowed_cidrs }
  }
  default_node_pool {
    name                        = local.system
    vm_size                     = var.node_pools[local.system].machine_type
    auto_scaling_enabled        = true
    min_count                   = var.node_pools[local.system].min
    max_count                   = var.node_pools[local.system].max
    os_disk_size_gb             = var.node_pools[local.system].disk_gb
    node_labels                 = var.node_pools[local.system].labels
    vnet_subnet_id              = azurerm_subnet.nodes.id
    zones                       = local.zones
    temporary_name_for_rotation = "rotating"
  }
  lifecycle { ignore_changes = [default_node_pool[0].node_count] }
  depends_on = [azurerm_role_assignment.network, azurerm_role_assignment.assign_node_identity, azurerm_role_assignment.vault, azurerm_subnet_network_security_group_association.nodes]
}

resource "azurerm_role_assignment" "admins" {
  for_each             = var.admins == "" ? toset([]) : toset(["Azure Kubernetes Service RBAC Cluster Admin", "Azure Kubernetes Service Cluster User Role"])
  scope                = azurerm_kubernetes_cluster.main.id
  role_definition_name = each.key
  principal_id         = var.admins
  principal_type       = "Group"
}

resource "azurerm_kubernetes_cluster_node_pool" "pool" {
  for_each              = local.others
  name                  = each.key
  kubernetes_cluster_id = azurerm_kubernetes_cluster.main.id
  orchestrator_version  = var.kubernetes_version
  vm_size               = each.value.machine_type
  auto_scaling_enabled  = true
  min_count             = each.value.min
  max_count             = each.value.max
  os_disk_size_gb       = each.value.disk_gb
  priority              = each.value.spot ? "Spot" : "Regular"
  eviction_policy       = each.value.spot ? "Delete" : null
  spot_max_price        = each.value.spot ? -1 : null
  vnet_subnet_id        = azurerm_subnet.nodes.id
  zones                 = local.zones
  tags                  = var.tags
  # AKS adds these two to spot pools by itself, so they are stated here to avoid false drift.
  node_labels = merge(each.value.labels, each.value.spot ? { "kubernetes.azure.com/scalesetpriority" = "spot" } : {})
  node_taints = concat([for t in each.value.taints : "${t.key}=${t.value}:${t.effect}"], each.value.spot ? ["kubernetes.azure.com/scalesetpriority=spot:NoSchedule"] : [])
  lifecycle { ignore_changes = [node_count] }
}

resource "azurerm_container_registry" "main" { # one registry holds every repository
  count                    = length(var.registries) > 0 ? 1 : 0
  name                     = "${local.compact}${local.suffix}"
  resource_group_name      = azurerm_resource_group.main.name
  location                 = azurerm_resource_group.main.location
  sku                      = "Premium"
  zone_redundancy_enabled  = var.zones > 1
  retention_policy_in_days = 30 # untagged images
  tags                     = var.tags
}

resource "azurerm_role_assignment" "pull" {
  count                = length(azurerm_container_registry.main)
  scope                = azurerm_container_registry.main[0].id
  role_definition_name = "AcrPull"
  principal_id         = azurerm_user_assigned_identity.node.principal_id
}

resource "azurerm_storage_account" "main" { # one account holds every container
  count                           = length(var.buckets) > 0 ? 1 : 0
  name                            = "${substr(local.compact, 0, 18)}${local.suffix}"
  resource_group_name             = azurerm_resource_group.main.name
  location                        = azurerm_resource_group.main.location
  account_tier                    = "Standard"
  account_replication_type        = var.zones > 1 ? "ZRS" : "LRS"
  min_tls_version                 = "TLS1_2"
  allow_nested_items_to_be_public = false
  shared_access_key_enabled       = false
  tags                            = var.tags
  blob_properties {
    versioning_enabled = true
    delete_retention_policy { days = 30 }
    container_delete_retention_policy { days = 30 }
  }
  network_rules { # only the cluster's network, and only with an identity
    default_action             = "Deny"
    bypass                     = ["AzureServices"]
    virtual_network_subnet_ids = [azurerm_subnet.nodes.id]
  }
}

resource "azurerm_storage_container" "main" {
  for_each           = var.buckets
  name               = each.key
  storage_account_id = azurerm_storage_account.main[0].id
}

resource "azurerm_management_lock" "main" {
  count      = var.deletion_protection ? 1 : 0
  name       = "akp-deletion-protection"
  scope      = azurerm_kubernetes_cluster.main.id
  lock_level = "CanNotDelete"
}
