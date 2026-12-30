# Palantir-like Ontology 物理映射与血缘契约（学习与实现对照）

本文档是**表结构、Edits 合并规则、Link 注册表与血缘字段的唯一真相源**，并说明每个设计对应 Palantir Foundry 的哪个概念。业务规则见 `docs/02_DOMAIN_CONTRACT.md`，权限与事务见 `docs/03_ARCHITECTURE_SPEC.md`。

## 1. Foundry 概念类比映射表
本项目用 PostgreSQL + Python 模拟 Foundry 的**核心机制**，不是等价实现。

| Foundry 概念 | 本项目实现 | 学习要点 |
| :--- | :--- | :--- |
| **Backing datasource** | `static_*` 表 | 仅 `etl_admin` 可写，业务修改永远不碰底表 |
| **User edits** | `ontology_edits_log`（只追加） | 修改是一条新事实，不是覆盖旧值 |
| **Object Storage v2 的已索引对象** | `live_*` 表 | 查询只读这一层。Foundry 由 Funnel 服务合并数据，这里在事务内同步合并 |
| **冲突策略 “Apply user edits”（默认）** | §3 合并规则 | 底表更新后，已编辑的属性仍以 Edits 为准 |
| **Link type / Search Around** | 外键 + `src/ontology/registry.py` | 把外键提升为有名字、有方向、有基数的关系 |
| **Function** | `src/ontology/functions.py` | 只读、确定性的业务逻辑，不交给 LLM 计算 |
| **Action type + Submission criteria** | `src/actions/handlers.py` | 修改数据的唯一入口：先校验权限和条件，再写入 |
| **Side effect webhook** | `wms_outbox` + Worker | 数据提交后再通知外部系统 |
| **Action log** | `ontology_edits_log` 的操作人、理由与快照字段 | Foundry 把日志也建模为对象，这里简化为一张表 |
| **Automate** | `src/automations/` | 监听对象状态并触发动作 |

