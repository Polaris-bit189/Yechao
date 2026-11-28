"""访问控制：**按绑定地址决定要不要令牌**。

## 为什么是这个判据，而不是「一律校验」

这个产品的默认形态是**单人本机工具**：`python -m yechao serve` 绑
`127.0.0.1`，外网根本进不来。在这种形态下强制令牌，只会让三步复现多一步
（赛题明确要求可复现），而它防的威胁并不存在。

危险的形态只有一种：**绑到非回环地址**（容器发布端口、`--host 0.0.0.0`）。
那一刻起，任何扫到端口的人都能调 33 个写接口 —— 包括
`PUT /api/llm`，改掉模型端点就把「原文不出本机」整个拆掉。

⇒ 判据：**绑回环 ⇒ 不校验；绑其它 ⇒ 必须配令牌，否则拒绝启动**。

## 为什么「没配令牌就拒绝启动」而不是「没配就放行」

放行的症状是：用户 `--host 0.0.0.0` 起服务，以为和平时一样，实际把
写接口暴露在公网。而**界面上一切正常** —— 这正是本项目最怕的形状
（「失败要响」）。所以宁可直接起不来，并告诉他怎么配。

## 令牌怎么传

只走环境变量 `YECHAO_AUTH_TOKEN`，不写进配置文件 —— 理由与云端口令相同：
配置文件会被导出、会被提交。
"""

from __future__ import annotations

import secrets

from fastapi import Request
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware

#: 允许免鉴权的路径。健康检查必须在内：容器编排与探活脚本都拿它判活，
#: 而它们没有令牌。它只返回「服务在、库通不通、缓存是哪个后端」，
#: 不含任何业务数据。
PUBLIC_PATHS: frozenset[str] = frozenset({"/api/health"})

#: 回环地址。绑在这些上面时不校验。
LOOPBACK = frozenset({"127.0.0.1", "::1", "localhost"})


def needs_auth(host: str | None) -> bool:
    """绑这个地址要不要鉴权。

    `None` / 空串按回环算 —— 那是 `serve` 的默认行为（`args.host or
    "127.0.0.1"`）。把它算成「需要鉴权」会让默认路径起不来。
    """
    if not host:
        return False
    return host.strip() not in LOOPBACK


class AuthMiddleware(BaseHTTPMiddleware):
    """令牌校验中间件。

    ※ 用**常量时间比较**（`secrets.compare_digest`）：普通 `==` 会在
    第一个不同的字节上返回，攻击者能靠计时逐字节猜出来。
    """

    def __init__(self, app, *, token: str) -> None:
        super().__init__(app)
        self._token = token

    async def dispatch(self, request: Request, call_next):
        if request.url.path in PUBLIC_PATHS:
            return await call_next(request)

        supplied = _extract_token(request)
        if supplied is None or not secrets.compare_digest(supplied, self._token):
            return JSONResponse(
                status_code=401,
                content={
                    "error": "unauthorized",
                    "message": (
                        "这个实例绑在非回环地址上，需要令牌。"
                        "在 Authorization: Bearer <YECHAO_AUTH_TOKEN> 里带上。"
                    ),
                },
                headers={"WWW-Authenticate": "Bearer"},
            )
        return await call_next(request)


def _extract_token(request: Request) -> str | None:
    """从 `Authorization: Bearer <token>` 取令牌。

    也接受 `X-Yechao-Token` —— 给不方便自定义 Authorization 的客户端
    （浏览器的 `<img>`、部分自动化工具）留一条路。
    """
    header = request.headers.get("authorization", "")
    if header.lower().startswith("bearer "):
        return header[7:].strip()
    alt = request.headers.get("x-yechao-token")
    if alt:
        return alt.strip()
    return None
