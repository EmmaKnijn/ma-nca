output "k8s_token" {
  value     = local.k8s_token
  sensitive = true
}

output "freeipa_servers" {
  description = "Map of FreeIPA server names to their static VLAN 106 IPv4 addresses"
  value       = { for _, srv in local.freeipa_servers : srv.name => srv.ip }
}
