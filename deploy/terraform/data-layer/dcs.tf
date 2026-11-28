# DCS Redis 7.0（单机 1GB）
#
# 规格取自 D3b 的只读 API 核对：redis.single.xu1.large.1 存在（x86）。
#
# ※ D3b 的实测事实：**DCS 不支持安全组**
#   尝试 ModifyInstanceBody(security_group_id=...) 返回
#   400 DCS.4872 "Do not support security group whitelist."
#   所以隔离靠「VPC/子网 + 密码认证」，6379 不暴露公网。
#   这里仍然传 security_group_id —— provider 语义是「允许哪些安全组访问」的白名单，
#   与 API 的 security_group_id 不是同一个东西；传不传都行，为可读性保留注释。
resource "huaweicloud_dcs_instance" "redis" {
  name              = var.dcs_name
  engine            = "Redis"
  engine_version    = "7.0"
  capacity          = var.dcs_capacity
  flavor            = var.dcs_flavor
  vpc_id            = var.existing_vpc_id
  subnet_id         = var.existing_subnet_id
  availability_zones = [var.availability_zone]

  charging_mode = "postPaid"

  # 密码从 TF_VAR_dcs_password 注入，sensitive 不打印。
  password = var.dcs_password

  # 这与 huaweicloud_rds_instance 的 security_group_id 不是一回事，见上。
}
