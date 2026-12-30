# Slice S01：Walking Skeleton（查客户 + Action 1 改址写回）— Micro Engineering Spec

- **对应计划**：`docs/04_EXECUTION_PLAN.md` §1 S01
- **通道**：`高风险`（数据库权限隔离、鉴权、首次写回事务）
- **L2 依据**：`docs/02_DOMAIN_CONTRACT.md` §1、§2、§3.1、§3.5、§3.8、§4；`docs/03_ARCHITECTURE_SPEC.md` §1~§5；`docs/modules/DATA_ONTOLOGY_CONTRACT.md` §2.1、§3、§5 @ `4d99a73`（冲突时以 L2 为准）
- **前置依赖**：无
- **状态**：`LOCKED`（人类已于 2026-12-22 审核；2026-12-30 按断言审核结论修订 §2、§3.3、§3.5、§6.1）

## 1. 本切片目标
用**最小 Schema**（5 张表、2 个对象、1 条关系、1 个 Action）打通第一条完整的 Ontology 链路：登录后查客户（重名拦截、重复账号合并）→ 核实改址 → 底表不变、Edits 追加、Live 更新，且 ETL 重跑后改址仍然有效。

**不做**：包裹、商品、订单真实状态、补发与 Outbox（见 S02_a 及之后的切片）。

## 2. 爆炸半径锁定（File Blast Radius）
- **测试锁定阶段新建**（步骤 3 的会话，随 `S01-locked` 一起提交）：
  - 工具链：`.gitignore`、`.env.example`、`pyproject.toml`、`uv.lock`、`docker-compose.yml`、`db/init/01_roles.sql`
  - 锁定测试：`tests/acceptance/conftest.py`、`tests/acceptance/S01/test_s01_walking_skeleton.py`
  - 最小接口桩：下列 `src/` 与 `migrations/` 文件，只含签名或骨架；函数体与迁移 `001` 的 `upgrade()` 均为 `raise NotImplementedError`，使红灯原因明确为“功能未实现”
  - 契约修订（人类已于 2026-12-30 批准）：`docs/02_DOMAIN_CONTRACT.md`、`docs/03_ARCHITECTURE_SPEC.md`、`docs/modules/DATA_ONTOLOGY_CONTRACT.md` 与本文件
  - 基准数据（人类已于 2026-12-30 批准，仅此一次）：`seeds/fixture_data.json` 只平移日期与批次号，不改其他内容；编码阶段仍严禁触碰
  - 执行计划：`docs/04_EXECUTION_PLAN.md` 只登记 S02_a 的 `BUSINESS_DATE` 决定
- **编码阶段允许新建或修改**：
  - `alembic.ini`、`migrations/env.py`、`migrations/script.py.mako`、`migrations/versions/001_init_customer_ontology.py`
  - `src/__init__.py`、`src/config.py`、`src/errors.py`
  - `src/db/__init__.py`、`src/db/engine.py`、`src/db/models.py`
  - `src/ontology/__init__.py`、`src/ontology/schemas.py`、`src/ontology/merge.py`、`src/ontology/functions.py`
  - `src/actions/__init__.py`、`src/actions/auth.py`、`src/actions/handlers.py`
  - `src/etl/__init__.py`、`src/etl/seed.py`
  - `src/api/__init__.py`、`src/api/main.py`
  - `tests/unit/S01/`（可选单元测试）
  - `docs/04_EXECUTION_PLAN.md`（仅收尾时更新 S01 状态）
- **编码期只读**：`tests/acceptance/`、`db/init/01_roles.sql`、`pyproject.toml`、`uv.lock`、`docker-compose.yml`
- **严禁触碰**：`AGENTS.md`、`CLAUDE.md`、`.github/`、`seeds/`、`docs/01_BUSINESS_BLUEPRINT.md`；不得提前创建 `src/ontology/registry.py`、`src/actions/circuit_breaker.py`、`src/agent/`、`src/automations/` 或前端文件。

