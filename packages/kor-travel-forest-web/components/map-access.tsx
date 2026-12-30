"use client";

import { useState, useSyncExternalStore, type ReactNode } from "react";
import { TreesIcon } from "lucide-react";
import { Button } from "@kor-travel/ui/button";
import { GoogleLogin } from "@kor-travel/ui/login";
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

function SignIn({ starting }: { starting: boolean }) {
  const [remember, setRemember] = useState(() => defaultRemember("google"));
  return <GoogleLogin
    checked={remember}
    onChange={setRemember}
    onLogin={login}
    disabled={starting}
    label="로그인 유지 (30일)"
    labelClassName="forest-remember"
    hint={<p>공용 기기에서는 로그인 유지를 해제하고 사용 후 로그아웃하세요.</p>}
  />;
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
