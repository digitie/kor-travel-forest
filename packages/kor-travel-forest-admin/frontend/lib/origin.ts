import { isSameOriginRequest, parseOriginList, type SameOriginOptions } from "@kor-travel/ui/admin-request";

const configured = () => process.env.FOREST_UI_PUBLIC_ORIGINS ?? process.env.FOREST_UI_PUBLIC_ORIGIN ?? "";

/** 설정한 공개 출처만 허용한다. 설정이 비었으면 개발에서만 요청 자신의 출처를 허용한다(운영은 거절). */
export function originOptions(origins = configured()): SameOriginOptions {
  return {
    publicOrigins: parseOriginList(origins),
    matchRequestOrigin: !origins.trim() && process.env.NODE_ENV !== "production",
  };
}

/** 상태를 바꾸는 요청이 허용한 출처에서 왔는가. */
export function isAllowedOrigin(request: Request, origins = configured()) {
  return isSameOriginRequest(request, originOptions(origins));
}
