# ──────────────────────────────────────────────────────────────────────────────
# GCE Spot VM: MTX 60K Telegram 通知（日盤 + 夜盤）
#
# 沿用原 MTX trader VM，但模擬下單服務已停用；僅執行短時間的 60K 通知任務。
#
# 網路：VM 放在現有 subnet、無外部 IP，egress 走現有 Cloud NAT
#       → 富邦 API IP 白名單（bag-holder-nat-ip）完全不變。
#
# 轉實盤：把 provisioning_model 改 "STANDARD"、preemptible 改 false、
#         移除 instance_termination_action、automatic_restart 改 true 即可。
#
# 注意：startup-script 變更只會 in-place 更新 metadata，VM 不會重啟；
#       新腳本在下次開機（或 VM 上手動執行 google_metadata_script_runner startup）才生效。
#
# 通知開關：var.mtx_alerts_enabled（微台均線／K 棒策略，預設關）、var.txf78_alerts_enabled（回踩吞噬策略，預設開）；
#           兩者皆關時暫停啟動排程並關機。
# ──────────────────────────────────────────────────────────────────────────────

locals {
  # VM 永遠 pull :latest（CI 每次 push 都會更新 :latest tag），
  # 與 var.image 的 SHA tag 解耦，避免每次 deploy 都改 VM metadata 觸發重啟。
  mtx_image_latest = "${split(":", var.image)[0]}:latest"
  mtx_vm_zone      = "${var.region}-b"
  mtx_vm_name      = "bag-holder-mtx-trader"
  # 總開關 schedules_enabled=false 時：VM 關機、所有啟動／關機排程暫停
  mtx_vm_enabled = var.schedules_enabled && (var.mtx_alerts_enabled || var.txf78_alerts_enabled)
}

resource "google_compute_instance" "mtx_trader" {
  name         = local.mtx_vm_name
  machine_type = "e2-small"
  zone         = local.mtx_vm_zone
  project      = var.project_id

  scheduling {
    provisioning_model          = "SPOT"
    preemptible                 = true
    automatic_restart           = false
    instance_termination_action = "STOP" # 搶占後 STOP（非 DELETE），keepalive scheduler 可 start 回來
  }

  boot_disk {
    initialize_params {
      image = "cos-cloud/cos-stable"
      size  = 20
      type  = "pd-standard"
    }
  }

  network_interface {
    subnetwork = google_compute_subnetwork.cloudrun.id
    # 不設 access_config → 無外部 IP，egress 走 Cloud NAT（白名單 IP 不變）
  }

  service_account {
    email  = local.runner_sa_email
    scopes = ["cloud-platform"]
  }

  metadata = {
    google-logging-enabled    = "true"
    google-monitoring-enabled = "true"
    startup-script            = file("${path.module}/mtx-trader-startup.sh")
    mtx-image                 = local.mtx_image_latest
    mtx-ma-alerts-enabled     = tostring(var.mtx_alerts_enabled)
    txf78-alerts-enabled      = tostring(var.txf78_alerts_enabled)
  }

  allow_stopping_for_update = true

  # 通知關閉時強制關機；開啟時交由 Cloud Scheduler 管理開關機（null = terraform 不介入）
  desired_status = local.mtx_vm_enabled ? null : "TERMINATED"
}

# Cloud Scheduler 以 runner SA 呼叫 instances.start/stop，需要 instance 層級權限
resource "google_compute_instance_iam_member" "runner_manage_vm" {
  project       = var.project_id
  zone          = google_compute_instance.mtx_trader.zone
  instance_name = google_compute_instance.mtx_trader.name
  role          = "roles/compute.instanceAdmin.v1"
  member        = "serviceAccount:${local.runner_sa_email}"
}

# GCE Guest Agent 每分鐘產生重複 INFO；保留 WARNING 以上與應用程式日誌。
resource "google_logging_project_exclusion" "mtx_guest_agent_info" {
  name        = "bag-holder-mtx-guest-agent-info"
  project     = var.project_id
  description = "Drop repetitive low-value GCE guest agent INFO logs"
  filter      = "resource.type=\"gce_instance\" AND resource.labels.instance_id=\"${google_compute_instance.mtx_trader.instance_id}\" AND log_id(\"GCEGuestAgent\") AND severity<WARNING"
}

