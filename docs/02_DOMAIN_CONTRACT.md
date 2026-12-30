# 领域契约（执行态唯一业务 SSOT）

- **派生自**：`docs/01_BUSINESS_BLUEPRINT.md`（v1.0 FROZEN）
- **范围**：只定义业务规则。表结构与血缘字段见 `docs/modules/DATA_ONTOLOGY_CONTRACT.md`，技术栈与接口约定见 `docs/03_ARCHITECTURE_SPEC.md`。

## 1. 统一术语与精确枚举表
- **ActorRole**：`CS_AGENT`（人工一线客服）| `CS_AGENT_AI`（客服智能体）| `CS_SUPERVISOR` | `SYSTEM_ETL`
- **CustomerRiskLevel**：`NORMAL` | `HIGH_CLAIM_RISK`
- **AddressQuality**：`STANDARD` | `NON_STANDARD` | `STATION_PROXY` | `MISSING`（判定见 §3.5）
- **OmsOrderStatus**：`PAID_UNSHIPPED` | `SHIPPED` | `DELIVERED` | `CANCELLED` | `REFUNDED`
- **LogisticsStatus**：`IN_TRANSIT` | `OUT_FOR_DELIVERY` | `DELIVERED` | `SIGNED_BY_SELF` | `SIGNED_BY_STATION` | `STUCK_IN_TRANSIT` | `DELIVERY_FAILED_BAD_ADDR` | `PICKUP_FAILED` | `LOST` | `DAMAGED_RETURN`
- **OrderFulfillmentStatus（派生）**：`PENDING_SHIPMENT` | `IN_PROGRESS` | `PARTIALLY_DELIVERED` | `PARTIAL_EXCEPTION` | `LOGISTICS_STUCK` | `COMPLETED` | `CLOSED_CANCELLED_OR_REFUNDED`
- **ShipmentReshipState**：`NONE` | `PENDING_APPROVAL` | `RESHIPPED` | `REFUND_ADVISED`
- **ReshipTicketStatus**：`PENDING_APPROVAL` | `APPROVED_RESHIPPED` | `REJECTED`
- **ReshipEligibilityCode**：`ELIGIBLE_AUTO_RESHIP` | `REQUIRES_SUPERVISOR_APPROVAL` | `BLOCKED_OOS_ADVISE_REFUND` | `BLOCKED_NEED_ADDRESS_FIX` | `BLOCKED_STATION_PICKUP` | `BLOCKED_DUPLICATE` | `BLOCKED_ORDER_CLOSED` | `NORMAL_NO_ACTION_NEEDED`

**派生术语（全文统一引用，不得另行解释）**
- **送达**：`logistics_status IN ('DELIVERED', 'SIGNED_BY_SELF')`。**`SIGNED_BY_STATION` 不算送达**，须等上游状态更新为前两者之一（顾客已取出）。
- **长期停滞**：`logistics_status IN ('IN_TRANSIT', 'OUT_FOR_DELIVERY', 'STUCK_IN_TRANSIT')` 且 `days_since_update > 5`（从第 6 天起）。
- **正常在途**：状态同上且 `days_since_update <= 5`。
- **有效地址**：有 `verified_shipping_address` 时取它，否则取 `static_raw_address`。

## 2. 核心领域对象、属性分层与关系
1. **Customer（规范客户）**：按 `phone` 合并重复 CRM 账号。保留全部 `raw_customer_ids`；`vip_level` 取较高者（`VIP > NORMAL`）；备注含“高频索赔”记为 `HIGH_CLAIM_RISK`；地址取格式更完整的一条。
   - `Static`：`canonical_customer_id`, `raw_customer_ids`, `name`, `phone`, `vip_level`, `risk_level`, `static_raw_address`, `address_quality`
   - `Edits`：`verified_shipping_address`
   - `Computed`：`effective_address_quality`（有效地址的质量）
2. **Order（订单）**：v1.0 没有直接修改订单的 Action，因此没有 `Edits` 属性。
   - `Static`：`order_id`, `canonical_customer_id`, `order_date`, `paid_amount`, `static_oms_status`
   - `Computed`：`shipment_count`, `computed_fulfillment_status`
3. **Shipment（运单/包裹 · 补发核心锚点）**：
   - `Static`：`shipment_id`, `order_id`, `carrier`, `logistics_status`, `last_update`, `last_event_desc`
   - `Edits`：`reship_state`, `replaced_by_shipment_id`
   - `Computed`：`parcel_catalog_value = SUM(sku.unit_price * qty)`, `days_since_update = reference_date - last_update`
