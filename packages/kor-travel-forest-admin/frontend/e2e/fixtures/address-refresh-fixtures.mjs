// 주소 갱신 격리 E2E 전용 fixture: 가짜 forest 관리 API(24302)와 가짜 Dagster GraphQL(24102).
// 127.0.0.1에만 붙고 외부·운영 주소로는 요청을 보내지 않는다. 실행 상태는 이 프로세스 메모리에만 있다.
// BFF의 Dagster 내부 URL은 native-delay-proxy.mjs(24602)를 거쳐 여기 24102로 온다.
import { randomUUID } from "node:crypto";
import { createServer } from "node:http";

const token = process.env.FIXTURE_ADMIN_TOKEN ?? "";
if (token.length < 32) {
  console.error("FIXTURE_ADMIN_TOKEN(32자 이상)이 필요합니다. BFF의 FOREST_ADMIN_WRITE_TOKEN과 같은 값을 줍니다.");
  process.exit(1);
}

const LOCATION = "kor-travel-forest";
const JOB = "address_refresh_job";
const ACTIVE = new Set(["QUEUED", "NOT_STARTED", "STARTING", "STARTED", "CANCELING"]);

const summary = {
  total: 1, due: 0, failed: 0, configured: true, auto_enabled: true,
  in_progress: false, manual_cycle: false, refresh_months: 6,
  last_resolved_at: "2026-11-01T00:00:00+00:00",
  items: [{
    target_key: "fixture-city-hall", name: "서울시청 fixture 위치", status: "ok", stale: false,
    provider: "vworld", address: { full: "서울특별시 중구 세종대로 110" },
    resolved_at: "2026-11-01T00:00:00+00:00", next_refresh_at: "2027-05-01T00:00:00+00:00",
    error_code: null,
  }],
};

/** @type {{ runId: string, status: string, requestId: string }[]} 최신 실행이 앞이다. */
let runs = [];

const json = (response, status, body) => {
  response.writeHead(status, { "content-type": "application/json" });
  response.end(JSON.stringify(body));
};
const readBody = async (request) => {
  const chunks = [];
  for await (const chunk of request) chunks.push(chunk);
  return Buffer.concat(chunks).toString("utf8");
};
const limitOf = (query) => Number(/runsOrError\(limit:\s*(\d+)/.exec(query)?.[1] ?? 1);
const page = (results, query) => ({ runsOrError: { __typename: "Runs", results: results.slice(0, limitOf(query)).map(({ runId, status }) => ({ runId, status })) } });

function graphql(query, variables = {}) {
  if (query.includes("query PreviousAddressRefresh")) {
    if (variables.location !== LOCATION) return { errors: [{ message: "fixture: unexpected location" }] };
    return { data: page(runs.filter(run => run.requestId === variables.requestId), query) };
  }
  if (query.includes("query ActiveAddressRefresh")) {
    if (variables.location !== LOCATION) return { errors: [{ message: "fixture: unexpected location" }] };
    return { data: page(runs.filter(run => ACTIVE.has(run.status)), query) };
  }
  if (query.includes("mutation LaunchAddressRefresh")) {
    const params = variables.executionParams ?? {};
    const tags = Object.fromEntries((params.executionMetadata?.tags ?? []).map(tag => [tag.key, tag.value]));
    if (params.selector?.repositoryLocationName !== LOCATION || params.selector?.pipelineName !== JOB
      || tags["kortravel/address-request"] !== variables.requestId || tags["dagster/code_location"] !== LOCATION) {
      return { errors: [{ message: "fixture: unexpected launch parameters" }] };
    }
    const prior = runs.find(run => run.requestId === variables.requestId);
    if (prior) return { data: { launchRun: { __typename: "IdempotentLaunchRunSuccess", replayed: true, run: { runId: prior.runId, status: prior.status } } } };
    const run = { runId: randomUUID(), status: "QUEUED", requestId: variables.requestId };
    runs.unshift(run);
    return { data: { launchRun: { __typename: "IdempotentLaunchRunSuccess", replayed: false, run: { runId: run.runId, status: run.status } } } };
  }
  return { errors: [{ message: "fixture: unsupported operation" }] };
}

// 가짜 forest 관리 API: BFF GET /api/address-refresh가 읽는 상태 요약.
createServer((request, response) => {
  if (request.method === "GET" && request.url === "/v1/forest/admin/address-refresh") {
    if (request.headers["x-forest-admin-token"] !== token) return json(response, 401, { detail: "fixture: bad token" });
    return json(response, 200, summary);
  }
  json(response, 404, { detail: "fixture: not found" });
}).listen(24302, "127.0.0.1");

// 가짜 Dagster: 주소 갱신 BFF가 보내는 고정 문서만 답한다. POST /__reset은 시험 사이 실행 기록을 비운다.
createServer(async (request, response) => {
  if (request.method === "POST" && request.url === "/__reset") {
    runs = [];
    return json(response, 200, {});
  }
  if (request.method !== "POST" || request.url !== "/graphql") return json(response, 404, {});
  try {
    const { query, variables } = JSON.parse(await readBody(request));
    json(response, 200, graphql(String(query ?? ""), variables ?? {}));
  } catch {
    json(response, 400, { errors: [{ message: "fixture: bad request" }] });
  }
}).listen(24102, "127.0.0.1");
