import test from "node:test";
import assert from "node:assert/strict";
import crypto from "node:crypto";
import { processDscSignRequest, verifyHmacSignature } from "../src/dscSigner.js";

test("verifyHmacSignature validates matching signature and rejects tampering", () => {
  const secret = "super-internal-hmac-key";
  const ts = "1796643000";
  const body = Buffer.from('{"portal":"nclt"}', "utf8");
  const sig = crypto.createHmac("sha256", secret).update(`${ts}.`).update(body).digest("hex");

  assert.equal(verifyHmacSignature(secret, ts, body, sig), true);
  assert.equal(verifyHmacSignature(secret, ts, Buffer.from('{"portal":"gst"}'), sig), false);
});

test("processDscSignRequest blocks non-dry-run without confirm_irreversible", () => {
  const digest = "a".repeat(64);
  assert.throws(
    () =>
      processDscSignRequest({
        portal: "nclt",
        tenant_id: "firm-1",
        document_sha256: digest,
        signer_pan: "ABCDE1234F",
        dry_run: false,
        confirm_irreversible: false,
      }),
    (err) => err.statusCode === 409
  );
});

test("processDscSignRequest returns dry_run_challenge safely", () => {
  const digest = "b".repeat(64);
  const res = processDscSignRequest({
    portal: "nclt",
    tenant_id: "firm-1",
    document_sha256: digest,
    signer_pan: "ABCDE1234F",
    dry_run: true,
  });
  assert.equal(res.status, "dry_run_challenge");
  assert.equal(res.signed, false);
  assert.ok(res.challenge_id.startsWith("dsc_"));
});
