// 서버 전용. 로그인한 요청의 계정과 권한.
import type { SessionVerification } from "@kor-travel/ui/admin-session";
import { NextResponse } from "next/server";

import { adminAccounts, adminSession } from "./session";

type Denied = Exclude<SessionVerification["status"], "valid">;
export type AdminActor = { actor: string; roles: string };

const DENIED = {
  invalid: { status: 401, code: "SESSION_REQUIRED", detail: "로그인이 필요합니다." },
  password_change: { status: 403, code: "PASSWORD_CHANGE_REQUIRED", detail: "새 비밀번호를 먼저 정해 주세요." },
  unavailable: { status: 503, code: "ACCOUNTS_UNAVAILABLE", detail: "관리자 계정을 확인하지 못했습니다. 잠시 뒤 다시 시도하세요." },
} as const;
export type AdminDenial = (typeof DENIED)[keyof typeof DENIED];

const denial = (status: Denied): AdminDenial =>
  status === "invalid" || status === "password_change" ? DENIED[status] : DENIED.unavailable;

/**
 * 로그인한 계정의 이름과 권한(`x-forest-admin-roles` 값), 아니면 거절할 응답 내용. 권한은 요청마다 저장소에서 읽는다.
 * 계정을 멈췄으면 401, 임시 비밀번호를 바꾸지 않았으면 403, 저장소나 설정을 읽지 못하면 503이다.
 */
export async function requestAdmin(request: Request): Promise<AdminActor | AdminDenial> {
  const session = adminSession();
  if (!session.readCookie(request)) return DENIED.invalid;
  const verified = await session.verifyRequest(request);
  if (verified.status !== "valid") return denial(verified.status);
  try {
    const account = adminAccounts().current(verified.subject);
    return account ? { actor: account.username, roles: account.roles.join(",") } : DENIED.invalid;
  } catch {
    return DENIED.unavailable;
  }
}

/** 거절 내용을 `detail` 형식의 응답으로 만든다. */
export const deniedReply = ({ status, code, detail }: AdminDenial) =>
  NextResponse.json({ detail, code }, { status, headers: { "cache-control": "no-store, private" } });
