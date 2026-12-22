import { parseVWorldBrowserKey } from "@kor-travel/ui/vworld-key";

/**
 * 빈 값·자리표시자·형식이 틀린 키는 라이브러리에 빈 문자열로 넘겨 `missing-api-key` 대체 화면을 쓰게 한다.
 * 판정은 `@kor-travel/ui/vworld-key`가 정본이고, 이 앱 예시 env의 `replace-with-…` 자리표시자만 더 거른다.
 */
export function vworldApiKey(value: string | undefined): string {
  const trimmed = value?.trim() ?? "";
  return trimmed.startsWith("replace-with-") ? "" : parseVWorldBrowserKey(trimmed).key;
}

/** 로그에 남기기 전에 메시지 안의 VWorld 키를 가린다(라이브러리 `redactVWorldUrl`은 URL 하나만 가린다). */
export function redactVWorldText(value: string | undefined): string | undefined {
  return value?.replace(/(\/req\/wmts\/1\.0\.0\/)([^/?#\s]+)(\/)/g, "$1***$3");
}
