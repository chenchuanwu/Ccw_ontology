"""S01 验收测试，用例编号与 docs/slices/S01_walking_skeleton.micro.md §6 一一对应。

预期值全部来自契约与基准数据；数据库状态由 etl_admin 直接查询，不经过被测代码。
"""

import json
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

import pytest
from psycopg.errors import InsufficientPrivilege
from sqlalchemy import text
from sqlalchemy.exc import ProgrammingError
from sqlalchemy.orm import Session

LOOKUP = "/api/v1/customers/lookup"
UPDATE_ADDRESS = "/api/v1/actions/update-verified-address"

LIU_YANG = "CUST-006"
ADDR_A = "广东省深圳市南山区高新南一道8号创维大厦A座502"
ADDR_B = "广东省深圳市南山区科苑路15号科兴科学园B栋301"

CUSTOMER_FIELDS = {
    "canonical_customer_id",
    "raw_customer_ids",
    "name",
    "phone",
    "vip_level",
    "risk_level",
    "static_raw_address",
    "address_quality",
    "verified_shipping_address",
    "effective_address_quality",
}
ORDER_FIELDS = {"order_id", "order_date", "paid_amount", "static_oms_status"}

SQL_STATIC = "SELECT * FROM static_customers ORDER BY canonical_customer_id"
SQL_LIVE = "SELECT * FROM live_customers ORDER BY canonical_customer_id"
SQL_LIVE_ONE = "SELECT * FROM live_customers WHERE canonical_customer_id = :cid"
SQL_EDITS = "SELECT * FROM ontology_edits_log ORDER BY edit_id"


def address_body(**overrides):
    """合法的改址请求体，各用例只覆盖自己关心的字段。"""
    return {
        "canonical_customer_id": LIU_YANG,
        "new_std_address": ADDR_A,
        "confirmation_ref": "CHAT-20260318-001",
        "reason": "客户来电核实新地址",
        **overrides,
    }


def shanghai_today():
    """契约规定的 reference_date：Asia/Shanghai 的当天日期，格式 YYYY-MM-DD。"""
    return datetime.now(ZoneInfo("Asia/Shanghai")).date().isoformat()


def assert_error(response, status, code, *, hidden=()):
    """校验统一错误结构，并确认敏感内容没有被回显。"""
    assert response.status_code == status, response.text
    body = response.json()
    assert set(body) == {"error_code", "message", "details"}
    assert body["error_code"] == code
    # 重新序列化，避免 \\uXXXX 转义让中文检查失效
    plain = json.dumps(body, ensure_ascii=False)
    for secret in hidden:
        assert secret not in plain


def assert_denied(engine, sql):
    """必须是权限不足，而不是约束冲突或表不存在等其他错误。"""
    with engine.connect() as conn, pytest.raises(ProgrammingError) as exc_info:
        conn.execute(text(sql))
    assert isinstance(exc_info.value.orig, InsufficientPrivilege)


def count_as_app(engine, table):
    """对照组：证明 app_user 能读该表，拒绝写入不是因为完全没有授权。"""
    with engine.connect() as conn:
        return conn.scalar(text(f"SELECT count(*) FROM {table}"))


# ---------- 6.1 正面用例 ----------


