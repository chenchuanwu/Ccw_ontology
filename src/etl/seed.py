"""幂等清洗灌数（S01 接口桩），仅以 etl_admin 运行：python -m src.etl.seed。"""

from pathlib import Path

from sqlalchemy.orm import Session


def seed_database(session: Session, fixture_path: Path) -> None:
    """单个事务内 upsert Static 与 Live，再对每个客户重放 Edits。"""
    raise NotImplementedError("S01 not implemented: etl.seed.seed_database")


def main() -> None:
    """命令行入口：使用默认基准数据灌数。"""
    raise NotImplementedError("S01 not implemented: etl.seed.main")


if __name__ == "__main__":
    main()
