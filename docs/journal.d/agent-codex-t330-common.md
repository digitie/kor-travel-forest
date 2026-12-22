## 2026-12-15 — Common 종료 상태 확인

- [Common #195](https://github.com/digitie/kor-travel-common/pull/195) UI 제작본 `fbd3a3fad165`과 정책 `ff120b4dbf94`에 고정했다. Python은 `c0001652f24c`를 유지한다.
- 서버에서 정상 종료를 시작한 WebSocket의 중복 close 호출을 생략한다. 공용 UI 시험 667건이 통과했고 공식 산출물과 로컬 제작본이 일치했다.

## 2026-12-14 — 운영 공통 코드 전환

- [Common T-330](https://github.com/digitie/kor-travel-common/pull/179)의 소비자 전환 범위를 점검한다. 권한·도메인 계약·색상은 유지한다.
- [Common #193](https://github.com/digitie/kor-travel-common/pull/193)과 [#194](https://github.com/digitie/kor-travel-common/pull/194)를 반영한 1.0.0 후보로 백엔드 Python과 두 웹의 공통 패키지를 맞췄다. 제작 커밋은 `c0001652f24c`([실행 49301033805](https://github.com/digitie/kor-travel-common/actions/runs/49301033805)), 카탈로그와 CI 정책은 `2a2fbb8cab5a`다. 직전 후보의 출처와 검증 기록은 이전 판에 보존했다.
- 관리자 로그·실패 알림에서 서버가 지원을 알린 WebSocket만 종료 요청을 보낸다. 공개 주차 웹과 HTTP 폴링은 적용 대상에서 제외된다.
- 로컬에서 Python 선언과 잠금, 두 워크플로의 정책 참조, 두 웹의 UI·토큰·토스트 패키지명과 버전, 설치 경로와 SHA-512 무결성을 대조했다. 원격 산출물 조회, 설치, 빌드, 실행 시험과 배포는 진행하지 않았다.
- 다음: CI와 정책 검사를 확인하고 관리자 실시간 보기를 닫을 때 해당 연결만 정상 종료되는지 검증한다. 최종 패키지 승인 전에는 배포하지 않는다.
