# 数据层 Terraform（RDS MySQL + DCS Redis）

## 为什么存在这个目录

赛题 1 的任务要求里有一条：

> 基于已有智能体和 Skills，进行关联 **RDS、REDIS 等华为云服务的快速开通创建**

而 CodeArts 的 `auto-deploy` Skill 在它的 `SKILL.md` 里写死了：

> **Out of scope**: ... **RDS/Redis/OBS/MQ/ELB/CCE/Kubernetes stacks**
> This skill does not create RDS, Redis, OBS, MQ, CCE, Kubernetes, ELB, ...

所以「用 Skill 开 RDS/Redis」这条路**在现有工具链下不可达**。数据层改用
Terraform 开通，应用层（ECS）仍用 Skill —— 两者各自可复现，材料按实际执行者
署名，不把 Terraform 的工作说成 Skill 的。

## 依赖的外部事实

这三样**不由本模块创建**，通过变量传入：

| 变量 | 来源 |
|---|---|
| `existing_vpc_id` | D3a 建的 `yechao-demo-vpc`（D10 时保留未删） |
| `existing_subnet_id` | D3a 建的 `yechao-demo-subnet` |
| `existing_security_group_id` | D3b 建的 `yechao-demo-data-sg`（入站只开 3306/6379，仅限子网网段） |

D10 的拆除记录写着这三个「仍然存在（不计费，未删）」。**执行前先确认它们还在**，
不在就先补建，否则 apply 会报找不到。

## 密码

两个密码只从环境变量读：

```bash
setx TF_VAR_rds_password "……"   # 或 export TF_VAR_rds_password=...
setx TF_VAR_dcs_password "……"
```

`variables.tf` 里两者都是 `sensitive = true`，Terraform 不会在 plan/apply 输出里
打印它们。**不写进 `.tfvars`，不写进任何文件。**

## 用法

```bash
# 0. 插件缓存：本机 GitHub 不可达，provider 二进制从 D10 备份拷来
#    （见 README 末节的离线初始化）
export TF_PLUGIN_CACHE_DIR="$HOME/.terraform.d/plugin-cache"

# 1. 初始化（离线可跑，只要 .terraform.lock.hcl 与 provider 已就位）
terraform init -backend=false -get=false

# 2. 静态校验（不联网、不花钱）
terraform validate

# 3. 计划（只读，不创建）
terraform plan -var-file=../../.tfvars/data-layer.json

# 4. 创建（**会产生费用**，要明确放行）
terraform apply -var-file=../../.tfvars/data-layer.json
```

## 费用（D3b/D5 实测）

| 资源 | 按量单价 |
|---|---|
| RDS `rds.mysql.n1.large.2` | 见控制台账单（D5 时与 DCS 合计约 2.6–3.0 CNY/小时，含 ECS） |
| DCS `redis.single.xu1.large.1` | 同上 |

按量计费、仅内网、不买包年。演示完立刻 `terraform destroy`。

## 离线初始化（GitHub 不可达时）

provider 二进制在 `D:\github\backup\yechao-d10-20261026\.auto-deploy\terraform\.terraform\`
里。把它拷到插件缓存与模块内即可：

```bash
SRC="D:/github/backup/yechao-d10-20261026/.auto-deploy/terraform/.terraform/providers/registry.terraform.io/huaweicloud/huaweicloud/1.90.0/windows_amd64"
DST="$HOME/.terraform.d/plugin-cache/registry.terraform.io/huaweicloud/huaweicloud/1.90.0/windows_amd64"
mkdir -p "$DST" && cp "$SRC"/* "$DST"/

cd deploy/terraform/data-layer
mkdir -p .terraform/providers/registry.terraform.io/huaweicloud/huaweicloud/1.90.0/windows_amd64
cp "$DST"/* .terraform/providers/registry.terraform.io/huaweicloud/huaweicloud/1.90.0/windows_amd64/
cp "D:/github/backup/yechao-d10-20261026/.auto-deploy/terraform/.terraform.lock.hcl" .
terraform init -backend=false -get=false
```

## 已知风险（不是猜测，是 D3b 实测过的）

1. **DCS 不支持安全组**。`ModifyInstanceBody(security_group_id=...)` 返回
   `400 DCS.4872 Do not support security group whitelist.` 隔离靠 VPC + 密码。
2. **RDS 单机必须显式 `replication_mode="async"`**。API 直调时 `Ha(mode="Single")`
   报 `DBS.280262`。provider 未暴露该字段；若 apply 报同类错误，退路是用
   `create_data_resources.py` 的 API 直调（D3b 当时的做法）。
3. **provider 不建库、不建账号**，只建实例 + 初始密码。`yechao` 库与 `yechao`
   账号要实例 `ACTIVE` 后手工或脚本创建。

## 状态

- 配置已写并 `terraform validate` 通过（2026-11-20）。
- **未 apply**：本机 `HW_ACCESS_KEY`/`HW_SECRET_KEY` 已于 2026-11-20 失效
  （IAM 401 `verify ak sk signature failed`，系统时钟已核对无偏差）。
  凭据更新后才能执行。
