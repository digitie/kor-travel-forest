# 시험 전략

실행 방법은 [시험 런북](runbooks/testing.md)에 있다. 이 문서는 무엇을 어디에서 확인하는지 정한다.

## 계층

| 계층 | 도구 | DB | 확인하는 것 |
|---|---|---|---|
| 백엔드 | pytest | SQLite(빠른 확인), PostgreSQL 18(CI와 최종 확인) | 고르기와 저장 규칙, API 계약, Dagster 정의, compose·gateway·배포 스크립트 계약 |
| 화면 단위 | Vitest | 없음 | 데이터 변환, 상태별 화면, 좁은 화면과 넓은 화면의 차이 |
| 화면 격리 e2e | Playwright | 없음(응답을 모의) | 로그인, 이동, 지도와 목록, 접근성 |
| 화면 배포 확인 | Playwright live | 배포한 백엔드 | 실제 로그인, 저장된 자료 표시 |
| gateway | `scripts/gateway-probe.py` | 없음 | 열린 경로와 닫힌 경로, 토큰과 주소 거절 |

## 꼭 지키는 시험

- **Map과 같은 값**: 원천 식별자, 이름, 원본 dict, 해시를 Map 변환 코드가 만든 값과 비교한다(`test_recreation_forests.py`, `test_mountain_sources.py`).
  이 값이 바뀌면 Map의 `feature_id`가 바뀐다.
- **뒤로 가기**: [뒤로 가기 표](design/back-navigation.md)가 기준이고 `packages/kor-travel-forest-web/e2e/back.spec.ts`가 확인한다. 새 화면이나 창, 지도를 옮기는 기능을 더하는 PR은 둘을 함께 고친다.
- **줄어든 집합 거절**: 일부만 받은 결과로 기존 항목을 내리지 않는다.
- **503 계약**: 낡았거나 없는 집합을 200으로 주지 않는다.
- **스키마**: 빈 DB에서 적용한 결과가 모델과 같다(`alembic check`).

## 외부 호출

- CI와 단위 시험은 원천을 부르지 않는다. 저장해 둔 응답을 쓴다.
- 실제 원천은 개발 PC에서 새 데이터셋을 만들거나 형식이 의심될 때만 부른다. 호출 수를 줄이고 키를 화면에 남기지 않는다.

## 격리

- PostgreSQL 시험은 시작할 때 표를 비운다(`backend/tests/conftest.py`). 표를 더하면 그 목록에도 넣는다. DB 하나에서 두 시험을 함께 돌리지 않는다.
- CI는 시험 파일을 네 묶음으로 나눈다(`scripts/ci/backend_ci.py`). 묶음의 합이 전체와 같은지 확인하는 작업이 따로 있다.

## 정하지 않은 것

커버리지 수치는 강제하지 않는다. 강제하려면 실제 값을 먼저 재고 할 일에 적는다.