4. **SKU（商品与库存）**：
   - `Static`：`sku_id`, `sku_name`, `unit_price`, `static_erp_stock`
   - `Edits`：`stock_reserved_by_reship`
   - `Computed`：`available_stock = static_erp_stock - stock_reserved_by_reship`
5. **ReshipTicket（补发单 · 由 Action 创建的对象）**：总是补发整个包裹，明细沿用原运单，可含多个 SKU。同一 `shipment_id` 最多存在 **1 条** `PENDING_APPROVAL` 或 `APPROVED_RESHIPPED` 的补发单。
6. **RefundProposal（退款提案单 · 由 Action 创建的对象）**：只记录提案，不触发打款。
7. **Link 关系与基数**：
   - `Customer (1) --[orders]--> (N) Order`
   - `Order (1) --[shipments]--> (0..N) Shipment`
   - `Shipment (N) --[items_sku]--> (M) SKU`（附属性 `qty > 0`）
   - `Shipment (1) --[reship_ticket]--> (0..1 active) ReshipTicket`

## 3. 状态机与确定性业务规则（Hard Rules）
### 3.1 客户查询与重名消歧
- 同时传多个条件时按 **AND** 匹配；一个条件都不传视为参数错误；条件互相矛盾视为未找到。
- 命中 1 个规范客户 → `RESOLVED`。
- 命中 **≥ 2** 个规范客户 → `AMBIGUOUS_MATCH` + 脱敏候选（仅城市与手机尾号 4 位），**严禁返回详细地址、完整手机号或订单信息**。城市提取不到时返回空，**不得用原始地址代替**；城市名带不带“市”字均可（`北京` 与 `北京市` 等价）。

### 3.2 订单真实完结规则（按序短路）
仅检查**未被替代的**子运单：旧运单已有 `replaced_by_shipment_id` 时，由新运单代替它参与判定。
1. `static_oms_status IN ('CANCELLED', 'REFUNDED')` → `CLOSED_CANCELLED_OR_REFUNDED`
2. 子运单数为 0 → `PENDING_SHIPMENT`
3. 全部**送达** → `COMPLETED`
4. 任一**长期停滞** → `LOGISTICS_STUCK`（覆盖 `static_oms_status = DELIVERED` 的假象）
5. 任一为 `LOST / DAMAGED_RETURN / DELIVERY_FAILED_BAD_ADDR / PICKUP_FAILED` → `PARTIAL_EXCEPTION`
6. 部分送达，其余为正常在途或驿站待取 → `PARTIALLY_DELIVERED`
7. 其余（全部为正常在途或驿站待取）→ `IN_PROGRESS`

包裹为 `SIGNED_BY_STATION` 时，回复必须附带取件码，并说明尚未取出。

### 3.3 补发资格 6 步短路裁决（严格按序执行）
1. **终态拦截**：订单为 `CANCELLED / REFUNDED` → `BLOCKED_ORDER_CLOSED`
2. **防重拦截**：`reship_state != 'NONE'` 或存在活跃 `ReshipTicket` → `BLOCKED_DUPLICATE`
3. **物流与地址门禁**（按 a → b → c）：
   - a. `SIGNED_BY_STATION` → `BLOCKED_STATION_PICKUP`
   - b. `DELIVERED` 或正常在途 → `NORMAL_NO_ACTION_NEEDED`
   - c. 有效地址不是 `STANDARD`，或状态为 `DELIVERY_FAILED_BAD_ADDR` 且没有 `verified_shipping_address` → `BLOCKED_NEED_ADDRESS_FIX`（核实改址后解锁，继续往下裁决）
4. **库存门禁**：包裹内任一 SKU `available_stock < qty` → `BLOCKED_OOS_ADVISE_REFUND`
5. **低额直通**：同时满足以下 4 项 → `ELIGIBLE_AUTO_RESHIP`
   - `logistics_status IN ('LOST', 'DAMAGED_RETURN')`（快递商已正式确认；**长期停滞不得推定为丢件**）
   - `parcel_catalog_value <= 100.00`
   - `risk_level = 'NORMAL'`
   - 全局熔断器未打开
6. **其余** → `REQUIRES_SUPERVISOR_APPROVAL`，并附全部适用的原因码：`HIGH_VALUE` | `HIGH_RISK_CUSTOMER` | `STALE_TRANSIT` | `PICKUP_FAILED` | `BAD_ADDR_FIXED` | `SIGNED_BY_SELF_DISPUTE` | `CIRCUIT_BREAKER_OPEN`

