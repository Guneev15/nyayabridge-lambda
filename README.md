# nyayabridge-lambda

> Serverless Indian legal-tech portal integration platform built on **AWS Lambda + API Gateway**, **DynamoDB** stateless session persistence, **AWS Secrets Manager**, **S3 6 MB payload offloading**, **PyMuPDF**, and an internal **Node.js DSC / e-Sign bridge**.

[![CI](https://github.com/Guneev15/nyayabridge-lambda/actions/workflows/ci.yml/badge.svg)](https://github.com/Guneev15/nyayabridge-lambda/actions/workflows/ci.yml)

---

## Problem Statement

Legal-tech platforms integrating with Indian court and tax portals (`eCourts`, `NCLT`, `GST`) face hard backend and serverless engineering challenges:
- **Stateless Lambda Traps**: Keeping portal cookies or CSRF tokens in module-level Python memory loses state on cold starts and leaks sessions across tenants.
- **Secret Leakage**: Logging request headers or exception payloads accidentally exposes `Cookie`, `Authorization: Bearer`, OTPs, and portal passwords to CloudWatch.
- **6 MB Payload Limit**: Synchronous AWS Lambda + API Gateway invocations crash when court order PDFs exceed 6 MB.
- **Fabricated Responses & Unsafe Mutations**: Guessing unverified portal response shapes or running real e-filing mutations during testing breaks customer workflows.
- **Cross-Runtime DSC / e-Sign**: Python scrapers/adapters must interoperate securely with a Node.js backend handling PKCS#7 / DSC signing flows.

`nyayabridge-lambda` implements a clean, production-patterned architecture solving every one of these failure modes.

---

## Architecture

```mermaid
flowchart TB
    APIGW["API Gateway (AWS_IAM Auth)\nREST v1 & HTTP v2 Proxy Events"] --> Lambda["Python AWS Lambda\n(lambda_handler.py)"]
    Lambda --> Registry["BasePortalAdapter\n(ecourts | nclt | gst)\nsandbox vs. live mode"]
    Registry --> DDB["DynamoDB\n(Stateless Sessions + TTL)"]
    Registry --> SM["AWS Secrets Manager\n(Portal Credentials & HMAC Keys)"]
    Registry --> Guard["PayloadGuard (>5.5 MB)\nPyMuPDF + Encrypted S3 Presigned URL"]
    Registry --> DSC["Node.js DSC / e-Sign Bridge\n(HMAC-SHA256 Internal Boundary)"]
```

---

## Key Engineering Guarantees

1. **Shared Provider / Adapter Pattern (`BasePortalAdapter`)**:
   - Config-driven `NYAYA_MODE=sandbox|live`. Adding a new portal means declaring its `EndpointSpec` manifest and response parsers rather than rewriting Lambda, IAM, or session plumbing.
2. **Honesty in Code (`verified` vs. `pending_capture`)**:
   - Endpoints marked `pending_capture` **always raise `PendingCaptureError` → HTTP `501 Not Implemented`**, even in `sandbox` mode. Unverified endpoints never return fake sample JSON.
3. **Irreversible Action Safety Model**:
   - Strictly separates `public_read` (BeautifulSoup HTML cause-list scraping), `authenticated_read` (session-gated APIs), and `irreversible_mutation` (appeal submissions, return filings).
   - Mutations default to `dry_run=True` SHA-256 request previews and refuse live execution unless `NYAYA_MODE=live` **and** `confirm_irreversible=True`.
4. **Stateless DynamoDB Sessions + Secret-Safe CloudWatch Logs**:
   - `DynamoSessionStore` persists cookies, CSRF tokens, and bearer tokens per `portal#tenant_id` with automatic DynamoDB TTL expiration.
   - `CloudWatchJsonFormatter` recursively redacts `Cookie`, `Set-Cookie`, `Authorization`, `password`, `otp`, `csrf_token`, and `dsc_pin`.
5. **6 MB Payload Guard + `PyMuPDF` Extraction**:
   - `PayloadGuard` checks serialized response size against AWS Lambda's 6 MB synchronous cap and offloads oversized PDFs to AES-256 encrypted S3 with presigned URLs alongside `PyMuPDF`-extracted metadata (`page_count`, `detected_cnr`, `detected_date`).
6. **Least-Privilege IAM & ECR Container Deployment (`template.yaml`, `Dockerfile`)**:
   - API Gateway enforces `AWS_IAM` auth (not exposed to the public internet), with scoped ARNs for DynamoDB, S3, and Secrets Manager.
7. **Node.js DSC / e-Sign Bridge (`services/dsc-bridge`)**:
   - Internal Node.js ESM service verifying `X-Nyaya-Timestamp` + `X-Nyaya-Signature` (`HMAC-SHA256` with `crypto.timingSafeEqual`) and enforcing `confirm_irreversible=true` on live signing.

---

## Repository Structure

```text
nyayabridge-lambda/
├── .github/workflows/ci.yml        # Python (ruff + pytest/moto) + Node.js (node --test) CI
├── Dockerfile                      # AWS Lambda Python 3.12 container image (ECR-ready)
├── template.yaml                   # AWS SAM template (AWS_IAM API Gateway, DynamoDB TTL, S3, Secrets)
├── examples/demo.py                # Live demo: Node.js DSC bridge + moto Lambda invocations
├── fixtures/                       # Versioned offline sandbox fixtures (HTML + JSON)
├── services/dsc-bridge/            # Node.js HMAC-authenticated DSC / e-Sign service
│   ├── src/dscSigner.js
│   ├── src/server.js
│   └── test/dscSigner.test.js
└── src/nyayabridge/
    ├── adapters/                   # BasePortalAdapter, ECourtsAdapter, NcltAdapter, GstPortalAdapter
    ├── aws/                        # DynamoSessionStore, SecretsResolver, PayloadGuard (6MB -> S3)
    ├── config.py                   # BridgeConfig (sandbox vs live)
    ├── contracts.py                # CaptureStatus, ActionSafety, PendingCaptureError (501)
    ├── dsc_client.py               # Python HMAC-SHA256 client for Node.js DSC bridge
    ├── lambda_handler.py           # API Gateway v1 & v2 proxy event handler
    ├── logging_utils.py            # CloudWatchJsonFormatter with secret redaction
    └── pdf_utils.py                # PyMuPDF court order parser
```

---

## Quickstart & Testing

```bash
# Install Python dependencies
pip install -e ".[dev]"

# Run the live end-to-end demo (Node.js DSC bridge + moto DynamoDB/S3/Secrets Lambda)
python examples/demo.py

# Run Python test suite (moto AWS mocks) & ruff lint
pytest -v --cov=nyayabridge
ruff check src tests

# Run Node.js DSC bridge tests
cd services/dsc-bridge
npm test
```
