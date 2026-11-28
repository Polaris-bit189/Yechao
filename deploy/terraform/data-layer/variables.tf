variable "region" {
  description = "华为云区域。D3b 实测该规格在 cn-north-4a 可用。"
  type        = string
  default     = "cn-north-4"
}

variable "availability_zone" {
  description = "可用区。单机 MySQL 必须与子网同 AZ，否则 API 报 Invalid AZ。"
  type        = string
  default     = "cn-north-4a"
}

# ---- 网络骨架（复用，不由本模块创建） ----

variable "existing_vpc_id" {
  description = "已有 VPC。D3a 建的 yechao-demo-vpc。"
  type        = string
}

variable "existing_subnet_id" {
  description = "已有子网。数据层实例必须挂在与应用同网段的子网里。"
  type        = string
}

variable "existing_security_group_id" {
  description = "数据安全组。入站只允许子网网段访问 3306 / 6379。"
  type        = string
}

# ---- RDS ----

variable "rds_name" {
  type    = string
  default = "yechao-demo-mysql"
}

variable "rds_flavor" {
  description = "D3b 核对为 normal 的最小可用规格（2C4G）。"
  type        = string
  default     = "rds.mysql.n1.large.2"
}

variable "rds_volume_size" {
  description = "云盘大小（GB）。"
  type        = number
  default     = 40
}

variable "rds_volume_type" {
  type    = string
  default = "CLOUDSSD"
}

variable "rds_database_name" {
  description = "业务库名。应用侧写 yechao。"
  type        = string
  default     = "yechao"
}

variable "rds_db_user" {
  type    = string
  default = "yechao"
}

# ---- DCS ----

variable "dcs_name" {
  type    = string
  default = "yechao-demo-redis"
}

variable "dcs_flavor" {
  description = "D3b 核对存在的最小规格（1GB 单机）。"
  type        = string
  default     = "redis.single.xu1.large.1"
}

variable "dcs_capacity" {
  type    = number
  default = 1
}

variable "dcs_password" {
  description = <<-EOT
    其实不通过 .tfvars 传：从环境变量 TF_VAR_dcs_password 读。
    sensitive = true 让 Terraform 在 plan/apply 的输出里不打印它。
  EOT
  type      = string
  sensitive = true
}

variable "rds_password" {
  description = "同上，从环境变量 TF_VAR_rds_password 读。"
  type        = string
  sensitive   = true
}
