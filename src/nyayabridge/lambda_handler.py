"""AWS Lambda entrypoint supporting API Gateway v1 (REST) and v2 (HTTP) proxy events."""

from __future__ import annotations

import base64
import json
from typing import Any

from nyayabridge.adapters import build_adapter
from nyayabridge.aws.payload_guard import PayloadGuard
from nyayabridge.aws.secrets import SecretsResolver
from nyayabridge.aws.session_store import DynamoSessionStore
from nyayabridge.config import BridgeConfig
from nyayabridge.contracts import IrreversibleActionBlockedError, PendingCaptureError
from nyayabridge.logging_utils import get_logger

logger = get_logger("nyayabridge.lambda")


def parse_proxy_event(event: dict[str, Any]) -> tuple[str, str, dict[str, Any], dict[str, str]]:
    """Normalize API Gateway REST v1 and HTTP API v2 proxy events into `(method, path, body, query)`."""
    if "requestContext" in event and "http" in (event.get("requestContext") or {}):
        http_ctx = event["requestContext"]["http"]
        method = str(http_ctx.get("method", "GET")).upper()
        path = str(event.get("rawPath", "/"))
    else:
        method = str(event.get("httpMethod", "GET")).upper()
        path = str(event.get("path", "/"))

    query = dict(event.get("queryStringParameters") or {})
    raw_body = event.get("body")
    body: dict[str, Any] = {}
    if raw_body:
        if event.get("isBase64Encoded"):
            raw_body = base64.b64decode(raw_body).decode("utf-8")
        if isinstance(raw_body, str):
            body = dict(json.loads(raw_body))
        elif isinstance(raw_body, dict):
            body = dict(raw_body)
    return method, path, body, query


def _json_response(status_code: int, payload: dict[str, Any]) -> dict[str, Any]:
    return {
        "statusCode": status_code,
        "headers": {"Content-Type": "application/json"},
        "body": json.dumps(payload),
    }


def make_handler(
    *,
    config: BridgeConfig | None = None,
    session_store: DynamoSessionStore | None = None,
    secrets: SecretsResolver | None = None,
    payload_guard: PayloadGuard | None = None,
) -> Any:
    """Factory allowing dependency injection in moto tests while keeping standard `handler(event, context)`."""
    cfg = config or BridgeConfig.from_env()
    store = session_store or DynamoSessionStore(
        cfg.dynamodb_session_table, region_name=cfg.aws_region, ttl_seconds=cfg.session_ttl_seconds
    )
    sec = secrets or SecretsResolver(region_name=cfg.aws_region)
    guard = payload_guard or PayloadGuard(
        cfg.s3_artifact_bucket, max_bytes=cfg.max_sync_payload_bytes, region_name=cfg.aws_region
    )

    def handler(event: dict[str, Any], context: Any = None) -> dict[str, Any]:
        method, path, body, query = parse_proxy_event(event)
        parts = [p for p in path.strip("/").split("/") if p]
        # Expected route shape: /portals/{portal}/{operation}
        if len(parts) == 1 and parts[0] == "health":
            return _json_response(200, {"status": "ok", "mode": cfg.mode.value})

        if len(parts) != 3 or parts[0] != "portals":
            return _json_response(
                404,
                {"error": "Route not found", "expected": "/portals/{portal}/{operation}"},
            )

        portal, operation = parts[1], parts[2]
        tenant_id = str(body.get("tenant_id") or query.get("tenant_id") or "default")
        params = dict(body.get("params") or query)
        confirm_irreversible = bool(body.get("confirm_irreversible", False))
        dry_run = bool(body.get("dry_run", True))

        try:
            adapter = build_adapter(
                portal,
                cfg,
                session_store=store,
                secrets=sec,
                payload_guard=guard,
            )
            result = adapter.execute(
                operation,
                tenant_id=tenant_id,
                params=params,
                confirm_irreversible=confirm_irreversible,
                dry_run=dry_run,
            )
            return _json_response(200, result.model_dump())
        except PendingCaptureError as exc:
            logger.warning(
                "Pending capture endpoint invoked",
                extra={"structured": {"portal": portal, "operation": operation}},
            )
            return _json_response(
                501,
                {
                    "error": "pending_capture",
                    "detail": str(exc),
                    "portal": portal,
                    "operation": operation,
                },
            )
        except IrreversibleActionBlockedError as exc:
            return _json_response(
                409,
                {"error": "irreversible_action_blocked", "detail": str(exc)},
            )
        except PermissionError as exc:
            return _json_response(401, {"error": "unauthorized", "detail": str(exc)})
        except KeyError as exc:
            return _json_response(404, {"error": "unknown_portal_or_operation", "detail": str(exc)})

    return handler


def handler(event: dict[str, Any], context: Any = None) -> dict[str, Any]:
    """AWS Lambda module-level handler entrypoint."""
    return make_handler()(event, context)
