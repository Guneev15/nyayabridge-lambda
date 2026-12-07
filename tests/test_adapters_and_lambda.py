"""End-to-end tests for portal adapters, DynamoDB stateless sessions, Secrets Manager, S3 6MB offload, and CloudWatch redaction."""

from __future__ import annotations

import json
import logging
from typing import Any

import boto3
import pytest
from moto import mock_aws

from nyayabridge.adapters import build_adapter
from nyayabridge.aws.payload_guard import PayloadGuard
from nyayabridge.aws.secrets import SecretsResolver
from nyayabridge.aws.session_store import DynamoSessionStore, PortalSessionState
from nyayabridge.config import BridgeConfig, ExecutionMode
from nyayabridge.contracts import CaptureStatus, IrreversibleActionBlockedError, PendingCaptureError
from nyayabridge.dsc_client import compute_hmac_signature
from nyayabridge.lambda_handler import make_handler
from nyayabridge.logging_utils import CloudWatchJsonFormatter


def _create_aws_resources(region: str = "ap-south-1") -> tuple[Any, Any, Any]:
    ddb = boto3.resource("dynamodb", region_name=region)
    ddb.create_table(
        TableName="nyayabridge-portal-sessions",
        KeySchema=[{"AttributeName": "session_key", "KeyType": "HASH"}],
        AttributeDefinitions=[{"AttributeName": "session_key", "AttributeType": "S"}],
        BillingMode="PAY_PER_REQUEST",
    )
    secrets = boto3.client("secretsmanager", region_name=region)
    secrets.create_secret(
        Name="nyayabridge/portals/gst/firm-1",
        SecretString=json.dumps({"username": "gst_user_01", "password": "VerySecretPassword!"}),
    )
    s3 = boto3.client("s3", region_name=region)
    s3.create_bucket(
        Bucket="nyayabridge-pdf-artifacts",
        CreateBucketConfiguration={"LocationConstraint": region},
    )
    return ddb, secrets, s3


@mock_aws
def test_lambda_handles_v1_and_v2_events_and_enforces_501_for_pending_capture() -> None:
    ddb, sec_client, s3_client = _create_aws_resources()
    cfg = BridgeConfig(mode=ExecutionMode.SANDBOX)
    handler = make_handler(
        config=cfg,
        session_store=DynamoSessionStore(cfg.dynamodb_session_table, dynamodb_resource=ddb),
        secrets=SecretsResolver(secrets_client=sec_client),
        payload_guard=PayloadGuard(cfg.s3_artifact_bucket, s3_client=s3_client),
    )

    # API Gateway v1 REST proxy event -> public cause list HTML scraping
    v1_event = {
        "httpMethod": "GET",
        "path": "/portals/ecourts/public_cause_list",
        "queryStringParameters": {},
    }
    resp1 = handler(v1_event)
    assert resp1["statusCode"] == 200
    body1 = json.loads(resp1["body"])
    assert body1["data"]["court"] == "Delhi High Court - Cause List 07-12-2026"
    assert len(body1["data"]["entries"]) == 2

    # API Gateway v2 HTTP proxy event -> pending_capture endpoint MUST return HTTP 501
    v2_event = {
        "requestContext": {"http": {"method": "POST"}},
        "rawPath": "/portals/ecourts/file_vakalatnama",
        "body": json.dumps({"tenant_id": "firm-1"}),
    }
    resp2 = handler(v2_event)
    assert resp2["statusCode"] == 501
    assert json.loads(resp2["body"])["error"] == "pending_capture"


@mock_aws
def test_6mb_payload_guard_offloads_large_pdf_to_s3_with_presigned_url() -> None:
    ddb, sec_client, s3_client = _create_aws_resources()
    # Use a 4096-byte threshold in test to prove S3 offload triggers deterministically without allocating 6MB
    cfg = BridgeConfig(mode=ExecutionMode.SANDBOX, max_sync_payload_bytes=4096)
    handler = make_handler(
        config=cfg,
        session_store=DynamoSessionStore(cfg.dynamodb_session_table, dynamodb_resource=ddb),
        secrets=SecretsResolver(secrets_client=sec_client),
        payload_guard=PayloadGuard(
            cfg.s3_artifact_bucket, max_bytes=cfg.max_sync_payload_bytes, s3_client=s3_client
        ),
    )

    event = {
        "requestContext": {"http": {"method": "POST"}},
        "rawPath": "/portals/ecourts/download_order_pdf",
        "body": json.dumps({"params": {"cnr": "DLHC010012342026", "simulate_padding_bytes": 5000}}),
    }
    resp = handler(event)
    assert resp["statusCode"] == 200
    payload = json.loads(resp["body"])
    assert payload["offloaded_to_s3"] is True
    assert payload["presigned_url"].startswith("https://")
    assert payload["data"]["detected_cnr"] == "DLHC010012342026"
    assert payload["data"]["page_count"] == 1


