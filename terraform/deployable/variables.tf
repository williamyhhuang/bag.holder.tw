variable "project_id" {
  description = "GCP project ID"
  type        = string
}

variable "region" {
  description = "GCP region"
  type        = string
  default     = "asia-east1"
}

variable "image" {
  description = "Full Docker image URI with tag, e.g. asia-east1-docker.pkg.dev/PROJECT/bag-holder-repo/bag-holder:SHA"
  type        = string
  # 由 CI/CD 注入，不設 default
}

variable "notification_email" {
  description = "Email address to receive failure notifications (Cloud Scheduler / Workflow / Cloud Run)"
  type        = string
}

variable "mtx_alerts_enabled" {
  description = "微台 60K/5K 均線排列、K 棒策略／持倉 Telegram 通知開關（false 時 VM 不安裝這些 timer）"
  type        = bool
  default     = false
}

variable "txf78_alerts_enabled" {
  description = "回踩吞噬策略 進出場 Telegram 通知開關。與 mtx_alerts_enabled 皆為 false 時暫停啟動 MTX VM 的排程並關機"
  type        = bool
  default     = true
}

variable "schedules_enabled" {
  description = "全部排程總開關：false 時 MTX VM 關機（TERMINATED）且所有 Cloud Scheduler 排程（含 ma-cross 14:30）暫停"
  type        = bool
  default     = false
}
