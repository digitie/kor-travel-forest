"use client";

import { useState, useSyncExternalStore, type ReactNode } from "react";
import { TreesIcon } from "lucide-react";
import { Button } from "@kor-travel/ui/button";
import { RememberMe } from "@kor-travel/ui/login";
import { defaultRemember } from "@kor-travel/ui/login-client";
import { login, logout, refreshSession, serverSnapshot, snapshot, subscribe, type Session } from "@/lib/map-auth";

const prompts: Record<Exclude<Session, "active">, string> = {
  checking: "로그인 상태를 확인하고 있습니다.",
  guest: "지도에서 산길과 휴양림을 찾으려면 Google 계정으로 로그인하세요.",
  expired: "로그인이 만료됐습니다. 계속하려면 다시 로그인하세요.",
  starting: "Google 로그인 화면으로 이동합니다.",
  denied: "로그인을 완료하지 못했습니다. 이 탭에서 다시 시도하세요.",
  unavailable: "로그인 상태를 확인할 수 없습니다. 잠시 후 다시 시도하세요.",
  leaving: "로그아웃하고 있습니다.",
  "logout-failed": "로그아웃을 확인하지 못했습니다. 이 기기를 떠나기 전에 다시 시도하세요.",
};

/** Google 로그인 단추 규격의 표식. 흰 바탕 위에 원래 색으로만 쓴다. */
const GoogleMark = () => <svg viewBox="0 0 48 48" aria-hidden="true">
  <path fill="#EA4335" d="M24 9.5c3.54 0 6.71 1.22 9.21 3.6l6.85-6.85C35.9 2.38 30.47 0 24 0 14.62 0 6.51 5.38 2.56 13.22l7.98 6.19C12.43 13.72 17.74 9.5 24 9.5z" />
  <path fill="#4285F4" d="M46.98 24.55c0-1.57-.15-3.09-.38-4.55H24v9.02h12.94c-.58 2.96-2.26 5.48-4.78 7.18l7.73 6c4.51-4.18 7.09-10.36 7.09-17.65z" />
  <path fill="#FBBC05" d="M10.53 28.59c-.48-1.45-.76-2.99-.76-4.59s.27-3.14.76-4.59l-7.98-6.19C.92 16.46 0 20.12 0 24c0 3.88.92 7.54 2.56 10.78l7.97-6.19z" />
  <path fill="#34A853" d="M24 48c6.48 0 11.93-2.13 15.89-5.81l-7.73-6c-2.15 1.45-4.92 2.3-8.16 2.3-6.26 0-11.57-4.22-13.47-9.91l-7.98 6.19C6.51 42.62 14.62 48 24 48z" />
</svg>;

function SignIn({ starting }: { starting: boolean }) {
  const [remember, setRemember] = useState(() => defaultRemember("google"));
  return <>
    <Button type="button" className="forest-google" disabled={starting} onClick={() => login(remember)}><GoogleMark />Google로 로그인</Button>
    <RememberMe checked={remember} onChange={setRemember} disabled={starting} label="로그인 유지 (30일)" labelClassName="forest-remember" />
    <p className="forest-hint">공용 기기에서는 로그인 유지를 해제하고 사용 후 로그아웃하세요.</p>
  </>;
}

export function MapAccess({ children }: { children: ReactNode }) {
  const state = useSyncExternalStore(subscribe, snapshot, serverSnapshot);
  if (state === "active") return children;
  return <main className="forest-access">
    <section aria-labelledby="forest-title">
      <TreesIcon aria-hidden="true" />
      <h1 id="forest-title">숲·산 지도</h1>
      <p role="status">{prompts[state]}</p>
      {state === "unavailable" && <Button type="button" onClick={() => void refreshSession()}>다시 확인</Button>}
      {state === "logout-failed" && <Button type="button" onClick={() => void logout()}>로그아웃 다시 시도</Button>}
      {["guest", "expired", "denied", "starting"].includes(state) && <SignIn starting={state === "starting"} />}
    </section>
  </main>;
}
