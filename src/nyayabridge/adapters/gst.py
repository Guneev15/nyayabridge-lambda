"""GST portal adapter demonstrating Secrets Manager credential lookup + DynamoDB stateless sessions."""

from __future__ import annotations

from typing import Any

from nyayabridge.adapters.base import BasePortalAdapter
from nyayabridge.aws.session_store import DynamoSessionStore, PortalSessionState
from nyayabridge.contracts import ActionSafety, CaptureStatus, EndpointSpec, PortalResponse


class GstPortalAdapter(BasePortalAdapter):
    """Adapter for GST portal authentication, return status checks, and guarded return filing."""

    portal_name = "gst"

    def manifest(self) -> dict[str, EndpointSpec]:
        return {
            "authenticate": EndpointSpec(
                operation="authenticate",
                method="POST",
                path="/services/api/auth/login",
                capture_status=CaptureStatus.VERIFIED,
                action_safety=ActionSafety.AUTHENTICATED_READ,
                requires_auth=False,
                verified_response_keys=["authenticated", "session_persisted"],
                notes="Reads credentials from Secrets Manager and persists cookies/CSRF/bearer to DynamoDB.",
            ),
            "gstr_filing_status": EndpointSpec(
                operation="gstr_filing_status",
                method="GET",
                path="/services/api/returns/status",
                capture_status=CaptureStatus.VERIFIED,
                action_safety=ActionSafety.AUTHENTICATED_READ,
                requires_auth=True,
                verified_response_keys=["gstin", "return_period", "gstr3b_status"],
            ),
            "submit_gstr_return": EndpointSpec(
                operation="submit_gstr_return",
                method="POST",
                path="/services/api/returns/gstr3b/submit",
                capture_status=CaptureStatus.PENDING_CAPTURE,
                action_safety=ActionSafety.IRREVERSIBLE_MUTATION,
                requires_auth=True,
                notes="Final DSC submission payload pending live HAR capture.",
            ),
        }

    def _execute_sandbox(
        self,
        spec: EndpointSpec,
        *,
        tenant_id: str,
        params: dict[str, Any],
        dry_run: bool,
    ) -> PortalResponse:
        if spec.operation == "authenticate":
            state = PortalSessionState(
                session_key=DynamoSessionStore.build_key(self.portal_name, tenant_id),
                portal=self.portal_name,
                tenant_id=tenant_id,
                cookies={"AuthToken": "sandbox_cookie_value"},
                csrf_token="sandbox_csrf_token",
                bearer_token="sandbox_bearer_token",
                authenticated=True,
            )
            if self.session_store is not None:
                self.session_store.save(state)
            return PortalResponse(
                portal=self.portal_name,
                operation=spec.operation,
                mode=self.config.mode.value,
                capture_status=spec.capture_status,
                action_safety=spec.action_safety,
                data={"authenticated": True, "session_persisted": self.session_store is not None},
            )

        if spec.operation == "gstr_filing_status":
            data = self.load_fixture_json("gst_status.json")
            if params.get("gstin"):
                data["gstin"] = str(params["gstin"])
            return PortalResponse(
                portal=self.portal_name,
                operation=spec.operation,
                mode=self.config.mode.value,
                capture_status=spec.capture_status,
                action_safety=spec.action_safety,
                data=data,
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
        base = str(params.get("base_url", "https://services.gst.gov.in")).rstrip("/")
        if spec.operation == "authenticate":
            if self.secrets is None:
                raise RuntimeError("SecretsResolver required for live GST authentication.")
            creds = self.secrets.get_json_secret(
                f"{self.config.secrets_prefix}/{self.portal_name}/{tenant_id}"
            )
            resp = self.http.post(
                f"{base}{spec.path}",
                json={"username": creds["username"], "password": creds["password"]},
                headers={"Origin": base, "Referer": f"{base}/services/login"},
                timeout=self.config.http_timeout_seconds,
            )
            resp.raise_for_status()
            body = resp.json()
            state = PortalSessionState(
                session_key=DynamoSessionStore.build_key(self.portal_name, tenant_id),
                portal=self.portal_name,
                tenant_id=tenant_id,
                cookies=dict(resp.cookies.items()),
                csrf_token=resp.headers.get("X-CSRF-Token"),
                bearer_token=body.get("bearer_token"),
                authenticated=True,
            )
            if self.session_store is not None:
                self.session_store.save(state)
            return PortalResponse(
                portal=self.portal_name,
                operation=spec.operation,
                mode=self.config.mode.value,
                capture_status=spec.capture_status,
                action_safety=spec.action_safety,
                data={"authenticated": True, "session_persisted": self.session_store is not None},
            )

        if session_state is None or not session_state.authenticated:
            raise PermissionError(
                f"GST session missing or expired in DynamoDB for tenant '{tenant_id}'."
            )

        headers = {"Origin": base}
        if session_state.bearer_token:
            headers["Authorization"] = f"Bearer {session_state.bearer_token}"
        if session_state.csrf_token:
            headers["X-CSRF-Token"] = session_state.csrf_token
        resp = self.http.get(
            f"{base}{spec.path}",
            cookies=session_state.cookies,
            headers=headers,
            params=params,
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
