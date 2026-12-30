"""验收测试公共夹具：只连接 ontology_test，每个用例前重置并重新灌数。

环境问题（连不上数据库、库名或账号不符）会在 `engines` 夹具中先行暴露，
不会与“功能未实现”混淆。
"""

import json
import os
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any, NamedTuple

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import Engine, NullPool, create_engine, text
from sqlalchemy.orm import Session

ROOT = Path(__file__).resolve().parents[2]
FIXTURE_PATH = ROOT / "seeds" / "fixture_data.json"
TEST_DB = "ontology_test"

# 一次性本地 / CI 口令，与 db/init/01_roles.sql 一致
ETL_URL = f"postgresql+psycopg://etl_admin:etl_pass@localhost:5432/{TEST_DB}"
APP_URL = f"postgresql+psycopg://app_user:app_pass@localhost:5432/{TEST_DB}"

# 角色 → (测试令牌, 服务端登记的 actor_id)
TEST_ACTORS = {
    "CS_AGENT": ("test-token-cs-agent", "agent-test"),
    "CS_AGENT_AI": ("test-token-cs-agent-ai", "ai-test"),
    "CS_SUPERVISOR": ("test-token-supervisor", "supervisor-test"),
    "SYSTEM_ETL": ("test-token-system-etl", "etl-test"),
}

# 必须在任何 src 模块被导入之前注入；环境变量优先于 .env，因此本地 .env 不会生效
os.environ["ETL_DATABASE_URL"] = ETL_URL
os.environ["APP_DATABASE_URL"] = APP_URL
os.environ["AUTH_TOKENS_JSON"] = json.dumps(
    {token: {"actor_id": actor_id, "role": role} for role, (token, actor_id) in TEST_ACTORS.items()}
)

Rows = list[dict[str, Any]]


class Engines(NamedTuple):
    etl: Engine
    app: Engine


def _assert_test_database(engine: Engine, expected_user: str) -> None:
    """重置会清空全部表，因此以服务器返回的真实库名为准，不只看连接串。"""
    with engine.connect() as conn:
        db, user = conn.execute(text("SELECT current_database(), current_user")).one()
    if db != TEST_DB or user != expected_user:
        raise RuntimeError(f"拒绝运行：当前为 {user}@{db}，应为 {expected_user}@{TEST_DB}")


@pytest.fixture(scope="session")
def engines() -> Iterator[Engines]:
    # lock_timeout：若被测代码泄漏了未结束的事务，重置时报错而不是无限等待
    etl = create_engine(
        ETL_URL, poolclass=NullPool, connect_args={"options": "-c lock_timeout=10000"}
    )
    app = create_engine(APP_URL, poolclass=NullPool)
    _assert_test_database(etl, "etl_admin")
    _assert_test_database(app, "app_user")
    yield Engines(etl, app)
    etl.dispose()
    app.dispose()


@pytest.fixture(scope="session")
def migrated(engines: Engines) -> None:
    """先降级再升级，避免沿用旧版迁移留下的表结构；同时覆盖 §6.4 的回滚路径。"""
    config = Config(str(ROOT / "alembic.ini"))
    command.downgrade(config, "base")
    command.upgrade(config, "head")


@pytest.fixture(scope="session")
def run_seed(engines: Engines) -> Callable[[], None]:
    """以 etl_admin 执行一次灌数。"""

    def _run() -> None:
        from src.etl.seed import seed_database

        with Session(engines.etl) as session:
            seed_database(session, FIXTURE_PATH)
            # 契约未规定由谁提交；若 seed_database 已自行提交，这里是空操作
            session.commit()

    return _run


@pytest.fixture(autouse=True)
def fresh_db(engines: Engines, migrated: None, run_seed: Callable[[], None]) -> None:
    """每个用例前清空全部业务表并重新灌数。"""
    _assert_test_database(engines.etl, "etl_admin")
    with engines.etl.begin() as conn:
        tables = conn.scalars(
            text(
                "SELECT quote_ident(tablename) FROM pg_tables "
                "WHERE schemaname = 'public' AND tablename <> 'alembic_version'"
            )
        ).all()
        assert tables, "迁移没有创建任何业务表"
        conn.execute(text(f"TRUNCATE {', '.join(tables)} RESTART IDENTITY CASCADE"))
    run_seed()


@pytest.fixture
def query(engines: Engines) -> Callable[..., Rows]:
    """以 etl_admin 读取数据库真实状态，不经过被测代码。"""

    def _query(sql: str, **params: Any) -> Rows:
        with engines.etl.connect() as conn:
            return [dict(row) for row in conn.execute(text(sql), params).mappings()]

    return _query


@pytest.fixture
def make_client() -> Callable[..., TestClient]:
    """创建独立客户端，供并发用例在各自线程中使用。"""

    def _make(**kwargs: Any) -> TestClient:
        from src.api.main import app

        return TestClient(app, **kwargs)

    return _make


@pytest.fixture
def client(make_client: Callable[..., TestClient]) -> TestClient:
    return make_client()


@pytest.fixture(scope="session")
def auth() -> Callable[[str], dict[str, str]]:
    """按角色返回登录请求头。"""

    def _auth(role: str) -> dict[str, str]:
        return {"Authorization": f"Bearer {TEST_ACTORS[role][0]}"}

    return _auth


@pytest.fixture(scope="session")
def raw_customers() -> dict[str, dict[str, Any]]:
    """基准数据中的原始客户，以原始客户号为键。"""
    data = json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))
    return {row["customer_id"]: row for row in data["raw_crm_customers"]}
