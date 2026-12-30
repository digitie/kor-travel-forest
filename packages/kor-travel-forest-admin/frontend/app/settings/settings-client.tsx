"use client";

import { useSettingsSession } from "@/components/settings-session";
import {
  AuthEventSection, SettingsBoundary, useSettingsQuery, SecretSettingsForm, providerKeyField, AdminPasswordSection, SettingsWorkspace, SettingsSection, type AuthEventRow, type ProviderKeyItem,
} from "@kor-travel/ui/settings";
import { ExternalKeysScreen, type ExternalKey, type ExternalKeyIssued, type ExternalKeyUsage } from "@kor-travel/ui/public-api-keys";
import { AdminAccountsSection, type AdminRoleOption } from "@kor-travel/ui/settings-accounts";
import { readRequestId, withRequestId } from "@kor-travel/ui/request-id";
import { ErrorText } from "@kor-travel/ui/request-id-note";
import { useState } from "react";

import { Button } from "@/components/ui/button";
import { requestIdFrom } from "@/lib/forest-request";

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

const PAGE = 50;

/** 백엔드가 나눈 권한(`backend/app/core/admin_roles.py`)을 그대로 적는다. */
const ACCOUNT_ROLES: readonly AdminRoleOption[] = [
  { id: "admin", label: "관리자", description: "모든 화면. 계정, 키, 수집 주기 변경과 연결 검사, 강제 종료, 로그인 기록" },
  { id: "operator", label: "운영자", description: "조회, 수집 실행과 중지, 자동 수집 켜고 끄기, 실패 확인" },
];

class HttpError extends Error {
  constructor(readonly status: number, readonly code?: string, readonly requestId?: string | null) { super(String(status)); }
}

async function readJson<T>(response: Response): Promise<T> {
  if (!response.ok) {
    const body = (await response.json().catch(() => null)) as { code?: unknown } | null;
    throw new HttpError(response.status, typeof body?.code === "string" ? body.code : undefined, readRequestId(body, response.headers));
  }
  return (await response.json()) as T;
}

async function readJsonFrom<T>(url: string, signal?: AbortSignal): Promise<T> {
  return readJson<T>(await fetch(url, { cache: "no-store", signal }));
}

/** 권한이 모자란 것(403)은 일반 실패와 구분해 알린다. */
function failureMessage(error: unknown, what: string) {
  const status = error instanceof Error ? (error as { status?: unknown }).status : undefined;
  return withRequestId(status === 403
    ? `이 계정의 권한으로는 ${what}을(를) 볼 수 없습니다.`
    : `${what}을(를) 불러오지 못했습니다.`, requestIdFrom(error));
}

function FailureNotice({ message, onRetry }: { message: string; onRetry: () => void }) {
  return (
    <div role="alert" className="grid justify-items-start gap-2 text-sm">
      <p className="m-0"><ErrorText>{message}</ErrorText></p>
      <Button type="button" variant="outline" size="sm" onClick={onRetry}>다시 시도</Button>
    </div>
  );
}

/** 이전 쪽을 커서(`before_id`)로 이어 붙인다. 첫 쪽 조회가 새로 오면(다시 시도) 이어 붙인 행을 버린다. */
function useOlderEvents(first: AuthEventPage | undefined) {
  const [more, setMore] = useState<{ base: AuthEventPage; rows: AuthEventRow[]; next: number | null } | null>(null);
  const [state, setState] = useState<"idle" | "loading" | { error: string }>("idle");
  const extra = more && more.base === first ? more : null;
  const next = extra ? extra.next : first?.next_before_id ?? null;

  async function loadMore() {
    if (!first || next === null) return;
    setState("loading");
    try {
      const page = await readJsonFrom<AuthEventPage>(`/api/admin/auth-events?limit=${PAGE}&before_id=${next}`);
      setMore({ base: first, rows: [...(extra?.rows ?? []), ...page.items], next: page.next_before_id });
      setState("idle");
    } catch (error) {
      setState({ error: withRequestId("이전 기록을 불러오지 못했습니다. 다시 시도하세요.", requestIdFrom(error)) });
    }
  }
  return { rows: extra?.rows ?? [], next, state, loadMore };
}

function LoadMoreEvents({ state, onLoad }: { state: "idle" | "loading" | { error: string }; onLoad: () => void }) {
  const loading = state === "loading";
  return (
    <div className="mt-3 flex flex-wrap items-center gap-2">
      <Button type="button" variant="outline" size="sm" loading={loading} onClick={onLoad}>
        {loading ? "이전 기록 불러오는 중" : "이전 기록 더 보기"}
      </Button>
      {typeof state === "object" ? <p role="alert" className="m-0 text-sm"><ErrorText>{state.error}</ErrorText></p> : null}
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
      errorFallback={<FailureNotice message={failureMessage(first.error, "로그인 기록")} onRetry={first.retry} />} />;
  }
  return (
    <AuthEventSection sessionKey={sessionKey} rowsSessionKey={first.data?.sessionKey ?? null}
      title="로그인 기록" description="관리 화면 로그인·로그아웃 결과입니다(최신순, KST)."
      rows={first.data ? [...first.data.page.items, ...older.rows] : null} loading={first.loading}>
      {first.data && older.next !== null ? <LoadMoreEvents state={older.state} onLoad={() => void older.loadMore()} /> : null}
    </AuthEventSection>
  );
}

