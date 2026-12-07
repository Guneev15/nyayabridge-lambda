# nyayabridge-lambda

Serverless Indian legal-tech portal integration platform built on **AWS Lambda + API Gateway**, **DynamoDB** stateless session persistence, **AWS Secrets Manager**, **S3 6 MB payload offloading**, **PyMuPDF**, and a **Node.js DSC / e-Sign bridge**.

## Design Principles

1. **Shared Provider / Adapter Pattern (`BasePortalAdapter`)**:
   - Portals (`ecourts`, `nclt`, `gst`) share a unified execution contract with config-driven `NYAYA_MODE=sandbox|live`.
   - Adding a new portal means declaring its `EndpointSpec` manifest and response parsers rather than rewriting Lambda or AWS plumbing.
2. **Honesty in Code (`verified` vs. `pending_capture`)**:
   - Endpoints marked `pending_capture` **always raise `PendingCaptureError` → HTTP `501 Not Implemented`**, even in `sandbox` mode. The platform never invents or stubs unconfirmed response shapes.
3. **Irreversible Action Guards**:
   - Public HTML scraping (`public_read`), authenticated API reads (`authenticated_read`), and state-mutating filings (`irreversible_mutation`) are strictly separated.
   - Irreversible submissions support `dry_run=True` request/digest previews and refuse real execution unless `NYAYA_MODE=live` **and** `confirm_irreversible=True`.
4. **Stateless Lambda Execution & Secret-Safe Logging**:
   - Portal cookies, CSRF tokens, and bearer tokens are stored in DynamoDB with TTL (`DynamoSessionStore`), never in Lambda in-memory globals.
   - `CloudWatchJsonFormatter` scrubs cookies, `Authorization` headers, passwords, OTPs, and CSRF tokens from structured logs.
   - `PayloadGuard` checks serialized response size against AWS Lambda's 6 MB limit and automatically offloads large PDFs to encrypted S3 with presigned URLs.
5. **Least-Privilege IAM & Private Auth (`template.yaml`)**:
   - API Gateway uses `AWS_IAM` authorization by default (no public unauthenticated endpoints), scoped DynamoDB/S3/Secrets Manager ARNs, and ECR container packaging (`Dockerfile`).
6. **Node.js DSC / e-Sign Bridge (`services/dsc-bridge`)**:
   - Internal Node.js microservice authenticated via `HMAC-SHA256` (`X-Nyaya-Timestamp` + `X-Nyaya-Signature` with timing-safe comparison) for DSC / PKCS#7 signing challenges.

## Running Tests Locally

```bash
# Python Lambda + moto (DynamoDB, Secrets Manager, S3) tests
pip install -e ".[dev]"
pytest -v
ruff check src tests

# Node.js DSC bridge tests
cd services/dsc-bridge
npm test
```
