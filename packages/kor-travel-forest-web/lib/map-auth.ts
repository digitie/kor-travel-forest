"use client";

import { createMapAuthClient, createWebProof } from "@kor-travel/ui/login-client";

import { addressQuery, keepAddress, usedAddress } from "./address";

const auth = createMapAuthClient("forest");
const PENDING = "forest.map-login";
const MAX_AGE = 15 * 60_000;
type Pending = { verifier: string; path: string; at: number };
export type Session = "checking" | "guest" | "active" | "starting" | "denied" | "unavailable" | "expired" | "leaving" | "logout-failed";

export async function startLogin(remember: boolean): Promise<string> {
  const { verifier, challenge } = await createWebProof();
  const url = await auth.start(challenge, remember);
  const pending: Pending = { verifier, path: location.pathname + addressQuery(), at: Date.now() };
  sessionStorage.setItem(PENDING, JSON.stringify(pending));
  return url;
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
  usedAddress();
  if (url.origin === location.origin && url.pathname === "/") history.replaceState(history.state, "", url.pathname + url.search);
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
    if (fragment.size !== 1 || !code) return "denied";
    try {
      await auth.exchange(code, pending.verifier);
    } catch {
      return "denied";
    }
  }
  // 브라우저가 쿠키를 거절했으면 지도 요청을 시작하지 않는다.
  try {
    return await auth.session() ? "active" : "guest";
  } catch {
    return "unavailable";
  }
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
  if (state !== "active") return;
  keepAddress();
  change(reason);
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
    await auth.logout();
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
    if (!event.persisted || state === "leaving" || state === "logout-failed") return;
    if (state === "active") keepAddress();
    change("checking");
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