@mock_aws
def test_dynamodb_stateless_session_persists_across_independent_lambda_invocations() -> None:
    ddb, sec_client, s3_client = _create_aws_resources()
    cfg = BridgeConfig(mode=ExecutionMode.SANDBOX)
    store_call_1 = DynamoSessionStore(cfg.dynamodb_session_table, dynamodb_resource=ddb)
    store_call_2 = DynamoSessionStore(cfg.dynamodb_session_table, dynamodb_resource=ddb)

    # Invocation 1 (e.g. cold Lambda A): authenticate and persist cookies/CSRF/bearer to DynamoDB
    gst_1 = build_adapter("gst", cfg, session_store=store_call_1)
    auth_resp = gst_1.execute("authenticate", tenant_id="firm-1")
    assert auth_resp.data["session_persisted"] is True

    # Invocation 2 (completely fresh Lambda B / empty memory): reload session from DynamoDB
    loaded: PortalSessionState | None = store_call_2.load("gst", "firm-1")
    assert loaded is not None
    assert loaded.authenticated is True
    assert loaded.cookies["AuthToken"] == "sandbox_cookie_value"
    assert loaded.csrf_token == "sandbox_csrf_token"

    gst_2 = build_adapter("gst", cfg, session_store=store_call_2)
    status_resp = gst_2.execute("gstr_filing_status", tenant_id="firm-1")
    assert status_resp.data["gstr3b_status"] == "Filed"


def test_irreversible_action_guard_and_pending_capture_in_adapters() -> None:
    cfg_sandbox = BridgeConfig(mode=ExecutionMode.SANDBOX)
    nclt = build_adapter("nclt", cfg_sandbox)

    # Dry-run preview works cleanly without executing mutation
    preview = nclt.execute(
        "submit_appeal",
        params={"appellant": "Mehta", "respondent": "State", "draft_id": "d_1"},
        dry_run=True,
    )
    assert preview.data["dry_run"] is True
    assert preview.data["submitted"] is False
    assert len(preview.data["digest_sha256"]) == 64

    # Real irreversible submission blocked in sandbox
    with pytest.raises(IrreversibleActionBlockedError):
        nclt.execute("submit_appeal", dry_run=False, confirm_irreversible=True)

    # Real irreversible submission blocked in live mode without explicit confirm_irreversible=True
    nclt_live = build_adapter("nclt", BridgeConfig(mode=ExecutionMode.LIVE))
    with pytest.raises(IrreversibleActionBlockedError):
        nclt_live.execute("submit_appeal", dry_run=False, confirm_irreversible=False)

    # Pending capture endpoint refuses even in sandbox
    gst = build_adapter("gst", cfg_sandbox)
    with pytest.raises(PendingCaptureError) as exc:
        gst.execute("submit_gstr_return")
    assert exc.value.status_code == 501
    assert gst.get_spec("submit_gstr_return").capture_status == CaptureStatus.PENDING_CAPTURE


def test_cloudwatch_formatter_never_leaks_secrets_or_cookies() -> None:
    formatter = CloudWatchJsonFormatter()
    record = logging.LogRecord(
        name="nyayabridge.test",
        level=logging.INFO,
        pathname=__file__,
        lineno=1,
        msg="Failed login with Cookie: sid=secret123 Authorization: Bearer jwt_abc_xyz",
        args=(),
        exc_info=None,
    )
    record.structured = {
        "tenant_id": "firm-1",
        "password": "MyRealPassword",
        "csrf_token": "csrf_999",
        "cookies": {"sid": "secret123"},
    }
    formatted = formatter.format(record)
    assert "secret123" not in formatted
    assert "jwt_abc_xyz" not in formatted
    assert "MyRealPassword" not in formatted
    assert "csrf_999" not in formatted
    assert "[REDACTED]" in formatted


def test_hmac_signature_helper_is_deterministic() -> None:
    sig = compute_hmac_signature("key", "1700000000", b'{"a":1}')
    assert len(sig) == 64
    assert sig == compute_hmac_signature("key", "1700000000", b'{"a":1}')
