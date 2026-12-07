import http from "node:http";
import { processDscSignRequest, verifyHmacSignature } from "./dscSigner.js";

const PORT = Number(process.env.PORT || 4100);
const HMAC_SECRET = process.env.DSC_HMAC_SECRET || "";

const server = http.createServer((req, res) => {
  if (req.method === "GET" && req.url === "/health") {
    res.writeHead(200, { "Content-Type": "application/json" });
    res.end(JSON.stringify({ status: "ok", service: "dsc-bridge" }));
    return;
  }

  if (req.method === "POST" && req.url === "/internal/dsc/sign") {
    const chunks = [];
    req.on("data", (chunk) => chunks.push(chunk));
    req.on("end", () => {
      const rawBody = Buffer.concat(chunks);
      const ts = req.headers["x-nyaya-timestamp"];
      const sig = req.headers["x-nyaya-signature"];

      if (!verifyHmacSignature(HMAC_SECRET, ts, rawBody, sig)) {
        res.writeHead(401, { "Content-Type": "application/json" });
        res.end(JSON.stringify({ error: "Invalid HMAC signature" }));
        return;
      }

      try {
        const payload = JSON.parse(rawBody.toString("utf8"));
        const result = processDscSignRequest(payload);
        res.writeHead(200, { "Content-Type": "application/json" });
        res.end(JSON.stringify(result));
      } catch (err) {
        const code = err.statusCode || 400;
        res.writeHead(code, { "Content-Type": "application/json" });
        res.end(JSON.stringify({ error: err.message }));
      }
    });
    return;
  }

  res.writeHead(404, { "Content-Type": "application/json" });
  res.end(JSON.stringify({ error: "Not Found" }));
});

if (process.argv[1] && process.argv[1].endsWith("server.js")) {
  server.listen(PORT, "127.0.0.1", () => {
    console.log(JSON.stringify({ event: "dsc_bridge_listening", port: PORT }));
  });
}

export { server };
