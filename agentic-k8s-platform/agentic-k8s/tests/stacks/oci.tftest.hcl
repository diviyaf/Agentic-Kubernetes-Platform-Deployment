mock_provider "oci" {
  mock_resource "oci_containerengine_cluster" {
    defaults = { endpoints = [{ private_endpoint = "10.0.0.1:6443", public_endpoint = "", kubernetes = "", vcn_hostname_endpoint = "", ipv6endpoint = "" }] }
  }
  mock_data "oci_identity_availability_domains" {
    defaults = { availability_domains = [{ name = "AD-1", id = "1", compartment_id = "c" }] }
  }
  mock_data "oci_core_services" {
    defaults = { services = [{ id = "s", cidr_block = "all-services", name = "All", description = "" }] }
  }
  mock_data "oci_containerengine_node_pool_option" {
    defaults = { sources = [
      { image_id = "arm", source_name = "Oracle-Linux-8.10-aarch64-2026.11.30-0-OKE-1.36.6-1", source_type = "IMAGE" },
      { image_id = "x86", source_name = "Oracle-Linux-8.10-2026.11.30-0-OKE-1.36.6-1", source_type = "IMAGE" },
    ] }
  }
}
run "secure" {
  command = plan
  assert {
    condition     = oci_containerengine_cluster.main.endpoint_config[0].is_public_ip_enabled == false && oci_core_subnet.main["nodes"].prohibit_public_ip_on_vnic && oci_core_subnet.main["pods"].prohibit_public_ip_on_vnic
    error_message = "The API, nodes and pods must be private"
  }
  assert {
    condition     = !anytrue([for k, r in oci_core_network_security_group_security_rule.main : r.direction == "INGRESS" && r.source == "0.0.0.0/0" && !startswith(k, "lb-")])
    error_message = "Only the load balancer may accept traffic from the internet"
  }
  assert {
    condition     = alltrue([for b in oci_objectstorage_bucket.main : b.access_type == "NoPublicAccess"])
    error_message = "Buckets must not be public"
  }
  assert {
    condition     = oci_containerengine_node_pool.pool["general"].node_source_details[0].image_id == "x86" && oci_containerengine_node_pool.pool["general"].node_shape_config[0].ocpus == 4
    error_message = "Wrong node image, or OCPUs not converted from vCPU"
  }
  assert {
    condition     = strcontains(base64decode(oci_containerengine_node_pool.pool["batch"].node_metadata.user_data), "akp.dev/spot=true:NoSchedule")
    error_message = "Spot pools need a taint"
  }
}
