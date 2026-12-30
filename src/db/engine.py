"""双引擎会话工厂（S01 接口桩）：ETL 与运行时使用不同的数据库账号。"""

from sqlalchemy.orm import Session


def get_etl_session() -> Session:
    """以 etl_admin 连接，仅供灌数使用。"""
    raise NotImplementedError("S01 not implemented: db.engine.get_etl_session")


def get_app_session() -> Session:
    """以 app_user 连接，是 API、Function 与 Action 的唯一入口。"""
    raise NotImplementedError("S01 not implemented: db.engine.get_app_session")
