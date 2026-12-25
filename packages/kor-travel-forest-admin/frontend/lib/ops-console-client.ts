import {
  createOpsActionAdapter, isOpsAccessDenied, opsCapabilitiesKey, type OpsCapabilities,
  type OpsActionHandlers, type OpsActionOutcome, type OpsActionRunResponse, type OpsLivePollData, type OpsMeta, type OpsPage,
} from "@kor-travel/ui/ops";
import { readRequestId, withRequestId } from "@kor-travel/ui/request-id";
import { discardAdminView } from "./admin-logout";
import type { ForestOverview } from "./ops-console-model";

export type Envelope<T> = { data: T; meta: OpsMeta };
type Problem = { result?: OpsActionRunResponse["result"]; code?: string; reason_code?: string; request_id?: string };

export function query(values: Record<string, string | number | boolean | null | undefined>) {
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(values)) if (value != null && value !== "") search.set(key, String(value));
  return search.size ? `?${search}` : "";
}

// 서버 기본값은 시간 초과까지 제외하므로 취소를 모두 받아 수동 취소만 화면에서 거른다.
export function failurePagePath(pageSize: number, cursor?: string | null, state?: string) {
  return "failures" + query({ state, include_canceled: true, cursor, page_size: pageSize });
}

export function opsHref(view: string, id?: string) {
  return `/ops${query({ view, id })}`;
}

export type ForestCapabilities = OpsCapabilities & { sessionRevision?: string };

export function accessKey(data: ForestCapabilities) {
  return JSON.stringify([data.sessionRevision, opsCapabilitiesKey(data)]);
}

function denied(response: Response, path: string, problem?: Problem | null) {
  if (isOpsAccessDenied(response)) return true;
  if (response.status !== 404) return false;
  // 사라진 개별 대상과 관리자 토큰을 거부한 은폐 응답을 구분한다. 볼 수 없는 동작은 찾을 수 없다고만 한다.
  return !problem?.code || problem.code === "ROUTE_NOT_FOUND" || problem.code === "OPS_UNAVAILABLE"
    || path === "resources" || path === "capabilities" || path.startsWith("live/");
}

export async function readOps<T>(path: string, signal?: AbortSignal): Promise<Envelope<T>> {
  const response = await fetch(`/api/ops/${path}`, { signal, cache: "no-store" });
  if (!response.ok) {
    const problem = await response.json().catch(() => null) as Problem | null;
    const hidden = denied(response, path, problem);
    if (hidden && !signal?.aborted) discardAdminView();
    const id = response.headers.get("x-request-id") ?? problem?.request_id;
    const error = new Error(withRequestId(`조회 실패 (${problem?.code ?? response.status})`, id));
    throw Object.assign(error, { status: hidden && response.status === 404 ? 403 : response.status, requestId: id });
  }
  const envelope = await response.json();
  if (path === "capabilities") {
    envelope.data.sessionRevision = response.headers.get("x-ops-session-revision") ?? undefined;
  }
  return envelope;
}

export const pageFrom = <T>({ data, meta }: Envelope<{ items: T[] }>): OpsPage<T> => ({
  items: data.items, nextCursor: meta.page?.next_cursor, sources: meta.sources,
  liveCursor: meta.live_cursor, ledgerId: meta.ledger_id,
});

async function actionRequest(path: string, init: RequestInit) {
  const response = await fetch("/api/ops" + path, init);
  if (!response.ok && !init.signal?.aborted) {
    const problem = response.status === 404 ? await response.clone().json().catch(() => null) : null;
    if (denied(response, path, problem) && !init.signal?.aborted) discardAdminView();
  }
  if (response.status >= 500) throw Object.assign(new Error("동작 결과 확인 불가"), { requestId: readRequestId(null, response.headers) });
  return response;
}

const actions = createOpsActionAdapter({
  failureTargetKind: "signature",
  request: actionRequest,
  createError: (status, code, requestId) => Object.assign(new Error("동작 결과 확인 불가"), { status, code, requestId }),
});