/** 모르는 코드이고 요청 번호도 없으면 공용 기본 문구를 쓴다. */
function saveFailure(error: unknown) {
  const known = error instanceof HttpError && error.code ? SAVE_ERROR[error.code] : undefined;
  const requestId = requestIdFrom(error);
  return known || requestId ? withRequestId(known ?? "바꾸지 못했습니다. 다시 시도해 주세요.", requestId) : null;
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
          errorFallback={<FailureNotice message={failureMessage(keysQuery.error, "제공기관 키 상태")} onRetry={keysQuery.retry} />} />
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
      errorMessage={saveFailure} />
  );
}

const EXTERNAL_KEYS = "/api/admin/public-api-keys";

function ExternalKeys({ access }: { access: ReturnType<typeof useSettingsSession> }) {
  const list = useSettingsQuery({
    sessionKey: access.sessionKey, queryKey: "admin-public-api-keys",
    read: async signal => {
      const rows = await readJsonFrom<ExternalKey[]>(EXTERNAL_KEYS, signal);
      if (!Array.isArray(rows)) throw new Error("키 목록 형식이 올바르지 않습니다.");
      return rows;
    },
  });

  function checkSession() {
    if (!access.isCurrent() || !access.isAdmin) throw new Error("세션이 만료되었습니다.");
  }

  async function write<T>(method: string, suffix: string, body?: unknown) {
    checkSession();
    const response = await fetch(EXTERNAL_KEYS + suffix, {
      method, cache: "no-store", redirect: "error",
      ...(body === undefined ? {} : { headers: { "content-type": "application/json" }, body: JSON.stringify(body) }),
    });
    const value = await readJson<T>(response);
    checkSession();
    return value;
  }

  return (
    <ExternalKeysScreen keys={list.data} loading={list.loading} canEdit={access.isAdmin}
      error={list.failed ? failureMessage(list.error, "외부 키") : null} onRetry={list.retry}
      onRefresh={list.refresh} onIssue={input => write<ExternalKeyIssued>("POST", "", input)}
      onChange={(id, input) => write("PATCH", "/" + encodeURIComponent(id), input)}
      onRevoke={id => write("DELETE", "/" + encodeURIComponent(id))}
      loadUsage={(id, signal) => {
        checkSession();
        return readJsonFrom<ExternalKeyUsage[]>(EXTERNAL_KEYS + "/" + encodeURIComponent(id) + "/usage", signal);
      }} />
  );
}

/** 설정: 제공기관 키, 관리자 계정과 비밀번호, 로그인 기록. 공용 `@kor-travel/ui/settings` 구역을 쓴다. */
export function SettingsClient({ view }: { view?: "audit" | "credentials" } = {}) {
  const access = useSettingsSession();
  const { sessionKey, identity, isAdmin } = access;
  // "비밀번호·키"에서 관리자의 비밀번호는 계정 구역에 있다.
  const ownPassword = view !== "audit" && (view !== "credentials" || !isAdmin);
  return (
    <div data-testid="forest-settings" className="grid min-w-0 gap-4">
      {/* 창에 돌아와도 열린 임시 비밀번호 창이 남도록 세션 경계 밖에 둔다. */}
      {view === "credentials" ? <AdminAccountsSection session={access} roles={ACCOUNT_ROLES} /> : null}
      <SettingsBoundary sessionKey={sessionKey} state={access.state}
        deniedMessage="관리자만 변경할 수 있습니다."
        errorFallback={<FailureNotice message={failureMessage(identity.query.error, "관리 권한")} onRetry={access.retry} />}>
        <SettingsWorkspace sections={{
          providers: view !== "audit" && <>
            <ProviderKeySections access={access} />
            {isAdmin && sessionKey && <ExternalKeys key={sessionKey} access={access} />}
          </>,
          credentials: ownPassword && (
            <div onSubmitCapture={access.guardPasswordSubmit}>
              <AdminPasswordSection sessionKey={sessionKey} title="내 비밀번호" />
            </div>
          ),
          audit: view !== "credentials" && sessionKey && (isAdmin ? <AuthEventsSection sessionKey={sessionKey} />
            : view === "audit" && <p role="status">로그인 기록은 관리자만 볼 수 있습니다.</p>),
        }} />
      </SettingsBoundary>
    </div>
  );
}