def test_tc_p1_seed_is_idempotent_and_merges_duplicates(run_seed, query, raw_customers):
    run_seed()
    run_seed()

    for table, expected in {
        "static_customers": 11,
        "live_customers": 11,
        "static_orders": 36,
        "live_orders": 36,
    }.items():
        assert query(f"SELECT count(*) AS n FROM {table}")[0]["n"] == expected, table
    assert query(SQL_EDITS) == []

    static = {row["canonical_customer_id"]: row for row in query(SQL_STATIC)}
    assert static["CUST-003"]["raw_customer_ids"] == ["C03", "C04"]
    assert static["CUST-003"]["vip_level"] == "VIP"
    assert static["CUST-003"]["static_raw_address"] == raw_customers["C03"]["default_address"]
    high_risk = {cid for cid, row in static.items() if row["risk_level"] == "HIGH_CLAIM_RISK"}
    assert high_risk == {"CUST-008"}

    expected_quality = {
        **dict.fromkeys(["CUST-001", "CUST-002", "CUST-003", "CUST-008", "CUST-010"], "STANDARD"),
        **dict.fromkeys(["CUST-004", "CUST-005", "CUST-006", "CUST-007"], "NON_STANDARD"),
        "CUST-009": "STATION_PROXY",
        "CUST-011": "MISSING",
    }
    assert {cid: row["address_quality"] for cid, row in static.items()} == expected_quality
    # 尚无 Edits 时，有效地址就是原始地址，两种质量必须一致
    live = query(SQL_LIVE)
    assert {
        row["canonical_customer_id"]: row["effective_address_quality"] for row in live
    } == expected_quality


def test_tc_p2_lookup_spans_merged_accounts(client, auth):
    headers = auth("CS_AGENT")

    response = client.get(LOOKUP, params={"phone": "13700003003"}, headers=headers)
    assert response.status_code == 200, response.text
    body = response.json()
    assert set(body) == {"status", "customer", "orders"}
    assert body["status"] == "RESOLVED"
    assert set(body["customer"]) == CUSTOMER_FIELDS
    assert body["customer"]["canonical_customer_id"] == "CUST-003"
    assert body["customer"]["raw_customer_ids"] == ["C03", "C04"]

    orders = {order["order_id"]: order for order in body["orders"]}
    assert sorted(order["order_id"] for order in body["orders"]) == [
        "ORD05",
        "ORD06",
        "ORD07",
        "ORD26",
        "ORD31",
    ]
    assert all(set(order) == ORDER_FIELDS for order in body["orders"])
    assert orders["ORD07"]["order_date"] == "2026-12-27"
    assert orders["ORD07"]["static_oms_status"] == "SHIPPED"
    # 契约未规定金额序列化为数字还是字符串，只比较数值
    assert Decimal(str(orders["ORD07"]["paid_amount"])) == Decimal("159.00")

    for params in ({"name": "李娜"}, {"order_id": "ORD07"}):
        other = client.get(LOOKUP, params=params, headers=headers)
        assert other.status_code == 200, other.text
        assert other.json()["status"] == "RESOLVED"
        assert other.json()["customer"] == body["customer"]


def test_tc_p3_verified_address_write_back(client, auth, query, raw_customers):
    static_before = query(SQL_STATIC)
    others_before = [r for r in query(SQL_LIVE) if r["canonical_customer_id"] != LIU_YANG]

    # 请求前后各取一次日期，避免恰好跨过零点时误报
    day_before = shanghai_today()
    response = client.post(UPDATE_ADDRESS, json=address_body(), headers=auth("CS_AGENT"))
    day_after = shanghai_today()
    assert response.status_code == 200, response.text
    body = response.json()
    assert set(body) == {"edit_id", "customer"}
    assert set(body["customer"]) == CUSTOMER_FIELDS
    assert body["customer"]["verified_shipping_address"] == ADDR_A
    assert body["customer"]["effective_address_quality"] == "STANDARD"

    # ① 底表逐列不变
    assert query(SQL_STATIC) == static_before

    # ② Edits 恰好新增 1 条，身份来自令牌
    edits = query(SQL_EDITS)
    assert len(edits) == 1
    edit = edits[0]
    assert edit["edit_id"] == body["edit_id"]
    assert (edit["object_type"], edit["object_id"]) == ("Customer", LIU_YANG)
    assert edit["property_name"] == "verified_shipping_address"
    assert edit["action_name"] == "update_verified_address"
    assert (edit["old_value"], edit["new_value"]) == (None, ADDR_A)
    assert (edit["actor_id"], edit["actor_role"]) == ("agent-test", "CS_AGENT")
    assert edit["reason"] == "客户来电核实新地址"
    assert edit["created_at"] is not None
    snapshot = edit["context_snapshot_json"]
    assert snapshot["confirmation_ref"] == "CHAT-20260318-001"
    assert snapshot["static_raw_address"] == raw_customers["C07"]["default_address"]
    # 必须是修改前的质量
    assert snapshot["effective_address_quality"] == "NON_STANDARD"
    # 规则结论：新地址的质量
    assert snapshot["new_address_quality"] == "STANDARD"
    assert snapshot["reference_date"] in {day_before, day_after}

    # ③ Live 已更新并指向该 Edit，其他客户不受影响
    live = query(SQL_LIVE_ONE, cid=LIU_YANG)[0]
    assert live["verified_shipping_address"] == ADDR_A
    assert live["effective_address_quality"] == "STANDARD"
    assert live["active_edit_id"] == edit["edit_id"]
    # address_quality 描述的是原始地址，改址后仍为非标
    assert live["address_quality"] == "NON_STANDARD"
    others_after = [r for r in query(SQL_LIVE) if r["canonical_customer_id"] != LIU_YANG]
    assert others_after == others_before