# ── Keepalive: 定期 instances.start（冪等；已 RUNNING 時回 400 屬預期）────────
# Spot VM 被搶占後 ≤10 分鐘內自動拉回；Persistent systemd timer 會補跑
# 尚未執行的最新一次 60K 檢查。
# 台北 09:00–13:50 週一至週五；08:35–08:55 由 preopen job 負責。
resource "google_cloud_scheduler_job" "mtx_vm_keepalive_day" {
  # schedules_enabled=false 時不建立（Cloud Scheduler 暫停的 job 仍按存在數量收費）
  count = var.schedules_enabled ? 1 : 0

  name             = "bag-holder-mtx-vm-keepalive-day"
  region           = var.region
  project          = var.project_id
  schedule         = "*/10 9-13 * * 1-5"
  time_zone        = "Asia/Taipei"
  attempt_deadline = "60s"
  paused           = !local.mtx_vm_enabled

  http_target {
    http_method = "POST"
    uri         = "https://compute.googleapis.com/compute/v1/projects/${var.project_id}/zones/${local.mtx_vm_zone}/instances/${local.mtx_vm_name}/start"

    oauth_token {
      service_account_email = local.runner_sa_email
    }
  }

  depends_on = [google_compute_instance.mtx_trader]
}

# 台北 00:00–04:50 週二至週六；05:00 由 close keepalive 負責。
resource "google_cloud_scheduler_job" "mtx_vm_keepalive_overnight" {
  # schedules_enabled=false 時不建立（Cloud Scheduler 暫停的 job 仍按存在數量收費）
  count = var.schedules_enabled ? 1 : 0

  name             = "bag-holder-mtx-vm-keepalive-overnight"
  region           = var.region
  project          = var.project_id
  schedule         = "*/10 0-4 * * 2-6"
  time_zone        = "Asia/Taipei"
  attempt_deadline = "60s"
  paused           = !local.mtx_vm_enabled

  http_target {
    http_method = "POST"
    uri         = "https://compute.googleapis.com/compute/v1/projects/${var.project_id}/zones/${local.mtx_vm_zone}/instances/${local.mtx_vm_name}/start"

    oauth_token {
      service_account_email = local.runner_sa_email
    }
  }

  depends_on = [google_compute_instance.mtx_trader]
}


# 日盤 08:45 開盤；提前 10 分鐘啟動，並在 08:45/08:55 補拉 Spot VM。
resource "google_cloud_scheduler_job" "mtx_vm_preopen_day" {
  # schedules_enabled=false 時不建立（Cloud Scheduler 暫停的 job 仍按存在數量收費）
  count = var.schedules_enabled ? 1 : 0

  name             = "bag-holder-mtx-vm-preopen-day"
  region           = var.region
  project          = var.project_id
  schedule         = "35,45,55 8 * * 1-5"
  time_zone        = "Asia/Taipei"
  attempt_deadline = "60s"
  paused           = !local.mtx_vm_enabled

  http_target {
    http_method = "POST"
    uri         = "https://compute.googleapis.com/compute/v1/projects/${var.project_id}/zones/${local.mtx_vm_zone}/instances/${local.mtx_vm_name}/start"
    oauth_token { service_account_email = local.runner_sa_email }
  }

  depends_on = [google_compute_instance.mtx_trader]
}

# 夜盤 15:00 開盤；提前 10 分鐘啟動。
resource "google_cloud_scheduler_job" "mtx_vm_preopen_night" {
  # schedules_enabled=false 時不建立（Cloud Scheduler 暫停的 job 仍按存在數量收費）
  count = var.schedules_enabled ? 1 : 0

  name             = "bag-holder-mtx-vm-preopen-night"
  region           = var.region
  project          = var.project_id
  schedule         = "50 14 * * 1-5"
  time_zone        = "Asia/Taipei"
  attempt_deadline = "60s"
  paused           = !local.mtx_vm_enabled

  http_target {
    http_method = "POST"
    uri         = "https://compute.googleapis.com/compute/v1/projects/${var.project_id}/zones/${local.mtx_vm_zone}/instances/${local.mtx_vm_name}/start"
    oauth_token { service_account_email = local.runner_sa_email }
  }

  depends_on = [google_compute_instance.mtx_trader]
}

# 台北 15:00–23:50 週一至週五，Spot 搶占後最多 10 分鐘拉回。
resource "google_cloud_scheduler_job" "mtx_vm_keepalive_night" {
  # schedules_enabled=false 時不建立（Cloud Scheduler 暫停的 job 仍按存在數量收費）
  count = var.schedules_enabled ? 1 : 0

  name             = "bag-holder-mtx-vm-keepalive-night"
  region           = var.region
  project          = var.project_id
  schedule         = "*/10 15-23 * * 1-5"
  time_zone        = "Asia/Taipei"
  attempt_deadline = "60s"
  paused           = !local.mtx_vm_enabled

  http_target {
    http_method = "POST"
    uri         = "https://compute.googleapis.com/compute/v1/projects/${var.project_id}/zones/${local.mtx_vm_zone}/instances/${local.mtx_vm_name}/start"
    oauth_token { service_account_email = local.runner_sa_email }
  }

  depends_on = [google_compute_instance.mtx_trader]
}

