# RDS for MySQL 8.0
#
# 规格取自 D3b 的只读 API 核对（docs/云部署记录.md）：
#   - rds.mysql.n1.large.2（2C4G）在 cn-north-4a 为 normal
#   - 单 AZ 下单机实例**必须**显式 replication_mode="async"
#     （Ha(mode="Single") 报 DBS.280262；Ha(mode="Ha") 报 DBS.280285 Invalid AZ）
# provider 的 huaweicloud_rds_instance 没有暴露 replication_mode 字段，
# 它按 ha_replication_mode 的默认值处理；若 apply 报同类错误，
# 退路是改用 create_data_resources 脚本的 API 直调。
resource "huaweicloud_rds_instance" "mysql" {
  name              = var.rds_name
  flavor            = var.rds_flavor
  vpc_id            = var.existing_vpc_id
  subnet_id         = var.existing_subnet_id
  security_group_id = var.existing_security_group_id

  # 单机实例必须与子网同 AZ
  availability_zone = [var.availability_zone]

  # 按量付费：演示期用完即删，不买包年
  charging_mode = "postPaid"

  # 业务库与账号。密码从 TF_VAR_rds_password 注入，sensitive 不打印。
  db {
    type     = "MySQL"
    version  = "8.0"
    port     = 3306
    password = var.rds_password
  }

  volume {
    type = var.rds_volume_type
    size = var.rds_volume_size
  }

  # 备份：7 天，凌晨窗口。与 D3b 的计划一致。
  backup_strategy {
    start_time = "03:00-04:00"
    keep_days  = 7
  }

  # 注意：provider 不建库、不建账号本身，只建实例与密码。
  # 应用账号 yechao 与库 yechao 需要实例 ACTIVE 后由脚本或 SQL 创建
  # （D3b 当时是这么做的）。
}
