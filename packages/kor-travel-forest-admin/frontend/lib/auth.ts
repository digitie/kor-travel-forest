import { adminSession } from "./session";

/** 검증된 관리자 세션의 사용자 이름. 세션이 없거나 확인하지 못하면 null이다. */
export async function adminSessionUser(request: Request): Promise<string | null> {
  const result = await adminSession().verifyRequest(request);
  return result.status === "valid" ? result.subject : null;
}

export async function hasAdminSession(request: Request) {
  return (await adminSessionUser(request)) !== null;
}
