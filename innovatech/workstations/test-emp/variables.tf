variable "pm_api_url" {
  type        = string
  description = "Proxmox API URL"
}

variable "pm_api_token" {
  type        = string
  description = "Proxmox API token"
  sensitive   = true
}

variable "vm_user_password" {
  type        = string
  description = "Break-glass local admin user password"
  sensitive   = true
}

variable "vm_user_ssh_key" {
  type        = string
  description = "Break-glass local admin SSH public key"
  sensitive   = true
}

variable "ipa_otp" {
  type        = string
  description = "One-time host enrolment password returned by `ipa host-add <fqdn> --random`"
  sensitive   = true
}

variable "workstation_hostname" {
  type        = string
  description = "Short hostname for the employee workstation"
  default     = "emp-a1b2c3d4-ws01"
}

variable "freeipa_domain" {
  type        = string
  description = "FreeIPA DNS domain"
  default     = "ipa.innovatech.internal"
}

variable "freeipa_realm" {
  type        = string
  description = "FreeIPA Kerberos realm"
  default     = "IPA.INNOVATECH.INTERNAL"
}

variable "freeipa_servers" {
  type        = list(string)
  description = "FreeIPA server FQDNs [primary, replica]"
  default = [
    "ehv2-prod-ipa-0001.ipa.innovatech.internal",
    "ehv2-prod-ipa-0002.ipa.innovatech.internal",
  ]
}

variable "freeipa_dns_ips" {
  type        = list(string)
  description = "FreeIPA DNS server IPv4 addresses"
  default     = ["192.168.106.211", "192.168.106.212"]
}

variable "workstation_template_id" {
  type        = number
  description = "Proxmox VM template ID for employee workstations"
  default     = 9002
}

variable "workstation_ip_address" {
  type        = string
  description = "IPv4 config on VLAN 106 ('dhcp' or CIDR such as '192.168.106.101/24')"
  default     = "dhcp"
}

variable "workstation_gateway" {
  type        = string
  description = "IPv4 gateway when using a static address (ignored when workstation_ip_address == 'dhcp')"
  default     = "192.168.106.1"
}

variable "pm_ssh_username" {
  description = "SSH user on the Proxmox host (used by the provider for snippet uploads)"
  type        = string
  default     = "root"
}

variable "pm_ssh_private_key" {
  description = "PEM private key for the Proxmox SSH user; empty falls back to the local SSH agent"
  type        = string
  default     = ""
  sensitive   = true
}
