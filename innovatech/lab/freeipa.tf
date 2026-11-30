# ==============================================================================
# FreeIPA Identity Infrastructure (Primary + Replica on Rocky Linux 9)
# Spec: REQ-NCA-P3-01..13 (D1: ipa.innovatech.internal, D3: Rocky 9, D4: VLAN 106)
# ==============================================================================

locals {
  freeipa_servers = {
    "ipa1" = {
      name = "ehv2-prod-ipa-0001"
      ip   = "192.168.106.211"
      role = "primary"
    }
    "ipa2" = {
      name = "ehv2-prod-ipa-0002"
      ip   = "192.168.106.212"
      role = "replica"
    }
  }
}

# Pull a pinned Rocky Linux 9 GenericCloud image into Proxmox storage.
# Pinned to the immutable vault snapshot (not "latest") for reproducibility.
resource "proxmox_virtual_environment_download_file" "rocky9_cloud_image" {
  content_type = "iso"
  datastore_id = "local"
  node_name    = "pve"
  url          = var.rocky9_cloud_image_url
  file_name    = "Rocky-9-GenericCloud-Base-9.6-20250531.0.x86_64.img" # renamed so Proxmox accepts it under the iso content type
  overwrite    = false
}

resource "proxmox_virtual_environment_vm" "rocky9_template" {
  name      = "rocky-9-cloudinit-template"
  node_name = "pve"
  vm_id     = 9001
  template  = true
  started   = false # templates should never boot themselves

  cpu {
    cores = 2
    type  = "host"
  }

  memory {
    dedicated = 2048
  }

  network_device {
    bridge = "vmbr0"
  }

  disk {
    datastore_id = "local-lvm"
    file_id      = proxmox_virtual_environment_download_file.rocky9_cloud_image.id
    interface    = "scsi0"
    iothread     = true
    discard      = "on"
    size         = 20
    file_format  = "raw"
  }

  serial_device {}

  scsi_hardware = "virtio-scsi-single"

  initialization {
    datastore_id = "local-lvm"
    ip_config {
      ipv4 {
        address = "dhcp" # overridden on clones
      }
    }
  }

  agent {
    enabled = true
  }

  operating_system {
    type = "l26"
  }

  lifecycle {
    ignore_changes = [
      network_device, # avoid template drift once clones exist
    ]
  }
}

resource "proxmox_virtual_environment_file" "freeipa_server_config" {
  for_each = local.freeipa_servers

  depends_on   = [null_resource.proxmox_snippets_dir]
  content_type = "snippets"
  datastore_id = "local"
  node_name    = "pve"

  source_raw {
    file_name = "${each.value.name}-init.yaml"
    data = templatefile("${path.module}/templates/freeipa-server-init.yaml.tftpl", {
      hostname = each.value.name
      fqdn     = "${each.value.name}.${var.freeipa_domain}"
      password = var.vm_user_password
      ssh_key  = var.vm_user_ssh_key
    })
  }
}

resource "proxmox_virtual_environment_vm" "freeipa_servers" {
  for_each = local.freeipa_servers

  name      = each.value.name
  node_name = "pve"

  clone {
    vm_id = proxmox_virtual_environment_vm.rocky9_template.vm_id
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

  disk {
    datastore_id = "local-lvm"
    interface    = "scsi0"
    file_id      = proxmox_virtual_environment_download_file.rocky9_cloud_image.id
    size         = 20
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
        address = "${each.value.ip}/24"
        gateway = "192.168.106.1"
      }
    }

    dns {
      servers = ["1.1.1.1", "8.8.8.8"]
    }

    user_data_file_id = proxmox_virtual_environment_file.freeipa_server_config[each.key].id
  }
}
