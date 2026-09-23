"""AI 功能开关的**应用层闸门**（`AiMcpIntegration.md` §14.1、§14.2）。

§14.2 写着「应用回滚通过关闭三个功能开关完成」—— 这句话要成立，开关就必须真的
拦住对应的功能面。而 P1 之前这三个开关只是**声明**：`config.py` 里有字段、
`compose` 与 `.env.example` 里有口径，但 `backend/app` 全树**没有任何一处读它们**。
于是「关掉开关」实际上什么也没关掉 —— 资料库接口照样能上传、能抽取、能改绑定。

本模块把这件事补上。设计取舍：

- **闸门放在依赖层（503 + 结构化 code），而不是「按开关决定要不要注册路由」（404）。**
  路由保持注册有三个好处：OpenAPI 里仍能看到该功能存在，运维翻一眼就知道是
  「有，但被关了」而不是「这个版本根本没有」；前端拿到 `FEATURE_DISABLED`
  可以优雅降级成一条说明，而不是白屏或裸报错；依赖是**逐请求**判定的，
  测试里改 `settings` 立刻生效，不需要重新导入模块。
- **用 503 而不是 403。** 403 表达的是「你没有权限」，而这里的问题与调用者身份无关，
  是服务端把功能面关掉了 —— 这正是 503 的语义。结构化 code 负责把
  「功能未启用」和「服务真的挂了」区分开。

P2（embedding）与 P4/P5（MCP）各自接入时，照 `require_ai_source_enabled` 的样子
再加一个依赖即可；现在**不预先写**那两个，避免留下没人调用的死代码。
"""

from fastapi import HTTPException, status

from app.core.config import settings


def _feature_disabled(feature: str, setting_name: str) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        detail={
            "code": "FEATURE_DISABLED",
            "message": f"{feature}功能未启用（{setting_name}=false）",
            "context": {"feature": feature, "setting": setting_name},
        },
    )


def require_ai_source_enabled() -> None:
    """资料库功能的闸门：`AI_SOURCE_ENABLED=false` 时整块接口返回 503。

    这是 §14.2「应用回滚靠关开关完成」在 P1 的落点：回滚时把它置回 `false`，
    AI 资料库立即从对外功能面上消失，而新增表、扩展与已存原文**一律原样保留**，
    不需要删任何东西。

    **实测到的依赖顺序**（`scripts/ai_switch_off_smoke.sh` 第 7 节）：router 级
    `dependencies` 排在路由级依赖之前，所以**未认证**请求也会先撞到闸门拿到 503，
    而不是先被鉴权拒成 401。这不泄露任何数据（该功能的存在与否在 §19 里是公开的），
    但与其假设顺序，不如把它测出来并写在这里。
    """

    if not settings.AI_SOURCE_ENABLED:
        raise _feature_disabled("AI 资料库", "AI_SOURCE_ENABLED")


def require_mcp_enabled() -> None:
    """MCP 功能的闸门：`MCP_ENABLED=false` 时 `/mcp` 与令牌管理接口返回 503。

    P3 的落点。与资料库闸门同一条哲学：关掉开关 = MCP 功能面整体消失，
    令牌、审计事件与检索能力**原样保留**，重新打开即恢复。
    令牌管理接口也挂这同一个闸门 —— 理由与 §14.2 的口径一致：
    「关掉 MCP」之后就不应该还能发新钥匙，哪怕它们暂时用不出去。
    """

    if not settings.MCP_ENABLED:
        raise _feature_disabled("MCP 接入", "MCP_ENABLED")
