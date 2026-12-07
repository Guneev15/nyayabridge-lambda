"""Shared Provider/Adapter base class enforcing verified vs pending_capture and sandbox vs live."""

from __future__ import annotations

import json
import os
from abc import ABC, abstractmethod
from pathlib import Path
from typing import Any

import requests

from nyayabridge.aws.payload_guard import PayloadGuard
from nyayabridge.aws.secrets import SecretsResolver
from nyayabridge.aws.session_store import DynamoSessionStore, PortalSessionState
from nyayabridge.config import BridgeConfig, ExecutionMode
from nyayabridge.contracts import (
    ActionSafety,
    CaptureStatus,
    EndpointSpec,
    IrreversibleActionBlockedError,
    PendingCaptureError,
    PortalResponse,
)
from nyayabridge.logging_utils import get_logger

FIXTURES_DIR = Path(
    os.environ.get("NYAYA_FIXTURES_DIR", Path(__file__).resolve().parents[3] / "fixtures")
)


class BasePortalAdapter(ABC):
    """Base portal adapter: adding a new portal means declaring its manifest and hooks."""

    portal_name: str = ""

    def __init__(
        self,
        config: BridgeConfig,
        *,
        session_store: DynamoSessionStore | None = None,
        secrets: SecretsResolver | None = None,
        payload_guard: PayloadGuard | None = None,
        http_session: requests.Session | None = None,
    ) -> None:
        self.config = config
        self.session_store = session_store
        self.secrets = secrets
        self.payload_guard = payload_guard
        self.http = http_session or requests.Session()
        self.logger = get_logger(f"nyayabridge.{self.portal_name}")

    @abstractmethod
    def manifest(self) -> dict[str, EndpointSpec]:
        """Return all operations supported by this portal mapped by operation name."""

    def get_spec(self, operation: str) -> EndpointSpec:
        specs = self.manifest()
        if operation not in specs:
            raise KeyError(f"Unknown operation '{operation}' for portal '{self.portal_name}'.")
        return specs[operation]

    def execute(
        self,
        operation: str,
        *,
        tenant_id: str = "default",
        params: dict[str, Any] | None = None,
        confirm_irreversible: bool = False,
        dry_run: bool = True,
    ) -> PortalResponse:
        """Centralized dispatch enforcing capture verification, safety guards, and mode routing."""
        spec = self.get_spec(operation)
        params = params or {}

        # 1. Honesty gate: NEVER fabricate or stub a pending_capture endpoint—even in sandbox!
        if spec.capture_status == CaptureStatus.PENDING_CAPTURE:
            raise PendingCaptureError(self.portal_name, operation, spec.notes)

        # 2. Irreversible mutation gate: require explicit opt-in & forbid real execution in sandbox
        if spec.action_safety == ActionSafety.IRREVERSIBLE_MUTATION:
            if not dry_run:
                if self.config.mode == ExecutionMode.SANDBOX:
                    raise IrreversibleActionBlockedError(
                        self.portal_name,
                        operation,
                        "Real irreversible submission is forbidden in sandbox mode; use dry_run=True for preview.",
                    )
                if not confirm_irreversible:
                    raise IrreversibleActionBlockedError(
                        self.portal_name,
                        operation,
                        "Pass confirm_irreversible=True to execute a real filing/mutation.",
                    )

        # 3. Authenticated endpoints check session state when in live mode
        session_state: PortalSessionState | None = None
        if spec.requires_auth and self.session_store is not None:
            session_state = self.session_store.load(self.portal_name, tenant_id)

        self.logger.info(
            "Dispatching portal operation",
            extra={
                "structured": {
                    "portal": self.portal_name,
                    "operation": operation,
                    "mode": self.config.mode.value,
                    "tenant_id": tenant_id,
                    "safety": spec.action_safety.value,
                    "dry_run": dry_run,
                }
            },
        )

        if self.config.mode == ExecutionMode.SANDBOX:
            return self._execute_sandbox(spec, tenant_id=tenant_id, params=params, dry_run=dry_run)
        return self._execute_live(
            spec,
            tenant_id=tenant_id,
            params=params,
            session_state=session_state,
            dry_run=dry_run,
            confirm_irreversible=confirm_irreversible,
        )

    def load_fixture_text(self, relative_path: str) -> str:
        return (FIXTURES_DIR / relative_path).read_text(encoding="utf-8")

    def load_fixture_json(self, relative_path: str) -> dict[str, Any]:
        return dict(json.loads(self.load_fixture_text(relative_path)))

    @abstractmethod
    def _execute_sandbox(
        self,
        spec: EndpointSpec,
        *,
        tenant_id: str,
        params: dict[str, Any],
        dry_run: bool,
    ) -> PortalResponse:
        """Run offline against verified sandbox fixtures."""

    @abstractmethod
    def _execute_live(
        self,
        spec: EndpointSpec,
        *,
        tenant_id: str,
        params: dict[str, Any],
        session_state: PortalSessionState | None,
        dry_run: bool,
        confirm_irreversible: bool,
    ) -> PortalResponse:
        """Run against live HTTP transport using DynamoDB session & Secrets Manager."""
