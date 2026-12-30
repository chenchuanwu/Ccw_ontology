"""SQLAlchemy 表映射（S01 接口桩）。

5 张表的映射在编码阶段按 docs/modules/DATA_ONTOLOGY_CONTRACT.md §2.1 补充。
"""

from sqlalchemy.orm import DeclarativeBase


class Base(DeclarativeBase):
    """全部表映射的声明基类。"""
