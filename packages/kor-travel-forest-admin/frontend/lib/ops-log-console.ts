import type { LogExplorerProps, OpsConsoleLogs, OpsConsoleTimeline, OpsLogConsoleProps, OpsLogRecord } from "@kor-travel/ui/ops";
import { pageFrom, query, readOps } from "./ops-console-client";

// 공용 검증에 Forest의 원천·페이지 크기와 검색 상한 계약만 더한다.
export const loadForestLogs: OpsLogConsoleProps["loadLogs"] = async ({ source, minutes, page_size, q, min_level, cursor }, signal) => {
  const response = await readOps<OpsConsoleLogs>(
    "logs/console" + query({ source, minutes, page_size, q: q?.trim(), min_level, cursor }), signal,
  );
  const { items, first_cursor } = response.data;
  const { page, sources } = response.meta;
  if (page?.page_size !== page_size || !first_cursor?.trim() ||
      (page.next_cursor != null && !page.next_cursor.trim()) ||
      (source !== "all" && items.some(row => row.source !== source))) {
    throw new Error("로그 목록 응답을 확인할 수 없습니다.");
  }
  // 각 원천의 기본키는 독립적이다. 페이지와 원천 필터가 바뀌어도 같은 행을 식별한다.
  response.data.items = items.map(row => {
    if (typeof row.log_id !== "string" || !row.log_id.trim()) throw new Error("로그 ID가 비어 있습니다.");
    return { ...row, log_id: row.source + ":" + row.log_id };
  });
  if (sources) {
    response.meta.sources = sources.map(row => row.reason === "LOG_SEARCH_TRUNCATED"
      ? { ...row, reason: "LOG_SEARCH_LIMIT" } : row);
  }
  return response;
};

export const loadForestTimeline: OpsLogConsoleProps["loadTimeline"] = (id, signal) =>
  readOps<OpsConsoleTimeline>("timeline/" + encodeURIComponent(id), signal);

// 기간별 /logs/console 커서는 실시간 원장 위치가 아니다.
export const fetchForestSystemLogs: LogExplorerProps["fetchPage"] = async ({ filters, cursor, pageSize }, signal) =>
  pageFrom(await readOps<{ items: OpsLogRecord[] }>("logs" + query({
    source: "system", min_level: filters.min_level, q: filters.q, cursor, page_size: pageSize,
  }), signal));
