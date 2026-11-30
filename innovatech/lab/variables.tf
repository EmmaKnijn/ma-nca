variable "pm_api_url" {
  type        = string
  description = "Proxmox API URL (e.g., https://192.168.1.100:8006/api2/json)"
}

variable "pm_api_token" {
  type        = string
  description = "Proxmox API Token (Format: user@realm!token_id=00000000-0000-0000-0000-000000000000)"
  sensitive   = true
}

variable "vm_user_password" {
  description = "Password for the VM user"
  type        = string
  sensitive   = true
}

variable "vm_user_ssh_key" {
  description = "SSH key for the VM user"
  type        = string
  sensitive   = true
}

variable "freeipa_domain" {
  description = "DNS domain managed authoritatively by FreeIPA"
  type        = string
  default     = "ipa.innovatech.internal"
}

variable "rocky9_cloud_image_url" {
  description = "Pinned Rocky Linux 9 GenericCloud qcow2 image URL for FreeIPA servers"
  type        = string
  default     = "https://dl.rockylinux.org/vault/rocky/9.6/images/x86_64/Rocky-9-GenericCloud-Base-9.6-20250531.0.x86_64.qcow2"
}

variable "fedora45_cloud_image_url" {
  description = "Pinned Fedora 45 Cloud Base Generic qcow2 image URL for employee KDE workstations"
  type        = string
  default     = "https://dl.fedoraproject.org/pub/fedora/linux/releases/45/Cloud/x86_64/images/Fedora-Cloud-Base-Generic-45-1.4.x86_64.qcow2"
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
