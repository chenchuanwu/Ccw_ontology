"""Action 事务处理器（S01 接口桩），写回步骤见 S01 Micro Spec §3.5。"""

from datetime import date

from sqlalchemy.orm import Session

from src.actions.auth import ActorContext
from src.ontology.schemas import UpdateAddressRequest, UpdateAddressResult


def update_verified_address(
    session: Session, actor: ActorContext, req: UpdateAddressRequest, *, reference_date: date
) -> UpdateAddressResult:
    """Action 1：先锁行，再追加 Edit，最后刷新 Live；任一步失败则全部回滚。

    reference_date 由调用方传入并写入审计快照，此处不得读取系统日期。
    """
    raise NotImplementedError("S01 not implemented: actions.handlers.update_verified_address")
