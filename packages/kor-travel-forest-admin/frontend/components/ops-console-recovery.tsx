"use client";

import { withRequestId } from "@kor-travel/ui/request-id";
import { ErrorText } from "@kor-travel/ui/request-id-note";
import { requestIdFrom } from "@/lib/forest-request";
import { useState, type FormEvent, type ReactNode } from "react";
import Link from "next/link";
import { OpsJsonButton, OpsScreenFallback, type OpsActionOutcome } from "@kor-travel/ui/ops";

import { opsHref, readActionDetail, recoverOpsAction } from "@/lib/ops-console-client";
import { Button } from "@/components/ui/button";
import { useOpsQuery } from "./ops-console-resource";

const labels: Record<OpsActionOutcome["result"], string> = {
  accepted: "수락됨", unchanged: "변경 없음", blocked: "차단됨", unknown: "결과 미확정", rejected: "거부됨",
};

/** 상세를 줄 수 없는 동작의 상태만 보인다. */
function NoDetail({ id, result, actor, retry }: {
  id: string; result: "blocked" | "processing" | "missing"; actor?: string | null; retry: ReactNode;
}) {
  if (result === "missing") return <section className="space-y-3">
    <h2>동작 결과</h2>
    <p role="status">동작을 찾을 수 없습니다.</p>
    <p><Link className="underline" href={opsHref("overview")}>운영 개요로 돌아가기</Link></p>
  </section>;
  return <section className="space-y-3">
    <h2>동작 결과</h2>
    <p role="status">{result === "blocked" ? "차단됨" : "처리 중"}</p>
    <p>동작 ID <code>{id}</code></p>
    {actor && <p>{actor} 계정이 한 동작입니다. 읽기만 할 수 있습니다.</p>}
    {result !== "blocked" && retry}
  </section>;
}

export function ActionRecovery({ id }: { id: string }) {
  const state = useOpsQuery(id, readActionDetail);
  const [message, setMessage] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const action = state.data;
  const force = action && "action" in action && action.action === "run.force_terminate";
  async function recover(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy || state.loading || action?.result !== "unknown") return;
    const fields = new FormData(event.currentTarget);
    setBusy(true);
    setMessage(null);
    try {
      const result = await recoverOpsAction(id, String(fields.get("reason")).trim(),
        force ? String(fields.get("confirm_text")) : undefined);
      if (result.httpStatus === 409) {
        setMessage("복구 요청이 거부되었습니다. 이미 처리 중이거나 완료된 동작일 수 있습니다. 상태를 다시 조회하세요."
          + (result.reason_code ? " · " + result.reason_code : ""));
        return;
      }
      setMessage(`${labels[result.result]}${result.reason_code ? ` · ${result.reason_code}` : ""}`);
      state.onRetry();
    } catch (error) {
      setMessage(withRequestId("복구 결과를 확인하지 못했습니다. 상태를 다시 조회하세요.", requestIdFrom(error)));
    } finally {
      setBusy(false);
    }
  }
  if (!action) return <OpsScreenFallback {...state} slot="forest-action" />;
  const retry = <Button type="button" variant="outline" loading={state.loading} onClick={state.onRetry}>{state.loading ? "상태 조회 중" : "상태 다시 조회"}</Button>;
  if (!("action" in action)) return <NoDetail id={id} result={action.result} actor={action.actor_name} retry={retry} />;
  return <section className="space-y-3">
    <h2>동작 결과</h2>
    <p>{action.action} · {action.target.id} · {labels[action.result]}</p>
    <p>동작 ID <code>{id}</code></p>
    {action.observed && <p>원천에서 확인한 상태 · {labels[action.observed.result]}</p>}
    {action.effect && <OpsJsonButton value={action.effect} />}
    {action.read_only && <p>{action.actor_name} 계정이 한 동작입니다. 읽기만 할 수 있습니다.</p>}
    {action.result === "unknown" && !action.read_only && <form onSubmit={recover} className="max-w-lg space-y-3">
      {action.mayBeProcessing && <p role="status">동작이 아직 처리 중일 수 있습니다. 복구를 요청하면 서버가 복구 가능 여부를 다시 확인합니다.</p>}
      <label className="block">복구 사유
        <input name="reason" required maxLength={500} className="block w-full rounded-control border border-input p-2" />
      </label>
      {force && <label className="block">강제 종료 확인 문구 <code>{action.target.id.slice(0, 8)}</code>
        <input name="confirm_text" required maxLength={200} autoComplete="off" className="block w-full rounded-control border border-input p-2" />
      </label>}
      <Button type="submit" loading={busy} disabled={state.loading}>{busy ? "복구 요청 중" : "복구 요청"}</Button>
    </form>}
    {retry}
    {message && <p role="status"><ErrorText>{message}</ErrorText></p>}
  </section>;
}
