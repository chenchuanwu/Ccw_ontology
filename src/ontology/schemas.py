"""枚举与出入参契约（S01 接口桩）：只声明字段，校验规则留给编码阶段。"""

from datetime import date
from decimal import Decimal
from enum import StrEnum
from typing import Literal

from pydantic import BaseModel


class ActorRole(StrEnum):
    CS_AGENT = "CS_AGENT"
    CS_AGENT_AI = "CS_AGENT_AI"
    CS_SUPERVISOR = "CS_SUPERVISOR"
    SYSTEM_ETL = "SYSTEM_ETL"


class CustomerRiskLevel(StrEnum):
    NORMAL = "NORMAL"
    HIGH_CLAIM_RISK = "HIGH_CLAIM_RISK"


class AddressQuality(StrEnum):
    STANDARD = "STANDARD"
    NON_STANDARD = "NON_STANDARD"
    STATION_PROXY = "STATION_PROXY"
    MISSING = "MISSING"


class OmsOrderStatus(StrEnum):
    PAID_UNSHIPPED = "PAID_UNSHIPPED"
    SHIPPED = "SHIPPED"
    DELIVERED = "DELIVERED"
    CANCELLED = "CANCELLED"
    REFUNDED = "REFUNDED"


class CustomerLiveDTO(BaseModel):
    canonical_customer_id: str
    raw_customer_ids: list[str]
    name: str
    phone: str
    vip_level: str
    risk_level: CustomerRiskLevel
    static_raw_address: str | None
    address_quality: AddressQuality
    verified_shipping_address: str | None
    effective_address_quality: AddressQuality


class OrderSummaryDTO(BaseModel):
    """static_oms_status 只是订单系统的原始状态，不得当作真实物流结论。"""

    order_id: str
    order_date: date
    paid_amount: Decimal
    static_oms_status: OmsOrderStatus


class CustomerCandidate(BaseModel):
    """重名候选：只含脱敏信息，提取不到城市时 city_hint 为空。"""

    canonical_customer_id: str
    name: str
    city_hint: str | None
    phone_last4: str


class ResolvedCustomer(BaseModel):
    status: Literal["RESOLVED"]
    customer: CustomerLiveDTO
    orders: list[OrderSummaryDTO]


class AmbiguousMatch(BaseModel):
    status: Literal["AMBIGUOUS_MATCH"]
    candidates: list[CustomerCandidate]


class UpdateAddressRequest(BaseModel):
    """Action 1 入参。编码阶段须补上 extra="forbid"、去除首尾空格与非空校验。"""

    canonical_customer_id: str
    new_std_address: str
    confirmation_ref: str
    reason: str


class UpdateAddressResult(BaseModel):
    edit_id: int
    customer: CustomerLiveDTO
