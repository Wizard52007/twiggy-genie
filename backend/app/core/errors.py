"""Structured domain exceptions mapped consistently to HTTP error responses."""

from __future__ import annotations

from typing import Any


class DomainError(Exception):
    """Base error carrying an HTTP status code, machine code, and structured details."""

    def __init__(
        self,
        code: str,
        message: str,
        *,
        status_code: int = 400,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code
        self.details: dict[str, Any] = details or {}

    def to_payload(self) -> dict[str, Any]:
        return {
            "error": {
                "code": self.code,
                "message": self.message,
                "details": self.details,
            }
        }


class UnauthorizedError(DomainError):
    def __init__(self, message: str = "Authentication required.", *, code: str = "UNAUTHORIZED"):
        super().__init__(code=code, message=message, status_code=401)


class ForbiddenError(DomainError):
    def __init__(self, message: str = "Action forbidden.", *, code: str = "FORBIDDEN"):
        super().__init__(code=code, message=message, status_code=403)


class NotFoundError(DomainError):
    def __init__(self, message: str = "Resource not found.", *, code: str = "NOT_FOUND"):
        super().__init__(code=code, message=message, status_code=404)


class ConflictError(DomainError):
    def __init__(
        self,
        code: str,
        message: str,
        *,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(code=code, message=message, status_code=409, details=details)


class PolicyViolationError(DomainError):
    def __init__(
        self,
        code: str,
        message: str,
        *,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(code=code, message=message, status_code=422, details=details)