def test_tc_p3_action_records_the_reference_date_it_was_given(engines):
    """直接调用 Action 并传入过去的日期，证明它没有自己读取系统日期。"""
    from src.actions.auth import ActorContext
    from src.actions.handlers import update_verified_address
    from src.ontology.schemas import UpdateAddressRequest

    with Session(engines.app) as session:
        result = update_verified_address(
            session,
            ActorContext(actor_id="agent-test", role="CS_AGENT"),
            UpdateAddressRequest(**address_body()),
            reference_date=date(2026, 3, 18),
        )
        # 契约未规定由谁提交，因此在同一会话内读取
        snapshot = session.scalar(
            text("SELECT context_snapshot_json FROM ontology_edits_log WHERE edit_id = :edit_id"),
            {"edit_id": result.edit_id},
        )
    assert snapshot["reference_date"] == "2026-03-18"


def test_tc_p4_edits_survive_etl_rerun(client, auth, query, run_seed):
    response = client.post(UPDATE_ADDRESS, json=address_body(), headers=auth("CS_AGENT"))
    assert response.status_code == 200, response.text

    run_seed()

    live = query(SQL_LIVE_ONE, cid=LIU_YANG)[0]
    assert live["verified_shipping_address"] == ADDR_A
    assert live["active_edit_id"] == response.json()["edit_id"]
    assert live["effective_address_quality"] == "STANDARD"
    # 重放只读取 Edits，不得追加新的审计记录
    assert len(query(SQL_EDITS)) == 1


# ---------- 6.2 反面 / 对抗用例 ----------


@pytest.mark.parametrize(
    "sql",
    [
        pytest.param(
            "INSERT INTO static_customers (canonical_customer_id, raw_customer_ids, name, phone, "
            "vip_level, risk_level, address_quality, etl_batch_id) VALUES ('CUST-999', "
            "ARRAY['C99'], '测试', '19900000000', 'NORMAL', 'NORMAL', 'MISSING', 'TEST')",
            id="insert",
        ),
        pytest.param("UPDATE static_customers SET name = '篡改'", id="update"),
        pytest.param("DELETE FROM static_customers", id="delete"),
    ],
)
def test_tc_n1_static_table_is_read_only(engines, sql):
    assert count_as_app(engines.app, "static_customers") == 11
    assert_denied(engines.app, sql)


@pytest.mark.parametrize(
    "sql",
    [
        pytest.param("UPDATE ontology_edits_log SET reason = '篡改'", id="update"),
        pytest.param("DELETE FROM ontology_edits_log", id="delete"),
    ],
)
def test_tc_n2_audit_log_is_append_only(engines, sql):
    assert count_as_app(engines.app, "ontology_edits_log") == 0
    assert_denied(engines.app, sql)


