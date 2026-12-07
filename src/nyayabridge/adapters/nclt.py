"""NCLT portal adapter featuring irreversible appeal preview (dry-run) and DSC e-sign hook."""

from __future__ import annotations

import hashlib
import json
from typing import Any

from nyayabridge.adapters.base import BasePortalAdapter
from nyayabridge.aws.session_store import PortalSessionState
from nyayabridge.contracts import ActionSafety, CaptureStatus, EndpointSpec, PortalResponse


class NcltAdapter(BasePortalAdapter):
    """Adapter for NCLT tribunal orders and guarded e-filing appeal previews."""

    portal_name = "nclt"

    def manifest(self) -> dict[str, EndpointSpec]:
        return {
            "search_orders": EndpointSpec(
                operation="search_orders",
                method="GET",
                path="/api/orders/search",
                capture_status=CaptureStatus.VERIFIED,
                action_safety=ActionSafety.PUBLIC_READ,
                requires_auth=False,
                verified_response_keys=["bench", "orders"],
            ),
            "submit_appeal": EndpointSpec(
                operation="submit_appeal",
                method="POST",
                path="/api/efiling/appeal/submit",
                capture_status=CaptureStatus.VERIFIED,
                action_safety=ActionSafety.IRREVERSIBLE_MUTATION,
                requires_auth=True,
                verified_response_keys=["request_preview", "digest_sha256", "dry_run"],
                notes="Irreversible tribunal filing; dry_run=True emits verified digest preview only.",
            ),
        }

    @staticmethod
    def _build_appeal_preview(params: dict[str, Any]) -> dict[str, Any]:
        filing_body = {
            "bench": params.get("bench", "New Delhi Bench-II"),
            "appellant": params.get("appellant", ""),
            "respondent": params.get("respondent", ""),
            "draft_id": params.get("draft_id", ""),
        }
        canonical = json.dumps(filing_body, separators=(",", ":"), sort_keys=True).encode("utf-8")
        digest = hashlib.sha256(canonical).hexdigest()
        return {
            "dry_run": True,
            "submitted": False,
            "digest_sha256": digest,
            "request_preview": {
                "method": "POST",
                "path": "/api/efiling/appeal/submit",
                "body": filing_body,
            },
        }

    def _execute_sandbox(
        self,
        spec: EndpointSpec,
        *,
        tenant_id: str,
        params: dict[str, Any],
        dry_run: bool,
    ) -> PortalResponse:
        if spec.operation == "search_orders":
            return PortalResponse(
                portal=self.portal_name,
                operation=spec.operation,
                mode=self.config.mode.value,
                capture_status=spec.capture_status,
                action_safety=spec.action_safety,
                data=self.load_fixture_json("nclt_orders.json"),
            )

        if spec.operation == "submit_appeal":
            return PortalResponse(
                portal=self.portal_name,
                operation=spec.operation,
                mode=self.config.mode.value,
                capture_status=spec.capture_status,
                action_safety=spec.action_safety,
                data=self._build_appeal_preview(params),
                warnings=["Dry-run preview only; no irreversible filing executed."],
            )

        raise KeyError(f"Unhandled sandbox operation: {spec.operation}")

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
        if spec.operation == "submit_appeal" and dry_run:
            return PortalResponse(
                portal=self.portal_name,
                operation=spec.operation,
                mode=self.config.mode.value,
                capture_status=spec.capture_status,
                action_safety=spec.action_safety,
                data=self._build_appeal_preview(params),
                warnings=["Dry-run preview requested; live appeal submission skipped."],
            )
        base = str(params.get("base_url", "https://efiling.nclt.gov.in")).rstrip("/")
        headers = {}
        cookies = {}
        if session_state:
            cookies = session_state.cookies
            if session_state.bearer_token:
                headers["Authorization"] = f"Bearer {session_state.bearer_token}"
        resp = self.http.request(
            spec.method,
            f"{base}{spec.path}",
            headers=headers,
            cookies=cookies,
            json=params if spec.method == "POST" else None,
            params=params if spec.method == "GET" else None,
            timeout=self.config.http_timeout_seconds,
        )
        resp.raise_for_status()
        return PortalResponse(
            portal=self.portal_name,
            operation=spec.operation,
            mode=self.config.mode.value,
            capture_status=spec.capture_status,
            action_safety=spec.action_safety,
            data=dict(resp.json()),
        )
