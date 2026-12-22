// SPDX-License-Identifier: GPL-3.0-or-later
// SPDX-FileCopyrightText: 2026 Youn-sok Choi (digitie)
import { createMapStatusFallback } from "@kor-travel/ui/map-engine";

// 지도를 열 수 없을 때(키 없음·WebGL·스타일·시한)는 공용 `MapStatusOverlay`가 지도 자리를 덮는다(common ui 1.6.0, vworld-map-web
// 1.1.0 `errorFallback`). 원본 오류는 VWorld 키가 URL 경로에 있어 남기지 않고 code만 남긴다. 다시 시도할 수 없는 실패에는 목록 보기를 안내한다.
const logMapFailure = ({ code }: { code: string }) => console.warn("[ForestMap] 지도를 표시할 수 없습니다", code);

/** 상태줄 알림 문구(범위 요약 바깥 위 `.map-feedback`). 지도 판은 요약 패널에 가릴 수 있어 짧은 알림을 함께 둔다. */
export function mapUnavailableNotice(code: string, listAvailable: boolean) {
  return `${code === "missing-api-key" ? "지도 키 없음" : "지도 표시 불가"}${listAvailable ? " · 목록 보기" : ""}`;
}
const LIST_FALLBACK = "목록 보기에서 장소를 확인할 수 있습니다.";
const MAP_ERROR_FALLBACK = createMapStatusFallback({ onFailure: logMapFailure });
const LIST_COPY = {
  "missing-api-key": { hint: `관리자에게 문의해 주세요. ${LIST_FALLBACK}` },
  "webgl-unsupported": { hint: `하드웨어(그래픽) 가속을 켜거나 다른 브라우저로 접속해 주세요. ${LIST_FALLBACK}` },
};
const MAP_ERROR_FALLBACK_WITH_LIST = createMapStatusFallback({ onFailure: logMapFailure, copy: LIST_COPY });

/** `VWorldMapView errorFallback`. 목록 보기가 있는 화면은 다시 시도할 수 없는 실패(키 없음·WebGL)에 목록 보기를 안내한다. */
export function mapErrorFallback(listAvailable: boolean, onFailure?: (code: string) => void) {
  if (!onFailure) return listAvailable ? MAP_ERROR_FALLBACK_WITH_LIST : MAP_ERROR_FALLBACK;
  return createMapStatusFallback({
    onFailure: failure => { logMapFailure(failure); onFailure(failure.code); },
    copy: listAvailable ? LIST_COPY : undefined,
  });
}
