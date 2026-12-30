"""FastAPI 路由入口（S01 接口桩），严禁在此写 SQL 或业务规则。"""

from datetime import date
from typing import Annotated

from fastapi import FastAPI, Header

from src.ontology.schemas import (
    AmbiguousMatch,
    ResolvedCustomer,
    UpdateAddressRequest,
    UpdateAddressResult,
)

app = FastAPI(title="E-commerce Ontology Prototype")


def get_reference_date() -> date:
    """返回 Asia/Shanghai 的当天日期；这是全项目唯一允许读取系统日期的地方。"""
    raise NotImplementedError("S01 not implemented: api.main.get_reference_date")


@app.get("/health")
def health() -> dict[str, str]:
    """存活检查，免登录。"""
    raise NotImplementedError("S01 not implemented: GET /health")


@app.get("/api/v1/customers/lookup")
def lookup_customer(
    name: str | None = None,
    phone: str | None = None,
    order_id: str | None = None,
    authorization: Annotated[str | None, Header()] = None,
) -> ResolvedCustomer | AmbiguousMatch:
    """查询客户及其订单。"""
    raise NotImplementedError("S01 not implemented: GET /api/v1/customers/lookup")


@app.post("/api/v1/actions/update-verified-address")
def update_verified_address_route(
    req: UpdateAddressRequest,
    authorization: Annotated[str | None, Header()] = None,
) -> UpdateAddressResult:
    """Action 1：核实改址。"""
    raise NotImplementedError("S01 not implemented: POST /api/v1/actions/update-verified-address")
