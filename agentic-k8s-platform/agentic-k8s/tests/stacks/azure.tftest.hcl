mock_provider "azapi" {
  mock_resource "azapi_resource" { defaults = { output = { properties = { keyUriWithVersion = "https://akp.vault.azure.net/keys/k/00000000000000000000000000000001" } } } }
}
mock_provider "azurerm" {
  mock_resource "azurerm_resource_group" { defaults = { id = "/subscriptions/12345678-1234-9876-4563-123456789012/resourceGroups/rg" } }
  mock_resource "azurerm_virtual_network" { defaults = { id = "/subscriptions/12345678-1234-9876-4563-123456789012/resourceGroups/rg/providers/Microsoft.Network/virtualNetworks/v" } }
  mock_resource "azurerm_subnet" { defaults = { id = "/subscriptions/12345678-1234-9876-4563-123456789012/resourceGroups/rg/providers/Microsoft.Network/virtualNetworks/v/subnets/s" } }
  mock_resource "azurerm_user_assigned_identity" { defaults = { id = "/subscriptions/12345678-1234-9876-4563-123456789012/resourceGroups/rg/providers/Microsoft.ManagedIdentity/userAssignedIdentities/i", principal_id = "11111111-1111-1111-1111-111111111111" } }
  mock_resource "azurerm_kubernetes_cluster" { defaults = { id = "/subscriptions/12345678-1234-9876-4563-123456789012/resourceGroups/rg/providers/Microsoft.ContainerService/managedClusters/c" } }
  mock_resource "azurerm_container_registry" { defaults = { id = "/subscriptions/12345678-1234-9876-4563-123456789012/resourceGroups/rg/providers/Microsoft.ContainerRegistry/registries/r" } }
  mock_resource "azurerm_storage_account" { defaults = { id = "/subscriptions/12345678-1234-9876-4563-123456789012/resourceGroups/rg/providers/Microsoft.Storage/storageAccounts/sa" } }
  mock_resource "azurerm_network_security_group" { defaults = { id = "/subscriptions/12345678-1234-9876-4563-123456789012/resourceGroups/rg/providers/Microsoft.Network/networkSecurityGroups/n" } }
  mock_resource "azurerm_key_vault" { defaults = { id = "/subscriptions/12345678-1234-9876-4563-123456789012/resourceGroups/rg/providers/Microsoft.KeyVault/vaults/v" } }
  mock_resource "azurerm_log_analytics_workspace" { defaults = { id = "/subscriptions/12345678-1234-9876-4563-123456789012/resourceGroups/rg/providers/Microsoft.OperationalInsights/workspaces/w" } }
  mock_data "azurerm_client_config" { defaults = { tenant_id = "11111111-1111-1111-1111-111111111111" } }
}
run "secure" {
  command = plan
  assert {
    condition     = azurerm_kubernetes_cluster.main.private_cluster_enabled && azurerm_kubernetes_cluster.main.local_account_disabled && azurerm_kubernetes_cluster.main.workload_identity_enabled
    error_message = "The API must be private, without local accounts, with workload identity"
  }
  assert {
    condition     = azurerm_storage_account.main[0].shared_access_key_enabled == false && azurerm_storage_account.main[0].allow_nested_items_to_be_public == false
    error_message = "Storage must not allow keys or public access"
  }
  assert {
    condition     = length(azurerm_management_lock.main) == 1 && length(azurerm_kubernetes_cluster.main.default_node_pool[0].zones) == 3
    error_message = "Production needs a lock and three zones"
  }
  assert {
    condition     = contains(azurerm_kubernetes_cluster_node_pool.pool["batch"].node_taints, "akp.dev/spot=true:NoSchedule")
    error_message = "Spot pools need a taint"
  }
}