function actionFailure(error: unknown): OpsActionRunResponse {
  if (error instanceof Error && "status" in error && typeof error.status === "number"
    && error.status >= 400 && error.status < 500) {
    return { result: "rejected", httpStatus: error.status,
      reason_code: "code" in error && typeof error.code === "string" ? error.code : null };
  }
  throw error;
}

export const submitOpsAction: OpsActionHandlers["run"] = intent => {
  // 카탈로그 키에서 단일 서버 위치만 제외한다.
  const { target } = intent;
  const id = target.kind === "job" ? target.id.slice(target.id.indexOf(":") + 1) : target.id;
  return actions.run({ ...intent, target: { kind: target.kind, id } }).catch(actionFailure);
};

type ActionState = OpsActionOutcome & { observed?: OpsActionOutcome | null; actor_name?: string | null; read_only?: boolean };
type ActionDetail = (ActionState & { mayBeProcessing?: boolean }) | { result: "blocked" | "processing" | "missing"; actor_name?: string | null };

export async function readActionDetail(id: string, signal: AbortSignal): Promise<{ data: ActionDetail }> {
  const response = await fetch("/api/ops/actions/" + encodeURIComponent(id), { signal, cache: "no-store" });
  if (!response.ok) {
    const problem = await response.json().catch(() => null) as Problem | null;
    if (!signal.aborted && denied(response, "actions", problem)) discardAdminView();
    if (response.status === 409 && problem?.result === "blocked") {
      return { data: { result: problem.code === "IDEMPOTENCY_IN_PROGRESS" ? "processing" : "blocked" } };
    }
    if (response.status === 404 && problem?.code === "ACTION_NOT_FOUND") return { data: { result: "missing" } };
    throw new Error(withRequestId("동작 조회 실패 (" + response.status + ")", readRequestId(problem, response.headers)));
  }
  const { data } = await response.json() as Envelope<ActionState>;
  if (data.result == null || data.reason_code === "IDEMPOTENCY_IN_PROGRESS") {
    return { data: { result: "processing", actor_name: data.actor_name } };
  }
  if (data.result !== "unknown" || data.reason_code || data.read_only) return { data };

  // 상세 GET은 만료된 동작과 처리 중인 동작을 모두 unknown으로 반환할 수 있다.
  // 최근 표본으로 구별할 수 없을 때는 수동 복구 요청 시 서버가 원장을 다시 확인한다.
  const overview = await readOps<ForestOverview>("overview", signal).catch(error => {
    if (signal.aborted) throw error;
    return null;
  });
  const recent = overview?.data.recent_actions?.find(row => row.action_id === id);
  if (!recent) return { data: { ...data, mayBeProcessing: true } };
  if (recent.result == null) return { data: { result: "processing" } };
  return { data: { ...data, result: recent.result } };
}

export const checkOpsAction = (id: string) => actions.checkStatus(id).catch(actionFailure);
export const recoverOpsAction = (id: string, reason: string, confirm_text?: string) =>
  actionRequest("/actions/" + encodeURIComponent(id) + "/recover", {
    method: "POST", headers: { "content-type": "application/json" }, cache: "no-store",
    body: JSON.stringify({ reason, confirm_text }),
  }).then(actions.readResponse).catch(actionFailure);

export async function getOpsTicket(signal?: AbortSignal) {
  const response = await fetch("/api/ops/live-ticket", { method: "POST", cache: "no-store", signal });
  if (!signal?.aborted && isOpsAccessDenied(response)) discardAdminView();
  if (!response.ok) throw Object.assign(new Error("실시간 연결 승인 실패"), { status: response.status });
  const { ticket } = await response.json() as { ticket: string };
  return ticket;
}

export async function pollOps(subs: string, signal?: AbortSignal) {
  const { data } = await readOps<OpsLivePollData>(`live/events${query({ subs })}`, signal);
  return data;
}
