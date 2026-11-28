# 输出只有「连得上」需要的字段。
# ※ 不输出密码 —— 密码在 TF_VAR_* 里，Terraform 也没法把它从 sensitive 变量
# 安全地回显到一个非敏感 output 里。
# 连接串由调用方用 outputs + 环境变量里的密码拼出来，脚本负责拼。

output "rds_private_ip" {
  description = "RDS 内网地址（3306 由实例固定）。D3b 当时是 192.168.1.173。"
  value       = huaweicloud_rds_instance.mysql.private_ips
}

output "rds_port" {
  value = huaweicloud_rds_instance.mysql.db[0].port
}

output "rds_name" {
  value = huaweicloud_rds_instance.mysql.name
}

output "dcs_private_ip" {
  description = "DCS 内网地址（6379）。D3b 当时是 192.168.1.96。"
  value       = huaweicloud_dcs_instance.redis.private_ip
}

output "dcs_port" {
  value = 6379
}

output "dcs_name" {
  value = huaweicloud_dcs_instance.redis.name
}