参考：[Core concepts](https://www.palantir.com/docs/foundry/ontology/core-concepts)、[How user edits are applied](https://www.palantir.com/docs/foundry/object-edits/how-edits-applied)、[Submission criteria](https://www.palantir.com/docs/foundry/action-types/submission-criteria)、[Webhooks](https://www.palantir.com/docs/foundry/action-types/webhooks)

## 2. 物理表结构清单（按切片分批建表，不提前创建）

### 2.1 S01 · 迁移 `001`
1. **`static_customers`**：`canonical_customer_id PK`, `raw_customer_ids TEXT[] NOT NULL`, `name NOT NULL`, `phone UNIQUE NOT NULL`, `vip_level`, `risk_level`, `static_raw_address`（可空）, `address_quality NOT NULL`, `etl_batch_id NOT NULL`, `synced_at`
2. **`static_orders`**：`order_id PK`, `canonical_customer_id FK`（建索引）, `order_date DATE`, `paid_amount NUMERIC(10,2)`, `static_oms_status`, `etl_batch_id NOT NULL`, `synced_at`
3. **`ontology_edits_log`**：`edit_id BIGSERIAL PK`, `object_type`, `object_id`, `property_name`, `old_value TEXT`, `new_value TEXT NOT NULL`, `action_name NOT NULL`, `actor_id NOT NULL`, `actor_role NOT NULL`, `reason NOT NULL`, `context_snapshot_json JSONB NOT NULL`, `llm_trace_id`, `created_at TIMESTAMPTZ DEFAULT NOW()`；索引 `(object_type, object_id, property_name, edit_id DESC)`
4. **`live_customers`**：`static_customers` 全部字段 + `verified_shipping_address TEXT`, `effective_address_quality NOT NULL`, `active_edit_id BIGINT FK → ontology_edits_log`
5. **`live_orders`**：`static_orders` 全部字段

### 2.2 S02_a · 迁移 `002`
6. **`static_skus`**：`sku_id PK`, `sku_name`, `unit_price NUMERIC(10,2)`, `static_erp_stock INT CHECK (>= 0)`, `etl_batch_id`, `synced_at`
7. **`static_shipments`**：`shipment_id PK`, `order_id FK`（建索引）, `carrier`, `logistics_status`, `last_update DATE`, `last_event_desc`, `etl_batch_id`, `synced_at`
8. **`static_shipment_items`**：`PK (shipment_id, sku_id)`, `qty INT CHECK (> 0)`；反向索引 `(sku_id)`
9. **`live_shipments`**：`static_shipments` 全部字段 + `origin VARCHAR(8) DEFAULT 'ETL'`（`ETL` | `ACTION`）, `parcel_catalog_value NUMERIC(10,2)`, `reship_state VARCHAR(24) DEFAULT 'NONE'`, `replaced_by_shipment_id FK → live_shipments`, `active_edit_id FK`
10. **`live_skus`**：`static_skus` 全部字段 + `stock_reserved_by_reship INT DEFAULT 0 CHECK (>= 0)`, `available_stock INT GENERATED ALWAYS AS (static_erp_stock - stock_reserved_by_reship) STORED`, `active_edit_id FK`, `CHECK (static_erp_stock - stock_reserved_by_reship >= 0)`

### 2.3 S02_b · 迁移 `003`
11. **`reship_tickets`**：`ticket_id PK`, `shipment_id FK`, `order_id FK`, `canonical_customer_id FK`, `reship_value NUMERIC(10,2)`, `target_address NOT NULL`, `status VARCHAR(24)`, `created_by NOT NULL`, `created_by_role NOT NULL`, `approved_by`（空表示自动直通或尚未裁决）, `decided_at`, `decision_reason`, `reason NOT NULL`, `context_snapshot_json JSONB NOT NULL`, `llm_trace_id`, `created_at`
    - 不存 SKU 列：补发整个包裹，明细通过 `shipment_id` 关联，并固化在快照中。
    - 部分唯一索引：`CREATE UNIQUE INDEX uq_active_reship_per_shipment ON reship_tickets (shipment_id) WHERE status IN ('PENDING_APPROVAL', 'APPROVED_RESHIPPED');`
12. **`wms_outbox`**：`outbox_id BIGSERIAL PK`, `idempotency_key VARCHAR(64) UNIQUE NOT NULL`, `event_type VARCHAR(32) NOT NULL`, `payload_json JSONB NOT NULL`, `status VARCHAR(16) DEFAULT 'PENDING'`, `retry_count INT DEFAULT 0`, `created_at`

### 2.4 后续切片（字段在对应 Micro Spec 起草时定稿，并回写本节）
- S02_c：`refund_proposals`；S03：`circuit_breaker_state`；S05：`automation_alerts`。

### 2.5 不落库的派生值
`shipment_count`、`days_since_update`、`computed_fulfillment_status` 由 Function 在查询时按 `reference_date` 计算。它们随日期或子对象变化，存进表里会过期。

## 3. Static + Edits → Live 合并规则
1. **按属性合并**：同一对象的同一属性，取 `edit_id` 最大的一条 Edit；没有 Edit 时取 Static 值。
2. **Edits 优先**：ETL 重跑只刷新 Static 字段，然后**重放 Edits**，不得清空已核实地址、库存预占或补发状态。
3. **同一事务**：Action 先追加 Edit，再刷新 `live_*`；任一步失败则全部回滚。
4. **同一份代码**：ETL 与 Action 共用 `src/ontology/merge.py`，不得各写一套。
5. **可重建**：清空 `live_*` 后，能只凭 `static_*` 与 `ontology_edits_log` 重建出相同的 ETL 来源对象。
6. **Action 创建的对象**：补发产生的新运单只写入 `live_shipments`（`origin = 'ACTION'`），没有 Static 行；ETL 重跑不得删除它。

## 4. Link 元数据注册表契约（`src/ontology/registry.py`，S02_a 启用）
以结构化字典声明 `docs/02_DOMAIN_CONTRACT.md` §2 的全部 Link：正反向 `api_name`、源表与目标表、关联列、基数、单跳返回上限 `max_limit=50`。`search_around` 与 LLM Schema Map 都从这里生成，不得重复手写。

## 5. 4 段数据血缘强制字段
| 区段 | 字段 | 能回答的问题 |
| :--- | :--- | :--- |
| 1. 上游清洗 | `static_*.etl_batch_id` + `synced_at` | 这个原始值是哪一批导入的？ |
| 2. 本体融合 | `live_*.active_edit_id` → `ontology_edits_log.edit_id` | 当前值是谁、为什么改的？ |
| 3. 决策与 AI | `context_snapshot_json` + `llm_trace_id` | 做决定时系统看到了什么？ |
| 4. 外部副作用 | `wms_outbox.idempotency_key` + `status` | 外部系统收到了吗？有没有重复？ |

快照至少包含：决策所依据的对象字段值、规则结论、`reference_date`。Action 1 的快照还必须包含 `confirmation_ref`，其规则结论记为 `new_address_quality`（新地址的质量）。`reference_date` 以 `YYYY-MM-DD` 字符串保存。

## 6. 逐切片拆解学习路线
每完成一个切片，先亲手做“观察”，再不看文档回答“自测”。

| 切片 | 学会的概念 | 动手观察 | 自测问题 |
| :--- | :--- | :--- | :--- |
| `S01` | Object、Edits、Action | 改址后分别查 `static_customers`、`ontology_edits_log`、`live_customers`，再重跑 ETL | 为什么不直接 `UPDATE` 原表？ETL 重跑后，已核实的地址为什么还在？ |
| `S02_a` | Link、Search Around、Function | 从客户出发走到订单、包裹、商品 | Link 比普通外键多了什么？为什么状态纠偏不交给 LLM？ |
| `S02_b` | Submission criteria、Action 状态机 | 用两个会话同时批准同一张补发单 | 权限校验和提交条件有什么区别？ |
| `S02_c` | 由 Action 创建对象 | 查看退款提案及其快照 | 没有底表来源的对象，如何追溯来历？ |
| `S03` | Side effect、并发控制 | 连续触发自动补发，直到熔断 | 为什么先提交数据，再通知仓库？ |
| `S04` | 受限的 AI Tool | 用提示词诱导 AI 审批补发 | 为什么光靠提示词拦不住越权？ |
| `S05` | Automate | 观察巡检如何生成预警 | 自动化与人工操作应共用同一套 Action 吗？ |
| `S06` | 对象视图与应用 | 从一个页面追溯完整血缘 | 界面为什么不应该包含业务规则？ |
