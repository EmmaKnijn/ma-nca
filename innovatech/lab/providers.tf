terraform {
  required_providers {
    proxmox = {
      source  = "bpg/proxmox"
      version = "~> 0.60.0"
    }
    random = {
      source  = "hashicorp/random"
      version = "~> 3.6.0"
    }
  }
  required_version = ">= 1.2"
}

provider "proxmox" {
  endpoint  = var.pm_api_url
  api_token = var.pm_api_token
  insecure  = true

  ssh {
    # CI authenticates with a dedicated key (PM_SSH_PRIVATE_KEY secret);
    # locally an empty key falls back to the SSH agent.
    agent       = var.pm_ssh_private_key == ""
    username    = var.pm_ssh_username
    private_key = var.pm_ssh_private_key == "" ? null : var.pm_ssh_private_key
  }
}