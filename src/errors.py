"""统一错误体系（S01 接口桩），错误码见 docs/03_ARCHITECTURE_SPEC.md §5。"""

from typing import Any


class DomainError(Exception):
    """业务异常基类，由 API 层转换为 {error_code, message, details}。"""

    def __init__(
        self,
        error_code: str,
        message: str,
        *,
        http_status: int,
        details: dict[str, Any] | None = None,
    ) -> None:
        raise NotImplementedError("S01 not implemented: errors.DomainError")
