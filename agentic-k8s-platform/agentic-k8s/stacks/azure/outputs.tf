output "cluster_name" { value = azurerm_kubernetes_cluster.main.name }
output "cluster_endpoint" { value = var.private_endpoint ? azurerm_kubernetes_cluster.main.private_fqdn : azurerm_kubernetes_cluster.main.fqdn }
output "network_id" { value = azurerm_virtual_network.main.id }
output "registries" { value = { for r in var.registries : r => "${azurerm_container_registry.main[0].login_server}/${r}" } }
output "buckets" { value = { for k, c in azurerm_storage_container.main : k => "${azurerm_storage_account.main[0].name}/${c.name}" } }
output "connect" { value = "az aks get-credentials --resource-group ${var.name} --name ${var.name}" }
