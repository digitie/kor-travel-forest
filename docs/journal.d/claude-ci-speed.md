## 2026-12-17 — CI backend 시험 4 shard 분할·경로 기반 생략·CI PostgreSQL 내구성 끄기

- `backend` pytest(약 46분, 3920개)를 `backend-tests (1/4)`~`(4/4)` matrix로 나눴다. 계획은
  `scripts/ci/backend_ci.py plan`이 `pytest --collect-only -q` 목록을 파일 단위로 묶어 저장 소요 시간
  (`scripts/ci/backend-test-durations.json`)으로 LPT 배정한다. 수집 요약 개수·INTERNALERROR를 확인한다.
- 기존 check 이름 `backend`는 집계 job으로 유지했다. shard 전부 성공, 실행 node id 합집합 = 전체 수집
  목록(누락·중복 없음), shard가 읽은 backend 밖 파일이 모두 경로 판정상 backend 영향인지 검사한다
  (`scripts/ci/pytest_ci_record.py` audit hook, 같은 프로세스의 읽기만).
- `changes` job이 PR merge commit의 변경 경로로 backend 영향을 판정한다. 문서(backend 시험이 읽는 4개 제외),
  공개 프런트엔드(Dockerfile·`.env*`·`src/app/api/` 제외), 관리 UI의 CSS·이미지·Markdown, 루트 Markdown,
  agent 문서만 바꾼 PR은 shard를 건너뛰고 `backend`가 성공한다. push(main)·workflow_dispatch는 항상 실행한다.
  main branch protection은 없고 ruleset `protect01`은 비활성(삭제·force push 규칙만)이라 required check 설정은
  바꾸지 않았다.
- CI PostgreSQL 서비스 컨테이너에 `ALTER SYSTEM`으로 `fsync`·`synchronous_commit`·`full_page_writes`를 끈다.
- `alembic check`·OpenAPI 검사·Common Python 정책 검사는 shard 1에서 한 번만 한다.
- CI workflow에 `concurrency`를 걸어 같은 PR의 이전 실행을 새 push 때 취소한다(main push·수동 실행은 취소하지 않음).
- 첫 분할 실행(시험 수 기준 계획): shard 6분·14.5분·14.5분·14.5분, 3925개 전부 1회 실행 확인. 그 실행의 파일별
  소요 합(2708초)으로 `scripts/ci/backend-test-durations.json`을 만들었다(계획상 shard당 677초로 균등).
- 측정: pytest 단계 합 setup 1878초·call 818초·teardown 12초 — 고정 비용은 fixture setup이다. 1303개가 `test_settings`
  (TRUNCATE), 450개가 `client`(기동 시 표본 seed + 기본 분석 캐시 갱신)를 쓴다. 로컬 기준 TRUNCATE 약 0.1초,
  `client` 기동 약 2.7초(seed 약 1.1초 + 분석 캐시 갱신 약 1.6초).
- 다음: `client` 기동의 표본 seed·분석 캐시 갱신 재사용은 현재 시각(10분 정렬·미정렬)에 의존하고, statement trigger가
  목록 밖 표(`reference_export_input_revisions`, `parking_analytics_dirty`)에 쓰므로 안전한 재사용 설계가 필요하다(별도 PR).
