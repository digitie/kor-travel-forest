"use client";

import { useSettingsSession } from "@/components/settings-session";
import {
  AuthEventSection, SettingsBoundary, useSettingsQuery, SecretSettingsForm, providerKeyField, AdminPasswordSection, SettingsWorkspace, SettingsSection, type AuthEventRow, type ProviderKeyItem,
} from "@kor-travel/ui/settings";
import { useState } from "react";

import { Button } from "@/components/ui/button";

type AuthEventPage = { items: AuthEventRow[]; next_before_id: number | null };
/** `GET·PATCH /v1/admin/settings` 응답. `writable=false`면 암호화 키가 없어 새 값을 저장할 수 없다. */
type SettingsResponse = { provider_keys: ProviderKeyItem[]; writable: boolean };
const WRITES_CLOSED_NOTICE = "암호화 키(FOREST_CREDENTIAL_ENCRYPTION_KEY)가 없어 새 값을 저장할 수 없습니다. 이미 저장한 값도 읽을 수 없어 그 키를 쓰는 수집이 멈춥니다.";
/** 백엔드가 키 저장을 거절한 이유의 화면 문구. 모르는 코드는 공용 기본 문구를 쓴다. */
const SAVE_ERROR: Record<string, string> = {
  SECRET_KEY_MISSING: "암호화 키가 없어 저장할 수 없습니다.",
  PROVIDER_KEYS_BUSY: "다른 사람이 키를 바꾸는 중입니다. 잠시 뒤 다시 시도하세요.",
  PROVIDER_KEYS_UNAVAILABLE: "저장소를 읽거나 쓰지 못했습니다. 잠시 뒤 다시 시도하세요.",
};

/** 로그인 기록 사유 코드의 화면 문구(API·BFF가 남기는 코드). */
const REASON_LABEL: Record<string, string> = {
  invalid_credentials: "아이디 또는 비밀번호 불일치",
  rate_limited: "시도 횟수 초과",
  not_configured: "로그인 설정 없음",
  misconfigured: "로그인 설정 오류",
  session_state_unavailable: "세션 상태를 확인하지 못함",
  rate_limit_unavailable: "시도 횟수를 확인하지 못함",
  password_state_unavailable: "비밀번호 저장소를 읽지 못함",
  invalid_origin: "허용하지 않은 주소에서 요청",
  invalid_json: "요청 형식 오류",
  body_too_large: "요청이 너무 큼",
};
const PAGE = 50;

class HttpError extends Error {
  constructor(readonly status: number, readonly code?: string) { super(String(status)); }
}

async function readJson<T>(response: Response): Promise<T> {
  if (!response.ok) {
    const body = (await response.json().catch(() => null)) as { code?: unknown } | null;
    throw new HttpError(response.status, typeof body?.code === "string" ? body.code : undefined);
  }
  return (await response.json()) as T;
}

async function readJsonFrom<T>(url: string, signal?: AbortSignal): Promise<T> {
  return readJson<T>(await fetch(url, { cache: "no-store", signal }));
}

/** `records_dropped.3`은 짧은 시간에 몰려 적지 않은 기록의 수다. */
function reasonLabel(reason: string) {
  const dropped = /^records_dropped\.(\d+)$/.exec(reason);
  return dropped ? `몰려서 적지 않은 기록 ${dropped[1]}건` : REASON_LABEL[reason] ?? reason;
}

const withReasonLabels = (rows: readonly AuthEventRow[]) =>
  rows.map(row => ({ ...row, reason: row.reason ? reasonLabel(row.reason) : row.reason }));

/** 역할 설정 오류(403)는 일반 실패와 구분해 알린다. */
function failureMessage(error: unknown, what: string) {
  const status = error instanceof Error ? (error as { status?: unknown }).status : undefined;
  return status === 403
    ? `${what}을(를) 볼 수 있는 관리 역할이 없습니다. 관리 화면 역할 설정(FOREST_ADMIN_SESSION_ROLES)을 확인하세요.`
    : `${what}을(를) 불러오지 못했습니다.`;
}

function FailureNotice({ message, onRetry }: { message: string; onRetry: () => void }) {
  return (
    <div role="alert" className="grid justify-items-start gap-2 text-sm">
      <p className="m-0">{message}</p>
      <Button type="button" variant="outline" size="sm" onClick={onRetry}>다시 시도</Button>
    </div>
  );
}

/** 이전 쪽을 커서(`before_id`)로 이어 붙인다. 첫 쪽 조회가 새로 오면(다시 시도) 이어 붙인 행을 버린다. */
function useOlderEvents(first: AuthEventPage | undefined) {
  const [more, setMore] = useState<{ base: AuthEventPage; rows: AuthEventRow[]; next: number | null } | null>(null);
  const [state, setState] = useState<"idle" | "loading" | "error">("idle");
  const extra = more && more.base === first ? more : null;
  const next = extra ? extra.next : first?.next_before_id ?? null;

  async function loadMore() {
    if (!first || next === null) return;
    setState("loading");
    try {
      const page = await readJsonFrom<AuthEventPage>(`/api/admin/auth-events?limit=${PAGE}&before_id=${next}`);
      setMore({ base: first, rows: [...(extra?.rows ?? []), ...page.items], next: page.next_before_id });
      setState("idle");
    } catch {
      setState("error");
    }
  }
  return { rows: extra?.rows ?? [], next, state, loadMore };
}

