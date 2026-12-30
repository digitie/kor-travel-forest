"use client";

const ROOT = "/map-auth/forest/";
const PENDING = "forest.map-login";
const MAX_AGE = 15 * 60_000;
type Pending = { verifier: string; path: string; at: number };
export type Session = "checking" | "guest" | "active" | "starting" | "denied" | "unavailable" | "expired" | "leaving" | "logout-failed";

function base64url(bytes: Uint8Array): string {
  return btoa(String.fromCharCode(...bytes)).replaceAll("+", "-").replaceAll("/", "_").replace(/=+$/, "");
}

async function request(action: "session" | "start" | "exchange" | "logout", body?: object) {
  return fetch(ROOT + action, {
    mode: "same-origin", credentials: "same-origin", redirect: "error", cache: "no-store",
    referrerPolicy: "no-referrer", signal: AbortSignal.timeout(15_000),
    ...(body ? { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) } : {}),
  });
}

export async function startLogin(remember: boolean): Promise<string> {
  const verifier = base64url(crypto.getRandomValues(new Uint8Array(32)));
  const digest = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(verifier));
  const response = await request("start", { code_challenge: base64url(new Uint8Array(digest)), remember_me: remember });
  if (response.status !== 200) throw new Error("로그인 준비 실패");
  const { authorize_url: url } = await response.json();
  if (typeof url !== "string") throw new Error("로그인 주소 오류");
  const target = new URL(url);
  if (target.origin !== "https://accounts.google.com" || target.username || target.password || target.hash) {
    throw new Error("로그인 주소 오류");
  }
  const pending: Pending = { verifier, path: location.pathname + location.search, at: Date.now() };
  sessionStorage.setItem(PENDING, JSON.stringify(pending));
  return target.href;
}

function takePending(): Pending | null {
  const raw = sessionStorage.getItem(PENDING);
  sessionStorage.removeItem(PENDING);
  if (!raw) return null;
  const pending: Pending = JSON.parse(raw);
  if (typeof pending?.verifier !== "string" || !/^[\w-]{43}$/.test(pending.verifier) ||
      !Number.isFinite(pending.at) || pending.at > Date.now() || Date.now() - pending.at > MAX_AGE) return null;
  return pending;
}

/** 지도는 루트 한 페이지다. 저장된 주소를 다시 탐색하거나 외부 주소를 허용하지 않는다. */
function restoreAddress(path: string) {
  if (typeof path !== "string" || !/^\/(?:\?[^#]*)?$/.test(path)) return;
  const url = new URL(path, location.origin);
  if (url.origin === location.origin && url.pathname === "/") history.replaceState(history.state, "", url.pathname + url.search);
}

async function authenticated(response: Response) {
  if (response.status !== 200) return false;
  const data = await response.json();
  return data?.authenticated === true && typeof data.remember_me === "boolean";
}

let callback: URLSearchParams | undefined;
export function captureCallback() {
  const fragment = new URLSearchParams(location.hash.slice(1));
  if (!fragment.has("map_code") && !fragment.has("map_error")) return;
  history.replaceState(history.state, "", location.pathname + location.search);
  callback = fragment;
}

export async function checkSession(): Promise<Session> {
  captureCallback();
  const fragment = callback;
  callback = undefined;
  if (fragment) {
    const pending = takePending();
    if (!pending) return "denied";
    restoreAddress(pending.path);
    const code = fragment.get("map_code");
    if (fragment.size !== 1 || !code || !/^[\w-]{1,512}$/.test(code)) return "denied";
    if (!await authenticated(await request("exchange", { code, code_verifier: pending.verifier }))) return "denied";
  }
  // 브라우저가 쿠키를 거절했으면 지도 요청을 시작하지 않는다.
  const response = await request("session");
  if (response.status === 401) return "guest";
  return await authenticated(response) ? "active" : "unavailable";
}

let state: Session = "checking";
let revision = 0;
const listeners = new Set<() => void>();
function change(next: Session) {
  state = next;
  revision++;
  for (const listener of listeners) listener();
}
export function closeSession(reason: "expired" | "unavailable") {
  if (state === "active") change(reason);
}

export async function refreshSession() {
  change("checking");
  const ticket = revision;
  const next = await checkSession().catch(() => "unavailable" as const);
  if (revision === ticket) change(next);
}

export async function login(remember: boolean) {
  if (state !== "guest" && state !== "expired" && state !== "denied") return;
  change("starting");
  const ticket = revision;
  try {
    const url = await startLogin(remember);
    if (revision === ticket) location.assign(url);
  } catch {
    if (revision === ticket) change("denied");
  }
}

const CHANNEL = "forest-map-session";
export async function logout() {
  if (state !== "active" && state !== "logout-failed") return;
  change("leaving");
  try {
    const response = await request("logout", {});
    if (response.status !== 204 && response.status !== 401) throw new Error("로그아웃 실패");
  } catch {
    change("logout-failed");
    return;
  }
  change("guest");
  try {
    const channel = new BroadcastChannel(CHANNEL);
    channel.postMessage("logout");
    channel.close();
  } catch { /* 다른 탭은 다음 세션 확인 또는 401에서 지도를 닫는다. */ }
}

export const snapshot = () => state;
export const serverSnapshot = () => "checking" as const;
let initialized = false;
export function subscribe(listener: () => void) {
  listeners.add(listener);
  // 개발 모드 재구독에도 콜백 교환은 문서당 한 번만 한다.
  if (!initialized) {
    initialized = true;
    void refreshSession();
  }
  const hide = (event: PageTransitionEvent) => {
    if (event.persisted && state !== "leaving" && state !== "logout-failed") change("checking");
  };
  const show = (event: PageTransitionEvent) => {
    if (event.persisted && state === "checking") void refreshSession();
  };
  window.addEventListener("pagehide", hide);
  window.addEventListener("pageshow", show);
  let channel: BroadcastChannel | undefined;
  try {
    channel = new BroadcastChannel(CHANNEL);
    channel.onmessage = event => {
      if (event.data === "logout" && (state === "active" || state === "checking")) change("guest");
    };
  } catch { /* 채널을 지원하지 않는 브라우저에서도 서버의 세션 확인은 필수다. */ }
  return () => {
    listeners.delete(listener);
    channel?.close();
    window.removeEventListener("pagehide", hide);
    window.removeEventListener("pageshow", show);
  };
}
