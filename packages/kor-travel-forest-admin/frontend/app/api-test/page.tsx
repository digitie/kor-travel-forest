"use client";

import { useSettingsSession } from "@/components/settings-session";
import { ApiCheckSection, SettingsWorkspace, SettingsBoundary } from "@kor-travel/ui/settings";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { isValidRequestId, RequestExplorer } from "@kor-travel/ui/ops";
import { readRequestId, withRequestId } from "@kor-travel/ui/request-id";
import { ErrorText } from "@kor-travel/ui/request-id-note";

import { PAGE_HEADINGS } from "@/components/admin-nav";
import { PageHeader } from "@/components/admin-shell";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { requestIdFrom } from "@/lib/forest-request";
import { opsHref } from "@/lib/ops-console-client";
import { SOURCE_FEATURE_DATASETS } from "@/lib/source-features";

const endpoints = [
  "forest/providers",
  ...SOURCE_FEATURE_DATASETS.map((dataset) => `forest/source-features/${dataset}?limit=10`),
];

export default function ApiTestPage() {
  const access = useSettingsSession();
  return (
    <>
      <PageHeader {...PAGE_HEADINGS["/api-test"]} />
      <SettingsBoundary sessionKey={access.sessionKey} state={access.state}
        errorFallback={<div role="alert" className="grid justify-items-start gap-2 text-sm">
          <p className="m-0"><ErrorText>{withRequestId("관리 권한을 확인하지 못했습니다.", requestIdFrom(access.identity.query.error))}</ErrorText></p>
          <Button type="button" variant="outline" onClick={() => void access.retry()}>권한 확인 다시 시도</Button>
        </div>}>
        <ApiRequests access={access} />
      </SettingsBoundary>
    </>
  );
}

function ApiRequests({ access }: { access: ReturnType<typeof useSettingsSession> }) {
  const router = useRouter();
  const [result, setResult] = useState<{ text: string; requestId?: string }>({ text: "조회할 endpoint를 선택하세요." });
  async function inspect(endpoint: string) {
    if (!access.isCurrent()) return;
    try {
      const response = await fetch(`/api/forest/${endpoint}`);
      const id = response.headers.get("x-request-id");
      const requestId = isValidRequestId(id) ? id : undefined;
      if (!response.ok) {
        const problem: unknown = await response.json().catch(() => null);
        setResult({ text: `조회 실패 ${response.status}\n${JSON.stringify(problem, null, 2)}`, requestId });
        return;
      }
      const payload: unknown = await response.json();
      setResult({ text: `정상 ${response.status}\n${JSON.stringify(payload, null, 2)}`, requestId });
    } catch {
      setResult({ text: "응답을 확인하지 못했습니다. 접속 상태를 확인해 주세요." });
    }
  }

  return <>
    {access.isAdmin ? (
      <SettingsWorkspace sections={{
        checks: (
          <ApiCheckSection
            title="연결 검사"
            sessionKey={access.sessionKey}
            checks={[{ id: "database", label: "숲·산 데이터베이스" }]}
            run={async (_id, signal) => {
              if (!access.isCurrent()) throw new Error("세션이 만료되었습니다.");
              const response = await fetch("/api/admin/api-checks/database", { method: "POST", signal });
              if (!response.ok) throw new Error(withRequestId("점검하지 못했습니다. 다시 시도해 주세요.", readRequestId(await response.json().catch(() => null), response.headers)));
              return response.json();
            }}
          />
        ),
      }} />
    ) : null}
    <div className="mb-4">
      <RequestExplorer onOpen={id => router.push(opsHref("request", id))} />
    </div>
    <Card size="sm">
      <CardContent className="flex flex-wrap gap-2">
        {endpoints.map(endpoint => <Button key={endpoint} onClick={() => inspect(endpoint)} type="button" variant="outline" size="sm">GET /v1/{endpoint}</Button>)}
      </CardContent>
    </Card>
    {result.requestId && <p className="mt-4 text-sm">
      요청 번호 <Link className="underline" href={opsHref("request", result.requestId)}>{result.requestId}</Link>
    </p>}
    <pre className="mt-6 max-h-[28rem] overflow-auto rounded-panel border border-border bg-surface-subtle p-4 font-mono text-2xs leading-normal break-words whitespace-pre-wrap text-text-primary">{result.text}</pre>
  </>;
}
