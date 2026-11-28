# 夜抄 · 数据层（RDS MySQL + DCS Redis）
#
# 为什么单独一个模块：赛题要求「关联开通 RDS、Redis 等华为云服务」，
# 而 CodeArts 的 auto-deploy Skill 明确声明它不创建 RDS/Redis
# （见该 Skill 的 SKILL.md：“This skill does not create RDS, Redis, OBS, ...”）。
# 所以数据层用 Terraform 开，应用层用 Skill 开 ECS —— 两者各自可复现。
#
# 这个模块只建两个**有状态**资源：MySQL 与 Redis。
# 它们故意不建 VPC / 子网 / 安全组：网络骨架在 D3a 建过，D10 时特意保留，
# 见 docs/云部署记录.md 的「仍然存在（不计费，未删）」一节。
#
# 依赖的外部事实（不由本模块创建，通过变量传入）：
#   - existing_vpc_id / existing_subnet_id：网络骨架
#   - existing_security_group_id：数据安全组（入站只开 3306/6379，且只限子网网段）
#
# ※ 密码只从环境变量读（TF_VAR_* 或调用方注入），永远不写进 .tf / .tfvars。
