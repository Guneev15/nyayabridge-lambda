"""Honest endpoint contracts: verified vs pending_capture (501) and irreversible mutation guards."""

from __future__ import annotations

from enum import Enum
from typing import Any

from pydantic import BaseModel, Field


class CaptureStatus(str, Enum):
    """Whether an endpoint's live request/response shape has been confirmed via HAR/DevTools."""

    VERIFIED = "verified"
    PENDING_CAPTURE = "pending_capture"


class ActionSafety(str, Enum):
    """Distinguishes unauthenticated scraping, authenticated APIs, and irreversible filings."""

    PUBLIC_READ = "public_read"
    AUTHENTICATED_READ = "authenticated_read"
    IRREVERSIBLE_MUTATION = "irreversible_mutation"


class PendingCaptureError(NotImplementedError):
    """Raised whenever an unverified endpoint is invoked -> maps cleanly to HTTP 501."""

    status_code = 501

    def __init__(self, portal: str, operation: str, reason: str = "") -> None:
        detail = f" ({reason})" if reason else ""
        super().__init__(
            f"Portal '{portal}' operation '{operation}' is marked 'pending_capture'{detail}. "
            "Refusing to invent or stub an unconfirmed response shape."
        )
        self.portal = portal
        self.operation = operation


class IrreversibleActionBlockedError(PermissionError):
    """Raised when an irreversible filing/mutation is called without explicit confirmation or in sandbox."""

    status_code = 409

    def __init__(self, portal: str, operation: str, reason: str) -> None:
        super().__init__(f"Blocked irreversible action '{portal}.{operation}': {reason}")
        self.portal = portal
        self.operation = operation


class EndpointSpec(BaseModel):
    """Declarative specification for one endpoint on a legal-tech portal adapter."""

    operation: str
    method: str
    path: str
    capture_status: CaptureStatus
    action_safety: ActionSafety
    requires_auth: bool = False
    verified_response_keys: list[str] = Field(default_factory=list)
    notes: str = ""


class PortalResponse(BaseModel):
    """Standardized response envelope returned by all portal adapters."""

    portal: str
    operation: str
    mode: str
    capture_status: CaptureStatus
    action_safety: ActionSafety
    data: dict[str, Any] = Field(default_factory=dict)
    offloaded_to_s3: bool = False
    presigned_url: str | None = None
    warnings: list[str] = Field(default_factory=list)