# 05:00 收盤時確認 VM 已啟動，讓 05:01 的最後通知可以執行。
resource "google_cloud_scheduler_job" "mtx_vm_keepalive_close" {
  # schedules_enabled=false 時不建立（Cloud Scheduler 暫停的 job 仍按存在數量收費）
  count = var.schedules_enabled ? 1 : 0

  name             = "bag-holder-mtx-vm-keepalive-close"
  region           = var.region
  project          = var.project_id
  schedule         = "0 5 * * 2-6"
  time_zone        = "Asia/Taipei"
  attempt_deadline = "60s"
  paused           = !local.mtx_vm_enabled

  http_target {
    http_method = "POST"
    uri         = "https://compute.googleapis.com/compute/v1/projects/${var.project_id}/zones/${local.mtx_vm_zone}/instances/${local.mtx_vm_name}/start"
    oauth_token { service_account_email = local.runner_sa_email }
  }

  depends_on = [google_compute_instance.mtx_trader]
}

# 日盤 13:45 收盤後關機；14:50 再由夜盤 preopen 拉起。
resource "google_cloud_scheduler_job" "mtx_vm_stop_midday" {
  # schedules_enabled=false 時不建立（Cloud Scheduler 暫停的 job 仍按存在數量收費）
  count = var.schedules_enabled ? 1 : 0

  name             = "bag-holder-mtx-vm-stop-midday"
  region           = var.region
  project          = var.project_id
  schedule         = "55 13 * * 1-5"
  time_zone        = "Asia/Taipei"
  attempt_deadline = "60s"
  paused           = !local.mtx_vm_enabled

  http_target {
    http_method = "POST"
    uri         = "https://compute.googleapis.com/compute/v1/projects/${var.project_id}/zones/${local.mtx_vm_zone}/instances/${local.mtx_vm_name}/stop"
    oauth_token { service_account_email = local.runner_sa_email }
  }

  depends_on = [google_compute_instance.mtx_trader]
}

# 夜盤 05:00 收盤，保留 10 分鐘讓 05:01 最後通知完成後關機。
resource "google_cloud_scheduler_job" "mtx_vm_stop_overnight" {
  # schedules_enabled=false 時不建立（Cloud Scheduler 暫停的 job 仍按存在數量收費）
  count = var.schedules_enabled ? 1 : 0

  name             = "bag-holder-mtx-vm-stop-overnight"
  region           = var.region
  project          = var.project_id
  schedule         = "10 5 * * 2-6"
  time_zone        = "Asia/Taipei"
  attempt_deadline = "60s"
  paused           = !local.mtx_vm_enabled

  http_target {
    http_method = "POST"
    uri         = "https://compute.googleapis.com/compute/v1/projects/${var.project_id}/zones/${local.mtx_vm_zone}/instances/${local.mtx_vm_name}/stop"
    oauth_token { service_account_email = local.runner_sa_email }
  }

  depends_on = [google_compute_instance.mtx_trader]
}

# ── 週末關機：週六 05:30（最後通知 05:01）→ 週一 08:00 由 keepalive 拉起 ──
resource "google_cloud_scheduler_job" "mtx_vm_weekend_stop" {
  # schedules_enabled=false 時不建立（Cloud Scheduler 暫停的 job 仍按存在數量收費）
  count = var.schedules_enabled ? 1 : 0

  name             = "bag-holder-mtx-vm-weekend-stop"
  region           = var.region
  project          = var.project_id
  schedule         = "30 5 * * 6"
  time_zone        = "Asia/Taipei"
  attempt_deadline = "60s"
  paused           = !local.mtx_vm_enabled

  http_target {
    http_method = "POST"
    uri         = "https://compute.googleapis.com/compute/v1/projects/${var.project_id}/zones/${local.mtx_vm_zone}/instances/${local.mtx_vm_name}/stop"

    oauth_token {
      service_account_email = local.runner_sa_email
    }
  }

  depends_on = [google_compute_instance.mtx_trader]
}

# ── 防火牆: IAP SSH（除錯用，VM 無外部 IP 只能走 IAP tunnel）──────────────────
resource "google_compute_firewall" "allow_iap_ssh" {
  name    = "bag-holder-allow-iap-ssh"
  network = google_compute_network.vpc.id
  project = var.project_id

  source_ranges = ["35.235.240.0/20"] # IAP 來源範圍

  allow {
    protocol = "tcp"
    ports    = ["22"]
  }
}
