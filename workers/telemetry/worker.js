const MAX_BODY_BYTES = 16 * 1024;
const MAX_DURATION_MS = 24 * 60 * 60 * 1000;

const CORS_HEADERS = {
  "Access-Control-Allow-Origin": "*",
  "Access-Control-Allow-Methods": "GET, POST, OPTIONS",
  "Access-Control-Allow-Headers": "Content-Type",
};

function jsonResponse(body, status = 200) {
  return new Response(JSON.stringify(body), {
    status,
    headers: {
      "Content-Type": "application/json",
      ...CORS_HEADERS,
    },
  });
}

function clampString(value, maxLen = 256) {
  // normalize empty or non-string fields to null so d1 rows stay predictable
  if (typeof value !== "string") return null;
  const trimmed = value.trim();
  if (!trimmed) return null;
  return trimmed.slice(0, maxLen);
}

export default {
  async fetch(request, env) {
    if (request.method === "OPTIONS") {
      return new Response(null, { status: 204, headers: CORS_HEADERS });
    }

    const url = new URL(request.url);

    if (request.method === "GET" && url.pathname === "/v1/health") {
      return jsonResponse({ ok: true, service: "tpotg-telemetry" }, 200);
    }

    if (request.method === "POST" && url.pathname === "/v1/events") {
      const contentLength = Number(request.headers.get("Content-Length") || "0");
      // check content-length early, then re-check actual text length in case the header lied
      if (Number.isFinite(contentLength) && contentLength > MAX_BODY_BYTES) {
        return jsonResponse({ ok: false, error: "Payload too large" }, 413);
      }

      let rawBody;
      try {
        rawBody = await request.text();
      } catch {
        return jsonResponse({ ok: false, error: "Failed to read request body" }, 400);
      }
      if (rawBody.length > MAX_BODY_BYTES) {
        return jsonResponse({ ok: false, error: "Payload too large" }, 413);
      }

      let payload;
      try {
        payload = JSON.parse(rawBody);
      } catch {
        return jsonResponse({ ok: false, error: "Invalid JSON" }, 400);
      }

      if (!payload || typeof payload !== "object" || Array.isArray(payload)) {
        return jsonResponse({ ok: false, error: "Expected JSON object" }, 400);
      }

      const installId = clampString(payload.install_id, 64);
      const event = clampString(payload.event, 128);
      if (!installId || !event) {
        return jsonResponse(
          { ok: false, error: "install_id and event are required" },
          400
        );
      }

      const appVersion = clampString(payload.app_version, 64);
      const flavor = clampString(payload.flavor, 32);
      const player = clampString(payload.player, 64);
      const errorCode = clampString(payload.error_code, 128);
      const durationMs =
        typeof payload.duration_ms === "number" &&
        Number.isFinite(payload.duration_ms) &&
        payload.duration_ms >= 0 &&
        payload.duration_ms <= MAX_DURATION_MS
          ? Math.round(payload.duration_ms)
          : null;

      let metaJson = null;
      // drop oversized meta blobs instead of rejecting the whole telemetry event
      if (
        payload.meta &&
        typeof payload.meta === "object" &&
        !Array.isArray(payload.meta)
      ) {
        const serialized = JSON.stringify(payload.meta);
        if (serialized.length <= 4096) {
          metaJson = serialized;
        }
      }

      try {
        await env.DB.prepare(
          `INSERT INTO telemetry_events
            (install_id, event, app_version, flavor, player, duration_ms, error_code, meta)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?)`
        )
          .bind(
            installId,
            event,
            appVersion,
            flavor,
            player,
            durationMs,
            errorCode,
            metaJson
          )
          .run();
      } catch {
        return jsonResponse({ ok: false, error: "Storage error" }, 500);
      }

      return jsonResponse({ ok: true }, 202);
    }

    return jsonResponse({ ok: false, error: "Not found" }, 404);
  },
};
