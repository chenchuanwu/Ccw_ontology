"""令牌鉴权与 RBAC（S01 接口桩）：身份只能来自服务端令牌表。"""

from pydantic import BaseModel, ConfigDict

from src.ontology.schemas import ActorRole


class ActorContext(BaseModel):
    """服务端注入的操作人身份，创建后不可修改。"""

    model_config = ConfigDict(frozen=True)

    actor_id: str
    role: ActorRole


def get_actor(authorization: str | None) -> ActorContext:
    """把 Authorization 请求头解析为 ActorContext，无效时返回 401。"""
    raise NotImplementedError("S01 not implemented: actions.auth.get_actor")


def require_role(actor: ActorContext, allowed: frozenset[ActorRole]) -> None:
    """角色不在允许范围内时返回 403。"""
    raise NotImplementedError("S01 not implemented: actions.auth.require_role")
