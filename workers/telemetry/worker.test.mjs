import test from "node:test";
import assert from "node:assert/strict";
import worker from "./worker.js";

function createMockDb({ shouldThrow = false } = {}) {
  // mimic the chained d1 prepare().bind().run() api in memory
  const statements = [];
  const rows = [];

  const db = {
    statements,
    rows,
    prepare(sql) {
      return {
        bind(...params) {
          return {
            async run() {
              if (shouldThrow) {
                throw new Error("D1 failure");
              }
              statements.push({ sql, params });
              rows.push({
                install_id: params[0],
                event: params[1],
                app_version: params[2],
                flavor: params[3],
                player: params[4],
                duration_ms: params[5],
                error_code: params[6],
                meta: params[7],
              });
              return { success: true };
            },
          };
        },
      };
    },
  };

  return db;
}

function makeRequest(path, { method = "GET", body, headers = {} } = {}) {
  const init = { method, headers: { ...headers } };
  if (body !== undefined) {
    init.body = typeof body === "string" ? body : JSON.stringify(body);
    if (!init.headers["Content-Type"]) {
      init.headers["Content-Type"] = "application/json";
    }
  }
  return new Request(`https://telemetry.example.com${path}`, init);
}

test("OPTIONS returns 204 with CORS headers", async () => {
  const db = createMockDb();
  const res = await worker.fetch(makeRequest("/v1/events", { method: "OPTIONS" }), {
    DB: db,
  });

  assert.equal(res.status, 204);
  assert.equal(res.headers.get("Access-Control-Allow-Origin"), "*");
  assert.equal(
    res.headers.get("Access-Control-Allow-Methods"),
    "GET, POST, OPTIONS"
  );
  assert.equal(res.headers.get("Access-Control-Allow-Headers"), "Content-Type");
  assert.equal(await res.text(), "");
});

test("GET /v1/health returns 200 service status with CORS headers", async () => {
  const db = createMockDb();
  const res = await worker.fetch(makeRequest("/v1/health"), { DB: db });

  assert.equal(res.status, 200);
  assert.equal(res.headers.get("Content-Type"), "application/json");
  assert.equal(res.headers.get("Access-Control-Allow-Origin"), "*");
  assert.deepEqual(await res.json(), {
    ok: true,
    service: "tpotg-telemetry",
  });
});

test("POST /v1/events validates, clamps fields, inserts into D1, and returns 202", async () => {
  const db = createMockDb();
  const res = await worker.fetch(
    makeRequest("/v1/events", {
      method: "POST",
      body: {
        install_id: `  ${"a".repeat(80)}  `,
        event: `  ${"e".repeat(150)}  `,
        app_version: "v".repeat(80),
        flavor: "f".repeat(40),
        player: "p".repeat(80),
        duration_ms: 1234.6,
        error_code: "c".repeat(160),
        meta: { codec: "hevc", retries: 2 },
      },
    }),
    { DB: db }
  );

  assert.equal(res.status, 202);
  assert.equal(res.headers.get("Access-Control-Allow-Origin"), "*");
  assert.deepEqual(await res.json(), { ok: true });

  assert.equal(db.rows.length, 1);
  assert.match(db.statements[0].sql, /INSERT INTO telemetry_events/i);
  assert.deepEqual(db.rows[0], {
    install_id: "a".repeat(64),
    event: "e".repeat(128),
    app_version: "v".repeat(64),
    flavor: "f".repeat(32),
    player: "p".repeat(64),
    duration_ms: 1235,
    error_code: "c".repeat(128),
    meta: JSON.stringify({ codec: "hevc", retries: 2 }),
  });
});

test("POST /v1/events normalizes invalid optional fields and oversized meta to null", async () => {
  const db = createMockDb();
  const res = await worker.fetch(
    makeRequest("/v1/events", {
      method: "POST",
      body: {
        install_id: "install-1",
        event: "playback_start",
        app_version: "   ",
        flavor: 123,
        player: "",
        duration_ms: Number.POSITIVE_INFINITY,
        error_code: null,
        meta: { blob: "x".repeat(4100) },
      },
    }),
    { DB: db }
  );

  assert.equal(res.status, 202);
  assert.deepEqual(await res.json(), { ok: true });
  assert.deepEqual(db.rows[0], {
    install_id: "install-1",
    event: "playback_start",
    app_version: null,
    flavor: null,
    player: null,
    duration_ms: null,
    error_code: null,
    meta: null,
  });
});

test("POST /v1/events rejects non-object JSON and missing required fields with 400", async () => {
  const db = createMockDb();

  const arrayRes = await worker.fetch(
    makeRequest("/v1/events", {
      method: "POST",
      body: [{ install_id: "1", event: "e" }],
    }),
    { DB: db }
  );
  assert.equal(arrayRes.status, 400);
  assert.deepEqual(await arrayRes.json(), {
    ok: false,
    error: "Expected JSON object",
  });

  const missingRes = await worker.fetch(
    makeRequest("/v1/events", {
      method: "POST",
      body: { install_id: "   ", event: "app_open" },
    }),
    { DB: db }
  );
  assert.equal(missingRes.status, 400);
  assert.deepEqual(await missingRes.json(), {
    ok: false,
    error: "install_id and event are required",
  });

  assert.equal(db.rows.length, 0);
});

test("POST /v1/events returns 400 on malformed JSON", async () => {
  const db = createMockDb();
  const res = await worker.fetch(
    makeRequest("/v1/events", {
      method: "POST",
      body: "{not-valid-json",
    }),
    { DB: db }
  );

  assert.equal(res.status, 400);
  assert.deepEqual(await res.json(), {
    ok: false,
    error: "Invalid JSON",
  });
  assert.equal(db.rows.length, 0);
});

test("POST /v1/events returns 500 when D1 insert fails", async () => {
  const db = createMockDb({ shouldThrow: true });
  const res = await worker.fetch(
    makeRequest("/v1/events", {
      method: "POST",
      body: { install_id: "install-1", event: "app_open" },
    }),
    { DB: db }
  );

  assert.equal(res.status, 500);
  assert.deepEqual(await res.json(), {
    ok: false,
    error: "Storage error",
  });
});

test("Unknown route returns 404", async () => {
  const db = createMockDb();
  const res = await worker.fetch(makeRequest("/v1/unknown"), { DB: db });

  assert.equal(res.status, 404);
  assert.deepEqual(await res.json(), {
    ok: false,
    error: "Not found",
  });
});