function LoadMoreEvents({ state, onLoad }: { state: "idle" | "loading" | "error"; onLoad: () => void }) {
  const loading = state === "loading";
  return (
    <div className="mt-3 flex flex-wrap items-center gap-2">
      <Button type="button" variant="outline" size="sm" disabled={loading} aria-busy={loading} onClick={onLoad}>
        {loading ? "이전 기록 불러오는 중" : "이전 기록 더 보기"}
      </Button>
      {state === "error" ? <p role="alert" className="m-0 text-sm">이전 기록을 불러오지 못했습니다. 다시 시도하세요.</p> : null}
    </div>
  );
}

/** 로그인 기록: 첫 쪽은 조회 훅, 이후 쪽은 커서로 이어 붙인다. 더 보기 버튼과 이미 본 행은 유지한다. */
function AuthEventsSection({ sessionKey }: { sessionKey: string }) {
  const first = useSettingsQuery({
    sessionKey, queryKey: "admin-auth-events",
    read: async signal => ({
      sessionKey,
      page: await readJsonFrom<AuthEventPage>(`/api/admin/auth-events?limit=${PAGE}`, signal),
    }),
  });
  const older = useOlderEvents(first.data?.page);
  if (first.failed) {
    return <SettingsBoundary sessionKey={sessionKey} state="error"
      errorMessage={failureMessage(first.error, "로그인 기록")} onRetry={first.retry} />;
  }
  return (
    <AuthEventSection sessionKey={sessionKey} rowsSessionKey={first.data?.sessionKey ?? null}
      title="로그인 기록" description="관리 화면 로그인·로그아웃 결과입니다(최신순, KST)."
      rows={first.data ? withReasonLabels([...first.data.page.items, ...older.rows]) : null} loading={first.loading}>
      {first.data && older.next !== null ? <LoadMoreEvents state={older.state} onLoad={() => void older.loadMore()} /> : null}
    </AuthEventSection>
  );
}

/** 제공기관 키 상태(읽기 전용)와 변경(관리자). */
function ProviderKeySections({ access }: { access: ReturnType<typeof useSettingsSession> }) {
  const { sessionKey, isAdmin } = access;
  const keysQuery = useSettingsQuery({
    sessionKey, queryKey: "admin-settings",
    read: signal => readJsonFrom<SettingsResponse>("/api/admin/settings", signal),
  });
  // 역할은 공용 해석 결과로만 판정한다(common AC-17). 형식 오류·응답 전·조회 실패는 관리자가 아니다.
  // 저장 응답은 같은 조회 결과 위에서만 쓴다. 다시 조회해 새 결과가 오면 서버 값이 이긴다.
  const [saved, setSaved] = useState<{ base: unknown; body: SettingsResponse } | null>(null);
  const current = (saved && saved.base === keysQuery.data ? saved.body : null) ?? keysQuery.data ?? null;
  const keys = current?.provider_keys ?? null;
  const writable = current?.writable ?? false;

  async function patch(changed: Record<string, string | null>) {
    if (!access.isCurrent() || !isAdmin) throw new Error("세션이 만료되었습니다.");
    const base = keysQuery.data;
    const response = await fetch("/api/admin/settings", {
      method: "PATCH", headers: { "content-type": "application/json" },
      body: JSON.stringify({ provider_keys: changed }),
    });
    const body = await readJson<SettingsResponse>(response);
    if (access.isCurrent()) setSaved({ base, body });
  }

  if (!keys) {
    return (
      <SettingsSection title="제공기관 API 키">
        <SettingsBoundary sessionKey={sessionKey} state={keysQuery.failed ? "error" : "loading"}
          errorMessage={failureMessage(keysQuery.error, "제공기관 키 상태")} onRetry={keysQuery.retry} />
      </SettingsSection>
    );
  }
  const editable = writable && isAdmin;
  return (
    <SecretSettingsForm title="제공기관 API 키"
      description={editable
        ? "입력한 키만 변경합니다. 저장한 값은 환경 변수보다 우선하며 30초 안에 수집기와 API에 반영됩니다."
        : "수집기와 API가 지금 쓰는 키의 설정 여부입니다. 관리 화면에서 저장한 값이 환경 변수보다 우선합니다."}
      fields={keys.map(providerKeyField)} canEdit={editable}
      readOnlyNotice={writable ? undefined : WRITES_CLOSED_NOTICE} onSave={patch}
      onClear={isAdmin ? key => patch({ [key]: null }) : undefined}
      errorMessage={error => (error instanceof HttpError && error.code ? SAVE_ERROR[error.code] : null)} />
  );
}

/** 설정: 로그인 기록 · 제공기관 키 상태(읽기 전용) · 제공기관 키 변경(관리자). 공용 `@kor-travel/ui/settings` 구역을 쓴다. */
export function SettingsClient({ view }: { view?: "audit" | "credentials" } = {}) {
  const access = useSettingsSession();
  const { sessionKey, identity, isAdmin } = access;
  return (
    <div data-testid="forest-settings">
      <SettingsBoundary sessionKey={sessionKey} state={access.state}
        deniedMessage="관리자만 변경할 수 있습니다."
        errorFallback={<FailureNotice message={failureMessage(identity.query.error, "관리 권한")} onRetry={access.retry} />}>
        <SettingsWorkspace sections={{
          providers: view !== "audit" && <ProviderKeySections access={access} />,
          credentials: view !== "audit" && isAdmin && (
            <div onSubmitCapture={access.guardPasswordSubmit}>
              <AdminPasswordSection sessionKey={sessionKey} />
            </div>
          ),
          audit: view !== "credentials" && sessionKey && <AuthEventsSection sessionKey={sessionKey} />,
        }} />
      </SettingsBoundary>
    </div>
  );
}
