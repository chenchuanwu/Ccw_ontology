"""Static + Edits → Live 合并（S01 接口桩），ETL 与 Action 共用同一份规则。"""

from sqlalchemy.orm import Session


def apply_customer_edits(session: Session, canonical_customer_id: str) -> None:
    """按属性取 edit_id 最大的 Edit，刷新 live_customers 的 3 个可写列。"""
    raise NotImplementedError("S01 not implemented: ontology.merge.apply_customer_edits")