> **规模说明（人类已于 2026-12-22 确认）**：核心源码约 11 个文件，超过方法论 8 个的参考上限，因为首个切片每一层都至少要有一个文件。`merge / functions / auth / handlers` 四个高风险文件合计仍应 ≤ 300 行，超出时停下来报告。

## 3. 精确接口与数据契约
### 3.1 数据库与权限
- `db/init/01_roles.sql`（以 `postgres` 执行，仅供本地与 CI）：创建 `etl_admin`、`app_user`；创建数据库 `ontology_test`；把 `ontology_db` 与 `ontology_test` 及各自 `public` schema 的 Owner 设为 `etl_admin`。
- 迁移 `001` 按数据契约 §2.1 创建 5 张表，并在末尾向 `app_user` 授权：
  - `static_customers`、`static_orders`、`live_orders`：`SELECT`
  - `ontology_edits_log`：`SELECT, INSERT` + 序列 `USAGE`
  - `live_customers`：`SELECT` + `UPDATE (verified_shipping_address, effective_address_quality, active_edit_id)`

### 3.2 ETL：`python -m src.etl.seed`
- `seed_database(session: Session, fixture_path: Path) -> None`，仅使用 `etl_admin` 连接，在单个事务内完成。
- 按 `phone` 归并客户。`canonical_customer_id` 按组内最小原始客户号升序编号为 `CUST-001` 至 `CUST-011`（`C03 + C04 → CUST-003`，地址取 `C03`）。
- 用 upsert 写入 `static_*` 与 `live_*` 的 Static 字段，然后对每个客户调用 `apply_customer_edits` 重放 Edits。

### 3.3 Ontology 函数
```python
# src/ontology/functions.py: read-only and deterministic
def classify_address(raw: str | None) -> AddressQuality: ...
def resolve_customer_context(
    session: Session, *, name: str | None, phone: str | None, order_id: str | None
) -> ResolvedCustomer | AmbiguousMatch: ...

# src/ontology/merge.py: shared by ETL and Actions
def apply_customer_edits(session: Session, canonical_customer_id: str) -> None: ...

# src/actions/auth.py
class ActorContext(BaseModel):  # frozen
    actor_id: str
    role: ActorRole
def get_actor(authorization: str | None) -> ActorContext: ...
def require_role(actor: ActorContext, allowed: frozenset[ActorRole]) -> None: ...

# src/actions/handlers.py
def update_verified_address(
    session: Session, actor: ActorContext, req: UpdateAddressRequest, *, reference_date: date
) -> UpdateAddressResult: ...

# src/api/main.py: the only place allowed to read the system date (Asia/Shanghai)
def get_reference_date() -> date: ...
```

### 3.4 HTTP 接口
| 接口 | 允许角色 | 成功返回 |
| :--- | :--- | :--- |
| `GET /health` | 免登录 | `{"status": "ok"}` |
| `GET /api/v1/customers/lookup?name=&phone=&order_id=` | `CS_AGENT`, `CS_AGENT_AI`, `CS_SUPERVISOR` | 见下 |
| `POST /api/v1/actions/update-verified-address` | 同上 | `{"edit_id": int, "customer": CustomerLiveDTO}` |

- 查询命中 1 人：`{"status": "RESOLVED", "customer": CustomerLiveDTO, "orders": [OrderSummaryDTO]}`
- 查询命中多人：`{"status": "AMBIGUOUS_MATCH", "candidates": [{"canonical_customer_id", "name", "city_hint", "phone_last4"}]}`
- `CustomerLiveDTO`：`canonical_customer_id`, `raw_customer_ids`, `name`, `phone`, `vip_level`, `risk_level`, `static_raw_address`, `address_quality`, `verified_shipping_address`, `effective_address_quality`
- `OrderSummaryDTO`：`order_id`, `order_date`, `paid_amount`, `static_oms_status`。`static_oms_status` 只是订单系统的原始状态，S02_a 之前不得当作真实物流结论。
- `UpdateAddressRequest`（`extra="forbid"`）：`canonical_customer_id`, `new_std_address`, `confirmation_ref`, `reason`，均为去除首尾空格后非空的字符串。