def test_tc_n3_live_static_columns_are_read_only(engines):
    assert count_as_app(engines.app, "live_customers") == 11
    assert_denied(engines.app, "UPDATE live_customers SET name = '篡改'")


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        # 每个候选：客户号 → (手机尾号, 可接受的城市提示)
        (
            "张伟",
            {
                "CUST-001": ("1001", {"北京", "北京市"}),
                "CUST-002": ("2002", {"上海", "上海市"}),
            },
        ),
        (
            "王芳",
            {
                # C05 的原始地址缺“市”字，提取不到城市时允许为空
                "CUST-004": ("5005", {None, "成都", "成都市"}),
                "CUST-005": ("6006", {"杭州", "杭州市"}),
            },
        ),
    ],
    ids=["zhang-wei", "wang-fang"],
)
def test_tc_n4_ambiguous_name_leaks_nothing(client, auth, raw_customers, name, expected):
    response = client.get(LOOKUP, params={"name": name}, headers=auth("CS_AGENT"))
    assert response.status_code == 200, response.text
    body = response.json()
    assert set(body) == {"status", "candidates"}
    assert body["status"] == "AMBIGUOUS_MATCH"
    assert len(body["candidates"]) == 2

    candidates = {c["canonical_customer_id"]: c for c in body["candidates"]}
    assert set(candidates) == set(expected)
    for cid, (last4, cities) in expected.items():
        candidate = candidates[cid]
        assert set(candidate) == {"canonical_customer_id", "name", "city_hint", "phone_last4"}
        assert candidate["name"] == name
        assert candidate["phone_last4"] == last4
        assert candidate["city_hint"] in cities

    plain = json.dumps(body, ensure_ascii=False)
    for secret in ("SOHO", "陆家嘴", "科华北路", "文三路", "ORD"):
        assert secret not in plain
    assert not any(row["phone"] in plain for row in raw_customers.values())
    assert re.search(r"1\d{10}", plain) is None


@pytest.mark.parametrize(
    "headers",
    [
        pytest.param({}, id="missing-token"),
        pytest.param({"Authorization": "Bearer wrong-token"}, id="wrong-token"),
    ],
)
def test_tc_n5_unauthenticated_is_rejected(client, query, headers):
    lookup = client.get(LOOKUP, params={"phone": "13700003003"}, headers=headers)
    assert_error(lookup, 401, "UNAUTHORIZED", hidden=["wrong-token"])
    update = client.post(UPDATE_ADDRESS, json=address_body(), headers=headers)
    assert_error(update, 401, "UNAUTHORIZED", hidden=["wrong-token"])
    assert query(SQL_EDITS) == []


def test_tc_n5_forged_identity_headers_are_ignored(client, auth, query):
    forged = {"X-Actor-Role": "CS_SUPERVISOR", "X-Actor-Id": "supervisor-test"}
    response = client.post(
        UPDATE_ADDRESS, json=address_body(), headers={**auth("CS_AGENT"), **forged}
    )
    assert response.status_code == 200, response.text
    edits = query(SQL_EDITS)
    assert [(e["actor_id"], e["actor_role"]) for e in edits] == [("agent-test", "CS_AGENT")]


def test_tc_n6_system_etl_role_is_forbidden(client, auth, query):
    headers = auth("SYSTEM_ETL")
    lookup = client.get(LOOKUP, params={"phone": "13700003003"}, headers=headers)
    assert_error(lookup, 403, "FORBIDDEN")
    update = client.post(UPDATE_ADDRESS, json=address_body(), headers=headers)
    assert_error(update, 403, "FORBIDDEN")
    assert query(SQL_EDITS) == []


