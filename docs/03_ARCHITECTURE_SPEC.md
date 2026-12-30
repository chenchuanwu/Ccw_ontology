# 工程架构规范（执行态唯一架构 SSOT）

## 1. 锁版技术栈（禁止私自增减重型组件）
- **语言与运行时**：Python 3.12
- **Web / Action 网关**：FastAPI 0.115+、Pydantic v2、`pydantic-settings`、`uvicorn`
- **数据库与迁移**：PostgreSQL 16（Docker Compose v2）+ SQLAlchemy 2.0（**同步模式 + `psycopg` v3**，避开异步会话与行锁陷阱）+ Alembic
- **AI 编排（S04 启用）**：LangGraph（配 `PostgresSaver`）+ OpenAI-compatible SDK（Structured Outputs）
- **质量与门禁**：`ruff`、`mypy`（在 `pyproject.toml` 中启用 `strict = true`）、`pytest`、`httpx`（FastAPI TestClient）
- **依赖锁定**：`uv` + `uv.lock`；本地与 CI 一律用 `uv sync --locked` 安装。精确版本以 `uv.lock` 为准。

## 2. 目录结构与单向依赖铁律
```text
src/
├── config.py                  # 配置加载（ETL_DATABASE_URL、APP_DATABASE_URL、AUTH_TOKENS_JSON）
├── errors.py                  # 统一 DomainError 错误体系
├── db/
│   ├── engine.py              # get_etl_session() 与 get_app_session() 双引擎工厂
│   └── models.py              # SQLAlchemy 2.0 表结构映射
├── ontology/
│   ├── schemas.py             # Pydantic 对象、诊断与 Action 出入参契约
│   ├── merge.py               # Static + Edits → Live 合并（ETL 与 Action 共用）
│   ├── registry.py            # [S02_a 启用] Link 元数据注册表
│   └── functions.py           # 只读确定性业务函数（零写副作用）
├── actions/
│   ├── auth.py                # 令牌 → ActorContext，以及 RBAC 校验
│   ├── handlers.py            # Action 事务处理器
│   └── circuit_breaker.py     # [S03 启用] 自动补发频次熔断器
├── etl/
│   └── seed.py                # 仅以 etl_admin 运行的幂等清洗灌数
├── agent/                     # [S04 启用] LangGraph 编排与受限 Tool 绑定
├── automations/               # [S05 启用] 巡检、缺址提醒与 Outbox Worker
└── api/
    └── main.py                # 极薄 FastAPI 路由入口（严禁写 SQL 或业务规则）
```

**单向依赖铁律**（只能从左指向右，严禁反向导入）：

`api / agent / automations → actions → ontology.functions → ontology.merge / ontology.registry → db`

- `etl` 是独立入口，可依赖 `ontology` 与 `db`，不得被其他模块导入。
- `config`、`errors`、`ontology.schemas` 为公共模块，可被任意层导入，自身不得导入业务层。

## 3. 数据库物理权限隔离（强制防越权）
初始化脚本创建两个独立角色，运行时严禁使用 `postgres` 超级用户：
- **`etl_admin`**：数据库与全部表的 Owner，仅用于 Alembic 迁移和 `src/etl/seed.py`。
- **`app_user`**：API、Function、Action、Agent 的唯一运行时账号，在每次迁移中显式授权：

| 表 | `app_user` 权限 |
| :--- | :--- |
| `static_*` | 仅 `SELECT` |
| `ontology_edits_log` | `SELECT`、`INSERT` + 序列 `USAGE`；禁止修改和删除 |
| `live_*` | `SELECT` + **仅 Edits 列、`effective_address_quality` 与 `active_edit_id`** 的列级 `UPDATE`，不得改写从 Static 复制来的字段 |
| `reship_tickets` | `SELECT`、`INSERT` + 仅状态与裁决列的 `UPDATE` |
| `wms_outbox` | `SELECT`、`INSERT` + 仅 `status`、`retry_count` 的 `UPDATE` |

- `live_shipments` 的 `INSERT` 权限到 S05 创建补发运单时才授予。
- **测试隔离**：自动化测试只使用独立数据库 `ontology_test`；重置数据前必须检查库名，不匹配就直接报错。

## 4. 事务、并发、异步解耦与血缘基线
- **写时合并**：读查询统一查 `live_*`；写操作在单个事务内先追加 `ontology_edits_log`，再刷新 `live_*`。规则见 `docs/modules/DATA_ONTOLOGY_CONTRACT.md` §3。
- **先锁后读**：Action 必须先 `SELECT ... FOR UPDATE` 锁住目标 `live_*` 行，再读取旧值和裁决。需要锁多个 SKU 时按 `sku_id` 升序加锁，避免死锁。
- **物理防重**：依靠部分唯一索引、负库存 `CHECK` 与原子 `WHERE status = 'PENDING_APPROVAL'` 兜底，不能只靠代码判断。约束定义见 `docs/modules/DATA_ONTOLOGY_CONTRACT.md` §2。
- **Transactional Outbox**：发仓与拦截指令写入 `wms_outbox`，提交后由独立 Worker 消费，绝不在数据库事务内发网络请求。
- **基准日期**：涉及日期的规则一律显式接收 `reference_date` 参数，业务代码不得直接读取系统日期。HTTP 请求的 `reference_date` 只能由 API 入口取 `Asia/Shanghai` 时区的当天日期，再向下传递；不接受客户端传入。
- **血缘字段**：见 `docs/modules/DATA_ONTOLOGY_CONTRACT.md` §5。

## 5. 统一错误模型与身份认证
所有异常统一返回 `{"error_code": "...", "message": "...", "details": {...}}`，不得泄露 SQL、堆栈或令牌：

| HTTP | `error_code` | 场景 |
| :---: | :--- | :--- |
| 400 | `VALIDATION_FAILED` | 参数错误或未满足提交条件（须覆盖 FastAPI 默认的 422） |
| 401 | `UNAUTHORIZED` | 缺少令牌或令牌无效 |
| 403 | `FORBIDDEN` | 角色没有该操作的权限 |
| 404 | `NOT_FOUND` | 对象不存在 |
| 409 | `CONFLICT` | 唯一约束或并发状态冲突 |
| 500 | `INTERNAL_ERROR` | 未预期的异常；只返回通用提示，不得包含内部信息 |
| 503 | `CIRCUIT_BREAKER_OPEN` | 熔断器打开时直接调用 Action 2 |

**身份认证（原型阶段）**
- 客户端只发送 `Authorization: Bearer <token>`；服务端用 `AUTH_TOKENS_JSON` 查出对应的 `actor_id` 与 `role`，生成 `ActorContext`。格式为 `{"<token>": {"actor_id": "...", "role": "<ActorRole>"}}`。
- **客户端自报的身份一律无效**：不读取 `X-Actor-*` 等请求头；请求体模型统一设置 `extra="forbid"`，出现 `actor_id` 或 `role` 即返回 400。
- 令牌只存放在 `.env`，不入库、不写日志；`.env.example` 只放占位值。
