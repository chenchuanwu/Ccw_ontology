# 执行计划（垂直切片调度台）

- **派生自**：`docs/02_DOMAIN_CONTRACT.md`、`docs/03_ARCHITECTURE_SPEC.md`、`docs/modules/DATA_ONTOLOGY_CONTRACT.md`
- **项目目的**：通过亲手实现来拆解学习 Palantir-like Ontology。每个切片的学习要点见 `docs/modules/DATA_ONTOLOGY_CONTRACT.md` §6。

## 1. 切片清单（S01 为最薄端到端链路，其后按风险从高到低逐条加厚）

| ID | 目标（1 句话） | 前置依赖 | 通道 | 可并行 | 可验证交付 | 状态 |
| :--- | :--- | :--- | :--- | :---: | :--- | :---: |
| **S01** | **Walking Skeleton**：客户与订单两个对象，打通“Static → Edits → Live”和 `Action 1` 核实改址 | - | 高风险 | 否 | Swagger 可查客户、可改址；底表不变、Edits 追加、Live 更新，且 ETL 重跑后改址仍在 | `TODO` |
| **S02_a** | **拆单穿透诊断**：加入包裹与商品、Link 注册表、`search_around`，计算订单真实状态 | S01 | 高风险 | 否 | `02` §5.1 的订单状态全部一致，如 `ORD10 → LOGISTICS_STUCK`、`ORD17 → IN_PROGRESS` | `TODO` |
| **S02_b** | **补发裁决与审批闭环**：6 步裁决、`Action 3` 提审、`Action 4` 主管裁决、库存行锁与 Outbox 写入 | S02_a | 高风险 | 否 | `02` §5.1 的补发裁决全部一致；一线与 AI 审批返回 403；并发批准只成功一次 | `TODO` |
| **S02_c** | **缺货转退款提案**：`Action 5` 与退款提案单 | S02_b | 高风险 | 否 | `SHP25`、`SHP27` 可生成提案；非缺货包裹被拒绝 | `TODO` |
| **S03** | **低额自动直通与全局熔断**：`Action 2`、熔断器、`Action 6` 主管恢复 | S02_b | 高风险 | 否 | `SHP37` 自动补发；并发双击只成功一次；超过阈值后降级，主管可恢复 | `TODO` |
| **S04** | **客服 Agent 与红线 Evals**：LangGraph 编排、受限 Tool（不含 `Action 4 / 6`）、对话 API | S02_c, S03 | 高风险 | 否 | 重名防泄密、状态纠偏、缺货拦截、提示词注入防越权的红线 Evals 100% 通过 | `TODO` |
| **S05** | **主动预警与新旧运单接替**：巡检、缺址提醒、Outbox Worker、模拟回执与补发运单 | S03 | 高风险 | 有条件（见 §2） | 预警清单与 `02` §5.1 一致；补发新单送达后原订单变为 `COMPLETED` | `TODO` |
| **S06** | **客服与主管工作台 UI**：查单对话、拆单卡片、审批台、血缘追踪页 | S04, S05 | 普通 | 否 | 浏览器完整演示“查单 → 补发 / 审批 → 血缘审计” | `TODO` |

## 2. 关键依赖与阻塞项
- **S01 开工前**：
  - [x] `docker compose` 已可用（2026-12-22，用户目录安装 v5.8.1，命令与 v2 相同）。
  - [ ] 仓库还没有远程。推送到 GitHub 后启用 `.github/workflows/gate.yml` 与主干保护，并确认一个故意失败的 PR 会被拦下。
- **S02_c 开工前**：查清 `docs/00_RAW_NOTES.md` 中 `ORD25`、`ORD31` 的金额差异，并确定退款金额的计算规则。`SHP27` 正好属于 `ORD25`。
- **S02_b / S03 写验收测试时**：基准数据没有覆盖以下场景，需在测试中另建数据，不修改 `seeds/fixture_data.json`：
  - 小额（≤ ¥100）但长期停滞 → 主管审批；
  - 小额、有库存、破损退回 → 自动直通；
  - 刚好停滞 5 天与 6 天的边界；
  - 一个包裹含多个 SKU；
  - 连续自动补发触发熔断（现有数据只有 `SHP37` 符合自动直通）。
- **S04 开工前**：
  - 在本地 `.env` 配置可用的 OpenAI-compatible 推理端点。
  - `PostgresSaver` 的表须由 `etl_admin` 创建，再授权给 `app_user`，不得为此放宽 `app_user` 的建表权限。
- **S05 开工前**：确定后台任务使用的服务身份及其权限，并登记到 `02` §4。
- **S04 与 S05 并行的条件**：两者都会修改数据库迁移与 `src/api/main.py`，默认串行。确需并行时，须先满足方法论 §三.1 的全部条件，并规定公共文件只归其中一个切片修改。

## 3. 明确延后的事项（及原因）
- `docs/modules/UI_IMPLEMENTATION_GUIDE.md`：S01 跑通后起草，S06 前定稿，避免底层契约微调引发返工。
- `docs/modules/AI_AGENT_EVALS_SPEC.md`：S03 合并后定稿，直接绑定已落地的 Tool 签名。
- 宏观多维经营分析：延后至 v2.0，v1.0 专注运营与受控写回。