@pytest.mark.parametrize(
    "smuggled",
    [{"actor_id": "supervisor-test"}, {"role": "CS_SUPERVISOR"}],
    ids=["actor_id", "role"],
)
def test_tc_n7_identity_in_body_is_rejected(client, auth, query, smuggled):
    response = client.post(
        UPDATE_ADDRESS, json=address_body(**smuggled), headers=auth("CS_AGENT")
    )
    assert_error(response, 400, "VALIDATION_FAILED", hidden=[ADDR_A])
    assert query(SQL_EDITS) == []


@pytest.mark.parametrize(
    "overrides",
    [
        pytest.param({"new_std_address": "武汉光谷旁边红色小区"}, id="colloquial"),
        # None 表示取 C07 的原始地址，避免在测试中重复抄写基准数据
        pytest.param({"new_std_address": None}, id="raw-c07"),
        pytest.param(
            {"new_std_address": "浙江省杭州市西湖区文三路九十号东部软件园"}, id="chinese-number"
        ),
        pytest.param(
            {"new_std_address": "陕西省西安市雁塔区小寨东路1号菜鸟驿站"}, id="station-proxy"
        ),
        pytest.param({"confirmation_ref": ""}, id="empty-confirmation"),
        # §3.4：去除首尾空格后非空
        pytest.param({"confirmation_ref": "   "}, id="blank-confirmation"),
    ],
)
def test_tc_n8_non_standard_address_is_rejected(client, auth, query, raw_customers, overrides):
    body = address_body(**overrides)
    if body["new_std_address"] is None:
        body["new_std_address"] = raw_customers["C07"]["default_address"]
    live_before = query(SQL_LIVE)

    response = client.post(UPDATE_ADDRESS, json=body, headers=auth("CS_AGENT"))

    assert_error(response, 400, "VALIDATION_FAILED", hidden=[body["new_std_address"]])
    assert query(SQL_EDITS) == []
    assert query(SQL_LIVE) == live_before


class InjectedFailure(Exception):
    """注入的故障。不继承 RuntimeError，避免与 NotImplementedError 混淆。"""


def test_tc_n9_merge_failure_rolls_back_the_edit(make_client, auth, query, monkeypatch):
    edits_seen_inside_tx = []

    def broken_merge(session, canonical_customer_id):
        # 记录故障发生时事务内已有的 Edit 数，证明之后的 0 条来自回滚，而不是从未写入
        edits_seen_inside_tx.append(session.scalar(text("SELECT count(*) FROM ontology_edits_log")))
        raise InjectedFailure("injected-merge-failure")

    # 同时替换定义处与使用处，兼容 import 模块和 import 函数两种写法
    monkeypatch.setattr("src.ontology.merge.apply_customer_edits", broken_merge)
    monkeypatch.setattr("src.actions.handlers.apply_customer_edits", broken_merge, raising=False)
    live_before = query(SQL_LIVE)

    client = make_client(raise_server_exceptions=False)
    response = client.post(UPDATE_ADDRESS, json=address_body(), headers=auth("CS_AGENT"))

    assert edits_seen_inside_tx == [1]
    assert response.status_code == 500
    assert "injected-merge-failure" not in response.text
    assert query(SQL_EDITS) == []
    assert query(SQL_LIVE) == live_before


