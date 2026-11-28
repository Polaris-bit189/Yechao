terraform {
  required_version = ">= 1.9.0"

  required_providers {
    huaweicloud = {
      source  = "huaweicloud/huaweicloud"
      version = "~> 1.90.0"
    }
  }
}

# 凭据只走环境变量 HW_ACCESS_KEY / HW_SECRET_KEY（provider 默认读这两个）。
# 不写进任何文件 —— 配置文件会被导出、会被提交。
provider "huaweicloud" {
  region = var.region
}
