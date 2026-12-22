# 공용 운영 콘솔 채택 인계 가이드 (OPS-CONSOLE-ADOPT → Codex)

> 작성 2026-12-12, Claude. 소유자 결정으로 forest 채택 작업을 **Codex가 이어받는다**. 이 문서는 인계용이고, 계약 정본은
> kor-travel-common [`docs/architecture/ops-console.md`](https://github.com/digitie/kor-travel-common/blob/main/docs/architecture/ops-console.md)
> (§13.1 체크리스트 15항)와 ADR-022·023이다. forest 요약은 [forest-admin.md](architecture/forest-admin.md)의
> "공용 운영 콘솔 채택" 절, 작업 항목은 [tasks.md](tasks.md) OPS-CONSOLE-ADOPT.
>
> 아래 0063~0070은 transport의 migration 번호다. forest에서는 이 표를 모두 `0001_initial`이 만들고, common 생성기 출력이 달라졌을 때
> 할 일은 [스키마 버전](architecture/data-model.md#스키마-버전)을 따른다.

## 1. 현재 상태

| PR | 브랜치 | 상태 | 내용 |
|---|---|---|---|
| [#380](https://github.com/digitie/kor-travel-transport/pull/380) | `claude/ops-console-ledger` (`ba8613ff`) | **draft, 미병합** | PR① 데이터 평면 |
| [#381](https://github.com/digitie/kor-travel-transport/pull/381) (base #380) | `claude/ops-console-live` (`87a1cf80`) | **draft, 미완성 WIP·시험 안 돌림** | live·브리지 착수분 |

### 1.1 PR①(#380)에 있는 것

- Common py 핀 dev7 `088fa94` → **dev8 `060ee844`** + `ops` extra(`kor-travel-common[dagster,ops,reverse-address]`), `uv.lock` 갱신,
  CI Python 정책 ref `.common-python-policy` → `02d08af847a4994e7a9e76f5c66b8dc7ecc2e871`(dev8 발행 기록).
- migration **`0064_ops_console`**: `ops_console` 스키마(concierge·PinVi와 같은 이름)에 원장(`ops_event`·pending·txmark·watermark·
  seq `CACHE 1`·deferred trigger·`emit_event`)·`ops_live_ticket_claim`·`ops_bridge_state`·`ops_bridge_run`·`ops_action`·`ops_log`·
  `ops_request_log`·`ops_call_log`. common 생성기 출력을 **파일 안에 얼렸다**(`FROZEN_STATEMENTS`) — 시험이 핀한 생성기 출력과 대조하므로
  common을 dev9로 올렸을 때 DDL이 달라지면 **0064를 고치지 말고 새 revision**으로 옮긴다. advisory 네임스페이스 `0x4B545452`('KTTR').
  SQLite에서는 no-op. `ALEMBIC_HEAD = "0064_ops_console"`.
- `backend/app/core/ops_console.py`:
  - 요청 ID: common `RequestIdMiddleware`를 `build_middleware_stack` 감싸기로 `ServerErrorMiddleware` 바깥에(500에도 헤더).
    수신 `X-Request-ID`는 **`x-forest-admin-token`이 맞는 요청(관리 BFF)만** 믿는다.
  - 요청 로그 `ForestRequestLogMiddleware`(common 표본 + 응답 없이 끝남 499, 공개 요청의 4xx는 표본만).
    client HMAC 키는 DATABASE_URL 파생(새 비밀 없음).
  - system 로그 `ForestOpsLogHandler`(root·`uvicorn.error`, WARNING↑, 설정 비밀의 인코딩 형태·DB 비밀번호·SQL `[parameters]`
    자르기 전 가림, 초당 20줄/묶음 200 상한, `sqlalchemy.engine` 제외). root에 handler가 없으면 stderr handler를 명시(`lastResort` 대체).
  - **호출 로그**: provider 라이브러리가 httpx client를 각자 만들므로 **httpx 기본 transport(`AsyncHTTPTransport`·`HTTPTransport`)에
    프로세스 훅**(sink가 열린 동안만 기록). target은 host 표(`HOST_TARGETS`), `operation`은 경로(공용 가림). URL은 common 가림 +
    사용자 위치·검색어 query(`x`·`y`·`lat`·`lon`·`point`·`q`·`query`…) `[REDACTED:pii]`.
  - **`raw_api_responses`는 원천 응답 보관 그대로**. 호출 기록은 `run_id`(= `collection_runs.orchestrator_run_id`)·시각으로 참조
    (`raw_response_scope`·`raw_responses_for_call`, FK 없음). 화면 연결은 아직.
  - 보존 loop(API lifespan, 1시간): 원장 24시간(seq)·`ops_log` 14일·요청 7일·호출 30일·`ops_action` 400일(완료 행만).
- Dagster: `_run_with_session`이 `run_telemetry`로 op 구간 sink를 열고 `run_id`(lease)·`step_key`(`OpExecutionContext.get()`)를 단다.
- 설정: `OPS_TELEMETRY_ENABLED`(true)·`OPS_LOG_LEVEL`(INFO|WARNING|ERROR)·`OPS_REQUEST_LOG_SAMPLE_RATE`(0.1)·`OPS_PURGE_INTERVAL_SECONDS`(3600).
  `tests/conftest.py` 기본 설정은 꺼 둔다.
- 시험 `backend/tests/test_ops_console.py`(실제 PG 왕복 포함). **첫 커밋 `bafd0dac`은 로컬 PG에서 20건 통과**, 리뷰 반영 커밋
  `ba8613ff` 뒤 로컬 결과는 **21 통과·3 실패**(시험 쪽이 새 동작을 못 따라감): `test_scrub_removes_configured_secrets_and_sql_parameters`
  (`configured_secrets`가 이제 인코딩 형태도 돌려준다 — 기대 tuple 갱신), `test_http_hook_records_provider_calls_only_while_active`(URL 기대값 —
  위치 query 가림 뒤 모양 확인), `test_request_log_status_for_disconnect_and_error`(499가 "공개 4xx 표본" 규칙에 걸려 버려진다 — 499는 표본에서
  빼거나 시험에 `privileged`). 전체 backend suite 로컬 결과는 확인 전.

### 1.2 PR②(`claude/ops-console-live`)

중단 시점의 WIP(시험·import 확인도 안 함). 맞지 않으면 버리고 다시 해도 된다.

- 한 것: 설정(`KT_OPS_*` 다섯, `ops_bridge_enabled`(기본 끔)·`ops_dagster_graphql_url`·`ops_dagster_location`), `backend/app/core/ops_live.py`
  (`/v1/ops/capabilities`(`live_cursor`·`ledger_id`)·WS `/v1/ops/live`·`/v1/ops/live/events`, BFF 발급 ticket, 비밀 규칙, Origin 정규화,
  꺼지면 404, actor HMAC, `ledger_id` 감시로 연결 닫기, 실제 내는 topic만), `main.py`(`/v1/ops` 관리자 guard 접두·lifespan·router, `/mcp` mount 앞),
  migration `0065_ops_console_bridge`(브리지 산출 4표, 보존 확장), 수집 연결 `application_name=dagster-run:<id8>`, `kortravel/request_id` run tag 상관.
- 안 한 것: `backend/app/core/ops_bridge.py`(브리지 본체 — 켜면 경고만), gateway `location = /v1/ops/live`·probe·guard 시험, uvicorn WS 옵션
  (`backend/Dockerfile`와 운영에서 덮는 `docker-compose.shared.yml` backend `command` 둘 다), compose·`.env.prod.example` env, `docs/openapi.json` 재생성,
  시험 전부, 문서. `/v1/ops` guard 추가가 기존 admin-auth·OpenAPI 시험에 영향 줄 수 있다.

### 1.3 #380에서 아직 안 고친 리뷰 지적(적대 리뷰 2인, 2026-12-12)

| 우선 | 내용 | 제안 |
|---|---|---|
| P2 | 호출 훅이 **헤더 수신 시점**에 기록 — 본문 읽기 실패(ReadTimeout)도 200 성공·`duration_ms`에 다운로드 제외. KRIC `.stream()` 다운로드가 해당 | `response.stream`을 감싸 닫힐 때 한 번 기록(실제 시간·읽은 바이트·본문 단계 오류) + 시험 |
| P2 | 처리되지 않은 500의 uvicorn 예외 로그가 `RequestIdMiddleware` 밖에서 나와 `ops_log.request_id`가 빈다 | `Exception` handler 안에서 `logger.exception`(요청 context 안) |
| P3 | 요청 로그 미들웨어가 설치된 상태의 시험이 없다(SQLite 시험은 미설치), `run_telemetry`·`_ops_correlation` 시험 없음 | PG 시험에서 `create_app` + TestClient로 왕복 |
| P3 | 0064 적용 전 새 이미지의 Dagster worker(`RUN_DB_MIGRATIONS=false`)는 호출마다 INSERT 실패 traceback을 stderr로 | `_start_writers`에서 `to_regclass('ops_console.ops_call_log')` 확인, 없으면 끔 |
| P3 | 응답 시작 뒤 예외는 200으로 기록 | `failed`면 500 또는 error_code |
| P3 | `OPS_LOG_LEVEL=INFO`는 root WARNING이라 거의 무효 | 문서화 또는 대상 logger 수준 조정 |
| P3 | 첫 보존 삭제가 1시간 뒤 — 1시간 안에 재시작하면 영영 안 돈다 | 짧은 jitter 지연으로 첫 실행 |
| P3 | 되돌리기 `DROP SCHEMA … CASCADE`(lock 5s)는 기록 중이면 실패 | 배포 노트: API 정지 또는 `OPS_TELEMETRY_ENABLED=false` 뒤 |
| P3 | `python-krits-api`는 Playwright 전용(httpx 없음) — 문서의 httpx 라이브러리 목록에서 빼고 "기록 안 됨"으로 | 문서 정정 |
| P3 | telemetry engine pool(1+1)을 sink 셋 + 보존이 공유 | 규모 커지면 분리 |
| 공백 | DB 역할 하나(`kor_travel_forest_app` = 소유자 = runtime): 원장 권한 강제·`ops_action` 감사 불변이 **DB로 강제되지 않음**. grep 시험만 | 역할 분리는 Manager db-init 결정(geo·concierge와 같은 공백으로 기록) |

## 2. 핀과 환경

- **Common py**: 지금 dev8 `060ee844`. 곧 **py dev9 + ui ~0.2.11 묶음 릴리스**(calllog 예외 격리 훅, IP-host 가림 수정, LiveHub `ledger_id`
  변경 처리, `useOpsLive` 1012 재연결, `OpsPageMeta` 이름 변경, 공용 pipeline·logs/calls/timeline 화면 부품). `gh release list --repo
  digitie/kor-travel-common`으로 확인하고 **UI 작업 병합 전에 dev9·ui 릴리스로 재핀**한다(py 핀 + CI `.common-python-policy` ref를 그 릴리스
  기록 커밋으로 + 관리 UI `vendor/` tarball·`common-artifacts.json`·guard ref). 재핀 때 `test_frozen_migration_matches_pinned_common_generator`가
  깨지면 DDL 차이를 새 revision으로.
- **Manager env**(병합됨, 값은 `ktdctl ops-console env forest`로 렌더 — forest는 Manager compose가 아니라 n150의 자체 compose):
  `KT_OPS_APP`(=`forest`), `KT_OPS_LIVE_ALLOWED_ORIGINS`(관리 UI origin), `KT_OPS_PROMETHEUS_URL`, `KT_OPS_TELEGRAM_BOT_TOKEN`,
  `KT_OPS_TELEGRAM_CHAT_ID`, `KT_OPS_LIVE_TICKET_SECRET`(**전용 32바이트 이상 비밀**, ticket 발급 BFF와 검증 API 둘 다 — 관리자 토큰
  `FOREST_ADMIN_WRITE_TOKEN`에서 파생 금지, 같은 값이면 거부, `<…>` 자리표시자 거부).
- **runtime DB 역할** `kor_travel_forest_app`(공용 instance `kor_travel_forest` DATABASE 소유자).

## 3. 남은 일 — §13.1 체크리스트 대응

| # | 항목 | 상태 | forest에서 할 일 |
|---|---|---|---|
| 1 | py `ops` 핀·ui catalog | 부분(py dev8) | dev9·ui 릴리스로 재핀 |
| 2 | 원장·저장 표 migration | #380(0064) | 브리지 산출 표(`ops_run_summary`·`ops_failure_signature`·`ops_failure_occurrence`·`ops_alert_delivery`)는 새 revision(geo 0034 참고) |
| 3 | `{ops}`·인증·capabilities | 미완(PR② WIP) | `{ops}` = `/v1/ops`. REST는 관리 BFF 토큰(`x-forest-admin-token`) + actor 헤더(BFF 세션 사용자, `Principal.sub`는 HMAC). `/v1/ops`를 관리자 경로 guard에 넣되 **WS `/v1/ops/live`는 예외**(Origin + ticket) |
| 4 | ticket 발급 위치·비밀·Origin | 미완 | 세션이 BFF에 있으므로 **BFF가 발급**(`issue_tickets=False`, concierge #301·#303 그대로) |
| 5 | API origin WS 직결 | 미완 | 공개 gateway `deploy/forest-admin/api-gateway.conf.template`에 `location = /v1/ops/live`(GET, Upgrade·Connection, read/send timeout ≥ 75초)만 추가 — 다른 `/v1/ops/*`는 열지 않는다. `scripts/gateway-probe.py`·gateway 시험 갱신. HAProxy `forest-api.` backend `timeout tunnel` ≥ 60초(소유자). uvicorn `--ws-ping-interval 20 --ws-ping-timeout 20 --ws-max-size 16384`(geo #671) |
| 6 | 명명 operation 레지스트리, Next `/api/dagster/*` 삭제 | 미완 | Next `app/api/dagster/{graphql,console}` + `lib/dagster-scope.ts`·`lib/dagster-console-*`(weather와 중복)를 common `ops.dagster_bridge` 레지스트리·`{ops}/dagster/*`·`POST {ops}/actions`로. **지킬 안전 성질**: 이름 붙은 서버 상수 operation만, forest code location 한정(응답 위치 다르면 제외), 파생 제출 키(`launchIdempotentRun`)로 멱등 launch, 결과 5종 |
| 7 | `emit_event` 생산 지점·앱 topic | 부분(`log.tail`) | 수집 run 상태 변화를 앱 topic `x.forest.collection_run`으로(같은 transaction 한 지점 — concierge 0034 trigger 참고) |
| 8 | Dagster `application_name`·run tag·contextvar | 부분(contextvar) | 수집 엔진 `application_name=dagster-run:<id8>`(지금 `kor-travel-forest-collector`), 동작 launch에 `kortravel/action_id`·`kortravel/request_id` tag |
| 9 | 호출 로그 | #380(전역 훅) | §1.3 P2(본문 단계) 수정. Playwright 수집·주소 갱신 job(`_run_with_session` 밖)은 미기록 |
| 10 | RequestId·OpsLog·요청 로그 | #380 | 기존 앱 로컬 구현 삭제 대상은 없음(forest는 요청 ID가 없었다) |
| 11 | `ops_monitor`(Manager 외부 선행) | 미착수 | Manager registry `ops_console` 블록·`ops-monitor provision` 뒤 존재 확인만 |
| 12 | Telegram 경보 | 미완 | 브리지 `on_run_finished` → 서명·`ops_alert_delivery` → leader sweeper(첫 줄 `[forest] <job> · <서명>`, backoff 5분→1시간·5회, `attempts = 0 OR next_attempt_at <= now()`만 재선택) |
| 13 | 보존 | #380 | 브리지 산출 표 보존(요약·발생·전달 90일, 서명 마지막 발생 뒤 180일) 추가 |
| 14 | 공용 화면·확장 칸 | 미착수 | 아래 §4 |
| 15 | 라이브 e2e | 미착수 | 연결·재연결·since 재개·reset·polling 대체·tier 3 동작·`unknown` 복구(n150 Linux Playwright 우선) |

## 4. forest 고유

- **`raw_api_responses`**: 호출 로그 원천이 아니다. 원천 응답 본문 보관(파싱 재처리)으로 남고 `ops_call_log`가 참조만 한다(§1.1). 화면이
  `raw_api_responses`를 호출 로그처럼 읽던 곳은 `ops_call_log`로 옮기고, 호출 상세에서 "원천 응답" 링크(`raw_responses_for_call`).
- **"수집 상태" provider 행 → 공용 `DatasetFreshness`**(데이터셋 레지스트리·신선도 규칙은 앱 몫, `listSources` 넘김) **+ 앱 확장 칸**
  `/ops/x/<section>`: KRIC 적재 범위, 주소 갱신, 배편 범위, 유가 지연 경고(기존 `recovery` 유가 신선도 판정 재사용).
- **"API 점검"(`app/api-test`) → 공용 request explorer 프리셋**.
- stdout 감사 → `ops_action`(common `ActionStore`, `Idempotency-Key` = `action_id`, 결과 `accepted·unchanged·blocked·unknown·rejected`).
- 시각 표시는 KST, enum 렌더는 common `ops-status` 레지스트리만(시험으로 확인).

## 5. 참고 PR(패턴·리뷰 지적)

- geo [#669](https://github.com/digitie/kor-travel-geo/pull/669)~[#673](https://github.com/digitie/kor-travel-geo/pull/673)
  (원장 동결·복원 뒤 `ledger_id` 재발급, 텔레메트리, live, 브리지·서명·Telegram, REST·동작),
  concierge [#299](https://github.com/digitie/kor-travel-concierge/pull/299)~[#303](https://github.com/digitie/kor-travel-concierge/pull/303)
  (단일 DB 역할, BFF ticket, 전용 ticket 비밀 이름), Map #1649~#1651, PinVi #873~#875. PR 본문의 "적대 리뷰 반영" 절을 꼭 읽는다.
- **반복된 리뷰 지적**:
  1. URL·SQL bind 값 가림 — URL query 전체/주소·좌표, `[parameters: …]`, 인코딩된 키, 자르기 전 가림, 경로 안 token(`/bot…`).
  2. 요청 ID 신뢰 — 신뢰 peer(관리 BFF)만, BFF는 브라우저 값을 버리고 자기 ID 발급.
  3. 복원·hot-swap 뒤 `ledger_id` 변경 — 열린 연결을 `bye{4000, ledger_changed}`로 닫기(dev9 LiveHub에서 처리 여부 확인).
  4. uvicorn이 lifespan 전 WS를 1012로 닫음 → `useOpsLive` 1012 jitter 재연결(ui 릴리스).
  5. calllog 훅 예외 격리 — 기록 실패가 업무 호출을 바꾸지 않게(dev9).
  6. 전용 ticket 비밀(관리자 토큰과 분리, 32바이트·자리표시자 거부).
  7. 멱등 동작 — 남의 `action_id` 404, mismatch 409, 성공 typename만 `accepted`, `run.force_terminate`는 tier 3 확인 문구.
  8. Dagster 명명 operation 프록시의 안전 성질 유지(위 §3-6).
  9. 경보 backoff·infra 서명 억제, 브리지가 Dagster 불통·설정 오류로 API 기동을 막지 않기, leader 연결은 pooler 밖 NullPool.
  10. root logger handler가 `lastResort`를 꺼 docker logs 경고 유실.

## 6. 시험·CI 요령

- 로컬: WSL Docker의 일회용 컨테이너(`--rm`) — `postgres:18`과 `python:3.12` + `uv==0.11.21`, `UV_PROJECT_ENVIRONMENT=/venv`로
  `uv sync --extra dev --locked`. env `TEST_DATABASE_URL`·`DATABASE_URL`·`KOR_TRAVEL_FOREST_TEST_DATABASE=1`. `alembic upgrade head` →
  `alembic check` → `downgrade -1` → `upgrade head`, `pytest tests -q`, `python ../scripts/export_openapi.py --check`(OpenAPI 바뀌면 재생성).
  dev box 메모리가 적다 — 컨테이너 하나씩, 끝나면 정지. `ruff format` 금지.
- CI 폴링은 Windows `gh pr checks`(wsl.exe 루프 금지). 머지 전 origin/main 병합(merge commit).
- 관리 UI: `npm run type-check && npm test && npm run build`, OpenAPI 바뀌면 타입 재생성.

## 7. 배포 노트

- #380: backend 이미지 재빌드(API·code server·worker 공통) → 0064(`RUN_DB_MIGRATIONS=false`면 one-shot `alembic upgrade head` 먼저 —
  새 스키마·표만, 기존 표 잠금 없음, `lock_timeout 5s`, 0063 단독 배포 뒤). env 추가 없음. 확인: 응답 `X-Request-ID`,
  `ops_console.ops_request_log`·`ops_log` 증가, 수집 run 뒤 `SELECT target, count(*) FROM ops_console.ops_call_log GROUP BY 1`(`run_id` 채움),
  `ops_event_pending` = 0, docker logs에 WARNING 유지. 되돌리기: 직전 이미지(스키마 무해). 스키마 삭제는 API 정지(또는
  `OPS_TELEMETRY_ENABLED=false`) 뒤 `alembic downgrade 0063_parking_series_from_slots`.
- live PR: `KT_OPS_*` env(위 §2)를 backend·관리 UI 컨테이너에, gateway 재생성(bind mount 설정 — 전용 두 서비스 force-recreate),
  HAProxy tunnel timeout, 관리 UI 이미지와 함께(옛 `/api/dagster/*` 삭제 PR은 api·ui 동시 교체).

## 8. #391 관리 UI 전환

관리 홈과 수집 상태는 로그인 세션을 확인하는 Next `/api/ops/dagster/diagnostics`를 읽는다. 수집 실패 한 건을
펼치면 같은 BFF에서 실행 이벤트를 조회한다. 공용 Dagster의 다른 코드 위치는 API가 제외한다. 일반 Dagster 브라우저
API 두 경로는 404이며, `/admin/dagster` 북마크는 `/ops?view=dagster`로 이동한다. 주소 갱신은
`/ops/x/address-refresh`와 전용 `/api/address-refresh`를 사용한다.

| 실행 역할 | 필요한 설정 |
|---|---|
| Forest `migrate` (일회성), `backend`, `dagster-code-server` 및 해당 run worker | 동일 릴리스 backend 이미지, 앱 DB `DATABASE_URL` (`kor_travel_forest_app`), 단일 Alembic head `0067_ops_console_store_patch`. production의 `RUN_DB_MIGRATIONS=false`에 맞춰 승인된 one-shot `migrate`를 사용한다. 배포 및 승인 순서는 incident 0066 runbook을 따른다. |
| `backend` / code-server·worker | `OPS_TELEMETRY_ENABLED=true`로 API 운영 조회와 worker 관측을 연다. `backend`의 `OPS_DAGSTER_GRAPHQL_URL`은 공용 loopback GraphQL(기본 `http://127.0.0.1:11002/graphql`)로 잡는다. Forest location은 `kor-travel-forest`다. `OPS_BRIDGE_ENABLED=true`는 API의 실패 서명 및 브리지 이벤트 수집을 켠다. Telegram은 Bot·Chat 설정이 있을 때만 사용한다. |
| 관리 `forest-admin-web` | `FOREST_API_INTERNAL_URL`은 Forest API loopback(기본 `http://127.0.0.1:12402`). `FOREST_ADMIN_WRITE_TOKEN`은 backend와 일치시킨다. 관리 HTTPS origin(`FOREST_UI_PUBLIC_ORIGIN`), 관리 사용자·비밀번호, 32자 이상의 `FOREST_UI_SESSION_SECRET`을 둔다. `FOREST_DAGSTER_INTERNAL_URL`은 전용 주소 갱신 BFF에 여전히 필요하다. 외부 Dagster 링크는 빌드 인자 `NEXT_PUBLIC_FOREST_DAGSTER_URL`을 쓴다. |
| Live를 제공하는 `backend`, `forest-admin-web`, `forest-api-gateway` | `KT_OPS_APP=forest`는 API에 둔다. API와 BFF는 동일한 `KT_OPS_LIVE_ALLOWED_ORIGINS` 및 32바이트 이상 전용 `KT_OPS_LIVE_TICKET_SECRET`을 쓴다. 서명 비밀과 관리자 토큰은 서로 다른 값이다. BFF의 `FOREST_OPS_LIVE_URL`은 API origin의 `wss://…/v1/ops/live`다. 이 URL만 비우고 API의 live 설정을 유지하면 브라우저는 HTTP polling을 사용한다. 공개 gateway에는 이 정확한 WS 경로만 열고 HAProxy tunnel timeout을 확인한다. |
| 공용 Dagster plane | 기존 Manager 공용 webserver·daemon과 Forest `dagster-code-server`를 선택한다. 전용 webserver·daemon을 따로 띄우지 않는다. 같은 일정이 두 번 발화한다. |

승인된 릴리스에는 관리 UI와 backend를 같은 전환 창에 배치한다. API가 준비된 뒤 관리 홈의 최근/진행 중 실행,
수집 실패 펼치기, 주소 갱신 상태 조회, Ops 재접속·polling을 확인한다. 관리 API를 공개 gateway에서 읽을 수
없어야 한다. 되돌릴 때는 관리 웹과 backend의 호환 릴리스 쌍을 사용하고 incident runbook의 DB 호환·복원 절차를
따른다.

격리 수용 재현은 Ubuntu-26.04 WSL ext4의 관리 frontend에서 `npm run build` 뒤
`bash scripts/test-ops-cutover.sh`를 실행한다. 이 시험은 로컬 Docker PostgreSQL 18을 새로 만들고,
실제 FastAPI와 Next production 서버 및 loopback Dagster fixture를 사용한다. 로그인 전 401, 다른 코드 위치
차단, 실패 상세의 on-demand 조회, 가려진 진단, 옛 두 API의 404를 Chromium에서 확인한다.
