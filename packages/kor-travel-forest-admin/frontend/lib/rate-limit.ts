const WINDOW_MS = 10 * 60 * 1000;
const MAX_ATTEMPTS = 5;
const attempts = new Map<string, { count: number; resetAt: number }>();

// 실패 창이 만료되거나 다른 요청이 성공해도 진행 중인 검증은 계속 센다.
const verifying = new Map<string, number>();

export function loginRateLimited(key: string | null, now = Date.now()) {
  if (!key) return false;
  const current = attempts.get(key);
  const failures = current && current.resetAt > now ? current.count : 0;
  return failures + (verifying.get(key) ?? 0) >= MAX_ATTEMPTS;
}

/** 본문을 읽는 동안에도 한도가 바뀔 수 있어 검증 직전에 동기적으로 자리를 확보한다. */
export async function verifyLoginAttempt(key: string | null, verify: () => Promise<boolean>) {
  if (!key) return verify();
  if (loginRateLimited(key)) return null;
  verifying.set(key, (verifying.get(key) ?? 0) + 1);
  try {
    const valid = await verify();
    if (valid) clearFailedLogins(key);
    else recordFailedLogin(key);
    return valid;
  } finally {
    const remaining = (verifying.get(key) ?? 1) - 1;
    if (remaining) verifying.set(key, remaining);
    else verifying.delete(key);
  }
}

export function recordFailedLogin(key: string | null, now = Date.now()) {
  if (!key) return;
  const current = attempts.get(key);
  if (!current || current.resetAt <= now) attempts.set(key, { count: 1, resetAt: now + WINDOW_MS });
  else attempts.set(key, { ...current, count: current.count + 1 });
}

export function clearFailedLogins(key: string | null) { if (key) attempts.delete(key); }

export function loginClientKey(headers: Headers) {
  if (process.env.FOREST_UI_TRUST_PROXY?.trim().toLowerCase() === "true") {
    const forwarded = headers.get("x-forwarded-for")?.split(",").at(-1)?.trim();
    if (forwarded) return forwarded;
  }
  // TCP peer 주소가 없는 Next Route Handler에서는 신뢰할 수 없는 header를 IP로
  // 사용하지 않는다. 공용 키로 묶으면 공격자 5회 실패만으로 전체 관리자가 잠긴다.
  return null;
}

export function resetLoginRateLimitForTests() { attempts.clear(); verifying.clear(); }
