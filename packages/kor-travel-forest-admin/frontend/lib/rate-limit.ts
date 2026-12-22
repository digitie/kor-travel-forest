import { createLoginGuard, createMemoryLoginRateLimitStore, type LoginVerificationResult } from "@kor-travel/ui/admin-login-limit";
import { parseTrustedProxyHops, trustedClientIp } from "@kor-travel/ui/admin-request";

/** 클라이언트 주소를 믿을 수 있을 때: 주소마다 10분에 실패 5번. */
export const CLIENT_LIMIT = { limit: 5, windowSeconds: 10 * 60 };
/**
 * 주소를 믿을 수 없을 때: 모든 시도를 하나로 묶어 1분에 실패 20번. 남이 채운 한도로 관리자가 함께 막히므로 창을 짧게 둔다.
 * 12자 이상의 비밀번호에는 하루 28,800번도 의미 있는 추측이 되지 못한다.
 */
export const SHARED_LIMIT = { limit: 20, windowSeconds: 60 };

const guard = (key: string, limit: typeof CLIENT_LIMIT) =>
  createLoginGuard({ stores: [createMemoryLoginRateLimitStore({ key: `forest-admin:${key}`, now: () => Date.now(), ...limit })] });
let clientGuard = guard("client", CLIENT_LIMIT);
let sharedGuard = guard("shared", SHARED_LIMIT);

const select = (client: string | null) => client ? [clientGuard, `ip:${client}`] as const : [sharedGuard, "shared"] as const;

/** 앞단 프록시를 믿을 때만 클라이언트 주소를 돌려준다. 아니면 전달 헤더를 보지 않고 null이다. */
export function loginClientKey(headers: Headers) {
  return trustedClientIp({ headers }, { trustedProxyHops: parseTrustedProxyHops(process.env.FOREST_UI_TRUST_PROXY) });
}

/** 본문을 읽기 전에 한도를 먼저 본다. 막혔으면 다시 시도할 때까지의 초를 돌려준다. */
export async function loginRetryAfter(client: string | null) {
  const [selected, bucket] = select(client);
  const blocked = await selected.check(bucket);
  return blocked?.outcome === "limited" ? blocked.retryAfterSeconds : null;
}

/** 한도 확인, 검증, 실패 기록을 한 번에 한다. 같은 버킷의 동시 시도는 하나만 진행한다. */
export function attemptLogin(client: string | null, verify: () => Promise<LoginVerificationResult>) {
  const [selected, bucket] = select(client);
  return selected.attempt(bucket, verify);
}

export function resetLoginRateLimitForTests() {
  const root = globalThis as unknown as Record<symbol, Map<string, unknown> | undefined>;
  for (const key of ["client", "shared"]) root[Symbol.for(`kor-travel.admin-login-limit:forest-admin:${key}`)]?.clear();
  clientGuard = guard("client", CLIENT_LIMIT);
  sharedGuard = guard("shared", SHARED_LIMIT);
}
