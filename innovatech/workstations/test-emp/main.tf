# ==============================================================================
# Per-Employee Test Workstation Stack (Separate State from innovatech/lab)
# Uses VLAN 106 (DHCP by default; configurable to static in 192.168.106.96/28)
# and enrols into FreeIPA via employee-vm-init.yaml.tftpl on first boot.
# ==============================================================================

locals {
  fqdn = "${var.workstation_hostname}.${var.freeipa_domain}"
}

resource "proxmox_virtual_environment_file" "workstation_init" {
  content_type = "snippets"
  datastore_id = "local"
  node_name    = "pve"

  source_raw {
    file_name = "${var.workstation_hostname}-init.yaml"
    data = templatefile("${path.module}/../../lab/templates/employee-vm-init.yaml.tftpl", {
      hostname    = var.workstation_hostname
      fqdn        = local.fqdn
      domain      = var.freeipa_domain
      realm       = var.freeipa_realm
      ipa_servers = var.freeipa_servers
      ipa_otp     = var.ipa_otp
      password    = var.vm_user_password
      ssh_key     = var.vm_user_ssh_key
    })
  }
}

resource "proxmox_virtual_environment_vm" "workstation" {
  name      = var.workstation_hostname
  node_name = "pve"

  clone {
    vm_id = var.workstation_template_id
    full  = true
  }

  cpu {
    cores   = 2
    sockets = 1
    type    = "host"
  }

  memory {
    dedicated = 4096
  }

  vga {
    type = "virtio"
  }

  disk {
    datastore_id = "local-lvm"
    interface    = "scsi0"
    size         = 30
    iothread     = true
    discard      = "on"
    file_format  = "raw"
  }

  serial_device {}

  scsi_hardware = "virtio-scsi-single"

  network_device {
    bridge   = "vmbr0"
    model    = "virtio"
    vlan_id  = 106
    firewall = false
  }

  agent {
    enabled = true
    timeout = "10s"
  }

  initialization {
    ip_config {
      ipv4 {
        address = var.workstation_ip_address
        gateway = var.workstation_ip_address == "dhcp" ? null : var.workstation_gateway
      }
    }

    dns {
      domain  = var.freeipa_domain
      servers = var.freeipa_dns_ips
    }

    user_data_file_id = proxmox_virtual_environment_file.workstation_init.id
  }
}