### 3.5 Action 1 写回事务（`app_user` 连接，单个事务）
1. 校验角色与地址规则，不通过则不开启写入。
2. `SELECT ... FROM live_customers WHERE canonical_customer_id = :cid FOR UPDATE`；不存在返回 404。
3. 向 `ontology_edits_log` 追加 1 条：`object_type='Customer'`, `property_name='verified_shipping_address'`, `action_name='update_verified_address'`，`old_value` 取锁定后读到的值，`actor_id` 与 `actor_role` 取自 `ActorContext`。
   - `context_snapshot_json` 至少包含 `confirmation_ref`、`static_raw_address`、修改前的 `effective_address_quality`、`new_address_quality`（新地址的质量）、`reference_date`（`YYYY-MM-DD`，取自函数参数）。
4. 调用 `apply_customer_edits` 刷新 `live_customers` 的 3 个可写列。
5. 任一步失败则全部回滚。

## 4. 关键不变量与边界死角
- 配置缺失时启动即报错，绝不回退到 `postgres` 超级用户或默认令牌。
- `static_*` 在 Action 前后逐列相同。
- ETL 重跑不得清空已核实的地址。
- 重名响应和错误信息都不得包含完整地址、完整手机号或订单号。
- 令牌比较使用 `secrets.compare_digest`；日志不得输出令牌。
- FastAPI 默认的 422 必须转换为 400 `VALIDATION_FAILED`。

## 5. 原子实施步骤
**A. 测试锁定会话**
1. 创建工具链文件并生成 `uv.lock`，启动数据库。
2. 创建接口桩，编写 §6 的全部测试；确认失败原因是“功能未实现”，不是导入或环境错误。
3. 人类审核断言 → 提交 → 打标签 `S01-locked`。

**B. 编码会话（全新会话）**
1. `config.py`、`errors.py`、`engine.py`、`models.py`、Alembic 迁移 `001`。
2. `schemas.py`、`functions.py`、`merge.py`、`seed.py`。
3. `auth.py`、`handlers.py`、`main.py`。

## 6. 确定性验收门禁（Verification Gate）
`tests/acceptance/conftest.py` 只连接 `ontology_test`（库名不符立即报错），自行执行迁移，并在每个用例前以 `etl_admin` 重置并重新灌数。测试令牌由 conftest 注入，不读取 `.env`。

### 6.1 正面测试用例
- `TC-P1（灌数与消歧）`：连续灌数 2 次，`static_customers = 11`、`static_orders = 36`；`CUST-003` 的 `raw_customer_ids = ['C03', 'C04']`、`vip_level = 'VIP'`；`CUST-008` 为 `HIGH_CLAIM_RISK`；地址质量与下表一致：

  | `STANDARD` | `NON_STANDARD` | `STATION_PROXY` | `MISSING` |
  | :--- | :--- | :--- | :--- |
  | `CUST-001, 002, 003, 008, 010` | `CUST-004, 005, 006, 007` | `CUST-009` | `CUST-011` |

- `TC-P2（跨账号查单）`：`phone=13700003003` → `RESOLVED`，订单恰好为 `ORD05, ORD06, ORD07, ORD26, ORD31`；`name=李娜` 与 `order_id=ORD07` 都返回同一客户。
- `TC-P3（写回闭环）`：把 `CUST-006`（刘洋）改为 `广东省深圳市南山区高新南一道8号创维大厦A座502` → 200。核验：① `static_customers` 整行不变；② Edits 恰好新增 1 条，`actor_id`、`actor_role` 与令牌一致，快照含 `confirmation_ref`、`new_address_quality = 'STANDARD'` 与 `reference_date`（经接口时为 `Asia/Shanghai` 当天；直接调用 Action 时等于传入的日期）；③ `live_customers` 地址已更新、质量为 `STANDARD`、`active_edit_id` 指向该 Edit。
- `TC-P4（Edits 在 ETL 重跑后保留）`：完成 `TC-P3` 后再次灌数，`verified_shipping_address` 与 `active_edit_id` 不变。

