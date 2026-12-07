"""eCourts India portal adapter: HTML cause-list scraping, authenticated case status, and PyMuPDF order download."""

from __future__ import annotations

import re
from typing import Any

from bs4 import BeautifulSoup

from nyayabridge.adapters.base import BasePortalAdapter
from nyayabridge.aws.session_store import PortalSessionState
from nyayabridge.contracts import ActionSafety, CaptureStatus, EndpointSpec, PortalResponse
from nyayabridge.pdf_utils import create_sample_order_pdf, extract_order_metadata


class ECourtsAdapter(BasePortalAdapter):
    """Adapter for eCourts Services (distinguishing public HTML scraping from authenticated APIs)."""

    portal_name = "ecourts"

    def manifest(self) -> dict[str, EndpointSpec]:
        return {
            "public_cause_list": EndpointSpec(
                operation="public_cause_list",
                method="GET",
                path="/ecourtindia_v6/?p=cause_list/index",
                capture_status=CaptureStatus.VERIFIED,
                action_safety=ActionSafety.PUBLIC_READ,
                requires_auth=False,
                verified_response_keys=["court", "date", "entries"],
                notes="Public HTML cause list parsed via BeautifulSoup + regex.",
            ),
            "case_status": EndpointSpec(
                operation="case_status",
                method="POST",
                path="/ecourtindia_v6/?p=home/viewHistory",
                capture_status=CaptureStatus.VERIFIED,
                action_safety=ActionSafety.AUTHENTICATED_READ,
                requires_auth=True,
                verified_response_keys=["cnr", "case_type", "next_hearing_date", "stage"],
                notes="Requires active session cookie + CSRF token persisted in DynamoDB.",
            ),
            "download_order_pdf": EndpointSpec(
                operation="download_order_pdf",
                method="GET",
                path="/ecourtindia_v6/?p=home/display_pdf",
                capture_status=CaptureStatus.VERIFIED,
                action_safety=ActionSafety.AUTHENTICATED_READ,
                requires_auth=True,
                verified_response_keys=["page_count", "detected_cnr", "offloaded_to_s3"],
                notes="Parses PDF with PyMuPDF and offloads >5.5MB payloads to S3.",
            ),
            "file_vakalatnama": EndpointSpec(
                operation="file_vakalatnama",
                method="POST",
                path="/ecourtindia_v6/?p=efiling/vakalatnama",
                capture_status=CaptureStatus.PENDING_CAPTURE,
                action_safety=ActionSafety.IRREVERSIBLE_MUTATION,
                requires_auth=True,
                notes="Authenticated e-filing response shape not yet captured from DevTools HAR.",
            ),
        }

    @staticmethod
    def parse_cause_list_html(html: str) -> dict[str, Any]:
        """Parse eCourts public cause-list HTML table cleanly using BeautifulSoup and regex."""
        soup = BeautifulSoup(html, "html.parser")
        heading = soup.find("h2", class_="court-title")
        court_name = heading.get_text(strip=True) if heading else "Unknown Court"
        date_match = re.search(r"(\d{2}-\d{2}-\d{4})", soup.get_text(" ", strip=True))
        entries: list[dict[str, str]] = []
        for row in soup.select("table#cause-list-table tbody tr"):
            cols = [td.get_text(" ", strip=True) for td in row.find_all("td")]
            if len(cols) >= 4:
                entries.append(
                    {
                        "sr_no": cols[0],
                        "case_number": cols[1],
                        "parties": cols[2],
                        "stage": cols[3],
                    }
                )
        return {
            "court": court_name,
            "date": date_match.group(1) if date_match else None,
            "entries": entries,
        }

    def _execute_sandbox(
        self,
        spec: EndpointSpec,
        *,
        tenant_id: str,
        params: dict[str, Any],
        dry_run: bool,
    ) -> PortalResponse:
        if spec.operation == "public_cause_list":
            html = self.load_fixture_text("ecourts_cause_list.html")
            parsed = self.parse_cause_list_html(html)
            return PortalResponse(
                portal=self.portal_name,
                operation=spec.operation,
                mode=self.config.mode.value,
                capture_status=spec.capture_status,
                action_safety=spec.action_safety,
                data=parsed,
            )

        if spec.operation == "case_status":
            data = self.load_fixture_json("ecourts_case_history.json")
            if params.get("cnr"):
                data["cnr"] = str(params["cnr"])
            return PortalResponse(
                portal=self.portal_name,
                operation=spec.operation,
                mode=self.config.mode.value,
                capture_status=spec.capture_status,
                action_safety=spec.action_safety,
                data=data,
            )

        if spec.operation == "download_order_pdf":
            cnr = str(params.get("cnr", "DLHC010012342026"))
            simulate_bytes = int(params.get("simulate_padding_bytes", 0))
            pdf_bytes = create_sample_order_pdf(
                cnr=cnr,
                order_date="07-12-2026",
                body_text="Matter listed for final arguments on 18-01-2027.",
                extra_padding_bytes=simulate_bytes,
            )
            meta = extract_order_metadata(pdf_bytes)
            if self.payload_guard is not None:
                payload = self.payload_guard.maybe_offload_pdf(
                    portal=self.portal_name,
                    case_ref=cnr,
                    pdf_bytes=pdf_bytes,
                    metadata=meta,
                )
            else:
                payload = {**meta, "pdf_size_bytes": len(pdf_bytes), "offloaded_to_s3": False}
            return PortalResponse(
                portal=self.portal_name,
                operation=spec.operation,
                mode=self.config.mode.value,
                capture_status=spec.capture_status,
                action_safety=spec.action_safety,
                data=payload,
                offloaded_to_s3=bool(payload.get("offloaded_to_s3")),
                presigned_url=payload.get("presigned_url"),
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
        base = str(params.get("base_url", "https://services.ecourts.gov.in")).rstrip("/")
        if spec.operation == "public_cause_list":
            resp = self.http.get(
                f"{base}{spec.path}",
                timeout=self.config.http_timeout_seconds,
            )
            resp.raise_for_status()
            return PortalResponse(
                portal=self.portal_name,
                operation=spec.operation,
                mode=self.config.mode.value,
                capture_status=spec.capture_status,
                action_safety=spec.action_safety,
                data=self.parse_cause_list_html(resp.text),
            )

        if session_state is None or not session_state.authenticated:
            raise PermissionError(
                f"No active authenticated DynamoDB session for '{self.portal_name}' tenant '{tenant_id}'."
            )

        headers = {"X-CSRF-Token": session_state.csrf_token or ""}
        if session_state.bearer_token:
            headers["Authorization"] = f"Bearer {session_state.bearer_token}"

        resp = self.http.post(
            f"{base}{spec.path}",
            cookies=session_state.cookies,
            headers=headers,
            data=params,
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
