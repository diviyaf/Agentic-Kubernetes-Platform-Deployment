output "cluster_name" { value = terraform_data.cluster.output.name }
output "cluster_endpoint" { value = "https://sandbox.invalid" }
output "network_id" { value = terraform_data.network.id }
output "registries" { value = { for r in var.registries : r => "sandbox.invalid/${r}" } }
output "buckets" { value = { for k, b in terraform_data.bucket : k => b.output } }
output "connect" { value = "echo 'The sandbox has no real cluster'" }
