# ==============================================================================
# Employee Workstation Template (Fedora 45 Cloud Base for KDE Plasma, VM ID 9002)
# Consumed by the separate per-employee workstation Terraform stack (Spec 5.3).
# Fedora KDE Plasma is distributed as a Live ISO rather than a pre-installed
# qcow2, so this template uses the pinned Fedora 45 Cloud Base qcow2 and
# employee-vm-init.yaml.tftpl installs KDE Plasma + SDDM + FreeIPA client.
# ==============================================================================

resource "proxmox_virtual_environment_download_file" "fedora45_cloud_image" {
  content_type = "iso"
  datastore_id = "local"
  node_name    = "pve"
  url          = var.fedora45_cloud_image_url
  file_name    = "Fedora-Cloud-Base-Generic-45-1.4.x86_64.img" # renamed so Proxmox accepts it under the iso content type
  overwrite    = false
}

resource "proxmox_virtual_environment_vm" "workstation_template" {
  name      = "fedora-45-kde-workstation-template"
  node_name = "pve"
  vm_id     = 9002
  template  = true
  started   = false

  cpu {
    cores = 2
    type  = "host"
  }

  memory {
    dedicated = 4096
  }

  vga {
    type = "virtio"
  }

  network_device {
    bridge  = "vmbr0"
    model   = "virtio"
    vlan_id = 106
  }

  disk {
    datastore_id = "iscsi-lvm"
    file_id      = proxmox_virtual_environment_download_file.fedora45_cloud_image.id
    interface    = "scsi0"
    iothread     = true
    discard      = "on"
    size         = 30
    file_format  = "raw"
  }

  serial_device {}

  scsi_hardware = "virtio-scsi-single"

  initialization {
    datastore_id = "iscsi-lvm"
    ip_config {
      ipv4 {
        address = "dhcp"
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
      network_device,
    ]
  }
}
