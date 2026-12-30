mock_provider "aws" {
  mock_resource "aws_iam_role" { defaults = { arn = "arn:aws:iam::123456789012:role/r" } }
  mock_resource "aws_launch_template" { defaults = { id = "lt-0123456789abcdef0", latest_version = 1 } }
  mock_resource "aws_kms_key" { defaults = { arn = "arn:aws:kms:ap-south-1:123456789012:key/k" } }
  mock_resource "aws_cloudwatch_log_group" { defaults = { arn = "arn:aws:logs:ap-south-1:123456789012:log-group:g" } }
  mock_resource "aws_eks_cluster" { defaults = { arn = "arn:aws:eks:ap-south-1:123456789012:cluster/c" } }
  mock_data "aws_availability_zones" { defaults = { names = ["a", "b", "c"] } }
}
run "secure" {
  command = plan
  assert {
    condition     = aws_eks_cluster.main.vpc_config[0].endpoint_public_access == false
    error_message = "The API must be private"
  }
  assert {
    condition     = alltrue([for t in aws_launch_template.pool : t.metadata_options[0].http_tokens == "required" && t.metadata_options[0].http_put_response_hop_limit == 1 && t.block_device_mappings[0].ebs[0].encrypted == "true"])
    error_message = "Nodes need IMDSv2, a hop limit of 1 and encrypted disks"
  }
  assert {
    condition     = alltrue([for b in aws_s3_bucket_public_access_block.main : b.block_public_policy && b.restrict_public_buckets])
    error_message = "Buckets must not be public"
  }
  assert {
    condition     = aws_eks_cluster.main.deletion_protection && length(aws_nat_gateway.main) == 3
    error_message = "Production needs deletion protection and a NAT gateway in every zone"
  }
  assert {
    condition     = anytrue([for t in aws_eks_node_group.pool["batch"].taint : t.key == "akp.dev/spot"])
    error_message = "Spot pools need a taint"
  }
}