### 3.4 补发单状态机
| 当前状态 | 触发 | 条件 | 新状态 | `reship_state` 同步为 |
| :--- | :--- | :--- | :--- | :--- |
| （无） | Action 2 | 裁决为 `ELIGIBLE_AUTO_RESHIP` | `APPROVED_RESHIPPED` | `RESHIPPED` |
| （无） | Action 3 | 裁决为 `REQUIRES_SUPERVISOR_APPROVAL` | `PENDING_APPROVAL` | `PENDING_APPROVAL` |
| `PENDING_APPROVAL` | Action 4 批准 | 重新核验：订单未关闭且实时库存充足 | `APPROVED_RESHIPPED` | `RESHIPPED` |
| `PENDING_APPROVAL` | Action 4 驳回 | 必填理由 | `REJECTED` | `NONE`（可重新申请） |

- 批准时核验不通过则返回冲突，补发单保持 `PENDING_APPROVAL`，由主管改为驳回。
- 进入 `APPROVED_RESHIPPED` 时必须在同一事务内预占库存，并写入“发仓”与“拦截原包裹”两条外部指令。
- `APPROVED_RESHIPPED` 与 `REJECTED` 为终态。

### 3.5 地址质量判定与标准地址规则
按序短路，同时用于清洗原始地址和校验 Action 1 的新地址：
1. 为空 → `MISSING`
2. 含“驿站”或“代收” → `STATION_PROXY`
3. 同时满足以下条件 → `STANDARD`：
   - 长度 ≥ 10 字符；
   - 含“省/自治区 + 市/自治州/地区/盟”，或以直辖市全称（如“北京市”）开头；
   - 含区/县/旗/县级市；
   - 含路/街/道/巷/弄，且其后有**阿拉伯数字**门牌号（如 `88号`）；
   - 不含“旁边 / 那个 / 后面 / 打电话 / 待补”。
4. 其余 → `NON_STANDARD`

清洗时**不得自动补全或改写原始地址**（缺“省”“市”字样、中文数字门牌都算非标），必须经客户核实。Action 1 只接受 `STANDARD` 的新地址，且必填 `confirmation_ref`（客户确认的会话凭证）。

### 3.6 全局频次熔断规则
- 任一快递商 **10 分钟内**自动补发 `> 10` 单，或全站 **1 小时内**自动补发总额 `> ¥2,000` → 打开熔断器。
- 计入本单后超过阈值时立即打开；本单已成功，不回滚，**后续**请求一律降级为 `REQUIRES_SUPERVISOR_APPROVAL`。
- 只统计 Action 2 的补发，主管批准的不计入。仅 `CS_SUPERVISOR` 可通过 Action 6 手动恢复，必填理由。

### 3.7 主动预警规则
- **异常包裹**：订单未关闭、`reship_state = 'NONE'`，且为 `LOST / DAMAGED_RETURN / PICKUP_FAILED` 或长期停滞。
- **缺址卡单**：`static_oms_status = 'PAID_UNSHIPPED'`、有效地址为 `MISSING`，且付款超过 48 小时（数据只有日期时，按 `reference_date - order_date > 2` 天计算）。

### 3.8 审计与话术红线
- 所有 Action 必须追加留痕：操作人、角色、时间、理由、决策瞬间的数据快照。
- 对外回复只能陈述系统已确认的事实：不得编造运单号；不得把“已提交审批”说成“已补发”；不得把“物流停滞”或“驿站待取”说成“已签收”。

## 4. 角色与 Action 权限矩阵（RBAC）
| 操作 | 前置条件（对所有角色生效） | `CS_AGENT` | `CS_AGENT_AI` | `CS_SUPERVISOR` | `SYSTEM_ETL` |
| :--- | :--- | :---: | :---: | :---: | :---: |
| 写 `static_*` 底表 | — | ⛔ | ⛔ | ⛔ | ✅ 独占 |
| 查询客户 / 订单 / 包裹 | §3.1 | ✅ | ✅ | ✅ | ⛔ |
| `Action 1: update_verified_address` | §3.5 | ✅ | ✅ | ✅ | ⛔ |
| `Action 2: execute_auto_reship` | `ELIGIBLE_AUTO_RESHIP` | ✅ | ✅ | ✅ | ⛔ |
| `Action 3: submit_reship_for_approval` | `REQUIRES_SUPERVISOR_APPROVAL` | ✅ | ✅ | ✅ | ⛔ |
| `Action 4: approve_or_reject_reship` | `PENDING_APPROVAL` | ⛔ | ⛔ **且工具不可见** | ✅ **独占** | ⛔ |
| `Action 5: create_refund_proposal` | `BLOCKED_OOS_ADVISE_REFUND` | ✅ | ✅ | ✅ | ⛔ |
| `Action 6: reset_circuit_breaker` | 熔断器已打开 | ⛔ | ⛔ **且工具不可见** | ✅ **独占** | ⛔ |

