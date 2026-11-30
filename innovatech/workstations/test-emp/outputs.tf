output "workstation_vm_id" {
  description = "Proxmox VM ID of the test employee workstation"
  value       = proxmox_virtual_environment_vm.workstation.vm_id
}

output "workstation_fqdn" {
  description = "Enrolled FreeIPA FQDN of the test employee workstation"
  value       = local.fqdn
}

output "workstation_ipv4_addresses" {
  description = "IPv4 addresses reported by QEMU guest agent"
  value       = proxmox_virtual_environment_vm.workstation.ipv4_addresses
}
