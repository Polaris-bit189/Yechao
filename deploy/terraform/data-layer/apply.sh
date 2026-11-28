#!/usr/bin/env bash
# 数据层开通/销毁的一键脚本。
#
# 为什么要有它：README 是给人读的，脚本是给「换一台机器也要跑通」用的。
# 赛题要求可复现 —— 一串能重跑的命令比一段说明可靠。
#
# 用法：
#   ./apply.sh plan      # 只计划（不花钱）
#   ./apply.sh apply     # 创建（会产生费用）
#   ./apply.sh destroy   # 销毁（立即停止计费）
#   ./apply.sh outputs   # 打印连接信息（不含密码）
#
# 前置：
#   HW_ACCESS_KEY / HW_SECRET_KEY   —— 已更新且有效
#   TF_VAR_rds_password / TF_VAR_dcs_password —— 数据库口令
#   terraform.tfvars（从 terraform.tfvars.example 复制并核对网络 ID）
#
# 失败要响：任何一步非零就退出，不吞错误。
set -euo pipefail

cd "$(dirname "$0")"

ACTION="${1:-plan}"

# ---------- 前置检查 ----------
fail() { echo "✗ $*" >&2; exit 1; }

: "${HW_ACCESS_KEY:?HW_ACCESS_KEY 未设置}"
: "${HW_SECRET_KEY:?HW_SECRET_KEY 未设置}"
: "${TF_VAR_rds_password:?TF_VAR_rds_password 未设置}"
: "${TF_VAR_dcs_password:?TF_VAR_dcs_password 未设置}"

[[ -f terraform.tfvars ]] || fail "terraform.tfvars 不存在：先 cp terraform.tfvars.example terraform.tfvars 并核对网络 ID"
[[ -f .terraform.lock.hcl ]] || fail ".terraform.lock.hcl 不存在：见 README「离线初始化」"

export TF_PLUGIN_CACHE_DIR="${TF_PLUGIN_CACHE_DIR:-$HOME/.terraform.d/plugin-cache}"

# 口令长度：RDS 要求 8–32 位且含三类字符；DCS 要求 8–64 位。
# 这里只做「不为空且够长」的粗检，具体规则由 API 报错（报错要看得见）。
check_pw() {
  local name="$1" val="$2" min="$3"
  (( ${#val} >= min )) || fail "$name 太短（至少 $min 位）"
}
check_pw TF_VAR_rds_password "$TF_VAR_rds_password" 8
check_pw TF_VAR_dcs_password "$TF_VAR_dcs_password" 8

# ---------- 动作 ----------
case "$ACTION" in
  plan)
    echo "→ plan（只读，不创建任何资源）"
    terraform init -backend=false -get=false
    terraform validate
    terraform plan -refresh=false
    ;;
  apply)
    echo "→ apply（**会创建付费资源**：RDS + DCS）"
    terraform init -backend=false -get=false
    terraform validate
    terraform plan -refresh=false -out=data-layer.tfplan
    echo
    echo "计划已保存到 data-layer.tfplan。确认无误后执行："
    echo "  terraform apply data-layer.tfplan"
    echo
    echo "（脚本不自动 apply —— 创建付费资源必须有人看一眼计划。）"
    ;;
  destroy)
    echo "→ destroy（立即停止计费）"
    terraform destroy
    ;;
  outputs)
    echo "→ 连接信息（不含密码）"
    terraform output -json | python -c '
import json, sys
d = json.load(sys.stdin)
print("RDS   ：", d["rds_name"]["value"], d["rds_private_ip"]["value"], "port", d["rds_port"]["value"])
print("DCS   ：", d["dcs_name"]["value"], d["dcs_private_ip"]["value"], "port", d["dcs_port"]["value"])
print()
print("※ 密码在 TF_VAR_rds_password / TF_VAR_dcs_password 里，不从这里回显。")
'
    ;;
  *)
    fail "未知动作: $ACTION（可用：plan / apply / destroy / outputs）"
    ;;
esac
