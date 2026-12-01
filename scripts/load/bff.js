// Load test for the management BFF (the only door). k6: https://k6.io
//
//   docker run --rm --network host -v "$PWD/scripts/load:/s" grafana/k6:0.55.0 run \
//     -e BASE_URL=http://127.0.0.1:8093 -e API_KEY=... -e RATE=20 -e DURATION=60s /s/bff.js
//
// The key's project needs a rate limit and token quota above the load, and
// JOB_MAX_ACTIVE_PER_PROJECT above the jobs in flight, or the door answers 429/503 by design.
// Thresholds are the SLO targets in docs/ops/slo.md: a run that misses one exits non-zero.
import http from "k6/http";
import { check, sleep } from "k6";
import { Trend, Rate } from "k6/metrics";

const BASE = __ENV.BASE_URL || "http://127.0.0.1:8093";
const KEY = __ENV.API_KEY || "";
const RATE = Number(__ENV.RATE || 20); // requests per second per scenario
const DURATION = __ENV.DURATION || "60s";
const AUTH = { headers: { "X-API-Key": KEY, "Content-Type": "application/json" } };

const jobEndToEnd = new Trend("job_end_to_end_ms", true);
const jobSucceeded = new Rate("job_succeeded");

function scenario(exec, rate) {
  return {
    executor: "constant-arrival-rate",
    exec,
    rate,
    timeUnit: "1s",
    duration: DURATION,
    preAllocatedVUs: Math.max(10, rate * 2),
    maxVUs: Math.max(50, rate * 10),
  };
}

export const options = {
  scenarios: {
    health: scenario("health", RATE),
    proxy: scenario("proxyEmbeddings", RATE),
    guardrails: scenario("guardrails", RATE),
    jobs: scenario("jobs", Math.max(1, Math.floor(RATE / 4))),
  },
  thresholds: {
    http_req_failed: ["rate<0.01"],
    "http_req_duration{scenario:health}": ["p(95)<50", "p(99)<150"],
    "http_req_duration{scenario:proxy}": ["p(95)<300", "p(99)<800"],
    "http_req_duration{scenario:guardrails}": ["p(95)<150", "p(99)<400"],
    "http_req_duration{name:job_create}": ["p(95)<300"],
    job_end_to_end_ms: ["p(95)<5000"],
    job_succeeded: ["rate>0.99"],
  },
};

export function health() {
  const res = http.get(`${BASE}/health`, { tags: { name: "health" } });
  check(res, { "health 200": (r) => r.status === 200 });
}

export function proxyEmbeddings() {
  const res = http.post(
    `${BASE}/v1/core/gateway/v1/embeddings`,
    JSON.stringify({ texts: ["count the boxes on the dock", "forklift near gate 3"] }),
    { ...AUTH, tags: { name: "proxy_embeddings" } },
  );
  check(res, { "proxy 200": (r) => r.status === 200 });
}

export function guardrails() {
  const res = http.post(
    `${BASE}/v1/core/guardrails/check`,
    JSON.stringify({ text: "please summarise the shift report for line 4" }),
    { ...AUTH, tags: { name: "guardrails_check" } },
  );
  check(res, { "guardrails 200": (r) => r.status === 200 });
}

export function jobs() {
  const started = Date.now();
  const created = http.post(`${BASE}/v1/core/jobs`, JSON.stringify({ type: "video", payload: { url: "https://example.com/a.mp4" } }), {
    ...AUTH,
    tags: { name: "job_create" },
  });
  if (!check(created, { "job 202": (r) => r.status === 202 })) {
    jobSucceeded.add(false);
    return;
  }
  const id = created.json("job_id");
  for (let i = 0; i < 100; i++) {
    const res = http.get(`${BASE}/v1/core/jobs/${id}`, { ...AUTH, tags: { name: "job_poll" } });
    const status = res.status === 200 ? res.json("status") : "";
    if (status === "succeeded" || status === "failed" || status === "cancelled") {
      jobEndToEnd.add(Date.now() - started);
      jobSucceeded.add(status === "succeeded");
      return;
    }
    sleep(0.1);
  }
  jobSucceeded.add(false);
}
