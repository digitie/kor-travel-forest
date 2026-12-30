## 2026-12-30 — 의존성 정책 승격과 패키지 정렬

- 관리 화면과 공개 웹의 설치본 및 Python 잠금을 대조한다. Forest의 Python 잠금 위반은 공용 정책에 따라 실패로 처리한다.
- [Common #382](https://github.com/digitie/kor-travel-common/pull/382)의 Python 1.19.1 제작 커밋 `dc906a64f1c22832e2639c882a563a2e117faf6c`과 UI·tokens·toast 1.18.1 중 이 앱이 사용하는 패키지를 반영한다. 정책 기준은 [Common #383](https://github.com/digitie/kor-travel-common/pull/383)의 병합본 `7835473e45c9df50eedd7a1fabc6caa1a7c7735d`이다.
- Dagster 호스트가 지원하는 상태로 실행 필터를 구성한다. 일시정지를 지원하지 않는 버전에서는 해당 상태만 요청할 때 빈 결과를 돌려준다.
- CI는 PR에서 의존성 캐시를 읽고 main 푸시에서만 새 항목을 저장한다.
- scripts/dagster-release.sh에서 대상 위치와 코드 서버를 고정하고 공용 도구로 수집 상태를 확인·정지·복구한다.
- 로컬 분석에서도 Ruff와 mypy가 Python 3.14 기준을 사용하도록 설정했다.
