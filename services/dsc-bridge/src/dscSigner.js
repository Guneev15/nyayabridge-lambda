import crypto from "node:crypto";

/**
 * Verify HMAC-SHA256 signature sent by Python Lambda over `<timestamp>.<rawBody>`.
 */
export function verifyHmacSignature(secret, timestamp, rawBody, providedHex) {
  if (!secret || !timestamp || !providedHex) {
    return false;
  }
  const expected = crypto
    .createHmac("sha256", secret)
    .update(`${timestamp}.`)
    .update(rawBody)
    .digest("hex");

  const a = Buffer.from(expected, "utf8");
  const b = Buffer.from(String(providedHex), "utf8");
  if (a.length !== b.length) {
    return false;
  }
  return crypto.timingSafeEqual(a, b);
}

/**
 * Create a deterministic DSC / e-Sign challenge or guarded signing response.
 * Refuses non-dry-run signing unless `confirm_irreversible === true`.
 */
export function processDscSignRequest(payload) {
  const { portal, tenant_id, document_sha256, signer_pan, dry_run = true, confirm_irreversible = false } = payload;

  if (!portal || !tenant_id || !document_sha256 || !signer_pan) {
    const err = new Error("Missing required DSC signing fields (portal, tenant_id, document_sha256, signer_pan).");
    err.statusCode = 400;
    throw err;
  }
  if (!/^[a-f0-9]{64}$/i.test(document_sha256)) {
    const err = new Error("document_sha256 must be a valid 64-char SHA-256 hex digest.");
    err.statusCode = 400;
    throw err;
  }
  if (!dry_run && confirm_irreversible !== true) {
    const err = new Error("Live DSC token signing blocked without confirm_irreversible=true.");
    err.statusCode = 409;
    throw err;
  }

  const challengeId = `dsc_${crypto.createHash("sha256").update(`${portal}:${tenant_id}:${document_sha256}`).digest("hex").slice(0, 16)}`;

  if (dry_run) {
    return {
      status: "dry_run_challenge",
      challenge_id: challengeId,
      portal,
      document_sha256,
      signed: false,
    };
  }

  return {
    status: "signed_ready",
    challenge_id: challengeId,
    portal,
    document_sha256,
    signed: true,
    pkcs7_algorithm: "SHA256withRSA",
  };
}
