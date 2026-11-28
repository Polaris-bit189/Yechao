"""数据层 Terraform 的契约覆盖 —— 不联网、不跑 terraform，每次 pytest 都跑。

## 为什么这个文件存在

`deploy/terraform/data-layer/` 创建的是**付费**资源（RDS + DCS）。它出错的代价
与普通代码不同：一次错的 `apply` 要么开出一台不合规的实例，要么在报错前
已经产生费用。而这些问题在 `terraform validate` 里是**看不见的** ——
`validate` 只查语法与类型，不查「密码会不会进仓库」「规格是不是那台便宜机器」。

## 判据取向

- **从文件本身读**，不维护一张手写的期望值表（手写的会漂移）；
- **不调用 terraform**（本机 GitHub 不可达、且不能保证 CI 装了它）；
- 每条都要能**机械地失败**，带空转自检（「这次真的读到了东西」）。
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
TF_DIR = ROOT / "deploy" / "terraform" / "data-layer"


def _tf_files() -> list[Path]:
    files = sorted(TF_DIR.glob("*.tf"))
    # 空转自检：目录里真有 .tf 文件，否则下面的断言全是恒真的。
    assert files, f"{TF_DIR} 下没有任何 .tf 文件 —— 这些断言在空转"
    return files


def _read(name: str) -> str:
    path = TF_DIR / name
    assert path.is_file(), f"缺少 {path}"
    return path.read_text(encoding="utf-8")


# ---------------------------------------------------------------- 敏感值


def test_密码只从环境变量读_不写进任何_tf_文件() -> None:
    """密码只允许出现在 `var.rds_password` / `var.dcs_password` 引用里。

    实测过的失败形态：有人把 `password = "Abc12345"` 直接写进 rds.tf，
    `terraform validate` 照样通过，而它会被提交。
    """
    literal_password = re.compile(r'password\s*=\s*"[^"]+"')
    offenders = []
    for f in _tf_files():
        for m in literal_password.finditer(f.read_text(encoding="utf-8")):
            offenders.append(f"{f.name}: {m.group(0)}")
    assert not offenders, f"密码被写成了字面量：{offenders}"

    # 正向：确实是从变量来的
    rds = _read("rds.tf")
    assert "password = var.rds_password" in rds
    dcs = _read("dcs.tf")
    assert "password = var.dcs_password" in dcs


def test_密码变量标记为_sensitive() -> None:
    """`sensitive = true` 是「plan/apply 输出不打印密码」的唯一保证。

    没有它时症状很安静：密码出现在 CI 的 plan 输出里，而没人往下翻。
    """
    variables = _read("variables.tf")
    for var in ("rds_password", "dcs_password"):
        # 找到 variable "xxx" { ... } 这一段
        pattern = rf'variable\s+"{var}"\s*\{{(.*?)\n\}}'
        blocks = re.findall(pattern, variables, re.S)
        assert blocks, f"找不到 variable {var} 的定义"
        assert "sensitive   = true" in blocks[0] or "sensitive = true" in blocks[0], (
            f"{var} 没有标 sensitive = true"
        )


def test_仓库不该跟踪_terraform_状态与真实_tfvars() -> None:
    """`.gitignore` 要挡住三类东西：provider 二进制、state、带密码的 tfvars。"""
    ignore = (ROOT / ".gitignore").read_text(encoding="utf-8")
    for pattern in (".terraform/", "*.tfstate", "terraform.tfvars"):
        assert pattern in ignore, f".gitignore 少了 {pattern}"
    # 模板必须放行，否则新人拿不到起点
    assert "terraform.tfvars.example" in ignore


# ---------------------------------------------------------------- 规格


def test_规格是_d3b_核对过的那两个_防止悄悄换贵机器() -> None:
    """规格不是随手写的：D3b 用只读 API 核对过它们在 cn-north-4a 存在且是最低配。

    失败形态：有人为了「跑得快」把 flavor 改成 4C8G，apply 时静默多花钱。
    """
    variables = _read("variables.tf")
    assert 'default     = "rds.mysql.n1.large.2"' in variables
    assert 'default     = "redis.single.xu1.large.1"' in variables

    # 计费方式必须是按量 —— 演示完要能立刻停掉
    for f in ("rds.tf", "dcs.tf"):
        text = _read(f)
        assert 'charging_mode = "postPaid"' in text, f"{f} 不是按量计费"


def test_只建_rds_与_dcs_不偷偷建网络资源() -> None:
    """网络骨架复用 D3a 建的那套；这个模块不该再建 VPC/子网/安全组。

    理由不是省钱，是**幂等**：两份东西都建同一个 VPC，apply 会冲突，
    而冲突在 plan 阶段看不出来。
    """
    sources = "\n".join(f.read_text(encoding="utf-8") for f in _tf_files())
    # 去掉注释再看 resource 声明
    code = re.sub(r"#.*", "", sources)
    declared = set(re.findall(r'resource\s+"([^"]+)"', code))
    assert declared == {"huaweicloud_rds_instance", "huaweicloud_dcs_instance"}, (
        f"data-layer 建了预期之外的资源：{sorted(declared)}"
    )


def test_网络与安全组走变量_不写死_id() -> None:
    """D10 删了计费资源但保留了网络骨架；ID 从变量传，换环境不用改代码。"""
    rds = _read("rds.tf")
    assert "vpc_id            = var.existing_vpc_id" in rds
    assert "subnet_id         = var.existing_subnet_id" in rds
    assert "security_group_id = var.existing_security_group_id" in rds


# ---------------------------------------------------------------- 脚本


def test_apply_脚本不自动_apply() -> None:
    """脚本的 `apply` 动作只**生成计划文件**，不执行。

    `apply` 是唯一会花钱的动作。让它必须由人看完计划后再敲一次，
    是给「手滑」留一道闸。
    """
    script = _read("apply.sh")
    # 找 case 分支里的 apply 段
    apply_block = re.search(r"^\s*apply\)(.*?);;", script, re.S | re.M)
    assert apply_block, "apply.sh 里找不到 apply) 分支"
    body = apply_block.group(1)
    assert "terraform plan" in body

    # 判据要区分「执行」与「提示」：脚本会 echo 一行让人自己敲，
    # 那行里含 terraform apply，但它不是执行。所以先剔除 echo/printf 行。
    executed = [
        line for line in body.splitlines()
        if "terraform apply" in line and not re.match(r"\s*(echo|printf)", line)
    ]
    assert not executed, f"apply 分支自己执行了 apply：{executed}"

    # 正向：明确告诉人「下一步自己敲」
    assert "不自动 apply" in body or "必须有人看一眼" in body
