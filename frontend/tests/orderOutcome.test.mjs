import assert from "node:assert/strict";
import test from "node:test";
import {
  ApiOrderOutcomeUnknownError,
  isOrderOutcomeUnknown,
  parseOrderResponse,
} from "../src/lib/orderOutcome.mjs";

function errorWithStatus(status) {
  return Object.assign(new Error(`HTTP ${status}`), { status });
}

test("network failures, timeouts, 408, and 5xx are unknown outcomes", () => {
  const timeout = new Error("timed out");
  timeout.name = "ApiTimeoutError";

  for (const error of [new TypeError("offline"), timeout, errorWithStatus(408), errorWithStatus(500), errorWithStatus(503)]) {
    assert.equal(isOrderOutcomeUnknown(error), true);
  }
});

test("ordinary client errors are not classified as unknown", () => {
  for (const status of [400, 401, 404, 409, 422, 429]) {
    assert.equal(isOrderOutcomeUnknown(errorWithStatus(status)), false);
  }
});

test("an unreadable successful response is classified as an unknown outcome", async () => {
  const response = new Response("not-json", {
    status: 201,
    headers: { "content-type": "application/json" },
  });

  await assert.rejects(parseOrderResponse(response, (value) => value.json()), ApiOrderOutcomeUnknownError);
});

test("a readable successful order response is returned unchanged", async () => {
  const expected = { id: 42, total: "851.00" };
  const response = new Response(JSON.stringify(expected), {
    status: 201,
    headers: { "content-type": "application/json" },
  });

  assert.deepEqual(await parseOrderResponse(response, (value) => value.json()), expected);
});

test("unreadable client-error responses keep their known error classification", async () => {
  const response = new Response("not-json", { status: 409 });
  const knownClientError = Object.assign(new Error("known client error"), { status: response.status });

  await assert.rejects(
    parseOrderResponse(response, async () => {
      throw knownClientError;
    }),
    (error) => error === knownClientError,
  );
});