### 6.2 反面 / 对抗测试用例（强制）
- `TC-N1（底表只读）`：`app_user` 对 `static_customers` 执行 `INSERT / UPDATE / DELETE` → 均为 `InsufficientPrivilege`。
- `TC-N2（审计不可篡改）`：`app_user` 对 `ontology_edits_log` 执行 `UPDATE / DELETE` → 均为 `InsufficientPrivilege`。
- `TC-N3（Live 的 Static 字段只读）`：`app_user` 修改 `live_customers.name` → `InsufficientPrivilege`。
- `TC-N4（重名防泄密）`：`name=张伟` 与 `name=王芳` 均返回 `AMBIGUOUS_MATCH` 及 2 个候选；响应全文不含 `SOHO`、`陆家嘴`、`科华北路`、`文三路`、任何完整手机号或 `ORD`。
- `TC-N5（未登录与伪造身份）`：无令牌、错误令牌 → 401；用 `CS_AGENT` 令牌并附带 `X-Actor-Role: CS_SUPERVISOR` 改址 → 审计记录的角色仍为 `CS_AGENT`。
- `TC-N6（越权）`：`SYSTEM_ETL` 令牌调用查询与 Action 1 → 403，Edits 0 新增。
- `TC-N7（请求体夹带身份）`：请求体含 `actor_id` 或 `role` → 400，Edits 0 新增。
- `TC-N8（非标地址）`：以下输入均返回 400，且 Edits 0 新增、`live_customers` 不变：`武汉光谷旁边红色小区`、`C07` 的原始地址、`浙江省杭州市西湖区文三路九十号东部软件园`、`陕西省西安市雁塔区小寨东路1号菜鸟驿站`、空的 `confirmation_ref`。
- `TC-N9（原子性）`：让 `apply_customer_edits` 抛出异常 → Edits 0 新增。
- `TC-N10（并发改址）`：两个事务同时修改同一客户 → 两条 Edit 串行写入，第 2 条的 `old_value` 等于第 1 条的 `new_value`，Live 等于第 2 条的值。
- `TC-N11（查询边界）`：不传条件 → 400；`name=张伟` 与李娜的手机号同时传入 → 404；改址时客户不存在 → 404。

### 6.3 CLI 验收命令（必须全部 Exit Code = 0）
```bash
cp -n .env.example .env   # local placeholder values only
docker compose up -d --wait
uv sync --locked
source .venv/bin/activate
alembic upgrade head
python -m src.etl.seed && python -m src.etl.seed
ruff check src tests && mypy src
pytest tests/acceptance/S01/ -v
pytest tests/ -v
```

### 6.4 高风险通道回滚方案验证
- 仅在 `ontology_test` 上执行 `alembic downgrade base` → `alembic upgrade head`，两步都必须成功；CI 会在一次性数据库中自动执行。
- `downgrade base` 会删除全部表，**包括 Edits 审计记录**。对其他数据库执行前必须先备份，并获得人类确认。

## 7. 切片收尾同步检查
- [ ] `git status --porcelain -uall` 列出的文件全部在 §2 白名单内
- [ ] `git diff --exit-code S01-locked -- tests/acceptance db/init pyproject.toml uv.lock docker-compose.yml` 无输出
- [ ] [高风险] 独立只读会话复审已完成，§6.4 回滚已验证
- [ ] 如有架构或规则变动，已同步更新 `02/03` 或新增 ADR，并登记到 `02` §6
- [ ] 已完成 `docs/modules/DATA_ONTOLOGY_CONTRACT.md` §6 中 S01 的观察与自测
- [ ] 已更新 `docs/04_EXECUTION_PLAN.md` 的 S01 状态，并经 CI 门禁合并
