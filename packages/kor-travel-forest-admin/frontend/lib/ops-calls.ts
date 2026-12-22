import {
  createOpsCallAdapter, isValidRequestId, publicOpsCall, redactText, toKstDate,
  type OpsCallRecord, type OpsInboundRequestRecord, type OpsOutboundTargetStats,
} from "@kor-travel/ui/ops";
import { z } from "zod";
import { pageFrom, query, readOps } from "./ops-console-client";

const instant = z.string().refine(value => toKstDate(value) !== null);
const count = z.int().nonnegative();
const method = z.string().regex(/^[!#$%&'*+.^_`|~A-Za-z0-9-]+$/);
const target = z.string().regex(/^[a-zA-Z0-9._:-]{1,200}$/);
const path = z.string().transform(value =>
  /^\/(?![\\/])/.test(value) ? redactText(value.split(/[?#]/, 1)[0]) : "—");
const callId = z.string().regex(/^[A-Za-z0-9_-]{1,200}$/).refine(id => id !== "inbound" && id !== "outbound");

const inbound = z.object({ request_id: z.string().refine(isValidRequestId), method, route: path });
const outbound = z.object({ call_id: callId, target, method, operation: path.nullish() });
const receipt = z.object({
  id: count, source: z.string(), received_at: instant, parse_status: z.string(), status_code: count.nullish(),
});

function forestCall(row: OpsCallRecord) {
  return { ...row, ...outbound.parse(row) };
}

async function loadPage<T>(path: string, pageSize: number, signal: AbortSignal) {
  const result = await readOps<{ items: T[] }>(path, signal);
  if (result.meta.page?.page_size !== pageSize) throw new Error("호출 목록의 페이지 정보를 확인할 수 없습니다.");
  return pageFrom(result);
}

type Aggregate = { items: OpsOutboundTargetStats[]; window_from: string; window_to: string };

const calls = createOpsCallAdapter({
  async fetchOutbound(signal) {
    const { data: { items, window_from, window_to }, meta } = await readOps<Aggregate>("calls/outbound", signal);
    z.array(z.object({ target, quota: z.object({ limit: z.int().positive() }).nullish() })).max(200).parse(items);
    return { data: { targets: items, window_from, window_to }, sources: meta.sources };
  },
  async fetchCalls({ cursor, pageSize, filters }, signal) {
    const path = "calls/outbound/list" + query({ cursor, page_size: pageSize, target: filters.target });
    const page = await loadPage<OpsCallRecord>(path, pageSize, signal);
    return { ...page, items: page.items.map(forestCall) };
  },
  async fetchInbound({ cursor, pageSize }, signal) {
    const page = await loadPage<OpsInboundRequestRecord>("calls/inbound" + query({ cursor, page_size: pageSize }), pageSize, signal);
    return { ...page, items: page.items.map(row => ({ ...row, ...inbound.parse(row) })) };
  },
});

export const fetchOutbound = calls.fetchOutbound;
export const fetchCalls = calls.fetchCalls!;
export const fetchInbound = calls.fetchInbound!;

export async function loadCall(id: string, signal: AbortSignal) {
  if (!callId.safeParse(id).success) throw new Error("호출 ID 형식을 확인해 주세요.");
  const { data } = await readOps<OpsCallRecord & { raw_responses: unknown }>("calls/" + encodeURIComponent(id), signal);
  if (data.call_id !== id) throw new Error("호출 상세를 확인할 수 없습니다.");
  return { data: { call: publicOpsCall(forestCall(data)), receipts: z.array(receipt).parse(data.raw_responses) } };
}
