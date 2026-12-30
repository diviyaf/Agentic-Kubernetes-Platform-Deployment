output "cluster_name" { value = oci_containerengine_cluster.main.name }
output "cluster_endpoint" { value = var.private_endpoint ? oci_containerengine_cluster.main.endpoints[0].private_endpoint : oci_containerengine_cluster.main.endpoints[0].public_endpoint }
output "network_id" { value = oci_core_vcn.main.id }
output "registries" { value = { for k, r in oci_artifacts_container_repository.main : k => "ocir.${var.region}.oci.oraclecloud.com/${data.oci_objectstorage_namespace.main.namespace}/${r.display_name}" } }
output "buckets" { value = { for k, b in oci_objectstorage_bucket.main : k => b.name } }
output "connect" { value = "oci ce cluster create-kubeconfig --cluster-id ${oci_containerengine_cluster.main.id} --region ${var.region} --token-version 2.0.0 --kube-endpoint ${var.private_endpoint ? "PRIVATE_ENDPOINT" : "PUBLIC_ENDPOINT"}" }
