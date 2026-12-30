output "cluster_name" { value = aws_eks_cluster.main.name }
output "cluster_endpoint" { value = aws_eks_cluster.main.endpoint }
output "network_id" { value = aws_vpc.main.id }
output "registries" { value = { for k, r in aws_ecr_repository.main : k => r.repository_url } }
output "buckets" { value = { for k, b in aws_s3_bucket.main : k => b.bucket } }
output "connect" { value = "aws eks update-kubeconfig --region ${var.region} --name ${var.name}" }
