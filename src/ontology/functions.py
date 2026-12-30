"""只读、确定性的业务函数（S01 接口桩），规则见 docs/02_DOMAIN_CONTRACT.md §3.1、§3.5。"""

from sqlalchemy.orm import Session

from src.ontology.schemas import AddressQuality, AmbiguousMatch, ResolvedCustomer


def classify_address(raw: str | None) -> AddressQuality:
    """按序短路判定地址质量，清洗原始地址与校验新地址共用。"""
    raise NotImplementedError("S01 not implemented: ontology.functions.classify_address")


def resolve_customer_context(
    session: Session, *, name: str | None, phone: str | None, order_id: str | None
) -> ResolvedCustomer | AmbiguousMatch:
    """多个条件按 AND 匹配；命中多个规范客户时只返回脱敏候选。"""
    raise NotImplementedError("S01 not implemented: ontology.functions.resolve_customer_context")