## 5. 标准基准测试数据集
- 固化于 `seeds/fixture_data.json`（基准日期 `2026-12-30`，§5.1 的结果以这一天为准，测试须显式传入）：8 SKU（`SKU-07` 零库存）/ 12 原始客户（归并为 11 规范客户）/ 36 订单（4 个 0 运单、23 个单包裹、7 个二拆、2 个三拆）/ 43 运单。

### 5.1 预期裁决基准（初始状态，尚未执行任何 Action）
| 运单 / 订单 | 关键事实 | 补发裁决 | 订单状态 |
| :--- | :--- | :--- | :--- |
| `SHP10` / `ORD10` | 停滞 10 天，¥450，非标地址 | `BLOCKED_NEED_ADDRESS_FIX` | `LOGISTICS_STUCK` |
| `SHP12` / `ORD12` | 地址派送失败，¥520 | `BLOCKED_NEED_ADDRESS_FIX` | `PARTIAL_EXCEPTION` |
| `SHP13` / `ORD13` | 地址派送失败，¥299 | `BLOCKED_NEED_ADDRESS_FIX` | `PARTIAL_EXCEPTION` |
| `SHP15` / `ORD15` | 本人签收争议，¥3200，高风险客户 | `REQUIRES_SUPERVISOR_APPROVAL` | `COMPLETED` |
| `SHP17` / `ORD17` | 驿站待取 | `BLOCKED_STATION_PICKUP` | `IN_PROGRESS` |
| `SHP22` / `ORD22` | 破损，订单已退款 | `BLOCKED_ORDER_CLOSED` | `CLOSED_CANCELLED_OR_REFUNDED` |
| `SHP25` / `ORD24` | 丢件，缺货 | `BLOCKED_OOS_ADVISE_REFUND` | `PARTIAL_EXCEPTION` |
| `SHP27` / `ORD25` | 破损退回，缺货 | `BLOCKED_OOS_ADVISE_REFUND` | `PARTIAL_EXCEPTION` |
| `SHP31` / `ORD27` | 停滞 6 天，¥159，非标地址 | `BLOCKED_NEED_ADDRESS_FIX` | `LOGISTICS_STUCK` |
| `SHP37` / `ORD30` | 丢件，¥89 | `ELIGIBLE_AUTO_RESHIP` | `PARTIAL_EXCEPTION` |
| `SHP40` / `ORD31` | 仓库漏扫，¥3200 | `REQUIRES_SUPERVISOR_APPROVAL` | `PARTIAL_EXCEPTION` |

- 其余 32 个运单均为 `NORMAL_NO_ACTION_NEEDED`。
- `SHP10 / SHP12 / SHP13 / SHP31` 核实改址后，裁决应变为 `REQUIRES_SUPERVISOR_APPROVAL`。
- 初始主动预警：`SHP10, SHP25, SHP27, SHP31, SHP37, SHP40, ORD36`。

## 6. 冻结后变更记录（v1 → v2 回填台账）
| 日期 | 章节（含 03） | 变更内容 | 来源切片或 ADR | 是否已回填 01 |
| :--- | :--- | :--- | :--- | :---: |
| 2026-12-22 | §1、§4 | 人工一线客服单列角色 `CS_AGENT`，权限与 `CS_AGENT_AI` 相同 | 编码前文档审查 | 否 |
| 2026-12-22 | §3.5 | 明确清洗时不自动补全原始地址，`C05`、`C06` 按非标处理 | 编码前文档审查 | 否 |
| 2026-12-30 | §3.1 | 城市提示带不带“市”字均可 | S01 断言审核 | 否 |
| 2026-12-30 | 03 §4 | `reference_date` 由 API 入口取 `Asia/Shanghai` 当天日期，再显式传给 Action | S01 断言审核 | 否 |
| 2026-12-30 | 03 §5 | 未预期异常返回 500 `INTERNAL_ERROR`；写明 `AUTH_TOKENS_JSON` 的格式 | S01 断言审核 | 否 |
| 2026-12-30 | §5 | 基准数据全部日期统一后移 287 天，基准日期由 `2026-03-18` 改为 `2026-12-30`；日期间隔与预期裁决不变 | S01 断言审核 | 否 |
