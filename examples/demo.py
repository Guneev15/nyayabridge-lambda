"""Self-contained live demo for nyayabridge-lambda + Node.js DSC Bridge."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import boto3
import requests
from moto import mock_aws

from nyayabridge.aws.payload_guard import PayloadGuard
from nyayabridge.aws.secrets import SecretsResolver
from nyayabridge.aws.session_store import DynamoSessionStore
from nyayabridge.config import BridgeConfig, ExecutionMode
from nyayabridge.dsc_client import DscBridgeClient
from nyayabridge.lambda_handler import make_handler


def main() -> None:
    repo_root = Path(__file__).resolve().parents[1]
    dsc_dir = repo_root / "services" / "dsc-bridge"

    # 1. Start live Node.js DSC / e-Sign Bridge and call with HMAC-SHA256
    proc = subprocess.Popen(
        ["node", "src/server.js"],
        cwd=dsc_dir,
        env={**os.environ, "PORT": "4199", "DSC_HMAC_SECRET": "demo-hmac-secret-2026"},
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        time.sleep(0.6)
        sess = requests.Session()
        sess.trust_env = False  # Bypass corporate/system HTTP_PROXY on loopback
        dsc = DscBridgeClient("http://127.0.0.1:4199", "demo-hmac-secret-2026", session=sess)
        dsc_res = dsc.sign_filing_digest(
            portal="nclt",
            tenant_id="firm-1",
            document_sha256="a" * 64,
            signer_pan="ABCDE1234F",
            dry_run=True,
        )
        print("Node.js DSC Bridge response:", json.dumps(dsc_res, indent=2))
    finally:
        proc.terminate()
        proc.wait(timeout=5)

    # 2. Invoke AWS Lambda handler backed by moto DynamoDB, Secrets Manager, and S3
    with mock_aws():
        ddb = boto3.resource("dynamodb", region_name="ap-south-1")
        ddb.create_table(
            TableName="nyayabridge-portal-sessions",
            KeySchema=[{"AttributeName": "session_key", "KeyType": "HASH"}],
            AttributeDefinitions=[{"AttributeName": "session_key", "AttributeType": "S"}],
            BillingMode="PAY_PER_REQUEST",
        )
        secrets = boto3.client("secretsmanager", region_name="ap-south-1")
        s3 = boto3.client("s3", region_name="ap-south-1")
        s3.create_bucket(
            Bucket="nyayabridge-pdf-artifacts",
            CreateBucketConfiguration={"LocationConstraint": "ap-south-1"},
        )

        cfg = BridgeConfig(mode=ExecutionMode.SANDBOX, max_sync_payload_bytes=4096)
        handler = make_handler(
            config=cfg,
            session_store=DynamoSessionStore(cfg.dynamodb_session_table, dynamodb_resource=ddb),
            secrets=SecretsResolver(secrets_client=secrets),
            payload_guard=PayloadGuard(cfg.s3_artifact_bucket, max_bytes=4096, s3_client=s3),
        )

        r1 = handler({"httpMethod": "GET", "path": "/portals/ecourts/public_cause_list", "queryStringParameters": {}})
        print("\nLambda eCourts public_cause_list ->", r1["statusCode"], r1["body"])

        r2 = handler({"requestContext": {"http": {"method": "POST"}}, "rawPath": "/portals/ecourts/file_vakalatnama", "body": "{}"})
        print("\nLambda eCourts pending_capture ->", r2["statusCode"], r2["body"])

        r3 = handler(
            {
                "requestContext": {"http": {"method": "POST"}},
                "rawPath": "/portals/ecourts/download_order_pdf",
                "body": json.dumps({"params": {"cnr": "DLHC010012342026", "simulate_padding_bytes": 5000}}),
            }
        )
        print("\nLambda 6MB S3 Payload Guard ->", r3["statusCode"], r3["body"])

        r4 = handler(
            {
                "requestContext": {"http": {"method": "POST"}},
                "rawPath": "/portals/nclt/submit_appeal",
                "body": json.dumps({"params": {"appellant": "Mehta", "respondent": "Union"}, "dry_run": True}),
            }
        )
        print("\nLambda NCLT dry-run appeal ->", r4["statusCode"], r4["body"])


if __name__ == "__main__":
    main()
