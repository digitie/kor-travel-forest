/** Dagster 외부 링크와 주소 갱신 BFF의 서버 고정 작업. */
export const DAGSTER_LOCATION_NAME = "kor-travel-forest";
/** Name Dagster gives the single implicit repository of a `Definitions` module. */
export const DAGSTER_REPOSITORY_NAME = "__repository__";
/** Run tag Dagster sets on every launched run: the code location's name. */
export const DAGSTER_UI_BASE = (process.env.NEXT_PUBLIC_FOREST_DAGSTER_URL ?? "https://dagster.digitie.mywire.org").replace(/\/+$/, "");

export function dagsterLocationUrl(path = ""): string {
  return `${DAGSTER_UI_BASE}/locations/${encodeURIComponent(DAGSTER_LOCATION_NAME)}${path}`;
}

export function dagsterRunUrl(runId: string): string {
  return `${DAGSTER_UI_BASE}/runs/${encodeURIComponent(runId)}`;
}

export function dagsterJobRunsUrl(jobName: string): string {
  return dagsterLocationUrl(`/jobs/${encodeURIComponent(jobName)}/runs`);
}


// 관리자 수동 주소 갱신 BFF 전용. 일반 readonly operation allowlist에는 등록하지 않는다.
export const ADDRESS_REFRESH_PREVIOUS_QUERY = 'query PreviousAddressRefresh($location: String!, $requestId: String!) { runsOrError(limit: 1, filter: { pipelineName: "address_refresh_job", tags: [{key: "dagster/code_location", value: $location}, {key: "kortravel/address-request", value: $requestId}] }) { __typename ... on Runs { results { runId status } } } }';
export const ADDRESS_REFRESH_ACTIVE_QUERY = 'query ActiveAddressRefresh($location: String!) { runsOrError(limit: 1, filter: { pipelineName: "address_refresh_job", statuses: [QUEUED, NOT_STARTED, STARTING, STARTED, CANCELING], tags: [{key: "dagster/code_location", value: $location}] }) { __typename ... on Runs { results { runId status } } } }';
export const ADDRESS_REFRESH_LAUNCH_MUTATION = 'mutation LaunchAddressRefresh($requestId: String!, $executionParams: ExecutionParams!) { launchRun: launchIdempotentRun(requestId: $requestId, executionParams: $executionParams) { __typename ... on IdempotentLaunchRunSuccess { replayed run { runId status } } } }';
