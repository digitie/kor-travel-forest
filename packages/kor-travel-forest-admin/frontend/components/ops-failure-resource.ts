"use client";

import { useEffect, useRef, useState } from "react";
import { createOpsRefreshQueue, opsLiveTransport, useOpsLive, type OpsLiveResume } from "@kor-travel/ui/ops";

import { discardAdminView } from "@/lib/admin-logout";
import { getOpsTicket, pollOps, readOps, type Envelope } from "@/lib/ops-console-client";

export type FailureLive = { liveUrl: string | null; liveEnabled: boolean; verify?: (signal: AbortSignal) => Promise<string | null> };
const TOPIC = "failure.signature";
const POLL_MS = 15_000;
const BURST_MS = 150;

export function useFailureResource<T>(path: string, { liveUrl, liveEnabled, verify }: FailureLive, signature?: string) {
  const [generation, setGeneration] = useState(0);
  const [result, setResult] = useState<{ path: string; generation: number; value?: Envelope<T>; error?: string }>();
  const current = result?.path === path && result.generation === generation ? result : undefined;
  const meta = current?.value?.meta;
  const refresh = useRef<(resume?: OpsLiveResume, poll?: boolean) => void>(() => {});
  const [rejected, setRejected] = useState<string | null>(null);
  const [checking, setChecking] = useState(false);
  const pending = useRef<AbortController | null>(null);

  async function reconnect() {
    if (!verify || pending.current) return;
    const request = new AbortController();
    pending.current = request;
    setChecking(true);
    try {
      const approved = await verify(request.signal);
      if (request.signal.aborted || !approved) return;
      // 거절된 구독과 이전 위치는 재사용하지 않는다. 새 REST 응답만 구독을 시작한다.
      setGeneration(value => value + 1);
      setRejected(null);
    } catch {
      if (!request.signal.aborted) discardAdminView();
    } finally {
      if (pending.current === request) {
        pending.current = null;
        setChecking(false);
      }
    }
  }

  useEffect(() => {
    const controller = new AbortController();
    const { signal } = controller;
    let resume: OpsLiveResume | undefined;
    const queue = createOpsRefreshQueue(async () => {
      const snapshotResume = resume;
      let value: Envelope<T>;
      try {
        value = await readOps<T>(path, signal);
      } catch (error) {
        // readOps에서 접근 거부를 즉시 처리한다. 이전 조회의 오류도 새 구독에 반영하지 않는다.
        if (snapshotResume !== resume) return;
        throw error;
      }
      // 조회 중 커서가 만료되면 reset 이전 응답으로 화면이나 구독 위치를 되돌리지 않는다.
      if (signal.aborted || snapshotResume !== resume) return;
      setResult({ path, generation, value });
      // 새 reset은 다음 조회가 응답할 때까지 기다린다.
      if (snapshotResume) {
        const { live_cursor: cursor, ledger_id: ledger } = value.meta;
        if (cursor && ledger) {
          snapshotResume(cursor, ledger);
          resume = undefined;
        }
      }
    }, BURST_MS, (error) => {
      if (!signal.aborted) setResult({ path, generation, error: error instanceof Error ? error.message : String(error) });
    });
    refresh.current = (next, poll) => {
      if (next) resume = next;
      queue.schedule(false, poll);
    };
    queue.schedule(true);
    return () => {
      controller.abort();
      pending.current?.abort();
      queue.dispose();
      refresh.current = () => {};
    };
  }, [path, generation]);

  const subs = liveEnabled && !rejected && meta?.live_cursor && meta.ledger_id
    ? [{ name: "failures", topic: TOPIC, since: meta.live_cursor, ledgerId: meta.ledger_id }]
    : [];
  const live = useOpsLive({
    ...opsLiveTransport({ url: liveUrl, getTicket: getOpsTicket, poll: pollOps }),
    subs, enabled: subs.length > 0, sessionKey: generation, onDenied: discardAdminView,
    // 같은 서명의 집계 시점과 원장 순서가 다를 수 있어 본문 대신 REST를 다시 읽는다.
    onEvent: (_, event) => {
      if (event.topic === TOPIC && (!signature || event.key === signature)) refresh.current();
    },
    onReset: (_, reason, resume) => {
      if (reason.startsWith("error:")) setRejected(reason);
      else refresh.current(resume);
    },
  });

  const fallback = !subs.length || live.state !== "live";
  useEffect(() => {
    if (!fallback) return;
    const timer = window.setInterval(() => refresh.current(undefined, true), POLL_MS);
    return () => window.clearInterval(timer);
  }, [fallback, path]);

  return {
    connection: liveEnabled ? {
      state: !subs.length ? "polling" as const : live.state,
      rejected, checking, reconnect: verify ? reconnect : undefined, updated: meta?.generated_at,
    } : null,
    data: current?.value?.data ?? null, meta, loading: !current, error: current?.error,
    onRetry: () => refresh.current(),
  };
}
