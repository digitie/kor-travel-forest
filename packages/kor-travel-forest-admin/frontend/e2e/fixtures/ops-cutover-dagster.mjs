// Loopback fixture for the full Next → FastAPI → Dagster boundary test.
import { createServer } from "node:http";

const location = "kor-travel-forest";
const repository = "__repository__";
const runId = "6a1f2b3c-4d5e-4f60-8a71-92b3c4d5e6f7";
const foreignId = "fa1f2b3c-4d5e-4f60-8a71-92b3c4d5e6f7";
const activeId = "ac1f2b3c-4d5e-4f60-8a71-92b3c4d5e6f7";
const now = Math.floor(Date.now() / 1000);
const owned = { repositoryLocationName: location, repositoryName: repository };
const recent = {
  runId, jobName: "recreation_forest_collection_job", status: "FAILURE", repositoryOrigin: owned, startTime: now - 300, endTime: now,
  tags: [{ key: "fixture/private", value: "server-only-canary" }],
};
const foreign = { ...recent, runId: foreignId, repositoryOrigin: { ...owned, repositoryLocationName: "foreign-code-location" } };
const active = { ...recent, runId: activeId, status: "STARTED", endTime: null, startTime: now - 500 };
const catalog = {
  __typename: "Repository", name: repository, location: { name: location }, jobs: [], sensors: [], assetNodes: [],
  schedules: [{ name: "fixture_daily", pipelineName: recent.jobName, cronSchedule: "0 */8 * * *",
    defaultStatus: "RUNNING", scheduleState: { status: "DECLARED_IN_CODE" } }],
};

function result(name, { filter, selector, limit, runId: requestedId }) {
  // 활성 실행 조회 전 SUSPENDED 지원 여부를 확인한다. backend/pyproject.toml의 호스트 버전과 맞춘다.
  if (name === "KtOpsForestHostVersion") return { version: "1.13.35" };
  // 이벤트 조회 전 단건 질의로 소유권을 확인한다. 외부 실행도 실제 출처를 반환해 API가 거부하도록 한다.
  if (name === "KtOpsForestRunDetail" && [runId, foreignId].includes(requestedId)) {
    return { runOrError: { __typename: "Run", ...(requestedId === runId ? recent : foreign) } };
  }
  if (name === "KtOpsForestCatalog" && selector?.repositoryLocationName === location && selector?.repositoryName === repository) {
    return { repositoryOrError: catalog };
  }
  if (!filter?.tags?.some(tag => tag.key === ".dagster/repository" && tag.value === `${repository}@${location}`)) return null;
  if (name === "KtOpsForestRuns" && limit === 30) {
    return { runsOrError: { __typename: "Runs", results: [foreign, recent] } };
  }
  if (name === "KtOpsForestRuns" && limit === 1000 && Array.isArray(filter.statuses)
    && filter.statuses.includes("STARTED") && filter.statuses.includes("SUSPENDED")) {
    return { runsOrError: { __typename: "Runs", results: [active] } };
  }
  if (name === "KtOpsForestRunEvents" && [runId, foreignId].includes(filter.runIds?.[0])) {
    const row = filter.runIds[0] === runId ? recent : foreign;
    return { runsOrError: { __typename: "Runs", results: [{ ...row, eventConnection: {
      __typename: "EventConnection", cursor: null, hasMore: false, events: [{
        __typename: "ExecutionStepFailureEvent", runId: row.runId, eventType: "STEP_FAILURE", level: "ERROR", timestamp: String(now * 1000),
        stepKey: "collect_recreation_forest", message: "fixture failure",
        failureMetadata: { metadataEntries: [
          { label: "error_code", text: "SOURCE_SCHEMA_DRIFT" }, { label: "stage", text: "provider_parse" },
          { label: "raw_payload", text: "server-only-canary" },
        ] },
      }],
    } }] } };
  }
  return null;
}

createServer(async (request, response) => {
  try {
    if (request.method !== "POST" || request.url !== "/graphql") {
      response.writeHead(404).end();
      return;
    }
    const chunks = [];
    for await (const chunk of request) chunks.push(chunk);
    const body = JSON.parse(Buffer.concat(chunks).toString("utf8"));
    const data = result(body.operationName, body.variables);
    response.writeHead(data ? 200 : 422, { "content-type": "application/json" }).end(JSON.stringify({ data }));
  } catch {
    response.writeHead(400).end();
  }
}).listen(Number(process.env.OPS_CUTOVER_DAGSTER_PORT ?? 12554), "127.0.0.1");
