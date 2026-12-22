## 2026-12-17 — common 2단계 이관: 문서 조각·사본 검사·웹 계층·Dagster·품질 게이트·관리 UI 부품(`claude/commonize-phase2`)

- 소유자 지시("공용화 안 된 것 모두 공용화")의 2단계. common 통합 브랜치 `claude/commonize-integration`
  (`8b0797fe7657`, 아직 릴리스 아님)에 임시로 고정했다. common 릴리스가 나오면 릴리스 커밋·tgz로 다시 고정하고 ready로 바꾼다.
- 문서 조각: `scripts/assemble_fragments.py`·`check_fragment_policy.py`·`test_doc_fragments.py`를 지우고 common
  `tools/fragments.py` + `docs/fragments.toml`(common 템플릿 `forest.toml`) + 재사용 workflow `fragments-check.yml`로 바꿨다.
  `print journal` 결과가 옛 도구와 바이트 동일함을 확인했다.
- common 모듈 사본: `kor-travel-common.vendored.json`과 재사용 workflow `vendored-copies-check.yml`로 `scripts/_common/` 두 파일의
  SHA-256을 대조한다(사본 원본은 main `51a7a81`). `.gitattributes`에 `-text`를 둬 Windows checkout에서도 바이트가 같다.
- 웹 계층(`kor-travel-common[web]`): `core/problems.py`의 `CodedHTTPException`은 공용 `ProblemException` 하위 class,
  `problem_body`·일시 DB 분류는 `web.problems`·`web.db_errors`(`contention=False`, `extra_types=(DatabaseConnectError,)`),
  `core/export_guard.py`는 `TransientDbMiddleware`·`deadline_route`·`mark_phase`, `core/read_timing.py`는
  `ServerTimingMiddleware`(`header=True`, 앱 계수 등록), 기동 warmup의 풀 채우기는 `web.warmup.prefill_pool`.
  동작 차이: SQLSTATE 없는 `OperationalError`(접속 거부·끊김)는 이제 export 503 `TRANSIENT_DB`(인증·없는 DB 문장은 500 유지),
  `__context__`의 SQLSTATE는 보지 않는다(시험 추가). 요청 로그 logger가 `kortravelcommon.web.timing`이 되고 앱 계수가 로그 줄
  `error=` 뒤·Server-Timing `loop_cpu` 뒤로 옮겼다(`request-timing-logs.md` 갱신). 풀 채우기는 쉬는 연결까지 pool_size개를 함께 쥔다.
- Dagster·품질: `dagster/compute_log_retention.py`는 `RetentionPolicy` + `run_cli` 위임(모듈 이름·CLI 유지),
  `services/field_completeness.py`는 `evaluate`·`FieldDegradation`·`Evaluation`을, `services/schema_drift.py`는 판정·기록을
  common에 위임했다(`serviceKey=<redacted>` 가림 유지). 이전 상태 형식 오류는 이제 `ValueError`다.
- 관리 UI(통합 tgz를 같은 이름 `vendor/kor-travel-*-1.4.0.tgz`로 덮어 vendor(공통 vendor 검사가 파일 이름을 고정한다), `common-artifacts.json` 갱신): `lib/session.ts`는
  `@kor-travel/ui/admin-session`(쿠키 형식이 바뀌어 첫 배포 때 한 번 다시 로그인),
  `lib/origin.ts`는 `admin-request`, `lib/format.ts`·`occurrence-key.ts`·`string-list.ts`는 `admin-format`·`admin-lists`
  재수출, maplibre worker 복사는 `@kor-travel/ui/copy-maplibre-worker.mjs`, VWorld 키 판정은 `vworld-key`.
- 남김: 로그인 실패 제한(`lib/rate-limit.ts` → `admin-login-limit`)과 `main.py` problem handler 교체는 열린 PR #417·#419가 같은
  login route·`main.py`를 고치고 있어 그 머지 뒤로 미뤘다. VWorld 키의 실행 시 주입(`VWorldKeyProvider`·Dockerfile build ARG 제거)은
  배포 설정을 바꾸므로 별도 PR. `proxy.ts`의 쿠키 존재 확인을 세션 검증으로 바꾸는 일은 격리 e2e 18개 spec이 가짜 쿠키로
  관리 화면을 여는 구조라 그 시험 고정(유효 쿠키 발급)과 함께 후속으로 미뤘다(페이지·API는 이미 서명을 검증한다). `reference_payload_fingerprint`는 ETag가 아니라 artifact 재사용 키라 범위 밖(common 문서).
- 의존: Python 고정 줄은 #418(common 고정 커밋 정렬)도 고친다. 이 PR은 main 기준이며 #418 머지 뒤 다시 맞춘다.
- 다음: common 릴리스 뒤 Python·npm 재고정, #417·#419 머지 뒤 로그인 제한·problem handler 이관.
- 2026-12-18 재고정: #418·#420 머지 뒤 main을 합쳤다. Python은 common `claude/secret-cipher-pii-uuid` `c4e728e679f7`(main `e0f905ce` =
  py 1.7.0 + 2단계 PR 전부 머지 + `kortravelcommon.secrets`·UUID 가림 수정, 아직 릴리스 아님)로, 관리·공개 프런트 둘 다 같은 커밋에서
  `npm pack`한 ui·tokens·toast `1.5.0` tgz로 바꿨다(공개 `frontend/`도 `@kor-travel/parking-ui` 의존 때문에 함께 1.5.0). common 1.7.0 운영
  모델 변경으로 `docs/openapi.json`을 다시 만들었다. 1.7.0 동작 저장소 열 이관(0070)과 설정 구역·역할은 #419가 가져온다 — #419 머지 뒤
  main을 합치고 provider 키 쓰기를 `SecretCipher`로 켠다.
