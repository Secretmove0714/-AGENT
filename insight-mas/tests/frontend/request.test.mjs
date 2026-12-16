import test from "node:test";
import assert from "node:assert/strict";

import {
  initialRequestState,
  reduceRequestState,
} from "../../src/insight_mas/web/static/js/request.js";

test("request lifecycle moves from idle to loading to success", () => {
  let state = initialRequestState();
  assert.equal(state.status, "idle");

  state = reduceRequestState(state, {
    type: "start",
    requestId: 1,
    question: "按地区统计销售额",
  });
  assert.equal(state.status, "loading");
  assert.equal(state.requestId, 1);

  state = reduceRequestState(state, {
    type: "success",
    requestId: 1,
    response: { task_id: "task-1" },
  });
  assert.equal(state.status, "success");
  assert.deepEqual(state.response, { task_id: "task-1" });
});

test("stale responses and errors are ignored after a newer request starts", () => {
  let state = initialRequestState();
  state = reduceRequestState(state, {
    type: "start",
    requestId: 1,
    question: "旧问题",
  });
  state = reduceRequestState(state, {
    type: "start",
    requestId: 2,
    question: "新问题",
  });

  const afterStaleSuccess = reduceRequestState(state, {
    type: "success",
    requestId: 1,
    response: { task_id: "stale" },
  });
  assert.equal(afterStaleSuccess, state);
  assert.equal(afterStaleSuccess.status, "loading");
  assert.equal(afterStaleSuccess.response, null);

  const afterStaleError = reduceRequestState(state, {
    type: "error",
    requestId: 1,
    error: { message: "stale error" },
  });
  assert.equal(afterStaleError, state);
});

test("abort and error only apply to the current loading request", () => {
  let state = initialRequestState();
  state = reduceRequestState(state, {
    type: "start",
    requestId: 5,
    question: "问题",
  });
  state = reduceRequestState(state, {
    type: "error",
    requestId: 5,
    error: { message: "网络错误" },
  });
  assert.equal(state.status, "error");
  assert.equal(state.error.message, "网络错误");

  const unchangedOnAbort = reduceRequestState(state, {
    type: "abort",
    requestId: 5,
  });
  assert.equal(unchangedOnAbort, state);

  let loading = reduceRequestState(initialRequestState(), {
    type: "start",
    requestId: 6,
    question: "问题",
  });
  loading = reduceRequestState(loading, { type: "abort", requestId: 6 });
  assert.equal(loading.status, "aborted");
});

test("reset returns a clean idle state", () => {
  const state = reduceRequestState(
    { status: "success", requestId: 9, response: { ok: true } },
    { type: "reset" }
  );
  assert.equal(state.status, "idle");
  assert.equal(state.requestId, 0);
  assert.equal(state.response, null);
});