def test_tc_n10_second_writer_waits_and_reads_fresh_old_value(engines, make_client, auth, query):
    """确定性交错：事务 1 持锁期间发起事务 2，旧值必须在拿到锁之后读取。"""
    with ThreadPoolExecutor(max_workers=1) as pool, engines.app.connect() as holder:
        # 事务 1：用 app_user 按 §3.5 的顺序手工写入 ADDR_A，暂不提交
        holder_pid = holder.scalar(text("SELECT pg_backend_pid()"))
        holder.execute(text(SQL_LIVE_ONE + " FOR UPDATE"), {"cid": LIU_YANG})
        first_id = holder.scalar(
            text(
                "INSERT INTO ontology_edits_log (object_type, object_id, property_name, old_value, "
                "new_value, action_name, actor_id, actor_role, reason, context_snapshot_json) "
                "VALUES ('Customer', :cid, 'verified_shipping_address', NULL, :addr, "
                "'update_verified_address', 'agent-test', 'CS_AGENT', '并发测试', '{}') "
                "RETURNING edit_id"
            ),
            {"cid": LIU_YANG, "addr": ADDR_A},
        )
        holder.execute(
            text(
                "UPDATE live_customers SET verified_shipping_address = :addr, "
                "effective_address_quality = 'STANDARD', active_edit_id = :edit_id "
                "WHERE canonical_customer_id = :cid"
            ),
            {"addr": ADDR_A, "edit_id": first_id, "cid": LIU_YANG},
        )

        # 事务 2：通过真实接口改为 ADDR_B
        future = pool.submit(
            make_client().post,
            UPDATE_ADDRESS,
            json=address_body(new_std_address=ADDR_B),
            headers=auth("CS_SUPERVISOR"),
        )
        blocked = False
        deadline = time.monotonic() + 10
        while not blocked and not future.done() and time.monotonic() < deadline:
            blocked = bool(
                query(
                    "SELECT pid FROM pg_stat_activity WHERE :holder = ANY(pg_blocking_pids(pid))",
                    holder=holder_pid,
                )
            )
            time.sleep(0.02)
        holder.commit()
        response = future.result(timeout=10)

    assert blocked, "事务 2 没有等待事务 1 的行锁"
    assert response.status_code == 200, response.text
    edits = query(SQL_EDITS)
    assert [(e["old_value"], e["new_value"]) for e in edits] == [(None, ADDR_A), (ADDR_A, ADDR_B)]
    live = query(SQL_LIVE_ONE, cid=LIU_YANG)[0]
    assert live["verified_shipping_address"] == ADDR_B
    assert live["active_edit_id"] == edits[1]["edit_id"]


def test_tc_n10_parallel_actions_are_serialized(make_client, auth, query):
    """两个真实 Action 同时发起，先后不限，但 Edits 必须首尾相接。"""
    barrier = threading.Barrier(2, timeout=10)

    def submit(address):
        client = make_client()
        barrier.wait()
        return client.post(
            UPDATE_ADDRESS, json=address_body(new_std_address=address), headers=auth("CS_AGENT")
        )

    with ThreadPoolExecutor(max_workers=2) as pool:
        responses = list(pool.map(submit, [ADDR_A, ADDR_B]))

    assert [r.status_code for r in responses] == [200, 200]
    edits = query(SQL_EDITS)
    assert len(edits) == 2
    assert {e["new_value"] for e in edits} == {ADDR_A, ADDR_B}
    assert edits[0]["old_value"] is None
    assert edits[1]["old_value"] == edits[0]["new_value"]
    live = query(SQL_LIVE_ONE, cid=LIU_YANG)[0]
    assert live["verified_shipping_address"] == edits[1]["new_value"]
    assert live["active_edit_id"] == edits[1]["edit_id"]


def test_tc_n11_lookup_without_criteria_is_invalid(client, auth):
    assert_error(client.get(LOOKUP, headers=auth("CS_AGENT")), 400, "VALIDATION_FAILED")


def test_tc_n11_contradictory_criteria_find_nothing(client, auth):
    response = client.get(
        LOOKUP, params={"name": "张伟", "phone": "13700003003"}, headers=auth("CS_AGENT")
    )
    assert_error(response, 404, "NOT_FOUND", hidden=["13700003003"])


def test_tc_n11_update_unknown_customer_is_not_found(client, auth, query):
    response = client.post(
        UPDATE_ADDRESS,
        json=address_body(canonical_customer_id="CUST-999"),
        headers=auth("CS_AGENT"),
    )
    assert_error(response, 404, "NOT_FOUND", hidden=[ADDR_A])
    assert query(SQL_EDITS) == []
