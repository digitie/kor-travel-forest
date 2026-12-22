## 2026-12-12 — memswap = mem + 1m(systemd cgroup driver의 swap 무제한 회피, `claude/memswap-plus-1m`)

- 원인(Manager PR #690 `docs/memswap-systemd.md`): Docker 29 + runc systemd cgroup driver는 `memswap_limit == mem_limit`을 "swap 미지정"으로
  다룬다. 생성 때 cgroup swap은 0이지만 systemd unit의 `MemorySwapMax`는 infinity로 남아, systemd가 unit 속성을 다시 적용하면 swap이 무제한이 된다.
  `mem + 1m`이면 runc가 `MemorySwapMax=1M`을 unit에 명시한다. 운영 컨테이너는 이미 `docker update`로 바뀌었다 — 저장소가 같지 않으면 다음
  재생성이 되돌린다.
- 변경(메모리 줄만): `docker-compose.shared.yml` backend 513m·code-server 2561m·frontend 385m, `docker-compose.forest-admin.yml` gateway 65m·
  admin web 513m, `docker-compose.fuel.yml` gateway 65m·fuel-web 513m(`mem_limit`은 그대로). `test_runtime_memory_contract.py`가
  `memswap == mem + 1m`을 단언하고 fuel 두 역할도 검사한다(fuel은 4032MiB 예산 합계 밖). 옛 `==` 형태·`+2m`·`1g`·`-1`·누락을 거절한다. ADR-014 결정 11 문장 정정.
- odroid 읽기 전용 확인(2026-12-12): backend·code-server·frontend·fuel 두 역할은 swap = mem + 1MiB(예: backend Memory 536870912 / MemorySwap 537919488).
  **`forest-admin-web`(12-12 02:42 UTC 생성)·`forest-api-gateway`(12-02 생성)는 Memory=0/MemorySwap=0 — 한도 없음.**
  두 컨테이너도 Manager stdin 렌더(`config_files=-`, 작업 폴더 `/home/digitie/apps/kor-travel-forest`)로 만들어졌고, Manager 등록상 admin 그룹
  렌더 원천은 그 폴더의 `docker-compose.forest-admin.yml`이다. 호스트 파일(2026-11-08 09:48 UTC 수정, blob `eca7cb35`)은 저장소 어느 커밋에도
  없다 — `a3fbb4e9`(11-08 유가 MCP) 판에서 **메모리 주석·`mem_limit`·`memswap_limit` 두 블록만 지운** 사본이다(diff는 그 6줄뿐). 그날 MCP 반영은
  "gateway 역할만 교체, 나머지 보존"이었고 당시 한도는 후보(미적용)였으므로, 무제한이던 운영 상태를 그대로 두려고 지운 것으로 보인다(추정 — 지운
  기록은 찾지 못함). 11-30 DEPLOY-COMPOSE-DRIFT는 core 두 파일(`docker-compose.yml`·`shared.yml`)만 대조해 admin 파일은 빠졌다.
  호스트 `docker-compose.shared.yml`도 아직 `==`(512m/2560m/384m) 판이다. 후속은 tasks MEMSWAP-HOST-SYNC.
- 리뷰 반영: `scripts/gateway-probe.py` fuel gateway를 `--memory 64m --memory-swap 65m`(운영 compose와 같은 `+1m`)으로 띄운다. 계약 시험이
  역할 목록 밖까지 모든 compose 파일(`docker-compose*.yml`·`*.override.yml`)에서 메모리 줄이 있는 서비스를 훑어 `memswap == mem + 1m`을 단언한다.
- 검증: 계약 시험 15 PASS(`--noconftest`). 임시로 다른 compose 서비스에 `100m`/`100m`을 넣으면 sweep 시험이 실패함을 확인했다.

## 2026-12-12 — 공용 운영 콘솔 PR③ REST와 동작(OPS-CONSOLE-ADOPT)

- 관리 BFF 인증 아래 `/v1/ops` 개요, Dagster 카탈로그·실행·로그·스케줄·센서, 실패/신선도, 호출/요청 타임라인을 추가했다.
  공유 Dagster에는 서버가 고른 명명 operation만 보낸다. 두 저장소 식별자와 요청한 run ID를 검증한다.
- `ActionStore`를 사용해 멱등 실행과 다섯 가지 결과를 제공한다. 다른 주체의 action ID는 숨기고, 동일 키의 다른 본문은 409다.
  작업 실행은 파생 제출 키와 최초 상관 태그로 복구한다. 확인되지 않은 취소나 스케줄 변경은 관측만 하고 자동으로 다시 보내지 않는다.
- 공개 API gateway는 기존대로 WebSocket 경로만 연다. Next Dagster 프록시는 관리 UI가 REST를 소비한 뒤 제거한다.
  서비스 간 타임라인 조회·런타임 자원 표본은 아직 제공하지 않는다. 수집 run 원장 trigger는 #383 뒤 revision 순서에 맞춰 추가한다.
- 코드 병합 순서는 #379 → #380 → #381 → #383이다. PR③은 정확한 #381 head 위의 별도 Draft이며 이번 변경에 migration은 없다.
  UI 병합은 Common dev9와 UI 0.2.11 발행 후에 진행한다.

## 2026-12-12 — 공용 운영 콘솔 PR② 실시간 채널과 Dagster 브리지(OPS-CONSOLE-ADOPT, #381)

- `/v1/ops/capabilities`와 polling은 관리 BFF 토큰으로 보호한다. 공개 gateway는 정확히 `GET /v1/ops/live`의
  WebSocket 업그레이드만 전달한다. Origin 허용 목록과 관리 BFF가 내는 30초 1회용 ticket이 필요하다.
  BFF 발급기 전에는 비밀과 origin을 비워 둔다. 운영 활성화 전에 HAProxy tunnel timeout 60초 이상을 확인한다.
- Common dev8에서 hello의 `ledger_id`를 연결마다 기억한다. 원장이 바뀌면 해당 연결만 4000 `ledger_changed`로 닫는다.
  capabilities의 cursor와 ledger ID는 같은 DB snapshot에서 읽는다. 관리자 DB 복원 뒤에는 원장 식별자를 새로 발급하고
  `pg_restore --no-acl`에서 빠진 PUBLIC 권한 제한을 복구한다. 외부 복원 경로에서는 트래픽 재개 전에 같은 처리가 필요하다.
- `0065_ops_console_bridge` 표를 사용한다. 별도 NullPool 연결로 leader를 선출하고 Forest 코드 위치의 명명된 GraphQL
  operation만 쓴다. run 요약, 실패 서명, Telegram 재시도 상태를 기록한다. 예외 원문은 실패 서명 표에 남기지 않는다.
  기존 실패 경보와 조정할 때까지 `OPS_BRIDGE_ENABLED`는 기본 false다.
- `0064_ops_console`과 `0065_ops_console_bridge`는 이 스택에서 유지한다. #383 돌발 이관은 두 PR과 merge 순서를 조정해
  단일 Alembic head를 만든 뒤 합친다. BFF 발급과 UI의 배포 조건은 Common py dev9·UI 0.2.11 발행이다.

## 2026-12-12 — 공용 운영 콘솔 채택 PR① 데이터 평면(OPS-CONSOLE-ADOPT, `claude/ops-console-ledger`)

kor-travel-common 운영 콘솔(설계 `docs/architecture/ops-console.md` §5.7·§9·§10·§11·§13.1 1·2·9·10·13, ADR-022·023) forest 채택 첫 PR.
선례는 geo #669·#670, concierge #299.

- **Common 핀** dev7(`088fa94`) → py 0.1.0.dev8(`060ee844`, Common #116) + `ops` extra. Python 정책 ref → `02d08af8`(dev8 발행 기록).
- **migration `0064_ops_console`**: `ops_console` 스키마에 원장(`ops_event`·pending·txmark·watermark·seq `CACHE 1`·`emit_event`)·ticket claim·
  브리지 상태·`ops_action`·`ops_log`·`ops_request_log`·`ops_call_log`. common 생성기 출력을 **파일 안에 얼렸다**(핀이 올라가도 적용된
  revision의 뜻이 안 바뀐다 — geo 리뷰 교훈). 시험이 핀한 생성기 출력과 대조한다(다르면 새 revision). advisory 키 `(0x4B545452 'KTTR', 1|2)`.
- **DB 역할 하나(알려진 공백)**: `kor_travel_forest_app` = 소유자 = runtime이라 §5.7 "runtime은 `emit_event` EXECUTE만"은 권한으로
  강제되지 않는다. 원장 직접 쓰기·`SET CONSTRAINTS ALL` 금지는 grep 시험(`test_ops_console.py`)으로 지킨다. 역할 분리는 Manager db-init 결정.
- **`app/core/ops_console.py`**: 요청 ID(common `RequestIdMiddleware`, `ServerErrorMiddleware` 바깥 — 500에도 헤더; 수신 값은 관리자 토큰이 맞는
  요청만 믿음), 요청 로그(common 규칙 + 응답 없이 끝난 요청 499), system 로그(`OpsLogHandler` root·`uvicorn.error`, WARNING 이상, 원천 키·SQL bind 값
  backstop 가림, root에 handler가 없으면 stderr handler를 명시해 docker logs 유지), 호출 로그, 보존 loop(1시간, 원장 24시간·로그 14일·요청 7일·
  호출 30일·동작 400일 완료 행만, 표마다 격리). 기록은 업무 pool이 아닌 전용 작은 engine(1+1, 문장 30초·잠금 2초).
- **호출 로그 배선**: httpx를 쓰는 provider 라이브러리가 httpx client를 각자 만들고 주입 방식이 달라(ADR-004) 프로세스의 httpx 기본 transport
  (`AsyncHTTPTransport`·`HTTPTransport`) 한 곳에 훅을 걸었다. 기록 sink가 열린 동안(API lifespan, Dagster op의 `_run_with_session` 구간)만
  기록하고 그 밖(daemon·sensor·CLI)은 원래 함수 그대로다. target은 host(`data.go.kr`·`kric`·`krex`·`opinet`·`krairport`…), `operation`은 경로.
  Dagster op는 `run_id`·`step_key`(`OpExecutionContext.get()`)를 단다. 브라우저 수집(OpiNet 브라우저·VADAHub·ITS 공개 지도, Playwright)과
  주소 갱신 job(`app/dagster/address_refresh.py`, `_run_with_session` 밖)은 기록되지 않는다(후속).
  본문을 읽고 닫을 때 실제 수신 바이트와 경과 시간을 한 번 기록한다. KRIC 파일 본문에서 타임아웃이 나면 이미 받은 바이트와
  예외 형식을 기록하고 성공 상태는 남기지 않는다.
- 처리되지 않은 500은 요청 context 안에서 예외 형식만 운영 로그에 남긴다. 500 응답과 요청 로그, 운영 로그의 요청 ID가 일치한다.
  응답 없는 종료(499)와 응답을 시작한 뒤 난 예외(500)는 공개 요청 표본률과 무관하게 기록한다.
- `OPS_LOG_LEVEL=INFO`는 logger가 이미 만든 INFO 레코드에 적용된다. root logger 수준이 WARNING이면 별도 logger 설정이 필요하다.
- **`raw_api_responses`**: 원천 응답 본문 보관으로 그대로 둔다. 호출 기록은 `run_id`(= `collection_runs.orchestrator_run_id`)와 시각으로 그 run의
  영수증을 참조한다(`raw_response_scope`·`raw_responses_for_call`, FK 없음 — 호출 로그는 손실 허용·30일).
- 새 설정: `OPS_TELEMETRY_ENABLED`(false, 검증 후 명시적으로 켬)·`OPS_LOG_LEVEL`(WARNING)·`OPS_REQUEST_LOG_SAMPLE_RATE`(0.1)·
  `OPS_PURGE_INTERVAL_SECONDS`(3600). 시험 기본 설정은 꺼 둔다(`conftest.py`).

## 2026-12-12 — Common 핀 py 0.1.0.dev8·UI 0.2.10·Tokens 0.1.11(`claude/common-ui-0.2.10-dev8`)

- Common이 py 0.1.0.dev8(`060ee844b6e57db68b17a32344201e41b9316315`, PR116 병합)과 같은 소스 main pack으로 ui 0.2.10·tokens 0.1.11·toast 0.1.10 catalog를 동결했다(Common #119, 기록 병합 커밋 `02d08af847a4994e7a9e76f5c66b8dc7ecc2e871`). healthcheck 작업 동안 0.2.10이 미발행이라 guard ref를 dev6 기록 `e6f3d50f`에 두었던 것을 정리한다.
- `ci.yml`·`common-frontend-policy.yml`의 frontend-consumer-guard 호출·`common-ref`, fuel MCP UI의 `.common-ui-policy`, backend의 `.common-python-policy` checkout을 모두 `02d08af`로 옮겼다(Python 정책 checkout은 dev7 핀이 등록된 `d564519c`였다 — dev8 핀은 `02d08af`의 versions.json에 등록돼 있다).
- 공개·관리 frontend: vendored `@kor-travel/ui` 0.2.9 → 0.2.10, `@kor-travel/tokens` 0.1.10 → 0.1.11. tarball은 Common main artifact 16603492602(ZIP sha256 `852da6a7…`)에서 받아 SHA256SUMS·SRI를 Common 기록과 대조했다. lock은 version·resolved·integrity와 tokens peer(관리 frontend는 `@kor-travel/parking-ui` 의존 버전도)만 바꿨다 — 0.2.10의 dependencies는 0.2.9와 같고 peer tokens만 0.1.11이다. toast는 쓰지 않아 vendoring하지 않고 `common-artifacts.json`은 Common catalog를 그대로 옮겼다. `frontend/src/package.json`(parking-ui) 버전도 맞췄다.
- backend 핀 `088fa94`(dev7) → `060ee844`(dev8), `uv lock`은 kor-travel-common 한 줄만 바뀌었다. dev8은 운영 콘솔 P0b(공개 API 추가만)라 forest 런타임 동작은 그대로다.

## 2026-12-12 — 공용 운영 콘솔 채택 Codex 인계(OPS-CONSOLE-ADOPT)

소유자 결정으로 forest 운영 콘솔 채택을 Claude에서 Codex로 넘겼다. 인계 가이드 [ops-console-adoption-guide.md](ops-console-adoption-guide.md):
draft #380(데이터 평면, 리뷰 반영 뒤 시험 3건 실패 남음)·#381(live·브리지 WIP), §13.1 대응 남은 일, 핀·env, 반복 리뷰 지적, 배포 노트.

## 2026-12-12 — Common 핀 py 0.1.0.dev7로 재핀(H1 B)

- kor-travel-common 핀 `cda3c1a`(dev6) → `088fa9450471b5317580f0c23139633115a1728e`(py-v0.1.0.dev7, Common PR115 병합 — PR114 포함). dev7의 `heartbeat check`는 파일 BOOTTIME이 PID 1 시작보다 앞서거나(앞 컨테이너 실행 — `/tmp`가 재시작을 넘어 남고 `init: true` 아래 writer PID가 매번 같다) 지금보다 앞서면(앞 부팅) escalation하지 않는다(H1 적대 리뷰 P1 재시작 고리). policy ref는 dev7 릴리스 기록 병합 커밋. `backend/uv.lock` 재생성.

## 2026-12-13 — 돌발 응답 잘림 조사와 구현 대조(#385)

- [변경 전 조사](incident-response-truncation-handoff.md)에서 급감 79건을 관측했다. main `8d2e096`에서 수집기와 export의 동작을 대조했다.
  #383은 사건 식별자를 바꿨고 #387은 짧은 재조회 결과를 보류한다. 수집기와 export의 추가 변경은 없었다.
- PostgreSQL 18에서 350건 이후 97건 반복 시 기존 집합 유지, 재조회 330건 반영, 정기 실행 세 번 확인 뒤 120건 승인과
  30분 신선도 제한을 확인했다. 보류도 `status_code = 200`이므로 조사 SQL에서 승인과 보류를 분리하고 표본 데이터로 검산했다.

## 2026-12-12 — 순번 기반 돌발 이력을 사건과 상태로 분리(PR #383)

인계 측정(운영 읽기 전용, 로컬 PostgreSQL 18 tmpfs 재생). 운영 상태 이력 711,831행·총 1,331 MB·옛 identity 392개.
2026-12-11 UTC 응답 120개 재생에서 상태 행 INSERT 10,992 → 1,135, 넓은 행 UPDATE 11,869 → 292,
WAL 45.9 → 9.85 MB, 저장 p95 90 → 113~138 ms였다. 인덱스 없는 대안은 WAL 5.06 MB였으나 지도 캐시
경계가 0.3 → 13.5 ms로 느려졌다. 운영 크기 모사 92만 행(1.44 GB)에서 0064는 52초, 결과는 상태 행
86,284개와 사건 행 69,300개였다. 하루 분량 재생과 이관의 이력·사건 결과 차이는 없었다. 동일 규모 읽기 p50은
지도 24시간 count 43.8 → 3.38 ms, 30일 통계 71.1 → 27.3 ms, 이력 200행 0.52 → 4.12 ms였다.
측정 조건과 수치는 [PR #383](https://github.com/digitie/kor-travel-transport/pull/383)에 있다.

Map `d3ca67f58a388fb4c3f359826803a43a109de3c4`에서 활성 export golden 응답의 `series:232`를
`acc:2026.10.02 09:11:24|0352|남이방향|03`로 바꿔 파싱·신선도 검사·상태 변환과 Feature 자연키를 비교했다.
관련 Map 시험 81개가 통과했다. ID 변경 호환성의 범위와 실제 코드 경로는
[Map export 인계](map-service-exports-handoff.md#돌발-사건-식별자와-시각)에 기록했다.

## 2026-12-12 — Dagster code server healthcheck을 heartbeat 파일로(H1 2단계, `claude/h1-code-server-heartbeat`)

**원인**: code server healthcheck(odroid 90초)이 점검마다 `python -I -c <약 4.5KB inline probe>`를 띄워 grpc를 import했다(로컬 x86
`import grpc`만 81.5 ms CPU, n150 Map 같은 probe 1회 0.49초). 부하 때 이 probe 자체가 timeout이 된다.

**변경**: Common `kortravelcommon.heartbeat` 래퍼(py 0.1.0.dev6 후보, Common #111)가 **같은 프로세스에서** `dagster code-server start`를
실행한다(`python -m kortravelcommon.heartbeat run --file /tmp/kt-heartbeat --probe kortravelcommon.dagster_heartbeat:code_server_probe
-- dagster code-server start ...`). 래퍼 스레드가 30초마다 옛 probe와 같은 판정(proxy `Check` → 자식 `ListRepositories`, load error 90초·
닿지 못함 90초·시간 초과 5분/30분, run worker 대기·2시간 천장, PID 1 SIGTERM, 첫 healthy 뒤 고아 run 정리)을 하고 성공할 때만 파일을
갱신한다. healthcheck은 처음 `find ... -exec false {} +`였고 아래 바깥 escalation 단락의 `-exec python -I -m kortravelcommon.heartbeat check ...`로 바꿨다. 상태는 `/tmp` 파일이 아니라
프로세스 메모리다. `x-dagster-code-server-probe` anchor(base·override)를 지웠고 `verify-forest-override.py`는 래퍼·find argv를 대조한다.
주기·timeout·retries·start_period는 그대로. Common 핀은 py-v0.1.0.dev6(`cda3c1a`, #111 병합 커밋) — **병합 전에 #111 병합 커밋으로 다시 핀한다.**

**바깥 escalation**(적대 리뷰 P1): GIL을 쥔 채 정지하면 래퍼 스레드도 멈춰 PID 1을 끝내지 못한다. healthcheck은 파일이 2분 넘게 낡았을 때만
`python -I -m kortravelcommon.heartbeat check ...`(별도 프로세스)를 띄우고, 10분(첫 healthy 전 30분, run worker가 있으면 2시간) 넘게 낡았으면
writer를 SIGKILL해 init이 끝나고 restart가 다시 띄운다. 신선할 때는 find만 돈다.

**정지 판정**: 래퍼 스레드는 serving 경로(자기 gRPC 포트)를 4초 예산으로 한 바퀴 돌아야 갱신한다 — 프로세스가 멈추거나(SIGSTOP 실측)
gRPC worker가 막히면 파일이 낡는다. 프로세스가 죽으면 쓸 주체가 없다.

## 2026-12-12 — HTTP healthcheck을 curl exec로(H1 1단계, `claude/h1-http-probes`)

**참고**(H1 리뷰): 1 MiB 상한은 curl ≥ 8.4이거나 응답에 Content-Length가 있을 때만 걸린다 — Debian bookworm curl 7.88은 chunked 본문에 --max-filesize를 적용하지 않아 그때 상한은 --max-time뿐이다.

**원인**(odroid 읽기 전용, `docker inspect` Healthcheck 23개): 점검마다 인터프리터를 새로 띄운다 — Python 분당 약 7.5회(forest
backend 30초 `kortravelcommon.http_health`, code server 90초 inline probe, geo api·weather api·code server·공용 daemon·webserver), Node 분당
약 6.7회(forest frontend 30초, admin-web·fuel-web 45초, geo ui 30초). 4코어 ARM이 포화일 때 이 probe가 timeout으로 끝나 건강한
서비스를 unhealthy로 표시한다. 로컬 x86 실측(30회 평균, `getrusage` 자식 CPU): `python -I -m kortravelcommon.http_health` 25.8 ms,
`node -e`(옛 UI probe) 29.5 ms, `python -I -c "import grpc"`만 81.5 ms, `curl` 5.9 ms, `find -mmin` 1.3 ms.

**변경**: forest의 HTTP 전용 점검 전부를 같은 curl argv로 바꿨다(exec 형식, 셸 없음) — backend(`docker-compose.yml`·`.shared.yml`·
`.live.yml`), frontend, forest-admin-web, fuel-web, 두 nginx gateway(옛 `CMD-SHELL wget`).
`curl -q --silent --fail --location --max-redirs 0 --max-time 4 --max-filesize 1048576 --noproxy * --output /dev/null <url>` —
`--location --max-redirs 0`이면 3xx가 실패(47)라 옛 probe의 strict 2xx·redirect 비추종과 같고, 1MiB 상한·전체 4초도 옛 `node -e`
probe와 같다(옛 fixture 12가지 모드 모두 같은 판정, `test_node_health_probes.py`). UI runner 이미지(공개 web, admin/fuel web)에
`apk add --no-cache curl`(+5.4MB, amd64 실측)을 넣었다. backend 이미지는 이미 curl이 있고 지우지 않게 시험으로 고정했다. nginx
alpine gateway 이미지에는 curl이 기본으로 있다. 주기·timeout·retries는 그대로다.

**검증**: 로컬 Docker(WSL 29.1.3) compose로 alpine+curl·debian+curl 두 서비스 — `up --wait`(depends_on `service_healthy`) 16초에 healthy,
서버 SIGSTOP(hang) → 두 번째 점검부터 exit 28, unhealthy, 남은 curl 프로세스 0 → SIGCONT로 healthy 복귀, 서버 SIGKILL → unhealthy.
Manager의 readiness 판정(`_service_readiness_policy`)은 `CMD` 첫 낱말만 보므로 영향 없다.

**2단계**(Common heartbeat 의존): Dagster code server probe는 heartbeat 파일 방식으로 바꾼다 — Common 새 Python 릴리스 뒤 별도 PR.

## 2026-12-12 — 고속도로 돌발 최근 행·교통 이력 쌍 조회 핫스팟(T5, `claude/t5-highway-db-hotspots`)

a833dbc6(0063) 배포 직후 측정(odroid 읽기 전용, `kor_travel_geo` `pg_stat_statements` forest dbid)에서 forest DB 시간 1·2·3위가 고속도로 수집 문장이었다.

**1. 돌발 최근 행 조회**(queryid 6746244888785955040, `_store_incidents`): 호출당 20~34초, 시간당 5~9회, 호출당 약 7만 블록(≈550 MiB) 디스크 읽기,
forest DB 시간 31~43%. 문장은 `row_number() OVER (PARTITION BY identity_key ORDER BY observed_at DESC, id DESC)`로 이번 응답의 identity(약 140개)
**전체 이력**을 raw_item_json째 읽고 정렬했다(운영 EXPLAIN: 유일 키 인덱스 범위 31.9만 행 → Incremental Sort → WindowAgg). 원인: 운영 `pg_stats`
`identity_key` n_distinct 373에 표 70.9만 행(1.3 GB). KREX `seriesNM`은 응답 안 순번이라(사건 식별자가 아니다) `series:113`에 서로 다른 사건이 매 주기
번갈아 들어온다(운영 표본: 같은 `series:113`의 연속 4행이 경부 버스 사고·서논산 정체·양양 살포 작업). 상태가 매번 "바뀌어" 새 이력 행이 쌓이고
identity당 이력이 수천 행이 됐다.
**변경**: PostgreSQL에서는 identity 배열을 `unnest`하고 `LATERAL (… ORDER BY observed_at DESC LIMIT 1)` — identity마다 유일 키
`(source, identity_key, observed_at)` 인덱스를 거꾸로 한 번 내려간다(운영 일반 계획 확인: `Index Scan Backward using uq_highway_incident_snapshot` + Limit).
유일 키라 관측 시각만으로 순서가 정해져 `id` 보조 정렬은 뺐다. SQLite(테스트)는 같은 의미의 window 문장. 쓰기·의미는 그대로다.
identity 설계 자체(seriesNM)는 따로 task로 남겼다(INCIDENT-IDENTITY-SERIESNM — 식별자 선택은 지도·export 의미를 바꾼다).

**2. 교통 이력 쌍 조회**(queryid -3679647937782547974 `update_traffic_current` 재조회, -3706129740746283307 `_store_traffic` 기존 행 확인):
누적 평균 226 ms였는데 배포 전후 창에서 558~1,084 ms·시간당 131~180회(짝 문장 282~412 ms), 읽기 0블록(CPU). 문장은
`(identity_key, observed_at) IN ((…), … 400쌍)` — 400갈래 OR. 하루 분할(0056·0057) 뒤 일반 계획은 분할 11개(MINVALUE legacy 36 GB 포함)마다
400갈래 BitmapOr를 만들고(운영 `EXPLAIN (GENERIC_PLAN)`), 맞춤 계획도 계획만 수십~백 ms다(로컬 87 ms). 분할 부모는 analyze된 적이 없다(reltuples -1).
**변경**: 공통 함수 `fetch_snapshots_by_key`(입력 쌍 중복 제거, 순서 유지). PostgreSQL은 문장 텍스트가 쌍 수와 무관한 두 모양 중 하나다.
서로 다른 관측 시각이 4개 이하(운영 보통 1 — current 8,356행의 관측 시각이 하나)면 시각마다 `source = $1 AND observed_at = $2 AND identity_key = ANY ($3::VARCHAR[])`
— 하루 분할 하나에서 한 범위만 훑는다. 더 많으면 쌍 배열 `JOIN unnest($1::VARCHAR[], $2::TIMESTAMPTZ[])`(쌍마다 유일 키 한 번, 실행 시 분할 가지치기 — 운영
일반 계획 확인). SQLite는 tuple IN 그대로. 첫 판은 unnest만 썼는데 적대 리뷰(운영 읽기 전용 측정)가 실행이 6~12 ms·34버퍼 → 20~49 ms·1,200~1,600버퍼로
늘었다고 짚었다(같은 관측 시각을 쌍마다 따로 내려감) — 시각 묶음 모양을 더했다.

**3. `collection_runs` FK 확인**(측정 메모: current upsert마다 FK 확인 시간당 약 7.6만): `highway_traffic_current`에는 FK가 없다(모델·운영
`pg_constraint` — `collection_runs`를 참조하는 FK는 `raw_api_responses`·`parking_snapshots` 둘뿐). 시간당 7.6만은 a833 배포 전 창(A2→C, 02:40~03:44,
배포 03:34)의 값이고 배포 뒤 창(C→B)은 20분 427회(시간당 약 1.3천 — 주차 관측·응답 본문 INSERT)다. 0059(#367)가 이미 정리했다 — 바꾸지 않는다.

**전후 측정**(로컬 postgres:18 tmpfs, 운영 모양 합성: 교통 legacy 404만 행 + 하루 분할 4개 각 101만 + 당일 19만 + 빈 미래 분할 5, 부모 통계 없음;
돌발 70.4만 행·373 identity·identity 1~150 각 약 4천 행·raw_item_json 약 1.2 KB. asyncpg 준비 문장(운영 드라이버, plan_cache_mode auto), 클라이언트 왕복 ms):

| 문장 | 이전 p50 / p95 | 이후 p50 / p95 | 변화 | 이전 → 이후 EXPLAIN (ANALYZE, BUFFERS) |
|---|---|---|---|---|
| 돌발 최근 행(139 identity) | 1,782 / 1,954 | 3.0 / 3.7 | −99.8% | 실행 1,657 ms·hit 119,014·read 21,991 → 1.4 ms·hit 556 |
| 교통 재조회(400쌍 모두 있음, 관측 시각 11개) | 88.1 / 122.0 | 3.7 / 4.3 | −96% | 계획 87 ms·실행 16 ms·hit 2,486 → 계획 0.5 ms·실행 2.0 ms·hit 1,600 |
| 교통 저장 확인(380 새 관측 + 20 기존) | 48.4 / 75.3 | 2.6 / 3.7 | −95% | 계획 39 ms·실행 11 ms·hit 2,419 → 계획 0.5 ms·실행 0.7 ms·hit 1,220 |

위 교통 두 줄은 첫 판(unnest만)이고 관측 시각이 여럿인 비관적 합성이다. 시각 묶음 모양을 더한 뒤 같은 합성 DB에서 시각 수별로 다시 쟀다(40회, p50 / p95 ms):

| 시나리오 | 이전 tuple IN | unnest 조인 | 시각 묶음(`= ANY`) | EXPLAIN 버퍼 unnest → 묶음 |
|---|---|---|---|---|
| 시각 1개·400쌍 모두 있음(운영 흔한 경우) | 8.3 / 14.7 | 5.7 / 7.2 | **4.1 / 5.9** | 1,600 → 117 |
| 시각 1개·400쌍 모두 새 관측(저장 확인) | 4.8 / 5.6 | 2.7 / 3.3 | **2.1 / 3.1** | 1,200 → 3 |
| 시각 4개(380 + 지난 시각 20) | 74.0 / 93.3 | 6.0 / 9.7 | 7.0 / 16.2 | 1,600 → 207 |
| 시각 11개(360 + 지난 시각 40) | 74.1 / 81.7 | **5.5 / 7.2** | 9.7 / 11.4 | 1,600 → 273 |

그래서 경계를 4개로 뒀다(4개까지는 왕복 1 ms 안팎 손해 대신 버퍼 1/8). 이전 tuple IN은 시각이 1개면 맞춤 계획이 `= ANY`로 접혀 빠르지만 여러
개면 계획 수십 ms + 400갈래 OR다.

**운영(odroid) 읽기 전용 측정**(`default_transaction_read_only=on`, `statement_timeout` 5초, current에서 고른 400쌍·관측 시각 1개, 호스트 부하 중이라 흔들림 큼):
- 돌발 최근 행: 적대 리뷰 측정 12~14 ms(이전 문장 5초 넘음, `pg_stat_statements` 20~34초) — 운영 이득 약 1,500~2,500배.
- 교통 쌍 조회: 적대 리뷰 측정 이전 ~40~110 ms → unnest 30~50 ms. 이득은 **계획 시간**(60~90 → 1~2 ms)과 **6번째 실행의 일반 계획 생성 약 2.6초
  스파이크 제거**이고 실행 자체는 줄지 않았다(위 문제) — −96%는 로컬 합성 숫자이지 운영 숫자가 아니다.
- 시각 묶음 대 unnest 10회씩(`EXPLAIN (ANALYZE, BUFFERS)`, plan_cache_mode auto): 실행 p50 47.9 대 61.1 ms(최대 73.9 대 188.7), 계획 p50 6.5 대 12.6 ms,
  버퍼 253 대 1,600. 운영 묶음 계획은 유일 키 대신 `(observed_at, route_no, direction)` 인덱스로 그 시각 행 전부를 훑고 identity를 거른다(당일 분할 통계가
  지금 시각을 몰라 추정 1행). 같은 조건의 이전 tuple IN(상수)은 같은 인덱스에 400갈래 OR 필터라 실행 2,063 ms였다.
- 측정 위치: `pg_stat_statements`는 `kor_travel_geo` DB의 `x_extension` 스키마에 있다.

쓰기 문장·스키마는 바뀌지 않았다(마이그레이션 없음). 배포 뒤 새 문장 평균을 다시 잰다(tasks HIGHWAY-HOTSPOT-T5-VERIFY).

검증: 관련 시험(`test_incident_store_batch`·`test_traffic_current`·`test_traffic_store_batch`·`test_highway_traffic_partition`·`test_forest_collection`·
`test_highway_missing_direction_integration`)을 SQLite·PostgreSQL 18 둘 다 통과. 새 시험: identity 이력 4행(상태 번갈아)에서 최근 행만 재관측,
PostgreSQL 문장에 LATERAL; 교통 재조회 문장 3개(805쌍)가 같은 문장 텍스트; 중복 입력(같은 쌍·같은 identity 두 번)에도 행이 한 번이고
곱 조합을 고르지 않는다(시각 묶음·unnest 두 모양 모두 — PostgreSQL LATERAL·unnest는 입력마다 행을 내 적대 리뷰 P2로 지적됨).

## 2026-12-12 — 공용 운영 콘솔(common ops console) 채택 포인터·OPS-CONSOLE-ADOPT 등록(문서만, `docs/ops-console-adoption`)

kor-travel-common이 운영 콘솔 설계를 accepted로 머지했다(common PR #112 — `docs/architecture/ops-console.md`, ADR-022, ADR-023).
`architecture/forest-admin.md`에 forest 관점 요약 절을 더했다: 채택 화면, 대체될 Next `/api/dagster/{graphql,console}`(weather와 중복된
dagster-console)·stdout 감사·polling, `raw_api_responses`는 원천 보관으로 남고 호출 로그는 `ops_call_log`, `{ops}` 계약, WS API origin 직결 +
`Origin` 허용 목록 + 30초 1회용 ticket, 같은 transaction 원장·commit 순서 seq·두 번 미루는 deferred trigger, Dagster 브리지 leader,
Prometheus 지표(odroid → n150 질의 경로는 Manager 선행), 공용 Telegram 운영 그룹, 가림·보존. 계약은 링크만 건다.
`tasks.md` "다른 저장소·Common·Manager 의존"에 **OPS-CONSOLE-ADOPT**(P2 — 나중, 다른 에이전트)를 열었다. Map·PinVi가 P1이다.

## 2026-12-12 — 7일 시계열을 칸 표에서 읽기(0063)·범위 통계 후보 문장 계획(T4, `claude/t4-analytics-payload-fuel-plan`)

**1. 사전집계 payload UPDATE**(odroid 읽기 전용, `kor_travel_geo` `pg_stat_statements` forest dbid, 11-17부터): `UPDATE analytics_caches SET
... payload_json=` 744,696회·평균 10.77 ms·누적 8,018초·호출당 WAL 8 KB, payload 없는 UPDATE 258,719회·0.44 ms. 공항 run마다 행 232개(공항 14·
주차장 44 × metric 4) 중 약 172개가 본문을 다시 썼다. 운영 JSONB 크기(`pg_column_size` 평균): 시계열 9,058 B(원문 138 KB, TOAST), 요일×시간
3,477 B, 인사이트 924 B, 이벤트 477 B. #370 뒤에도 남는 이유: 7일 시계열은 창이 갱신마다 밀리고, 시계열·인사이트 payload는 `generated_at`을 품어
내용이 같아도 digest가 늘 달랐다.

**변경**(0063):
- 사전집계 payload에 생성 시각을 넣지 않는다. 시계열·인사이트 응답의 `generated_at`은 행을 쓴 시각(`updated_at` — 갱신이 `generated_at`과
  같은 값으로 쓴다, 예전 payload 값과 같다)으로 채운다. 같은 결과면 digest가 같아 본문을 다시 쓰지 않는다.
- 누적 집계 경로의 7일 시계열 행은 항목을 저장하지 않는다. 읽을 때(`cached_payload` → `load_timeseries_items`) 칸 표에서 한 문장으로
  만든다: 공항 전체는 새 파생 표 `parking_analytics_airport_slots`(공항 × 10분 칸 합계, 갱신이 주차장 칸을 다시 계산한 범위에서 같이 씀) +
  창 하한 바로 뒤 칸 하나만 주차장 칸에서 관측 시각으로 걸러 합한 값, 주차장 범위는 주차장 칸, 주차장별 최신 칸은 기본키 역방향 max.
- 시점 일관성: 칸 표는 갱신 transaction 안에서만 바뀐다. 누적 집계를 맞춘 생성 시각을 `parking_analytics_rollup_state.synced_at`에 남기고,
  읽는 문장이 칸과 `synced_at`을 같은 snapshot으로 읽어 행을 쓴 시각과 같을 때만 쓴다. 사이에 갱신이 commit되면 행을 다시 고르고, 갱신에서
  빠진 범위(비활성 주차장)는 사전집계 없음 → 원본 계산. 원본 계산 대체 경로(`analytics_rollup_fallback`)는 예전처럼 항목을 저장한다.
- 0063은 공항 칸 합계를 주차장 칸에서 바로 채우고 재구성 표지를 넣지 않는다(아래 적대 리뷰 반영). 요일×시간은 그대로 저장한다(지금 시각 묶음이 관측마다 바뀐다).
- run 태그 `kortravel/analytics-refresh`·`analytics_refresh_health`(시계열 행 `generated_at` 최솟값)·Manager `analytics_refresh_lag` 의미는 그대로다
  — 갱신은 여전히 232행 모두의 `generated_at`을 쓴다.

**동등성**: `test_parking_analytics_incremental`의 무작위 시험(시계를 옮기며 새·늦은·수정·삭제 관측, 주차장 이름·비활성·삭제, 뉴욕 DST)이 이제
응답 payload(`cached_payload`)를 원본 전체 재계산과 비교하고, 저장 payload에 생성 시각이 없음·누적 경로 시계열에 항목이 없음을 확인한다.
새 시험: 단독 route·대시보드 JSON이 원본 재계산과 같음, 칸 표가 다른 세대면 칸 표로 만들지 않고 원본 계산, 읽는 사이 갱신 commit이면 새 행을
다시 고름, 정상 갱신은 시계열 본문을 다시 쓰지 않음. 0062 고정 경계 동등성(`test_parking_analytics_compact`)·갱신 실패/유예 시험(`test_parking_analytics_refresh`)
그대로 통과. 로컬 합성 벤치에서 before/after 공개 응답 5개(대시보드 ICN·ICN 주차장, 시계열 ICN·GMP, 인사이트 ICN) JSON이 바이트까지 같다.

**측정**(로컬 WSL postgres:18 tmpfs, 운영 비율 합성: 공항 14·주차장 44, 60일 47만 5천 행, 정상 상태 24주기 — 주기마다 주차장별 관측 1행 뒤
갱신, 앞 2주기 버림. before = main `58c852aa`(0062), after = 이 브랜치. 같은 장비에 다른 작업 시험이 함께 돌아 시간 값은 잡음이 크다 —
행·WAL·블록·문장 수는 결정적이다):

| 갱신 1회(p50) | before | after | 변화 |
|---|---:|---:|---:|
| payload 본문 UPDATE | 181.5회 | 69회 | −62% |
| payload UPDATE 실행 시간 | 93.9 ms | 29.9 ms | −68% |
| payload UPDATE WAL | 1,011 KB | 258 KB | −74% |
| 갱신 전체 WAL | 1,113 KB | 469 KB | −58% |
| 읽고 쓴 행 | 91,373 | 52,049 | −43% |
| 공유 버퍼 블록 | 56,259 | 22,734 | −60% |
| DB 실행 합 | 162.6 ms | 94.6 ms | −42% |
| 벽시계 | 1,852 ms | 1,351 ms | −27% |
| 문장 수 | 677 | 738 | +61(공항 칸 합계 삭제·삽입) |

갱신 쪽은 7일 칸 원자료 조회(공항마다 1만 행대)도 없어졌다 — 인사이트용 주차장별 최신 칸은 기본키 역방향 한 번.

읽기(같은 프로세스·같은 DB에서 예전 전체 payload 행과 새 칸 표 읽기를 220회씩 번갈아, 응답 모델 직렬화 포함): ICN 공항 5.37/6.93 → 7.63/9.85 ms
(p50/p95), GMP 5.72/8.25 → 7.98/12.05 ms, ICN 주차장 5.76/8.17 → 7.86/10.74 ms — 요청당 약 +2 ms. 칸 표 문장 자체는 EXPLAIN ANALYZE 0.44~0.59 ms
(공유 버퍼 134). 처음 판(공항 범위를 주차장 칸 1만 행에서 합산)은 문장 18.6 ms·요청 +6 ms라 공항 칸 합계 표를 더했다. 남은 +2 ms는 asyncpg
1,023행 해독과 1,009칸 dict 생성(예전은 JSONB 한 값 해독)이다. 대시보드 요청 전체(로컬 p50 35~100 ms, 잡음 큼)에 비해 작고, 갱신 쪽 이득
(run당 payload UPDATE 약 110회·WAL 약 640 KB 감소, 운영 추정 run당 약 1.2초 = 110 × 10.8 ms)과 바꿀 만하다고 판단했다.

**2. 공개 지도 범위 통계 후보 문장**(`viewport_fuel_statistics`의 `fuel_candidates`, 703회 평균 1,125 ms·최대 49.9초·호출당 블록 8,978;
유종 필터 판 695회 평균 981 ms·최대 104초·블록 5,165). 운영 EXPLAIN(0058, 공개 세대 1개만 남은 지금): 상태 표 조인 때문에 계획이
`ix_fuel_statistics_points_generation`을 `source`만 색인 조건으로 훑고 세대를 위쪽 **병합 조인 조건**으로 둔다 — 남은 세대 전부를 읽은 뒤
거른다(지금 3만 행, 콜드 126 ms·웜 59 ms). 11월 말 정리가 밀려 54세대(156만 행)가 남았을 때 같은 모양이 호출당 수천 블록·평균 1초대였다(+
호스트 과부하). 0060(기본키 재배치·인덱스 재생성) 뒤 로컬 계획은 중첩 루프로 세대를 색인 조건에 넣지만, 같은 병합 조인 모양이 나올 수 있다.
→ 범위 통계와 화면 최저가(`resolve_price_ceiling`)가 읽는 세대를 공개 세대로 고정한다(`fixed_generation` InitPlan — 다른 공개 문장과 같은 방식,
상태 표 조인 없음). 응답 세대가 캐시 키의 세대와 같아지는 부수 효과도 있다. 운영에서 새 모양을 EXPLAIN ANALYZE하면(같은 화면) 지금 크기에서는
seq scan 1,363블록(콜드 169 ms)을 고른다 — 세대 1개뿐이라 맞는 선택이다.

로컬(WSL postgres:18 tmpfs, `tests/benchmarks/fuel_public_places.py` seed: 주유소 11,905·세대당 point 30,289, 공개 세대 포함 **54세대**, VACUUM ANALYZE 뒤.
문장마다 EXPLAIN ANALYZE 15회, main `58c852aa`와 이 브랜치를 두 번씩 번갈아 — 표는 2회차):

| 문장(p50 / p95 ms, 블록) | main | 이 브랜치 |
|---|---:|---:|
| 범위 통계 서울(유종 5) | 10.87 / 11.66, 1,759 | 11.12 / 12.73, 1,757 |
| 범위 통계 서울 B027 | 10.89 / 13.38, 1,605 | 10.92 / 11.84, 1,603 |
| 범위 통계 넓은 화면(유종 5) | 25.59 / 27.90, 8,408 | 24.75 / 30.49, 8,406 |
| 범위 통계 넓은 화면 B027 | 8.75 / 9.72, 2,757 | 8.26 / 9.20, 2,755 |
| 화면 최저가 서울 B027 | 9.08 / 10.73, 2,277 | 10.57 / 12.96, 2,276 |
| 화면 최저가 넓은 화면 B027 | 8.31 / 9.66, 2,787 | 6.65 / 7.54, 2,786 |
| 범위 통계 작은 화면(유종 5) | 2.48 / 2.94, 515 | 2.29 / 2.42, 513 |

로컬 계획기(0060 뒤 기본키 `(source, generated_at, product_code, station_key)`, 새 통계)는 main에서도 세대를 색인 조건으로 넣는 중첩 루프를
골라 차이가 잡음 안이다(블록 같음). 즉 **0060 뒤 지금 크기에서는 실제 계획 문제가 없다** — 운영 평균 1초대는 0060 전 세대 인덱스 병합 조인 +
54세대 적체 + 호스트 과부하(조사 시각 부하 평균 수백)가 겹친 값이다. 세대 고정은 운영에서 본 병합 조인 모양(세대가 색인 조건이 아님)이 다시
나오지 않게 하는 방어다. **다시 잴 것**: 0060 배포(2026-12-12) 뒤 하루치 `pg_stat_statements`에서 두 문장(이제 `fuel_statistics_states` 조인
없음) 평균·호출당 블록 — 100 ms 안팎·수백~수천 블록이 기대값이다. 새 시험 `test_viewport_statistics_and_price_ceiling_read_only_the_public_generation`
(PostgreSQL)이 실제 두 문장에 상태 표 조인이 없고 point 스캔마다 세대 조건이 있음을 고정한다(main 코드에서 실패 확인).

**적대 리뷰 반영**(2명, 논리 오류 없음):
- P1 배포 전환: 운영은 이미 0062다(2026-12-12 배포, 표지 표 비어 있음, 주차장 칸 12만 6,944행). 0063이 혼자 올라갈 때 재구성 표지를 넣으면
  migrate와 새 이미지 사이 옛 코드 갱신이 그 표지를 먼저 꺼내 공항 칸 합계 없이 끝나고, 새 코드는 `synced_at`을 믿어 공항 그래프가 대부분 0이
  될 수 있었다(경보 없음). → 0063은 공항 칸 합계를 주차장 칸에서 바로 채우고(`INSERT ... SELECT ... GROUP BY`) 표지를 넣지 않는다. 새 코드는
  `synced_at`이 비어 있으면 공항 칸 합계를 주차장 칸에서 통째로 다시 만든다(`rollup.airport_slots_backfilled`). 런북은 0063 단독 배포(pause→drain→
  migrate→deploy-prebuilt→restore — 옛 backend는 항목 없는 시계열 행에서 500)로 다시 썼다. 시험: 전환 상태(동기화 시각 없음·공항 칸 합계 빔)에서
  첫 갱신 동등성, PostgreSQL 0062 → 0063 upgrade가 표지 없이 공항 칸 합계 = 주차장 칸 GROUP BY.
- 주차장 삭제(CASCADE)는 갱신 밖에서 주차장 칸을 지워 다음 갱신까지 공항 칸 합계(삭제 주차장 포함)와 마지막 항목(제외)이 어긋났다(재현).
  → 동기화 때 `parking_lots` 수·id 합을 `rollup_state`에 남기고, 읽는 문장이 지금 값과 다르면 칸 표를 쓰지 않는다(원본 계산). 시험 추가.
- 재시도는 칸 표 동기화가 행보다 새로울 때(사이 갱신 commit)만 한다. 더 오래된 동기화(갱신에서 빠진 비활성 주차장 행)는 바로 원본 계산.
- 읽기 비용의 odroid 측정은 약 +7 ms p50 / +10 ms p95(리뷰어, 주차장 칸 GROUP BY로 잰 상한 추정)로 performance.md에 적었다.
- 유가: 0060 뒤 중립 변경임을 분명히 했고, 필터 지역 카드(`fuel_regions`)도 같은 방식으로 세대를 고정했다. 넓은 화면 약 370 ms(운영)는 세대와
  무관 — tasks FUEL-VIEWPORT-WIDE-20261212로 따로 뒀다. 시험 DB 초기화(TRUNCATE)에 `parking_analytics_rollup_state`를 넣었다.

## 2026-12-12 — Dagster 런타임 kortravelcommon 이관(py 0.1.0.dev5, `claude/common-dagster-runtime`)

- `app/dagster/runtime.py`(DAGSTER-RUN-OVERHEAD-20261211에서 "kortravelcommon 이관 후보"로 둔 것)를 지우고 common PR #109의
  `kortravelcommon.dagster_runtime`을 쓴다. 공용 판은 weather 판과 합친 것이라 `executor_for(*ops, op_retry_policy=None)`·
  `consolidated_job`이 job 수준 기본 재시도(`op_retry_policy`)의 대기도 보고 `RETRY_WAIT_EXECUTOR`를 고른다. forest job은 job 수준
  정책이 없으므로 executor 배정은 그대로다(배선 시험이 각 job에서 공용 규칙과 같은 답인지 확인한다).
- 일반 계약 시험(사슬 실패 격리·순서·별칭 충돌·인자 전달·태그 단조 상향)은 common으로 옮겼고 이 저장소에는 forest 배선 시험만 남긴다.
- backend 이미지: `compileall -q -j 0 --invalidation-mode checked-hash /app/app`을 stdlib 준비와 같은 RUN의
  `kortravelcommon.build_bytecode --stdlib --source /app/app`으로 바꿨다(checked-hash·optimize 0·force, 결과 같음).
  `test_health_cpu_contract`의 common `build_bytecode.py` digest를 dev5 값으로 갱신했다.
- admin 실패 진단의 단계 이름에서 `weather_short_forecast_retention`(weather #345가 job을 제거)을 지웠다.

## 2026-12-13 — 토요일 KRIC 시간표 누락 시 휴일표 참고(SRCH-058, #384)

12월 12일 PinVi 점검에서 서울역 5개 노선(공항철도·1호선·4호선·GTX-A·경의중앙)이 모두 미수집으로 보였다.
당시 KRIC 토요일 수집 기록은 `no_data` 860역, `stored` 133역, `pending` 1역이다. 서울역 5개 노선은 토요일 자료가 없고
평일·휴일 저장본이 있었다. 이 수치로 토요일과 휴일 시각이 같다고 단정할 수 없다.

- 대체 표시를 유실하는 소비자에게는 첫차·막차·전체표가 토요일 시각으로 보일 수 있다. 기존 요청은 미수집을 유지한다.
  대체표를 구분하는 소비자가 `allow_holiday_fallback=true`로 요청하고 달력상 토요일에 같은 역의 KRIC 토요일 저장본이 없고 시도가 `no_data`이면 비어 있지 않은 KRIC 휴일표를 제공한다.
  기존 저장본·시도 쿼리에서 두 요일을 함께 읽는다. 요일을 직접 지정한 요청에는 해당 요일만 제공한다.
- [시간표 계약](architecture/kric-timetable.md)에 따라 공개 상세·요약 및 service export에 실제 저장본 요일과 대체 사유를 추가했다.
  관리 화면 두 곳은 오늘 조회에만 대체를 허용한다. 첫차·막차와 전체표에 휴일 참고용임을 표시하고 다음 열차를 계산하지 않는다.
  기본 요청과 대체 요청 간 ETag를 교차 검증해 휴일표가 기존 소비자에게 재사용되지 않음을 확인했다.
- WSL SQLite 91건 통과(PostgreSQL 전용 1건 제외), Docker PostgreSQL 18에서 92건 통과, 관리 화면 Vitest 815건 통과.
  Alembic·OpenAPI·관리 화면 타입 검사와 변경 파일 린트도 통과했다.
- 운영 조회·배포는 진행하지 않았다. PinVi 안내와 배포 후 확인은 [RAIL-SATURDAY-HOLIDAY-VERIFY](tasks.md)에 남겼다.

## 2026-12-11 — 주차 분석 사전집계를 누적 집계로(0062, `claude/parking-analytics-incremental`)

**원인**(odroid 읽기 전용, `kor_travel_geo` `pg_stat_statements` forest dbid, 11-17부터): 공항 수집 run마다 `refresh_default_analytics_cache`가
공항 14곳 × 원본 21일(약 12만 행, `row_number() OVER (PARTITION BY parking_lot_id, observed_at ...)` 정렬)을 다시 읽었다 — 59,618회·평균 371 ms·
누적 22,143초(run당 약 5.2초). 같은 갱신의 payload UPDATE 73만 회·평균 10.9 ms·7,967초, 갱신 첫머리의 사전집계 전체 SELECT(payload 포함,
행 232개) 4,262회·평균 1,133 ms·4,830초.

**변경**:
- 누적 집계 표 넷(주차장×10분 칸, 주차장×1시간, 관측 사이 임계치 통과, 10분 합계 시계열 하향 통과)과 변경 표지 표 `parking_analytics_dirty`.
  `parking_snapshots`의 문장 단위 trigger(INSERT·UPDATE·DELETE·TRUNCATE)가 바뀐 (주차장, 관측 범위)를 남기고, 갱신이 공항 수집 lock 아래에서
  꺼내 그 범위만 다시 계산한다. 늦게 온 과거 관측·같은 시각의 우선 소스·값 수정·삭제·주차장 삭제(CASCADE)도 같은 경로다. payload는 누적
  집계에서 만든다: 7일 시계열은 10분 칸, 요일×시간은 1시간 묶음 + 창 앞 1시간 미만 원본 조각, 임계치 이벤트는 저장한 통과 top 20, 인사이트는
  저장한 하향 통과 + 창 하한 근처 두 칸·마지막 칸·최신 관측 항목 직접 계산. 시간대 오프셋이 정시 단위가 아니면 예전 계산(`rollup_supported`).
- `analytics_caches.payload_digest`: 갱신이 payload를 읽지 않고 같은 결과의 재기록을 건너뛴다.
- run 태그 `kortravel/analytics-refresh`·사전집계 재사용·유예 규칙은 그대로(`analytics_caches.generated_at` 기준).

**동등성**: `test_parking_analytics_incremental.py` — 무작위 24일 원본(공백, 마이크로초 시각, 5분 격자 동률, migration_·다른 소스 중복)에서
10단계 동안 시계를 옮기며(5~11분, 가끔 3·9·26시간 — Asia/Seoul 날짜 경계·창 하한 통과) 새 관측·늦은 과거 관측(7d·14d·21d 하한 ± 마이크로초)·
값 수정·삭제·이름 변경·비활성·주차장 삭제를 넣고, 매 갱신 뒤 모든 공항·주차장 × 4 metric payload·`source_observed_at`을 원본 전체 재계산과
비교한다(CI 2 seed, 로컬 추가 10 seed SQLite 통과, PostgreSQL 2 seed). 재구성 표지 경로, 정상 갱신이 21일 원본을 읽지 않음, trigger가 분석 열
변경만 표시함, 시간대 판정도 시험한다. 기존 `test_parking_analytics_compact`의 고정 경계 동등성 시험도 그대로 통과.

**측정**(로컬 WSL postgres:18 tmpfs, 운영 비율 합성: 공항 14·주차장 44, 60일 47만 행(운영 38.8만), 주차장당 5·10·15분 간격, 정상 상태 24주기 —
주기마다 주차장별 관측 1행씩 행 단위 INSERT 뒤 갱신. DB 시간은 그 DB의 `pg_stat_statements` 합):

| 갱신 1회 | before | after | 변화 |
|---|---|---|---|
| 벽시계 p50 / p95 | 3,767 / 4,407 ms | 1,555 / 1,701 ms | −59% / −61% |
| DB 실행 p50 / p95 | 396 / 451 ms | 135 / 145 ms | −66% / −68% |
| 읽고 쓴 행 p50 | 166,640 | 78,366 | −53% |
| 공유 버퍼 블록 p50 | 7,912 | 11,113 | +40%(작은 색인 조회가 많다, 모두 hit) |
| WAL p50 | 985 KB | 1,073 KB | +9%(누적 집계 행 교체) |
| 문장 수 | 316 | 875 | 작은 조회·쓰기 |
| 관측 INSERT 1행 | 1.55 ms | 1.40 ms | 측정 잡음 안(trigger 1문장) |
| 배포 뒤 첫 갱신(22일 재구성, 1회) | — | 8.6초 · DB 2.8초 | |

문장별(EXPLAIN ANALYZE BUFFERS 15회 p50/p95, ICN): 21일 원본 조회 97.3/106.3 ms(814 블록, 6.5만 행) → 7일 칸 4.4/6.1 ms(216 블록) + 1시간 묶음
1.1/1.5 ms + 시계열 통과 2.4/2.6 ms + 이벤트 top 20 0.14/0.20 ms. 갱신 첫머리 사전집계 SELECT 57.8 → 0.8 ms(payload 미포함). payload UPDATE(약 85 ms,
행 168개)는 그대로 — 시계열 창이 갱신마다 밀려 내용이 바뀐다. 운영 추정: run당 원본 조회 약 5.2초 + 사전집계 SELECT 1.1초가 사라지고 누적
집계 읽기(로컬 약 45 ms, ARM 수백 ms 예상)가 남는다.

공개 읽기(API, 사전집계를 읽는 경로는 바뀌지 않음 — TestClient 60회 p50/p95): `/v1/dashboard/analytics` ICN 49.8/183 → 45.5/193 ms, ICN 주차장 30.6/34.7 →
30.4/35.9 ms, threshold-insights 10.4/11.8 → 9.9/11.7 ms, threshold-events 10.1/11.6 → 9.2/10.8 ms, by-weekday-hour 11.4/13.8 → 11.2/12.4 ms. 사전집계 행 조회
EXPLAIN 0.07 ms 같음.

**적대 리뷰 반영**(2명, P0 없음): migration 번호를 #369 뒤 0062로, trigger 함수 `search_path` 고정, trigger 신뢰 판정(네 개 켜짐·
`session_replication_role=origin`·정의 지문 바뀌면 전체 재구성), 누적 집계 갱신 실패(예: 첫 재구성이 문장 상한 60초)·미지원 시간대·trigger
불신 때 그 갱신은 원본 계산으로 대체(`analytics_rollup_fallback`)하고 표지가 끝없이 쌓이지 않게 함, 전체 재구성은 주차장마다 한 문장,
파생 표 migration 멱등(0062 이전 덤프 복원 뒤 남은 표), 보존 정리를 `(airport_id, 시각)` 인덱스로. 시험 추가: 여러 행 upsert·COPY,
갱신 중 다른 세션 commit, 뉴욕 DST 동등성, 갱신 실패·미지원 시간대·꺼진 trigger 대체, 0062 downgrade → 남은 표 → upgrade → 첫 재구성.

남은 것: payload UPDATE 비용(운영 10.9 ms × 행 172개/run)은 시계열 payload를 저장하는 한 남는다 — 줄이려면 시계열을 읽을 때 칸 표에서
만드는 설계가 필요하다(별도 task).
## 2026-12-11 — 유가 통계 조인·point 인덱스·기준정보 지문(0060·0061, `claude/fuel-stats-perf`)

0059 조사(아래)가 남긴 세 가지. 운영 odroid 읽기 전용 확인(조사 시각 부하 평균 320 — 운영 절대 시간은 부풀어 있다).

1. **공개 가격 분포의 시군구 유종 등급**(`product_grades_statement`) — `pg_stat_statements` 평균 8.8초(9회), 같은 모양 2.3초(20회).
   운영 EXPLAIN ANALYZE(화성시 251곳, 셀프 필터) **37.8초**: 조인 `fuel_stations.id = CASE WHEN source = 'opinet_browser' THEN
   station_key::int END`는 point → 주유소 기본키는 쓰지만 계획기가 식의 선택도를 모르고 등가 클래스도 만들지 않아, 시군구 주유소
   하위 질의(251)와 셀프 주유소(150)를 **곱으로 묶고 37,650쌍마다 point 기본키를 찾았다**(쌍당 0.8 ms — 팽창한 인덱스).
   → 저장 때 채우는 정수 열 `fuel_station_id`로 조인한다(`station_for_point`), 시군구 키 하위 질의는 지운다.
2. **`fuel_statistics_points` 인덱스 205 MB / heap 11 MB / 실제 3만 행**: 정리가 밀렸던 54세대(156만 행) 때 커진 페이지가 남은 것.
   인덱스 사용(11-09부터): 기본키 399만·bbox 3,433·세대 1,932·세대+유종 2,683. 세대 `(source, generated_at)`은 세대+유종의 앞부분과 같다.
   INSERT는 행 단위 169만 회(executemany, 회당 1.6 ms).
   → 기본키를 `(source, generated_at, product_code, station_key)`로 바꾸고 세대·세대+유종 인덱스 삭제(4 → 2), bbox는 REINDEX.
   주유소 하나의 point 읽기는 PG18 skip scan. INSERT는 열마다 배열 하나를 `unnest`하는 한 문장(1,000행). 여러 행 VALUES는
   SQLAlchemy 컴파일만 묶음당 0.14초라 게시가 2.9 → 7.3초로 늘어 버렸다.
3. **기준정보 sha256 지문** — 철도 777 ms × 4,419회(3,434초)·버스 341 ms × 4,359회·여객선 138 ms × 4,393회. 5분 `realtime_collection_job`
   꼬리 `prepare_reference_exports` op가 run마다 새 프로세스라 프로세스 memo가 늘 비어, 바뀌지 않은 입력을 매번 전부 해시했다.
   → `reference_export_revision_memos`(0061): 프로세스 memo와 같은 키(입력별 transactional `(component, epoch, revision)`·코드 지문·
   종류·head)의 결과를 DB에 둔다. 값은 여전히 행 해시다(ADR-016 "입력 해시를 timestamp로 대체하지 않는다"를 지킨다). 쓰기는 RR
   transaction 안 savepoint에서 best-effort(같은 키를 다른 run이 먼저 commit해 40001이면 savepoint만 되돌린다), 읽기 전용
   transaction은 읽기만 한다. 종류마다 최근 16행.

로컬 측정(WSL postgres:18 tmpfs, `tests/benchmarks/fuel_public_places.py` seed: 주유소 11,905·세대당 point 30,289, 운영처럼 251곳 시군구
하나. 읽기는 문장마다 20회 + EXPLAIN ANALYZE 5회 중앙값. before = `c76d58c5`(0058 — 0059는 이 표들과 무관), after = 이 브랜치):

| 읽기(EXPLAIN 실행 중앙값) | before | after |
|---|---:|---:|
| 등급 문장 셀프(251곳) | 120.8 ms(쌍 탐색 32,630) | 5.8 ms(−95%) |
| 등급 문장 상표+셀프 | 82.8 ms | 5.2 ms(−94%) |
| 등급 문장 필터 없음 | 1.7 ms | 5.9 ms(+4 ms, 세대·유종 point 해시 조인) |
| 가격 색인 B027 셀프 | 10.4 ms | 10.8 ms |
| 화면 시군구 상표+셀프 | 19.4 ms | 18.3 ms |
| 범위 통계 후보 셀프 | 7.9 ms | 8.8 ms |
| 지역 필터 셀프 | 16.6 ms | 12.5 ms |
| 주유소 하나 point(기본키) | 0.02 ms | 0.05 ms(skip scan) |

| 쓰기·크기 | before | after |
|---|---:|---:|
| 오피넷 게시 point INSERT 문장 | 30,289 | 31 |
| 게시 WAL | 42.2 MB | 35.7 MB(−15%) |
| 게시 시간(반복 주기 중앙값) | 2.63 s | 2.55 s |
| 인덱스 개수 | 4 | 2 |
| 정상 상태 인덱스 합(게시·정리·VACUUM 반복) | 8.3 MB(6주기) | 11.3 MB(6·16주기 같음 — 기본키가 세대 약 3개 분량에서 멈춤) |

| 철도 입력 revision(새 프로세스마다, 1,466역·주소 1,414·코드 1,108·매핑 948) | before | after |
|---|---:|---:|
| 첫 run | 43.6 ms | 66.2 ms(계산 + memo 쓰기) |
| 다음 run p50 / p95 | 41.7 / 55.8 ms | 5.5 / 7.1 ms(−87%) |
| sha256 문장(21 run) | 21회 440 ms | 1회 26 ms |

인덱스 합은 정상 상태에서 늘었다(+3 MB): 세대가 앞인 기본키는 지운 지난 세대 페이지를 VACUUM 뒤에야 재사용해 세대 약 3개 분량에서 멈춘다.
대신 인덱스가 둘이라 게시 쓰기(WAL)가 줄고, 운영의 205 MB는 0060의 기본키 재생성·REINDEX로 돌아온다. 등급 문장 필터 없음이 4 ms 늘어난
것은 point를 세대·유종으로 한 번 읽는 해시 조인 때문이다(곱 조인 위험이 없는 모양).

적대 리뷰(2명, P0 없음) 반영:

- **배포 묶음**: 운영은 0058이라 0059·0060·0061을 한 번에 올린다. alembic이 여러 버전을 한 transaction으로 돌려 0060·0061이 실패하면
  0059 표지까지 되돌아갔다(다시 실행하면 0059 CLUSTER부터 반복 — 리뷰 재현). `env.py`에 `transaction_per_migration=True` — 로컬 재현:
  0061을 일부러 실패시키면 표지는 0060에 남고 다시 실행은 0061만 한다. 런북은 묶음 절차 하나(전부 quiesce, 다시 실행, 0058 롤백)로 합쳤다.
- **`fuel_station_id`를 STORED generated 열로**: 쓰는 쪽이 넣지 않으므로 채우기·NULL 구간이 없다(옛 이미지가 migrate 뒤 게시해도 찬다 —
  plain 열이면 `_published_points` inner join 때문에 가격 분포·등급 응답이 다음 수집까지 통째로 비었다). PostgreSQL·SQLite가 같은 식
  (`length`·`trim(..., '0123456789')`, 정규식 없음). 열 추가가 표를 다시 쓰며 bbox 인덱스도 새로 만든다. 다시 잰 값(같은 seed):
  등급 셀프 5.3 ms·게시 2.43 s·point INSERT 31문장, 읽기 나머지 변화 없음.
- **memo 쓰기 잠금**: 같은 키를 본문 준비 중인 다른 transaction이 쥐면 HTTP 요청이 `lock_timeout`(2초)까지 기다렸다(리뷰 재현).
  savepoint 안에서만 `lock_timeout` 50 ms(되돌리면 설정도 돌아온다), 55P03·40001 시험 추가.
- **memo 신뢰**: trigger가 모두 켜져 있고 `session_replication_role = origin`일 때만 읽고 쓴다, 키에 trigger·함수 정의 xmin.
  주소·registry 해시 열이 0043 투영 안에 있는지 계약 시험 확장. 우회 쓰기 뒤 표 비우기는 런북·ADR-016 사실 갱신.
- 등급 계획 시험이 매칭 주유소 0곳 시군구로 헛돌던 것(리뷰 재현)을 주유소가 있는 시군구 + "point 스캔 loops = 1" 검사로 바꿨다.

## 2026-12-11 — DB 불합리 쓰기 정리(0059, `claude/db-perf`)

운영 odroid `kor_travel_forest` 읽기 전용 조사(클러스터 `pg_stat_statements`를 forest dbid로 거름, 2026-11-17부터 누적 실행
250,932초; 표·인덱스 통계는 서버 시작 11-09부터). 누적 상위와 처리:

| 순위 | 문장(누적 실행 시간) | 판단 |
|---|---|---|
| 1·3·5·6 | 고속도로 소통 INSERT 25,878초·조회 22,114초·current upsert 20,935초·5분 재대조 24,118초 | 대부분 옛 표(`*_legacy`)·옛 코드 시절 값. 0053~0058(분할·raw 삭제·반복 관측 무쓰기·current 집합)에서 이미 고쳤다 — 이번 범위 아님 |
| 2 | `raw_api_responses` `source=? AND endpoint=? ORDER BY received_at DESC, id DESC LIMIT 1` 62만 회·평균 36 ms·22,431초 | **고침**: `source` 단독 인덱스뿐이라 원천 응답 전체를 정렬. 장소 위치 보강·카카오 장소가 실행마다 대상 수천 개를 한 건씩 본다 |
| 4 | 주차 21일 원본 재계산(`analytics_caches` 갱신) 59,603회·598M행·22,093초 + 캐시 UPDATE 7,958초 | 고치지 않음 — 증분 분석 설계 변경(다른 에이전트의 5분 job 병합과 겹침) |
| 7 | 유가 원본 upsert 1,685문장 평균 6.0초·10,180초·WAL 39 GB(행당 11.6 KB) | **고침**: 행의 92%(985/1,068바이트)가 유종마다 다시 쓴 그 수집의 주유소 원본 JSON(코드는 읽지 않음 — 지우면 수집별 원본 이력이 없어진다), 인덱스 9개 중 5개가 쓰기 전용 |
| 8 | 역주소 대상 bbox 조회(kor-travel-common) 4.1초 × 2,208회 | 고치지 않음 — 형제 라이브러리 소유(ADR-004) |
| — | FK 확인 `SELECT 1 FROM collection_runs ... FOR KEY SHARE` 4,330만 회·3,636초 | 대부분 옛 고속도로 표. 남은 유가·돌발 표 FK는 **지움**(실행 행은 지우지 않아 ON DELETE SET NULL이 일한 적 없다) |
| — | 기준정보 sha256 지문 조회 777 ms × 4,419회 등 | 고치지 않음 — 별도 조사 필요 |
| — | 돌발 저장 행 단위 SELECT 78만·UPDATE 43만(HOT 0)·INSERT 35만, 행 UPDATE마다 장소 revision trigger(95만 회) ≈ 6,000초 | **고침**: 묶음 문장 6개/실행 |
| — | `fuel_latest_prices` UPDATE 344만 회 중 HOT 1.7% (`snapshot_id` 인덱스) | **고침**: FK·인덱스 삭제 + fillfactor 50 |

같은 시각 47분 창(09:20~10:08Z)에는 고속도로 실행이 없었고(다른 작업 중으로 보임), 공개 유가 통계 조회
`fuel_statistics_points JOIN fuel_stations ON id = CASE ... station_key::int` 22초/회(누적 9회·78,755초)가 가장 컸다 — 이번 범위 밖, tasks에 남긴다.

변경(0059 + 코드):

- `raw_api_responses`: `(source, endpoint, received_at DESC, id DESC)`·`(source, received_at)` 추가, `source` 단독 삭제.
- `fuel_price_snapshots`: `raw_item_json` 삭제 후 `CLUSTER ... USING pkey`로 한 번 다시 씀, 쓰기 전용 인덱스 5개·`collection_runs` FK 삭제.
  저장 전후 실행별 개수 세기를 `RETURNING (xmax = 0)`로 바꿨다(PostgreSQL. SQLite 시험은 예전 방식).
  열만 지우고 다시 쓰지 않으면 새 작은 행이 기존 페이지 틈마다 흩어져 checkpoint 뒤 페이지 전체를 WAL에 썼다(로컬: heap FPI 20 → 225 MB/수집) — 그래서 다시 쓴다.
- `fuel_latest_prices`: `snapshot_id` FK·인덱스 삭제, `fillfactor=50` → 두 번째 수집부터 55,383/55,385행 HOT.
- `highway_incident_snapshots`: 같은 첫 열이 있는 단독 인덱스 2개·사용 0 인덱스 1개·FK 삭제. `_store_incidents`를 묶음 처리(최근 행 조회 1·재관측 UPDATE 1·같은 키 확인 1·INSERT 1).
- `highway_traffic_five_minute_statistics`: 유일 키와 같은 열의 인덱스 삭제.

로컬 측정(WSL postgres:18, tmpfs, 운영 비율 표본: 유가 이력 188만 행·주유소 1.2만·최신 5.5만, 영수증 13.7만, 돌발 70만, 5분 통계 69만.
읽기와 쓰기는 같은 seed의 다른 DB. 쓰기는 각 측정 전 CHECKPOINT — 운영처럼 checkpoint 뒤 첫 수정의 FPI를 포함한다):

| 쓰기 | before | after |
|---|---|---|
| 유가 한 수집(`_store_fuel_snapshot`, 4.7만 삽입 + 0.8만 갱신 + 최신 5.5만 갱신) | 9.1~9.3초, WAL 417~461 MB | 6.8~7.2초(−24%), WAL 210~238 MB(−49%) |
| 그중 `fuel_latest_prices` HOT | 0 / 55,385 | 두 번째 수집부터 55,383 / 55,385 |
| `fuel_price_snapshots` heap / 인덱스 | 1,839 MB / 572 MB(9개) | 182 MB / 261 MB(4개) |
| 돌발 한 실행(113건: 재관측 63·새 50) | p50 285 ms / p95 334 ms, 문장 281개, revision trigger 113회 | p50 16 ms / p95 19 ms, 문장 6개, trigger 51회(20실행 1,020) |
| 0059 migrate(188만 행 CLUSTER 포함) | — | 7.3초 |

읽기(같은 데이터, 15회 EXPLAIN ANALYZE): 대상별 영수증 −98~99%, 원천 하루 호출 수 −95%, KRIC 형식 변경 차단 −94%, 유가 통계 부분집계 −36%,
가격 이력 −56%, 나머지 ±12% 안(잡음). 느려진 것은 수동 복구 전용 전 이력 최신값 재계산(`upsert_latest_fuel_prices(collected_at=None)`,
`scripts/backfill-fuel-latest-prices.py`) 284 → 961 ms(+239%, 운영 540만 행이면 수 초) — 운영 수집 경로가 아니라 인덱스(347 MB)를 두지 않는다.
고속도로 급감 기준(`_highway_success_count`, `source=? AND status_code=200 AND parse_status=? ORDER BY id DESC LIMIT 1`, 고속도로 실행당
1회): 맞는 행이 최근에 있으면 같은 기본키 역순 계획 2.0 → 2.4 ms, 없으면 `source` 인덱스 대신 `(source, received_at)` + 정렬 1.1 → 1.6 ms —
실행당 0.5 ms 미만이라 그대로 둔다.
`fuel_latest_prices` fillfactor 50은 한 수집 뒤 heap 페이지가 두 배가 되어 전 행 순차 읽기(통계 세대 조회)가 버퍼 2,999 → 4,875, 시간 +0~11%다.

배포 메모: 적대적 리뷰(2명)가 첫 판의 0059가 한 transaction이라 `collection_runs`·`raw_api_responses`·`fuel_latest_prices`의
ACCESS EXCLUSIVE를 CLUSTER 끝까지 쥔다는 것을 재현했다(모든 수집기·관리 실행 목록·공개 유가 지도가 수 분 멈춤, 교착(40P01)이면
migration 중단). 0057처럼 단계마다 따로 commit하고(인덱스 CONCURRENTLY, 문장마다 55P03·40P01 재시도), CLUSTER·ANALYZE를 마지막
단계로 떼었다 — 그 단계는 `fuel_price_snapshots`만 잠근다(시험 `test_forest_write_diet_migration.py`). 절차는 deployment.md "0059" 절.
`fuel_price_snapshots.raw_item_json` 삭제는 수집별 오피넷 원본 이력을 없앤다(`fuel_stations.raw_item_json`은 마지막 원본뿐, 오피넷
`raw_api_responses`는 건수만) — 소유자가 2026-12-11 이 손실을 받아들였다(내부 시험 단계, 읽는 곳 없음).

## 2026-12-11 — 전국주차장 수집 "12-03 이후 성공 없음" 점검(`claude/t3-public-parking-collection`)

- 의심: `forest_collection_states.source='datagokr_parking_lots'`의 마지막 성공이 2026-12-03 20:24 UTC이고 지도는 그 세대(19,697곳)다.
- 운영 읽기 전용 확인 결과 장애가 아니다. job `public_parking_reference_job`은 **월 1회**(`45 4 4 * *` Asia/Seoul = 매월 4일 04:45 KST,
  12-03 19:45 UTC)다. Dagster schedule `RUNNING`, 12월 tick `SUCCESS` → run `14559fb6` 생성 19:45:01, 시작 20:23:28(run group
  `reference` 상한 1 대기 38분), 끝 20:34:14 `SUCCESS`. `collection_runs` 18579 success(9분 11초), 상태 `last_error` 없음. 다음 tick은
  2027-01-03 19:45 UTC(2027-01-04 04:45 KST). 실패 이력은 11-03 두 건(`IncompletePublicParkingCollection`·`TransportError`)뿐이고 같은 날
  수동 재실행이 성공했다.
- 건수: 저장 19,850행 중 최신 세대 19,697(지도 값과 같음), 그중 좌표 있는 행 18,947(96.19%; 전체 행 기준은 19,099). 나머지 153행은 원천에서
  빠진 옛 세대다.
- 기준: 성공 간격은 정상이어도 28~31일(+대기·재실행)이고 시스템 stale 표시는 90일(`public_parking_routes.STALE_AFTER`) 뒤다. 운영 확인은
  "이번 달 4일 04:45 KST 실행 뒤 성공이 있는가"(대략 35일 이내)로 본다.
- PR #366 영향 없음: 이 job의 run group은 `reference`라 5분 실시간 수집(`parking` 상한 1)과 줄을 나누지 않는다. 이를 고정하는 시험
  `test_monthly_job_stays_out_of_realtime_parking_run_group`을 더했고, `shared-db-dagster.md` 수집 일정 표에 월 1회 cadence를 적었다.
- 운영자 조치: 없음. 1월 확인 기준은 2027-01-04 KST 안에 `last_success_at`이 바뀌는지다.

## 2026-12-11 — Dagster run당 프로세스 줄이기·5분 수집 통합(`claude/dagster-run-overhead`)

- odroid CPU 기아(부하 평균 53~97). 운영 event log 실측: forest run 하나의 고정비(프로세스 기동 p50 약 26초 + RunStart → 첫 step p50
  약 48초)가 수집 시간(공항 p50 83초·고속도로 100초)과 맞먹었다. `multiprocess_executor`가 step마다 자식 프로세스(RSS 140~230MB, code
  location 재import)를 더 띄워 24시간 프로세스가 962개(run 396)였고, 5분 job 둘이 그 91%였다. 5분 tick의 35~42%는 앞 run이 안 끝나
  coalescing으로 버려졌다. 숫자·선택지 평가는 [보고서](reports/2026-12-11-dagster-run-overhead.md).
- 모든 forest job을 `in_process` executor로(run 하나 = 프로세스 하나). `airport_collection_job`·`highway_collection_job`을
  `realtime_collection_job` 하나로 합쳤다 — 사슬 둘(공항 → 기준정보 본문 준비, 고속도로)이 독립이라 한쪽 실패가 다른 쪽을 막지 않고,
  원천별 상태는 지금처럼 `collection_runs` trigger로 남는다. 실행 순서는 고속도로 → 공항 → 본문 준비. op별 상한(고속도로 1,200·공항
  900초)과 run 상한 2,160초. run group은 공용 instance에 상한이 이미 있는 `parking`(주차 통계 보관·고속도로 분할 정리와 공유).
- 적대 리뷰 반영(2명, P0 없음): (P1) Manager plane-watchdog `analytics_refresh_lag`가 옛 job 이름을 보고 있었다 — 짝 PR
  kor-travel-docker-manager#682(`highway` run group 상한 제거 포함), 배포 순서는 보고서 §5. (P1) 공항 뒤에 돌던 고속도로의 deadline이
  공항 시간만큼 깎여 끊기면 claim 예약(1,140초)이 최대 19분 남았다 → 고속도로를 먼저, 공항 상한 900초, run 상한은 두 op 상한 합 +
  여유라 서로 깎지 않는다(시험). (P2) in-process의 재시도 대기는 막힌 sleep이라 유가 두 job은 multiprocess로 둔다. 순서 시험의 op 이름을
  이름 순서와 반대로, in-process run worker 장애의 infra 재시도 시험, 별칭 충돌·`job_kwargs` 전달, 옛 job 라벨·옛 job 재시도 안내,
  보고서의 격리 범위(예외만)·288 run 상한 표기·stale 문서를 고쳤다.
- 이미지가 앱 소스(`/app/app`, `.pyc` 0개)를 빌드에서 `compileall --invalidation-mode checked-hash`로 미리 컴파일한다 — 프로세스마다
  하던 앱 모듈 재컴파일을 없앤다(2026-11-24 RT-14). forest에는 Prometheus multiprocess 수집기가 없다(weather의 주 원인과 다름).
- 일반 도구는 `app/dagster/runtime.py`(`SINGLE_PROCESS_EXECUTOR`·`single_process_job`·`consolidated_job`·`escalate_run_tag`)로
  분리했다 — forest를 모르며 kortravelcommon 이관 후보다.
- 기각: op 본문 지연 import(5분 수집에 필요한 모듈만 import해도 CPU 5% 감소), Dagster 밖 장기 수집 프로세스(회수·재시도·이력이
  Dagster run에 기댄다).
- 기대: 5분 수집 프로세스 하루 1,440(정상 cadence) → 288, forest 전체 962 → 약 327. 배포 뒤 하루 run 수·run 시간·부하 평균을 본다.

## 2026-12-11 — 일반 주차장 지도를 화면 범위 조회로(`claude/parking-map-viewport`)

- 관리 화면 일반 주차장 지도에 대구만 보였다. 저장 데이터는 전국 19,697곳(최신 세대)인데, 화면이 목록 API 첫 페이지(ID 순 100곳)를
  지도에 찍었고 그 100곳이 대구였다. 목록의 "100곳 더 불러오기"를 눌러야 다른 지역이 조금씩 늘었다.
- 검색어·선택이 없는 첫 지도는 `ForestMap`의 새 `mode="parking"`(종류 `public_parking_lot` 하나)으로 `/forest/features/places`
  화면 범위 조회를 쓴다(운영 확인: 서울 도심 범위 276곳, 0.7초). 검색 결과·목록에서 고른 주차장은 기존처럼 불러온 목록을 지도에 표시한다.
  검색창·수집 미완 안내·마지막 완료 시각은 첫 지도에도 그대로 둔다.
- 리뷰 반영: 두 지도에 다른 `key`를 줘 모드가 바뀔 때 새로 마운트한다(같은 인스턴스를 쓰면 화면 범위 지도의 전국 클러스터·
  조회 중 상태·내부 선택이 검색 결과 지도에 남았다). 첫 지도에서는 배경 목록 요청의 로딩·오류·첫 페이지 새로고침을 숨긴다.
  화면 범위 조회도 목록과 같은 최신 수집 세대만 보이는지 backend 테스트에 단언을 더했다.
- 한계: 확대(12 이상)한 밀집 범위는 종류당 300곳에서 잘리며 지도에는 잘림 안내가 없다(기존 공용 지도와 같다).

## 2026-12-11 — KRIC "데이터 없음" 역 7일 보류(`claude/kric-no-data-backoff`)

- 12-11 배포 후 첫 KRIC 실행(00:39~01:32Z, 성공)이 저장 0건이었다. 저장본 없는 역·요일이 967개(KRIC 미제공인 대전·대구·김포골드라인 등)
  있고, 이들을 먼저 처리하는데 03 응답이면 대체 조회까지 2회를 써서 시간당 예산 500회가 250개에서 끝났다. 24시간마다 같은 일이
  반복되면 이미 저장된 2,015개 시간표의 갱신이 매일 몇 시간씩 밀린다. 라이브 확인: 인천 1호선 동막은 306행, 대전·대구 역은 두 조회 모두 03.
- 저장본이 한 번도 없는 역·요일이 두 조회 모두 03이면 7일 뒤에 다시 묻는다(`KRIC_NO_DATA_RETRY`). 예전 저장본이 있는 역의 03은
  일시적일 수 있어 그대로 24시간 뒤에 묻는다. 예산 때문에 1차 조회만 하고 멈춘 역은 확정이 아니므로 `pending`으로 남겨 24시간 뒤에 묻는다.
- 리뷰 반영: 보류는 KRIC 조회에만 둔다(부산 humetro는 한 페이지로 세 요일을 받으므로 대상 아님). 보류가 끝난 재확인 967개가 한꺼번에
  돌아와 다시 예산을 먼저 쓰지 않도록, 후보 정렬에서 만료된 저장본 갱신 뒤에 둔다. 강제 재조회는 attempt 행을 되돌리거나 지운다(data-model 0037).
- 배포 직전에 예산 소진으로 대체 조회 없이 `no_data`로 남은 행(실행당 최대 1개)은 7일 보류된다. 영향이 작아 마이그레이션하지 않는다.
- 마이그레이션 없음. 배포 후 확인: 다음 실행들의 `stored_snapshot_count`가 0보다 큰지, 하루 뒤 `no_data` 재조회가 사라졌는지.

## 2026-12-10 — 관리 화면 전체 다듬기(`claude/admin-ui-polish`, PR #363)

- 관리 화면 공통 시각 규칙을 `app/admin-polish.css`(utilities 다음 `admin` 레이어 + 레이어 밖 도메인 규칙)로 모으고 셸 루트 `.ktt-admin` 아래에만 건다. 관리 화면의 대화상자·팝오버(portal)는 `body:has(.ktt-admin)`로 같은 규칙을 받는다. 공개 유가 화면·`/public`·parking-radar 화면은 바뀌지 않는다.
- 레일 열 배경을 본문 끝까지 잇고, 상단 바 제목 위계·동작 버튼 크기·본문 컨트롤 36px(지도 필터 패널 30px)·카드·표·오류 상자·숫자 요약 줄바꿈을 맞췄다. 탭·보기 전환은 segmented 하나로 통일했다.
- **의도한 기능 제거:** 비행·공항 화면의 주차장별 원그래프(`@kor-travel/parking-ui/parking-charts`의 `ParkingAvailabilityCharts`, 197418ce·resume 2026-11-13의 파이/P번호 동심원)를 지웠다. 같은 주차장 요약 카드가 바로 아래에 중복돼 있었고 260px 원 5개가 화면 대부분을 차지했다. 대신 주차장마다 잔여/전체·잔여 비율 막대·사용 면수·관측 시각을 한 카드에 둔다. 면수 검증은 원그래프와 같은 `parkingCounts`(이를 위해 parking-ui `exports`에 `./parking-chart-model`을 더했다)를 쓰고, 검증 실패는 "주차면 수치 확인 필요", 미래 관측은 "관측 시각 확인 필요"로 적는다. 상단 "확인된 잔여 주차면" 합계도 유효한 카드만 더한다. `/parking`의 parking-radar 원그래프는 그대로다.
- 레일 브랜드는 `교통`을 유지한다(워드마크 제거 결정과 e2e 계약). design.md를 이에 맞췄다.

## 2026-12-10 — 고속도로 소통 집합 급감 방어(`claude/krex-flow-shrink-guard`)

- KREX 0405(소통 전체 목록)가 12-10 06:10~07:03, 10:06~10:52(KST)에 `count`와 목록이 일치하는 1~3행 응답을 냈다
  (평소 약 8,356행, 그 1행의 기준시각은 04:59). 완결 증거가 있는 원천은 재확인하지 않아 성공으로 저장됐고,
  `update_traffic_current`가 빠진 구성원을 지우므로 current 소통 집합이 1행으로 줄어든다(코드 경로로 확인, 당시 화면은
  보지 못함). 그동안 고속도로 지도·current export의 소통이 거의 비었을 것이다.
- 소통도 돌발처럼 완결 여부와 상관없이 직전 기준과 비교한다. 기준은 current 집합 상태의 `member_count`(받아들인
  마지막 집합 크기, 없으면 원본 건수)다. 25% 미만이면 한 번 다시 조회하고, 회복되지 않으면 두 응답이 같은 건수로
  완결이어도 받지 않는다(KREX가 같은 1행을 45분 반복). 실패로 남겨 마지막 집합을 유지하고 수집 상태에 드러낸다.
- 탈출구: 소통이 6시간 넘게 성공하지 못했으면 급감도 한 번 재조회해 두 완결 응답이 같은 건수일 때 받는다. 실제로
  줄어든 집합(VDS 철거·좁은 필터의 구간 감소)이 영구 실패로 갇히지 않고, 장애 직후 1행 응답 한 번은 재조회로 거른다.
  12-10 KREX 급감 구간은 최장 약 2시간이었다. 기준이 없는 첫 실행도 두 완결 응답의 같은 건수로 받는다.
- 실패 코드는 `TRAFFIC_FLOW_SHRANK`다. "마지막 집합 유지"는 current(`FOREST_MAP_CURRENT_ENABLED=true`, 운영 기본)
  이야기이며, 꺼진 배포는 실패 기록만 남고 기준은 최신 원본 건수다.
- 0건 완결 응답은 기준이 없거나 탈출구 상태에서 두 번 연속이면 받는다(main과 같은 수용, 돌발 0건 거부와는 다르다).
- 한계: 기준의 25% 이상인 잘린 완결 응답(예: 8,356 중 2,100행)은 여전히 받는다. 이번 사고(1~3행)를 막는 최소 변경이다.
- 같은 `updated_at`이 반복되는 원천 정체(12-10 09:21~09:55 등)는 이전 관측 유지가 맞아 바꾸지 않는다.

## 2026-12-10 — KRIC 시간표·김포 비행편 수집 복구(`claude/kric-kac-collection-fix`)

- KRIC 시간표는 12-03 이후 성공 0건이었다. KRIC가 자료 없음(03)을 `body` 키 없이
  `{"header":{"resultCnt":0,"resultCode":"03",...}}`로 주기 시작해 `python-kric-api`가 이를 서버 오류로 올렸고,
  12-10 운영 원장에서는 실행마다 공항철도 역(A01~A07) 토요일 조회가 연속 3회 실패해 그 실행이 멈췄다(실패한 역·요일은 24시간 뒤 다시 대상). 라이브러리 #17(`e6765c20`)이 응답이 header뿐이고
  건수 0일 때만 자료 없음으로 구분한다.
- 김포 비행편 조회는 `KAC 출도착 페이지에 중복 항공편이 있습니다.`로 매번 실패했다. KAC는 같은 예정시각 행의
  순서를 페이지마다 다르게 정해 페이지 경계에서 행이 반복되고 다른 행이 빠진다(12-10 출발 1편·도착 3편 누락).
  `numOfRows`는 100이 상한이다. 라이브러리 #19(`3c371d3c`)가 `from_time`/`to_time` 예정시각 구간을 이어 읽고
  구간 총건수 연속성·합계·중복으로 누락을 실패로 남긴다. 운영 컨테이너에서 새 코드를 메모리로만 바꿔 KAC 14개
  공항 12-10·12-11 전부 성공(김포 237·239편, 제주·김포 호출 8회).
- backend는 두 라이브러리 핀만 올린다. 마이그레이션·설정 변경 없음.
- 고속도로: 교통량 공백(최대 3시간 50분)은 KREX 쪽이다. 같은 `updated_at`이 반복되거나 응답이 1~3행뿐인 구간에
  수집은 성공으로 기록되고 이전 관측을 유지한다. 사고 정보 부분 실패(조회 중 총건수 변경·빈 목록 보류)는 약 5%다.


## 2026-12-09 — 공개 주유소 상세 재배치(`claude/fuel-detail-polish-20261209`)

- 주소 공유·주소 복사·길찾기는 상세 본문 맨 위의 아이콘 알약(39px)이다. 길찾기 목록은 네이버지도·카카오맵·Google 지도·마이현대다. 네이버지도는 모바일에서 앱, PC에서 웹을 연다. 마이현대는 장소 링크를 휴대폰 공유창에 보내고 사용자가 앱을 고른다.
- 품질인증은 주유소 이름 옆 아이콘이고 누르면 설명이 나온다. 목록의 이름 옆에도 표시한다.
- 맨 아래 주유소 정보는 주소·전화·편의시설·인증(품질인증·전산보고)을 한 카드에 모은다. 주소는 한 번만 보인다.
- 순위 응답의 `ranked_stations`에 `is_kpetro`를 더한다. backend를 먼저 배포하지 않으면 순위 목록에 아이콘이 나오지 않을 뿐 다른 동작은 같다.

## 2026-12-08 — 공개 유가 화면 다듬기(`claude/fuel-ui-polish-20261208`)

- 공개 지도 배치: 지도 출처는 접힌 ⓘ로 시작하고 축척은 그 왼쪽, 현재 위치는 왼쪽 아래, 지도 도구 메뉴는 현재 위치가 있던 왼쪽 위에 둔다.
- 위치 이동은 목록 행(24px)과 상세 머리글(31px) 맨 왼쪽의 동그라미다(터치 44px). 버튼에 팔레트의 파랑·초록·황갈 색을 입힌다. 이동하면 직전 위치(화면 안에 현위치 점이 있으면 현위치)와 주유소를 함께 담고 필요할 때만 축소한다.
- 상세의 가격 분포 버튼은 30일 유가 제목 오른쪽의 24px 알약이다(터치 44px).
- 목록 접기는 외곽 없는 16px 아이콘이다(터치 44px).
- PC(1024px 이상)의 주유소 목록은 최대 720px 폭으로 가운데에 둔다.
- 주유소 상세는 이름·가격을 크게 하고 반복 가격 원을 빼며, PC에서는 내용 높이만큼만 차지한다.
- 서버가 나눠 보낸 지도가 나타나기 전까지 빈 화면 대신 "화면을 불러오는 중…"을 보인다.
- 640px 이하 주유소 순위 행은 가격 아래에 거리를 두어 이름 폭을 넓힌다.
- 640px 이하 범위 요약은 주유소 수를 화면 읽기 프로그램에만 남겨 390px에서 유종마다 한 줄이다(320px은 두 줄까지).
- 공개 지도의 지역 카드만 안쪽 여백·줄 높이를 줄여(5유종 약 138→108px, 최소 44px) 지도를 덜 가린다. 관리 화면은 그대로다.

## 2026-12-07 — 공개 유가 지도 조작 버튼과 주유소 상세

- 현재 위치는 왼쪽 위에서 찾고, 통계·최저가순·지역 이동은 오른쪽 위 도구를 펼쳐 사용한다. 오른쪽 아래의 확대·축소 버튼은 각 22px다.
- 지도와 목록에서 여는 주유소 상세는 두 영역보다 위에 표시하며, 이름 아래에 유종 약칭·가격·등급을 한 줄로 표시한다.
- 첫 화면의 위치·지도 도구 버튼은 브라우저가 입력을 처리할 수 있을 때 켜진다. 위치 권한은 사용자가 위치 버튼을 누를 때 요청한다.
- 목록 행의 핀 버튼과 주유소 상세의 ‘지도 중심으로 이동’ 버튼은 현재 배율을 유지하면서 해당 주유소를 지도 한가운데에 표시한다. 목록에서 이름을 누르면 상세를 열고, 상세에서 이동하면 팝업이 닫혀 지도가 보인다.

## 2026-12-07 — 공개 유가 지도 최저가순 목록

- 일반 지도의 중심과 표시 영역을 기준으로 주유소를 조회한다. 반경 5km와 넓은 지도 범위를 구분하고, 묶음 마커와 별도로 전체 가격 순위를 페이지로 읽는다.
- 첫 화면에서 정렬을 켜고 목록은 접을 수 있게 한다. 주소 공유·복사와 길찾기는 기본 주유소 상세의 마지막에 둔다.

## 2026-12-04 — 고속도로 반복 관측 무쓰기·current 집합 표(`claude/highway-unchanged-no-rewrite`, 0058)

- 배포 뒤 실측(odroid 읽기 전용, `kor_travel_geo`의 `pg_stat_statements` forest dbid): ① 반복 관측 확인 UPDATE(유일 키 IN)
  126회·50,400행·WAL 58.9 MB(행당 1.17 KB, 약 50분) — 원천이 멈춘 주기마다 8,400행 × 1.2 KB ≈ 10~12 MB, 하루 최대 약 3.4 GB.
  `_legacy` UPDATE 260만 회 중 HOT 796. 읽는 곳 없음(원본은 응답 본문 35일, 마지막 확인은 current 집합 상태). ②
  `highway_traffic_current` UPDATE 1,826만 회 HOT 0 — 매 주기 새 세대 uuid를 모든 행에 쓰는데 그 열이 인덱스(26 MB, 사용 1회)에 있다.
  upsert 문장은 주기당 21회·8,400행·WAL 11.9 MB·DB 시간 약 6초(run 18768 차이). 운영 단계 시간 30~85초의 나머지는 400행 VALUES 문장을
  매번 새로 컴파일하는 Python 비용으로 본다. ③ 원천 정체: 06:59~07:45Z 응답 본문 `updated_at`이 모두 15:52 KST(06:52Z) 한 값 —
  KREX 쪽이다(05:15~06:12Z에도 14:09 KST로 같은 현상, 배포 전). 수집기는 본문 최대값을 그대로 저장했다.
- 변경(0058): 반복 관측은 관측 이력에 쓰지 않는다(세기만). 이력 행의 `collected_at`·`collection_run_id`는 처음 저장(또는 값 정정)
  시각·실행. current 표는 집합 그 자체 — 행 `generation` 열·인덱스 둘 삭제, `carried` 열, `fillfactor 70`. 관측 시각이 같고 정정도
  없으면 그 구성원을 읽지도 쓰지도 않는다. 새·바뀐 구성원만 이력에서 읽어 한 문장 executemany로 upsert, 빠진 구성원은 지우거나
  (격리 행 수 이하·나이 안이면) `carried`로 남긴다. 내보내기의 항목 `collected_at`은 `carried`가 아니면 집합 확인 시각(예전과 같은 뜻).
- 기대(원천 정체 주기): 이력 UPDATE 0·current 쓰기 0(예전 각 약 10~12 MB WAL). 새 관측 주기: current 8,400행 갱신이 HOT 가능
  (보조 인덱스 없음) — 행당 WAL 1.40 KB → 수백 바이트 예상.

## 2026-12-04 — Common py 0.1.0.dev4 핀(주소 갱신 sensor `has_work` count 전환)

- PR #345 후속 제안 4의 Common 몫(kor-travel-common #107, 머지 `ebae0766`)을 받는다. `has_work`가 `LIMIT 1` nested loop(원천 행마다 entries PK probe) 대신 `count(*) > 0` hash join으로 원천을 비교한다. 술어·반환 같음, 코드·migration·인덱스 변경 없음.
- 운영 실측(odroid `pg_stat_statements`, 11-17~12-04): `has_work` 2,154회·평균 4,136 ms·회당 48,302 블록(하루 약 520초). 같은 SQL EXPLAIN 교대 4회: 0.89~2.14초·49,455 블록 → 0.17~0.35초·8,520 블록. 기대: 회당 약 4.1초 → 약 0.3초, 하루 약 520초 → 약 40초.
- 변경: `backend/pyproject.toml`·`uv.lock` Common 핀 `aefdc869`→`ebae0766`(0.1.0.dev4), CI Python policy ref를 Common release 기록 PR(#108, registry ref·packageTree 고정)로. `test_health_cpu_contract.py`의 `http_health.py`·`build_bytecode.py` digest는 dev3와 같아 그대로다.
- 배포 영향: `reference_payload_fingerprint`가 kor-travel-common 배포 정체성을 포함하므로 배포 뒤 T3 reference 산출물이 한 번 재생성된다.

## 2026-12-04 — 고속도로 관측 이력 하루 분할·보존 정리(`claude/highway-traffic-partitions`, 0056·0057, 0055 위에 쌓음)

- 근거(odroid 읽기 전용): `highway_traffic_snapshots` 38 GB·2026-10-14부터 지운 적 없음(`n_tup_del` 0), 최근 하루 88만~113만 행. PG 볼륨
  80%(NVMe, 남은 190 GB). DELETE 보존은 같은 양의 WAL·FPI를 다시 쓰고 VACUUM이 매번 인덱스 전체를 훑으며 파일이 줄지 않는다(오래된 행이
  파일 앞쪽). 0055 뒤에도 옛 행 공간(약 26 GB)은 표 다시 쓰기 없이는 돌아오지 않는다. `highway_incident_snapshots` 1 GB·
  `raw_api_responses`의 고속도로 응답 1.45 GB도 지운 적이 없다.
- 0056(온라인, 0055 코드 호환): 기존 표에 `CHECK (observed_at < T) NOT VALID`(T = 72~96시간 뒤 UTC 자정, 기존 행의 가장 늦은 관측 다음
  자정보다 앞서지 않음, 잠금 5초 × 재시도) → `VALIDATE`(표 한 번 읽기, 쓰기 안 막음). T가 지나도록 0057을 미루면 수집 INSERT가 실패한다
  (0057은 T가 1시간 안이면 새 T로 다시 한다).
- 0057: ① FK 둘(`highway_traffic_current.snapshot_id`, `collection_run_id` → `collection_runs` — 모든 forest 수집기의 표를 잠근다) 삭제를
  잠금 5초 × 최대 24번 재시도로, `DROP INDEX CONCURRENTLY ix_highway_traffic_collection_run_id`(248 MB, 사용 0). ② 전환 문장
  (`statement_timeout 30s`, `lock_timeout 5s`, 55P03이면 5초 뒤 다시 최대 24번): 기존 표 인덱스 정의(`pg_get_indexdef`)와 FK 0을 먼저
  확인(다르면 예외 — ATTACH가 인덱스를 잠근 채 만들지 않게), 이름 바꾸기·같은 열 분할 부모·`FROM (MINVALUE) TO (T)` ATTACH(읽기·인덱스
  생성 0)·7일치 하루 분할·일련번호 소유 이전. 부모에는 기본키가 없고 유일 키가 행을 식별한다.
- 수집: 반복 확인·값 정정 UPDATE를 유일 키로(정정은 batch당 executemany). 분할보다 오래된 관측(보존보다 오래 멈춘 센서)은
  `traffic_expired_rows`로 세고 넣지 않는다(동작 변경: 35일 넘게 멈춘 센서는 이력·current에서 빠진다). 미리 만든 분할보다 먼 미래
  관측은 `traffic_out_of_range_rows`로 세고 current 갱신을 건너뛰며(마지막 정상 집합 유지) 실행을 부분 성공(격리)으로 남긴다.
- `highway_retention_job`(매일 04:20 KST, run group `highway` — 운영 공용 instance에 상한 1 설정 확인): 고아 분할 표(떼었지만 못 지운 표·
  붙이지 못한 빈 표) 지우기, 7일치 분할 미리 만들기(빈 표 + ATTACH), 상한 ≤ 지금−35일 분할 `DETACH … CONCURRENTLY` + DROP(기존 표도
  T+35일에 통째로), T가 지난 기존 표 `autovacuum_enabled=false`, 돌발 `collected_at` 100일·고속도로 원본 응답 소통 35일·돌발 100일 묶음
  삭제(예산 240초). 분할 끝이 2일 안이면 실패, DDL 건너뜀·예산 초과는 partial.
- 동작 변경: 통계 `days` > 35의 시작 경계 5분 미만은 원본이 없어 다음 경계부터 센다(5분 집계는 남는다). 사전 집계가 비었을 때의 원본
  직접 집계(`forest_statistics.py` fallback)는 35일까지만 원본이 있다.
- downgrade는 운영 롤백이 아니다(모든 분할 행을 한 표로 옮기는 동안 잠금. FK는 NOT VALID, 실행 인덱스는 transaction 밖 CONCURRENTLY).
  운영 롤백은 stamp 0055 + 하루 분할마다 `(id)` 인덱스(0055 코드는 id로 UPDATE한다) + 분할 유지 job이 멈추므로 DEFAULT 분할(PR 본문).
- 검증: 로컬 PG18 데이터 있는 0055 → head·`check`(분할은 `include_name`으로 제외)·downgrade·재 upgrade, 미래 관측이 있는 기존 표의 T 보정,
  별도 schema로 분할 만들기·떼기·고아 지우기·autovacuum 끄기 시험.
- 재리뷰 반영: 0057 FK 두 개를 따로 commit하는 문장으로(첫 FK의 `highway_traffic_current` 잠금을 둘째의 `collection_runs` 재시도 동안
  쥐지 않게). 미래 관측은 분할 끝이 수집 시각에서 1일보다 가까울 때(분할 유지 실패)만 current를 멈추고 부분 성공, 아니면 그 행만 뺀다.
  기존 표 autovacuum 끄기는 anti-wraparound를 막지 않는다(xid 나이 약 3,500만이라 T+35일 전에 문턱에 닿지 않음). 배포는 창 B(`5835aa81`,
  main HEAD 아님) → C0(0055) → C1(0056 온라인) → C2(0057, 48시간 안) — [runbook](runbooks/deployment.md).

## 2026-12-04 — 고속도로 관측 행의 항목 원본 제거(`claude/highway-drop-raw-item-json`, 0055, 0054 위에 쌓음)

- 근거(odroid 읽기 전용): `highway_traffic_snapshots` 표본(0.05%, 17,862행) 평균 행 743바이트 중 `raw_item_json`(JSONB)이 580바이트(78%).
  행이 2 KB보다 작아 TOAST·압축 없이 heap에 들어가므로 heap 26 GB 중 약 20 GB다. 같은 원본이 실행마다 `raw_api_responses.body_text`의
  `items`(같은 `_provider_json(item)`, 같은 transaction)에 있다 — `krex_traffic_flow` 응답 6,526개가 TOAST 압축으로 1.28 GB(1/16).
  운영 대조: 최근 실행·약 4주 전 실행(run 6014)에서 관측 행 표본 200·300개의 `raw_item_json`이 모두 그 실행 응답 본문 항목과 같았다.
  코드는 이 열을 읽지 않는다.
- 변경(0055): `ALTER TABLE ... DROP COLUMN IF EXISTS raw_item_json`(카탈로그만, ACCESS EXCLUSIVE 순간·`lock_timeout 60s`). 수집은 값 열만
  비교·저장한다 — 저장하지 않는 원천 필드만 바뀐 응답은 값이 같은 반복 관측처럼 확인(수집 시각·실행)만 갱신한다(원본은 응답 본문에 있다).
  downgrade는 빈 JSONB 열을 즉시 되살린다.
- 합성(postgres:18, 0054 뒤 인덱스, 8,410행 묶음·CHECKPOINT 뒤): WAL 행당 1.5 → 0.83 KB, 92~112 ms. heap 1,334 → 284 MB(4.7배).
  운영 기존 행의 공간은 그대로다(표를 다시 쓰지 않는다 — 배포 직후 디스크 효과 0). 보존 분할(0056·0057)이 기존 표를 통째로 지울 때
  돌려받는다.
- 리뷰 반영: 배포 전 전수 대조(`ix_highway_traffic_collection_run_id`로, 0057 전에만 가능) — 관측 행이 있는 실행 4,312개 중
  `krex_traffic_flow` 200 응답이 없는 실행 0·`collection_run_id` NULL 행 0(200 응답 5,615개, 최근 하루 고속도로 run 168·응답 133 — 응답이
  없는 run은 행도 쓰지 않았다). 반복 확인 UPDATE가 행의 실행을 마지막 확인 실행으로 옮기므로 그 실행 응답에 관측이 있다. 원본 응답은
  0057 뒤 35일만 남는다(그보다 오래된 기존 표 행은 원본 없음). DROP COLUMN은 `lock_timeout 5s` × 최대 24번 재시도.
  하루 행 수는 최근 7일 88만~113만(평균 63만은 초기 포함).

## 2026-12-04 — 고속도로 관측 유일 키 시간 우선(`claude/highway-unique-reorder`, 0054)

- 근거(odroid 공용 PostgreSQL 18.6 `kor_travel_forest`, 읽기 전용): 고속도로 수집 한 번은 같은 `observed_at` 하나로 8,410행을
  넣는다(최근 실행 3개 모두 관측 시각 1종, identity 18자). 유일 키 `(source, identity_key, observed_at)` 4.2 GB(35.6M회 사용)는 identity마다
  자기 구간 끝에 한 항목씩 붙어 한 실행이 서로 다른 leaf 약 8,400개를 고친다 — checkpoint(15분, `wal_compression=off`) 뒤 첫 수정마다
  8 KB full-page image. `ix_highway_traffic_observed`(272 MB, 2,225회)는 시간 우선 유일 키·`ix_highway_traffic_statistics_observed`가 대신한다.
- 변경(0054): `CREATE UNIQUE INDEX CONCURRENTLY uq_highway_traffic_snapshot_tf (source, observed_at, identity_key)` → 한 DO 문장에서
  옛 제약 DROP + `ADD CONSTRAINT uq_highway_traffic_snapshot UNIQUE USING INDEX`(이름 유지, ACCESS EXCLUSIVE 순간) →
  `DROP INDEX CONCURRENTLY ix_highway_traffic_observed`. 잠금 대기 60초 상한·문장 상한 없음, invalid 잔재 재생성, 오프라인 SQL 지원.
  코드 질의는 그대로다(기존 행 조회는 세 열 모두 등호).
- 합성(postgres:18, 8,410 identity × 200회 = 168만 행, 0053 뒤 인덱스 구성, 매번 CHECKPOINT 뒤 8,410행 한 묶음): WAL 행당 8.7 KB·
  350~370 ms → 1.5 KB·124~206 ms. 유일 인덱스 147 → 126 MB(무작위 분할로 반쯤 빈 leaf가 없어진다).
- 리뷰 반영: 제약 교체는 DO 블록 안에서 `lock_timeout 5s`로 시도하고 못 잡으면 그 시도만 되돌려 5초 뒤 다시(최대 24번) —
  ACCESS EXCLUSIVE 대기 줄 뒤에 수집 INSERT가 오래 서지 않게 한다. 운영 CIC는 40~120분(4코어 A55, NVMe), PG 볼륨 80%(남은 190 GB).
  배포 뒤 측정은 `pg_current_wal_lsn` 차이(weather WAL이 대부분)가 아니라 `kor_travel_geo`의 클러스터 `pg_stat_statements`를 forest
  dbid로 걸러 `INSERT INTO highway_traffic_snapshots`의 wal_bytes/rows(기준 6.95 KB)·wal_fpi/rows(기준 0.89)로 본다.
- 롤백은 `alembic stamp 0053_hot_scan_indexes`(0053 코드는 같은 이름 제약·등호 조회만 쓴다). downgrade는 38 GB CIC 두 번이라 운영 금지.

## 2026-12-03 — 죽은 `ForestDashboard`·대시보드 캐시 키 삭제

- `components/forest-dashboard.tsx`는 2026-10-24부터 어느 경로에도 그려지지 않았다(운영 홈으로 대체). 그것만 쓰던
  `components/forest-bar-chart.tsx`도 함께 지운다.
- 캐시 키 `kor-travel-forest-dashboard-v1/v2`를 쓰는 코드가 없어졌으므로 `admin-shell.tsx`의 로그아웃·로그인 화면 정리
  (`clearDashboardCache`, `onSubmit`, `useEffect`)도 지운다. 로그아웃은 그대로 스크립트 없이 동작하는 POST 폼이다.
- 시험: `admin-shell-menu.test.tsx`는 POST 폼 검사만 남기고, live `forest-admin.spec.ts`의 "늦게 저장된 통계 캐시" 시험과
  로그아웃 시험의 sessionStorage 단언, 격리 `weather-visual-parity.spec.ts`의 같은 단언을 뺐다.
- `admin-shell.tsx`는 #337도 고쳐 그 브랜치 위에 쌓았다가, #337 머지(434a8b58) 뒤 main으로 base를 바꿨다.

## 2026-12-03 — 공항 주차장 격리 E2E(parking-admin)를 PR CI에 올림

- `forest-admin-isolated-e2e.yml`에 `parking-admin` job 추가: 관리 앱 + 루트 `frontend/` 공개 주차장 앱을 빌드해 127.0.0.1:12305·
  12356에 띄우고 `npm run test:e2e:parking`(Chromium·Firefox·터치 2 project). Firefox는 이 job에서만 설치한다(브라우저 캐시 키 분리).
  공개 앱 빌드는 npm ci 포함 약 2분이라 공개 경로 시험을 건너뛰지 않았다. workflow 경로 필터를 `frontend/src/**` → `frontend/**`로 넓혔다.
- 낡은 spec 갱신(UI는 그대로): 분석 히트맵 수치 표는 "시간대별 수치 표" 접힘 안 — 보이는 차트(`시간대별 잔여면 히트맵`)로 확인하고
  표는 펼친 뒤 검사 · 하루 흐름·이력 선은 2026-11-13부터 ECharts canvas(SVG `daily-overlay-line`·`.history-line` 없음) → 날짜 토글 7개 +
  canvas 크기 · 옛 `.rail` → 공통 admin shell `admin-shell-header` · 날짜 단추 locator가 "주차 자료 갱신 안내" popover와 겹쳐 `:not([aria-label])`.
- 알려진 UI 결함(test.fixme 3, 리포트만): ① 관리자 `/parking` 과거조회(320px 문서 폭 1842px)·일별 흐름 4배 축(414px 4770px)에서 차트가
  page-shell·탭·지도 필터 막대까지 넓힌다(공개 앱 `/history` 320px는 0) — 달력 Portal 시험. ② ①의 여파로 이력 로딩 중(차트 unmount)
  필터 막대가 두 줄로 접혀 날짜 단추·달력이 40px 내려가, 800ms 지연 + 좌표 클릭에서 21일 대신 14일이 눌린다 — 빠른 연속 선택 시험.
  ③ 414px 요금계산 입차·출차 datetime 입력이 27px 넘침(Chromium·Firefox) — 네 뷰 414px.
- 검증: WSL 컨테이너(Playwright 1.65) 4 project 34건 → 24 통과·8 fixme skip·414px 2건은 위 ③으로 fixme.

## 2026-12-03 — 주소 갱신 격리 E2E를 loopback fixture로 PR CI에 올림

- `address-refresh.spec.ts`(17)·`address-refresh-native-retry.spec.ts`(1)는 BFF가 서버에서 관리 API·Dagster를 직접 불러 opt-in으로만
  남아 있었다. 새 `e2e/fixtures/address-refresh-fixtures.mjs`가 가짜 관리 API(24302)와 가짜 Dagster GraphQL(24102, 주소 갱신 고정
  문서 3개·멱등 예약·`/__reset`)을 127.0.0.1에만 띄우고, 기존 `native-delay-proxy.mjs`(24602)가 그 앞에서 첫 예약을 12초 늦춘다.
- CI: `forest-admin-isolated-e2e.yml` shard 1에서 같은 빌드를 `127.0.0.1:24305`로 한 번 더 띄우고(upstream = fixture, 관리 토큰은
  실행마다 무작위) worker 1로 순차 실행. 운영·외부 주소는 어디에도 주지 않는다.
- spec 갱신: 로그인 암호 env를 다른 격리 spec과 같은 `E2E_FOREST_UI_PASSWORD`로, 예약을 만드는 두 시험은 fixture 큐를 먼저 비운다.
  UI·BFF 코드는 그대로다.
- 검증: WSL 컨테이너(Node 26.13.1·Playwright 1.65) 18/18 통과(55초).

## 2026-12-03 — HOT-SCAN: 공용 PostgreSQL 반복 순차 탐색·고속도로 INSERT 쓰기 증폭(`claude/hot-seqscan-indexes`, 0053)

- 근거(odroid 공용 PostgreSQL 18.6 `kor_travel_forest`, 읽기 전용 — `default_transaction_read_only`·EXPLAIN만, `pg_stat_statements`
  초기화 2026-11-17): `collection_runs` seq scan 22,319회·3.4억 행(표 1.8만 행). 원인 문장은 Dagster 회수
  `reconcile_collection_runs`(`id > :c AND status = 'running' AND orchestrator_run_id IS NOT NULL ORDER BY id`, 36,093회·65.9 ms·회당
  388블록 — 운영 EXPLAIN Seq Scan)와 교통 상태 실행 중 목록(LIKE 접두 + running, Seq Scan). status 인덱스가 없었다.
  trigger별 마지막 시작(43,676회)은 `started_at` 인덱스를 거꾸로 읽으며 다른 trigger를 걸렀다(드문 trigger는 끝까지).
- `highway_traffic_snapshots` 38 GB(heap 26·인덱스 12 GB, 8개): INSERT 400행 문장 평균 672 ms·16일 WAL 103 GB(행당 7.1 KB)·
  dirtied 2천만 블록. 트리거 없음(FK 1개 — `collection_runs` KEY SHARE 검사 3,837만 회, 기본키라 싸다). 원인은 시간이 첫 열이 아닌
  인덱스의 FPI: `(source, identity_key, observed_at)` 유일 4.2 GB, `(conzone_id, observed_at)` 949 MB(사용 0), `(route_no, observed_at)`
  482 MB(사용 0, 앞 두 열이 같은 통계 인덱스와 중복), `(route_no, observed_at, direction)` 3 GB(사용 24). 노선 조건 공개 질의는 운영
  계획상 `ix_highway_traffic_statistics_observed`를 쓴다.
- 변경(0053, 모두 CONCURRENTLY·`lock_timeout 60s`·`statement_timeout 300s`·invalid 재생성·오프라인 SQL 지원): `collection_runs (status, id)`·
  `(trigger, started_at)` 추가, `ix_highway_traffic_conzone_observed`·`ix_highway_traffic_route_observed` 삭제. 실행 중 조건은
  `COLLECTION_RUN_RUNNING` literal로 내 generic plan에서도 새 인덱스를 고른다(바인드 변수면 generic plan이 기본키를 끝까지 훑음 — 합성 372블록).
- 합성 측정(postgres:18, shared_buffers 128 MB, 고속도로 160만 행·인덱스 596 MB, 실행 1.8만 행): 회수 질의 Seq Scan 311블록 → Index Scan
  3블록, 실행 중 목록 314 → 9, 드문 trigger 마지막 시작 292 → 4블록. 고속도로 4,000행 묶음(매번 CHECKPOINT 뒤, 운영 5분 주기와 같다):
  230~258 ms·WAL 행당 10.3~11.3 KB·FPI 6,249~6,738 → 125~169 ms·7.5~8.9 KB·4,189~5,349.
- 후속 제안(이 PR 밖): ① 유일 키를 `(source, observed_at, identity_key)`로 바꾸면 같은 합성에서 62~103 ms·행당 1.1 KB·FPI 11~16
  (`ix_highway_traffic_observed`·route 통계 인덱스도 함께 정리). 운영 38 GB 표에 유일 인덱스 CONCURRENTLY 재생성(수십 분, 임시 4 GB+)이라
  별도 배포 창. ② `fuel_price_snapshots.raw_item_json`(4.4M 행·heap 4.8 GB)은 주유소 원본 `item.raw` 전체를 유종마다 복사한다
  (주유소 표에도 같은 원본). 가격 행에는 NULL·주유소 원본 이력은 `(station, sha256)` 중복 제거 별표로 — 보존 정책 결정이라 제안만.
  ③ `ix_fuel_prices_product_observed`·`product_collected`·`station_collected`(0회, 211 MB)도 쓰기 증폭 후보. ④ reverse-address
  `has_work`(kor-travel-common, 2,067회·평균 4.1초·회당 4.8만 블록)는 LIMIT 1 nested loop가 할 일이 없을 때 목표 1.4만 개를 모두 probe한다
  — fuel_stations seq scan의 가장 큰 호출자다. common에서 hash anti-join이 되게 고쳐야 한다. ⑤ `highway_traffic_snapshots`·
  `collection_runs`는 보존 정리가 없다(하루 약 93만 행 증가).

## 2026-12-03 — 배포 drain 2단계(긴 run 대기 중 5분 주기 수집 유지)와 code-server `cpus: 2`

- 실측(읽기 전용, odroid): 5분 주기 schedule 공백 11/11이 배포의 code-server 교체와 겹쳤다. 배포가 모든 instigator를 멈춘 뒤
  긴 run(최장 2시간)을 30~50분 기다렸고 그동안 공항·고속도로 수집이 끊겼다. 호스트 CPU 96.5%(4코어).
- `scripts/dagster-forest-quiesce.py`: `pause-long`(연속 tick 간격 15분 이하 schedule과 `--keep`은 두고 나머지 정지)·`drain-long`
  (지금 RUNNING인 instigator가 낸 것이 아닌 active run이 0이 될 때까지, 기본 상한 3시간)을 더했다. 그 뒤 기존 `pause`→`drain
  --timeout 600`. `--location`으로 같은 plane의 weather에도 쓴다. 카탈로그 질의에 `cronSchedule`(Dagster 1.13.24 schema 검증 통과).
- `docker-compose.shared.yml` `dagster-code-server`에 `cpus: 2`(비중은 기본 1024). 공용 daemon·webserver 2048은 Manager가 정본이다.
- 절차: [deployment.md](runbooks/deployment.md) "Odroid 배포 전후 Forest pause·drain·restore".
- 리뷰 반영: 1단계가 5분 수집을 지키는 sensor(`forest_worker_recovery`·공항·고속도로 infra 재시도)까지 3시간 멈추던 것 →
  짧은 schedule의 job만 겨누거나 run을 내지 않는 sensor는 자동으로 남긴다(`targets{pipelineName}`). `drain-long`은 instigator가
  아니라 run의 job으로 짧고 긺을 가른다. 기본 location이 아니면 `--code-server` 필수, snapshot에 code-server를 적고 불일치는 거절.
  `--keep` 모호·STOPPED 검사, 종료 코드 2 = 멈추고 restore.
- 운영 리뷰 반영: `--allow-stopped` → `--expect-stopped NAME`(정확 일치, 이중 pause 보호 유지). snapshot·pause-long·pause는 다른 배포
  도구(`apply-when-ready`·`rollout.py`·`codex-*` unit)가 돌면 거절. drain-long drift·오류는 `RESTORE REQUIRED` 안내.
  code-server `cpus: 2`는 유지(관측 0.1~0.8코어).

## 2026-12-03 — admin 터치·접근성 결함 4건과 도시철도 시간표 새로고침 깜빡임 수정(#336 후속)

- 배경: #336 격리 E2E가 `test.fixme`로 남긴 UI 결함과 리뷰에서 나온 도시철도 시간표 결함을 고친다.
- coarse 포인터 칩 해제 단추 24px → 44px: 공통 `map-controls.css`(@kor-travel/ui 0.2.8)는 `.kt-map-workspace .kt-map-combobox`만 44px로
  키운다. 공통 패키지 수정 전까지 `app/globals.css` coarse 블록에서 해제 단추 44px + combobox·칩 고정 높이 해제(`height:auto`,
  combobox `padding-block:0` → 칩이 있으면 46px). 공통 패키지 쪽 정본 수정 제안은 PR 본문.
- drawer 로그아웃 30px → `pointer-coarse:h-11`(44px).
- 공백 없는 긴 출처 옵션: 옵션 단추가 flex라 글자 노드가 min-width:auto로 넘쳤다 → 이름을 `min-w-0 flex-1 [overflow-wrap:anywhere]` span에 담음.
- 빈 검색 결과 안내: `combobox-empty`를 `role=status aria-live=polite`로 늘 그려 두고 글만 바꾼다(내용과 함께 생기는 live region은 읽지 않는 낭독기가 있다).
- 도시철도 시간표: `revision`이 key에 들어가 60초 자동·수동 새로고침마다 결과를 비웠다(카드 사라짐·펼친 전체 시간표 "표시할 저장 시간표가
  없습니다" 깜빡임·실패 시 이전 결과 없음). `useMetroStationTimetable`이 같은 역·운행 기준의 마지막 성공 결과를 새로고침 중·실패 뒤에도
  유지하고 실패 경고를 함께 낸다(실패 뒤에는 오래된 결과라 "N분 후" 숨김). 역·운행 기준이 바뀌면 버린다. `/rail/metro`는 지도 상세와
  아래 시간표 구획이 `MetroStationDetail`을 두 번 그려 조회·60초 타이머가 두 배였다 → 훅 한 번, `MetroStationSummary` 두 곳이 공유.
- #339가 남긴 map-workspace fixme 7건(3결함)도 고쳤다:
  - `/fuel` 414·768px 상세 닫기 뒤 초점 body: 초점을 목록 행으로 돌린 직후 유가 목록이 다시 그려지며 그 행을 지운다(focusin 행 →
    행 제거 → body, 로컬 재현 2/24). `restoreDetailFocus`가 2초 동안 초점이 body로 떨어지면 같은 장소(`data-place-key`)의
    새 행을 다시 잡는다(사용자가 옮긴 초점은 두지 않음). 재현 조건 반복 60/60 통과.
  - 320×568 확장 + 글자 200% 유가 요약·상세 갱신 상태 잘림: 확장 작업면을 size 컨테이너로 두고 `@container (max-height: 20rem)`
    (rem은 루트 글자 크기라 글자를 키울수록 일찍 접힘)에서 좌표·건수 읽기 줄을 화면에서만 숨겨(낭독은 유지) 지도에 148px을 돌려줌.
  - 확장 지도에서 시간표·비교 anchor가 고정 레이어 아래 대상을 못 드러냄: 고정 레이어·스크롤 잠금을 `:target`이 작업면 밖이
    아닐 때만 건다. 작업면 밖 구획을 따라가면 같은 높이·폭(main 좌우 여백 상쇄)으로 문서 흐름에 돌아와 브라우저가 대상까지
    스크롤하고, "지도 작업면으로"(`.map-route-primary`)로 돌아가면 다시 고정된다. 확장 상태는 유지.
- 주차장 관리 화면 결함 3건(#347이 `test.fixme`로 표시 — #347 머지 뒤 fixme 해제 필요):
  - `/parking` 과거조회·일별 흐름 4배 축이 문서 폭을 넓힘(320px 1842px): `.parking-admin`이 한 열 grid인데 암묵 트랙(auto)이 차트의
    넓은 내용 폭을 따라 늘었다 → `grid-template-columns: minmax(0, 1fr)`. 차트는 자기 스크롤 칸 안에서만 넓고, 로딩 중 차트를 내려도
    폭이 그대로라 필터 막대가 두 줄로 접히며 날짜 단추·달력이 40px 내려가던 것(800ms 지연 시 21일 대신 14일 클릭)도 사라졌다.
  - 터치 달력 오른쪽 0.19px 넘침(위 수정 뒤 드러남): 44px 칸 × 7 = 308px가 320px 끝에 붙고 위치를 기기 픽셀(DPR 2.625)로 반올림해
    320.19px → `history-view.tsx` 달력 PopoverContent `collisionPadding={4}`(공개 앱도 같은 부품).
  - 414px 요금계산 입차·출차 datetime-local(고유 최소 폭 약 228px)이 27px 넘침 → 한 칸 쌓기 기준을 24rem에서 36rem으로, 입력은 칸 폭 이하.
  - Firefox 글자 200% 320px 과거조회 문서 폭 433px(#347 fixme 해제 뒤 CI에서 드러남): "관측 시점 선택" range 입력의 Firefox 기본 폭이
    글자 크기를 따라 360px로 패널(224px)보다 넓었다 → `history-chart.tsx` `.history-point-picker input[type=range] { max-width: 100% }`.
  - 확인: #347 spec을 로컬에 가져와 fixme를 끄고 chromium·chromium-touch 17건 → 15 통과·2 skip(공개 앱 경로). spec은 이 PR에 넣지 않았다.
- CI 격리 E2E 4b 흔들림(공개 유가 지역 이동 기본 선택이 종로구 대신 중구): 지도가 첫 범위를 알리기 전에 "지역 이동"을 열면 지도 중심을
  기본 카메라(전국 127.8, 36.2)로 넘겨 가장 가까운 중구를 골랐다 → URL 카메라(?longitude·latitude)를 대신 쓴다.
- #336이 남긴 `test.fixme("빈 검색 결과를 aria-live로 알린다")`·`test.todo`(갱신 중·실패 뒤 이전 시간표 유지)도 실제 시험으로 바꿨다
  (60초 자동 갱신은 fake interval로, 수동 새로고침 실패·키보드 초점 유지는 jsdom으로).
- 검증: WSL 컨테이너(Node 26.13.1·Playwright 1.65, workers 2) map-combobox·weather-visual-parity·rail-timetables 39건 통과 → main(#338~#343) 병합 뒤 map-workspace·map-content-regressions·map-combobox·weather-visual-parity·rail-timetables·shared-map-ui·forest-user-journeys·journey 164건(격리 gate 켬) 통과(parity `/map 375px`
  1회 흔들림 — "지도 필터" 단추 클릭 경합, 재실행 3/3 통과, 이번 변경과 무관), vitest 935, `tsc --noEmit`, eslint, react-doctor.

## 2026-12-03 — admin 격리 E2E를 현재 UI로 갱신하고 PR CI로 고정

- 배경: 아래 항목(#333)에서 격리 spec을 loopback 전용으로 나눴지만 CI job이 없어 129건이 낡은 채였다.
- 환경: 격리 지도 spec은 실제 SDK 엔진으로 마커를 그린다. `NEXT_PUBLIC_VWORLD_API_KEY`가 비면 `missing-api-key` 대체 화면이라
  마커가 0이다 → 자리표시자 키 `forest-layout-local-fixture`로 빌드(타일은 spec이 막거나 모의). `next start`는 production이라
  `FOREST_UI_PUBLIC_ORIGIN=http://127.0.0.1:12305`가 있어야 로그인 origin 검사를 통과한다.
- 고친 원인(UI는 그대로, spec만): 1024px 미만 메뉴·로그아웃은 "메뉴 열기" drawer · 640px 이하 지도 필터는 "지도 필터" 뒤에 접힘 ·
  지도 보기는 z7에서 `product_codes`를 보내지 않음 · 상세 닫기 초점은 상세를 연 컨트롤로 · 위치 근거는 "장소 위치의 근거" popover ·
  `/map`은 주유소 없음 · 타일 실패 안내 "지도 타일 오류 · 목록 보기" · 빈 목록은 건수만 · 버스는 목록 보기 터미널 검색+연결 목록,
  "지금 이후만" 기본 · 공항 자동 조회 · 도시철도 `/rail/metro`(저장 역 목록 + `rail/stations/{id}/timetable`, 마커는 노선 배지·이름) ·
  일반철도 공통 Select·단일 역 combobox · Dagster 화면의 여러 경고 중 조회 경고만 · 375px에서 안내 popover 닫힘 애니메이션 뒤 Escape.
- 지운 시험 25(기능이 사라짐): dashboard-resize 1·tab-overflow 5·weather-inspector 통계 3·shadcn-ui 교통 현황 탭 1(2026-10-24부터
  안 그리는 `ForestDashboard`. 죽은 `components/forest-dashboard.tsx` 삭제는 후속 — admin-shell 캐시 키 정리와 함께),
  rail-timetables 14(옛 `/rail` 체크박스·일괄 `rail/timetables` 화면), ui-first-release 1("입력 전 버스 목록 요청 없음" — 지도용
  터미널 목록을 미리 읽는다). 지운 rail-timetables의 상태 안내는 `metro-station-detail.test.tsx`에 단위 시험으로 옮겼다(unlinked·
  not_collected·day_unresolved·빈 stored·calendar_unavailable·조회 실패). 옮기지 못한 것 — 갱신 중·갱신 실패 뒤 이전 결과 유지 —는
  **실제 회귀**라 `test.todo`로 남겼다: `MetroStationDetail`이 `revision`을 응답 key에 넣어 60초 자동 갱신·새로고침마다 결과가
  비고(로딩 깜빡임, 행선지 카드 사라짐, 펼친 전체 시간표가 "표시할 저장 시간표가 없습니다"), 실패하면 이전 결과 없이 경고만 남는다.
  또 `metro-journey.tsx`가 같은 역의 `MetroStationDetail`을 상세 overlay와 아래 시간표에 두 번 그려 역마다 조회·60초 타이머가 2개다.
- 알려진 UI 결함(test.fixme 3, UI 수정 거리): coarse 포인터에서 지도 combobox 칩 해제 단추 24px(공통 map-controls CSS가 combobox만
  44px), drawer 로그아웃 30px(`admin-shell.tsx` `h-control-sm`), 공백 없는 긴 출처 옵션이 flex 최소 폭 때문에 줄바꿈되지 않고 넘침
  (`filter-combobox.tsx`). 빈 검색 결과 안내(`combobox-empty`)가 `aria-live` 영역이 아니게 된 것도 fixme 1(map-combobox, 다른 PR이 고친다).
- CI: `forest-admin-isolated-e2e.yml`(admin frontend·`frontend/src` 변경 PR·main push) — build → 127.0.0.1 `next start` →
  `npm run test:e2e -- --shard n/2`, Chromium 캐시. BFF upstream은 닫힌 loopback 포트(`127.0.0.1:9`), 실행마다 무작위로 만든 로그인 암호·세션 비밀(workflow에 평문 없음 — `test_no_plaintext_admin_credentials` 준수), secret 미사용.
- 검증: WSL 컨테이너(Node 26.13.1·Playwright 1.65, workers 2) 전체 격리 429건 → 206 통과·0 실패·223 skip, 8.0분. `tsc --noEmit`·eslint e2e 통과.
- shard에서 드러난 흔들림: button-border-region-cards "Tab 포커스" 검사가 focus 직후 초기 outline(medium 3px·offset 0)을 읽는 경우가
  있었다(CI shard 1 두 번, 로컬 반복 1/8). focus-visible 스타일 적용을 `expect.poll`로 기다린 뒤 검사 — 로컬 반복 12/12 통과.
- env gate spec(`E2E_PUBLIC_FUEL`·`E2E_PARKING_ADMIN`·`E2E_MAP_SDK`·`E2E_MAP_CONTENT`·`E2E_MAP_WORKSPACE`·`E2E_FUEL_STATISTICS`·
  `E2E_KRIC_MAPPING_E2E`·address-refresh fixture)는 이번 범위 밖 — 별도 서버·fixture가 필요해 여전히 opt-in이다.

## 2026-12-03 — 통합 교통 통계 미적중이 조회 기간에 비례하지 않게(`perf/forest-statistics-days`)

- 증상(2026-12-03 라이브 E2E): 공개 `GET /v1/forest/statistics?days=N`이 N=1~10에서 4~40초, `days=7` 한 번은 45초 초과.
  같은 날 공개 GET(odroid, 호출 사이 간격, 총 5회): `/health` 0.64초, `days=1` 12.7초, `days=3` 20.7초 504,
  노선 필터로 교통·돌발을 비운 `days=1&route_no=ZZZ999` 4.9초, 같은 조건 `days=2` 20.9초 504(앱 시한 20초).
- 원인: 응답 캐시(60초, 키=노선·기간)가 비면 창 전체를 다시 집계했다. 유가는 `count(DISTINCT fuel_station_id)` 단일 문장이라
  창 안 모든 가격 행을 정렬했고(합성 7일 69.5만 행 external merge), visibility map이 낡으면 계획이 수 GB 원본 표 전체 순차
  스캔으로 바뀐다(합성 4.1GB·VM 0%: `days=7` 14.5초 Parallel Seq Scan, `days=1`은 같은 상태에서 index-only + heap fetch 9.9만).
  운영 1일 4.9초 → 2일 20초 초과의 비선형 증가가 이 계획 전환과 맞는다(운영 EXPLAIN은 보지 못했다 — odroid 접근 없음).
  돌발 집계도 노선 순서 인덱스(`ix_highway_incidents_route_observed`) 전체를 훑었다.
- 수정(`backend/app/services/forest_statistics.py`, 계약·OpenAPI 불변, migration 없음):
  유가는 "유가 세대"(오피넷 상태 `last_success_at` + 원본 최대 id — 저장 경로가 원본과 같은 transaction에서 바꾼다)
  안에서 수집 시각별 부분 집계(건수·합·최소·최대·최신 관측)와 유종·주유소별 마지막 수집 시각을 한 번만 만들고 접는다.
  주유소 수는 "마지막 수집 시각 >= cutoff"로 세어 `count(DISTINCT)`와 같고, 평균은 PostgreSQL `numeric` 나눗셈으로 내
  옛 `avg`와 자리까지 같다. 부분 집계 문장은 수집 시각 등호 3개씩이라 기간과 무관하게 부분 인덱스 범위 탐색이다.
  수집 시각 목록은 재귀 CTE로 인덱스를 건너뛰어 읽는다(행 수가 아니라 수집 횟수에 비례). 교통 5분 통계·돌발은
  3시간(재대조 창 2시간 + 여유)보다 오래된 UTC 하루 구간과 오늘 정시 구간 부분 집계를 프로세스 안에 둔다(최근 8일 10분,
  그보다 오래된 구간 6시간, LRU 512). 첫날의 남은 부분(하루 미만)과 최근 몇 시간만 직접 읽어 구간을 모든 기간이 같이
  쓴다. 비어 있는 구간은 하루 3개·수집 3회씩 끊어 읽고 읽은 만큼 남겨 시한에 끊겨도 이어 읽는다. 종류마다 채우기는
  한 번에 하나(asyncio 잠금). 돌발 노선 순서는 DB collation으로 정렬한다. 관리자 백업 복원은 캐시를 비운다.
  SQLite는 옛 문장을 그대로 쓴다. 남는 차이: 3시간보다 오래된 5분 bucket을 고치는 드문 경로(지연 관측의 bucket 재계산,
  7일 지평 repair)는 TTL만큼 늦게 보이고, 교통 평균 속도는 float 합 순서 때문에 마지막 자리가 다를 수 있다.
- 적대 리뷰 2인(정확성·운영 렌즈) 반영: 긴 기간 cold의 교통·돌발 채우기 끊어 읽기·이어 읽기, 구간 TTL을 나이별로(한꺼번에
  만료 방지), 첫날 머리를 직접 읽어 기간마다 다른 정시 구간이 쌓이던 LRU thrash 제거, 동시 미적중 single-flight, 유가 세대
  키에서 `updated_at` 제거(수집 시작·실패·회수만으로 버리던 것), 시험 oracle을 옛 `main.py` 코드 그대로로(새 구현과 코드 공유
  없음), 유가 평균 `numeric` 나눗셈, 돌발 순서 DB collation, 복원 시 캐시 비우기, 유가 저장 경로에 세대 불변식 주석.
- 측정(로컬 WSL, PostgreSQL 15, 운영 규모 합성 30일: 유가 307만 행·4.4GB·VM 0%, 5분 통계 120만, 돌발 44만, 실제 함수):
  리뷰 반영 전 두 번: 옛 문장 `days=1/2/7/30` 0.49~0.93/0.43~1.25/3.7~4.1/6.3~7.4초, 새 cold 0.28~0.41/0.51~0.71/2.1~2.5/
  8.0~10.0초. 최종 코드(첫날 남은 부분 직접 읽기): 옛 0.65/0.52/5.0/8.3초, 새 cold 0.38/0.47/3.4/9.3초, 반복 warm(같은
  연결 10회, `days=7`) 교통 16~23ms·돌발 8~11ms·유가 11~14ms(cold 직후 첫 warm은 0.05~0.5초). `days=1` 뒤 2..10을 차례로
  처음 부르면 각 0.60~0.83초(옛 문장은 매번 창 전체). cold는 유가 세대(하루 3회 수집)·구간 TTL당 한 번이고, 30일 cold는
  병렬 계획을 쓰던 옛 문장보다 느리다(수집 시각 등호 문장은 직렬) — 끊겨도 이어 읽는다.
- 적대 리뷰 2인(정확성·운영 렌즈) 반영: 긴 기간 cold의 교통·돌발 채우기 끊어 읽기·이어 읽기, 구간 TTL을 나이별로(한꺼번에
  만료 방지), 첫날 머리를 직접 읽어 기간마다 다른 정시 구간이 쌓이던 LRU thrash 제거, 동시 미적중 single-flight, 유가 세대
  키에서 `updated_at` 제거(수집 시작·실패·회수만으로 버리던 것), 시험 oracle을 옛 `main.py` 코드 그대로로(새 구현과 코드 공유
  없음), 유가 평균 `numeric` 나눗셈, 돌발 순서 DB collation, 복원 시 캐시 비우기, 유가 저장 경로에 세대 불변식 주석.
- 측정(로컬 WSL, PostgreSQL 15, 운영 규모 합성 30일: 유가 307만 행·4.4GB·VM 0%, 5분 통계 120만, 돌발 44만, 실제 함수):
  두 번 실행한 범위. 옛 문장 `days=1/2/7/30` 0.49~0.93/0.43~1.25/3.7~4.1/6.3~7.4초, 새 cold 0.28~0.41/0.51~0.71/2.1~2.5/
  8.0~10.0초(유가는 세대당 한 번, 교통·돌발은 구간 30분마다), 새 warm 27~30/32~37/70~93/165~294ms. `days=1` 뒤 2..10을 차례로
  처음 부르면 각 0.33~0.72초(옛 문장은 매번 창 전체). 30일 cold는 병렬 계획을 쓰던 옛 문장보다 느리다(수집 시각 등호 문장은
  직렬, 교통 하루 구간 문장은 그룹 수 오추정으로 외부 정렬) — 세대·TTL당 한 번이고 끊겨도 이어 읽는다.
- 독립 리뷰(APPROVE) 후속 3건: ① 채우기 잠금을 채우기 전체가 아니라 한 문장(교통·돌발 한 run, 유가 수집 3회 한 묶음)마다
  잡고 최근 구간부터 채운다 — `days=90` 채우기가 도는 동안 `days=1`이 그 뒤에 줄 서서 함께 504가 나고 미적중 슬롯 2개를
  다 차지하던 것. 유가는 묶음마다 세대 키를 다시 읽는다. 시험: 긴 채우기 중 짧은 요청이 먼저 끝난다(잠금을 전체로 되돌리면
  빨갛다). ② 운영자 `reconcile_traffic_statistics_range`로 8일 넘은 bucket을 고치면 최대 6시간 뒤 보임 — 바로 반영은 API
  재시작(forest-admin.md). ③ 백업 복원이 60초 응답 캐시도 비운다.
- 시험 `tests/test_forest_statistics_partials.py`: 구간 계획 성질 4건, PostgreSQL에서 옛 단일 문장(partials=None)과의 동등성
  (기간 1~4·노선 3·순방향/역방향 데우기, cutoff·정시·자정·꼬리 시작과 정확히 같은 관측과 cutoff와 같은 수집 시각 포함),
  유가 세대 전환(새 행·재확인 이동·가격 정정·상태만 갱신·상태 없이 새 id), 데운 뒤 재집계 없음(문장 수·`array_agg`·`date_bin`
  가드), TTL 경계, 유가·교통 구간 시한 뒤 이어 읽기. oracle은 옛 `main.py` 코드 그대로다. 경계 변이 6개를 모두 잡는다.
- 남은 것: 운영 반영 뒤 `days=1..10` 공개 GET 재측정, 운영 `fuel_price_snapshots`의 `relallvisible/relpages`·마지막 autovacuum
  확인(낮으면 cold 미적중이 heap fetch로 느리다).

## 2026-12-03 — 휴게소 기준정보 축소·자연키 붕괴 가드(#332 후속)

- 배경: #332 뒤 지도·목록 휴게소는 마지막 성공 세대만 보인다. 채움률 게이트는 기본 경고만(`collection_field_completeness_blocking=False`)이라
  일부만 받은 실행이나 노선·방향이 무너진 실행도 "성공"이면 곧바로 지도 집합을 바꾼다(12-02 사고가 그대로 지도에 나간다).
- `RestAreaCollectionService._refuse_degraded_reference_set`(저장 전, 직전 현재 집합 50행 이상일 때):
  - 축소: 이번 배치(이름 있는 고유 자연키)가 현재 집합의 90%(`REFERENCE_MIN_KEEP_RATIO`) 미만이면
    `ShrunkRestAreaReferenceCollectionError`. 먹거리와 같이 마지막 성공 36시간 뒤 풀린다.
  - 자연키 붕괴: 현재 집합에서 50% 이상 채워진 `route_name`·`direction`이 이번 배치에서 1% 이하면
    `CollapsedRestAreaIdentityError`. 시간으로 풀리지 않고 `collection_field_completeness_acknowledged_csv`에
    `krex_rest_area:route_name`(·`direction`)을 넣어야 받는다. 반대(null → 채움, 사고 수정 배포)는 막지 않는다.
  - 실패 실행은 상태·행을 바꾸지 않으므로 지도와 Map export는 직전 집합을 유지한다.
- 시험: `test_rest_area_collection` 4건(88% 거부·90% 수용, 36시간 해제, 붕괴 거부·시간 미해제·확인 시 수용, 회복 수용).
  SQLite 휴게소·먹거리·채움률·export·journey 103 passed.
- 리뷰 반영(2인 승인 후): 해제 시계를 마지막 성공이 아니라 **처음 거부한 실행**(같은 trigger의 실패 실행 `error_message`
  앞머리)에서 36시간으로 — 무관한 장애 뒤 첫 축소 배치도 먼저 거부한다. 먹거리 가드도 같다. 두 가드 오류와 먹거리 축소를
  `OWN_MESSAGE_ERRORS`에 넣어 건수·필드·확인 키를 실행 기록에 남기고, `/v1/forest/providers` `error_code`를
  `rest_area_shrink_refused`(36시간 자동 해제)·`rest_area_identity_collapsed`(원천 수정 또는 1회 확인 후 제거)로 구분, 관리 화면 문구 추가,
  거부 전 `logger.warning`. 빈 배치는 가드가 판정하지 않고 기존 `EmptyRestAreaCollectionError`. collection.md 가드 절(확인 키가 가드도
  끈다·1회 후 제거)·service-exports.md §6(붕괴 거부가 이어지면 3일 뒤 export 503은 의도).

## 2026-12-03 — admin live E2E를 배포 수용 spec만으로(격리 회귀 분리)

- 증상: `forest-admin-live-e2e.yml`이 2026-09-22 뒤 한 번도 통과하지 못했다. 마지막 run 47010150206(`bundle/e2e-20261203`
  f71c44df): 169 failed · 264 passed · 225 skipped · 102 did not run, 40.8분. 원인: 워크플로가 `playwright test` 전체를 돌렸다.
  9월 통과 때는 `forest-admin.spec.ts` 한 파일뿐이었고, 그 뒤 더한 52개 spec 대부분은 `page.route` 모의 격리 회귀다.
- 분류(169건, 같은 spec을 loopback `next start`+죽은 backend로 다시 돌려 대조):
  - (a) loopback 전용 격리 spec, loopback에서는 통과 21: `requireLoopbackOrigin` 가드 19(admin-mobile-navigation 8·
    button-border-region-cards 6·admin-review-regressions 2·rail-map-server-frame 2·fuel-overflow-touch 1), ferry-state:81 1,
    weather-visual-parity `/map 1440px` 1.
  - (c) 낡은 spec 145 — 운영과 loopback에서 같은 줄로 실패. 수용 spec 10(forest-admin 9: 2026-10-24부터 안 그리는
    `ForestDashboard` "교통정보 찾아보기"·지도 안내 문구, ferry-reference.live 375px 로그아웃이 drawer 안) + 격리 spec 135
    (journey 32·weather-inspector 20·map-combobox 16·rail-timetables 16·rail-markers 12·weather-visual-parity 11·shadcn-ui 6·
    ui-first-release 6·tab-overflow 5·manual-location 4·forest-user-journeys 4·shared-map-ui 2·dashboard-resize 1).
  - (d) 시간·환경 3: 공개 `statistics?days=7` 45초 초과 1(같은 run의 1~10일이 4~40초 — 통계 지연은 별도 확인 거리),
    VWorld 실제 타일 2(GitHub 러너에서 타일 0장, Firefox 지도 미생성).
  - (b) 운영 버그로 드러난 실패 0. 단 `map-combobox.spec.ts:7` 조사 중 지도 휴게소 중복(옛 키 `이름::::`)을 찾아 PR #332로 따로 고쳤다
    (이 spec은 응답을 모의해 중복과 무관했다 — 닫기 버튼 이름이 `상세 닫기`로 바뀐 낡은 spec).
  - serial describe 첫 시험이 낡은 제목에서 실패해 private 행렬·화면 102건이 "did not run"이었다.
- 수정: `playwright.shared.ts`(`LIVE_SPECS` = `forest-admin.spec.ts`·`*.live.spec.ts`·`*-live.spec.ts`),
  `playwright.live.config.ts` + `npm run test:e2e:live`(워크플로가 이것만), `playwright.config.ts`는 live spec을 빼고 loopback이
  아니면 즉시 오류. `forest-admin.spec.ts`에서 모의 시험을 `admin-mocked-status.spec.ts`로 옮기고(5건, 현재 UI로 갱신),
  사라진 대시보드·지도 안내 시험 4건은 지웠다. 제목은 `PAGE_HEADINGS` 정본(`교통 - 운영 홈` 등), 지도 요청 kinds에
  `public_parking_lot`, 시간표 요청 판정은 `/api/forest/`만(Next RSC 프리페치 `/rail/timetable` 제외), describe는 serial→default.
  VWorld 실제 타일은 `E2E_VWORLD_TILES=1`일 때만. 격리 spec은 기계적인 것만 고쳤다(map-combobox 4·weather-inspector 2: `상세 닫기`,
  유가 지도 `kind` 인자, 일반 주차장 종류, 돌발 주소 링크).
- 검증: loopback 컨테이너(Node 26.13.1·Playwright 1.65)에서 `admin-mocked-status` 5/5, `forest-admin` UI 시험 15건 중 데이터 없는
  지도 상세 1건 외 통과, map-combobox 고친 4건 통과, `tsc --noEmit`·eslint 통과. 운영 live run은 하지 않았다(운영 비밀번호 secret).
- 남은 일: 격리 spec 129건 갱신(위 목록) — CI job이 없어 계속 낡는다. 격리 e2e CI job 추가가 근본책.
- 리뷰 반영: `docs/fuel-statistics.md`(+10-21 보고서)의 운영 명령에 `--config playwright.live.config.ts`, live 지도 시험에
  타일 전부 실패 시 `지도 타일 오류 · 목록 보기` 안내 확인 복원, 옛 "느린 7일 통계" 시험의 후속으로 "느린 수집 상태 조회가
  운영 홈을 가로막지 않는다"(지금 홈은 7일 통계를 부르지 않는다 — `/forest/providers` 지연), live 설정은 `E2E_VWORLD_TILES=1`이
  아니면 Firefox project를 빼고 워크플로는 Chromium만 설치. loopback 6/6, `tsc`·eslint 통과.

## 2026-12-03 — 지도 휴게소는 마지막 성공 수집 세대만(옛 자연키 `이름::::` 중복 제거)

- 증상: 필드 이름 변경 사고(아래 12-02) 수정 배포 뒤 공개 `GET /v1/forest/features/places?kind=rest_area`가 430행을 돌려줬다
  (2026-12-03 운영 실측). 215곳이 두 번씩 — 옛 키 `이름::::`(노선·방향·시설 없음)과 새 키 `이름::노선::방향`이 같은 좌표에 겹쳤다.
  지도·목록 읽기에는 휴게소 현재 집합 조건이 없어 표에 남은 옛 행이 3일이 아니라 **영구히** 보일 상태였다(Map용 export만
  `CURRENT_SET_WINDOW` 3일 겹침 창을 쓴다).
- 수정: `place_map_reads.current_rest_area_conditions()` — 지도·목록·요약(셀) 경로의 휴게소를 `last_seen_at ==
  forest_collection_states.last_success_at`(원천 `krex_rest_area`)인 행으로 제한한다. 전국주차장 `current_parking_conditions`와 같은 규칙.
  Map export(3일 창)와 옛 행 데이터는 바꾸지 않는다. 장소 캐시는 상태 표 digest를 이미 본다.
- 시험: `test_journey_api`에 옛 키 행이 목록·셀 총계에 안 나오는 경우를 더하고, 휴게소 fixture를 실제 원천·상태 행으로 심었다.
  PostgreSQL 18 컨테이너에서 장소·export 관련 8개 파일 205 passed(1건은 하니스가 `deploy/`를 복사하지 않아 난 무관한 실패).
- 계기: forest admin live E2E 실패 조사. `map-combobox.spec.ts:7` 휴게소 시험 실패 자체는 응답을 모의하므로 중복과 무관했다
  (닫기 버튼 이름이 `상세 닫기`로 바뀐 낡은 spec).

## 2026-12-02 — 비행편 조회를 python-krairport-api로만(인천 자체 파서 제거)

- 소유자 결정: 비행편은 자체 HTTP·파서 없이 krairport로만. KAC는 이미 `client.kac.flight_status()`였고, 인천은
  `iiac_raw_items`(raw dict) + forest 파서였다. krairport에 `IiacClient.flight_status()`·통합 `KrairportClient.flight_status()`를
  더했다(PR `feat/flight-status-parity`). forest는 공항 코드와 날짜만 넘긴다.
- 실제 응답(2026-12-02 인천, 로컬 키 GET 4회): 출발 1,179·도착 1,166행, `numOfRows=1000` 두 페이지씩. forest는 `numOfRows=500`
  한 페이지만 읽어 하루의 앞 500행만 보였다(출발 12:45·도착 13:30 예정분까지). 이제 끝까지 읽고 불완전하면 실패한다.
- 공동운항: 원천 `codeshare`(Master/Slave)·`masterflightid`를 라이브러리가 검증해 `master_flight_id`로 준다. 판매편을 마커 하나로
  묶는 것은 표시 정책이라 forest(`flight_status_items`)에 남겼다. 옛 인천 키(변경시각·노선)는 시각·노선이 같은 다른 운항을
  합쳤다(그날 출발 3·도착 4쌍, 예: 7C1401/OZ132).
- 삭제: `parse_flight_status_xml`·`parse_kac_flight_detail_json`·`parse_incheon_flight_status_json`, 샘플 XML/JSON 빌더, 옛 endpoint
  상수, `FlightSourceResponse`의 원문 필드. `sanitize_upstream_error`는 주차·유가 경로도 쓰므로 그대로 둔다.
- 라이브러리 오류(구조 이탈 `KrairportParseError` 포함)는 오늘처럼 `upstream_error`, 호출 제한은 `rate_limited`.
- 적대 리뷰 2인 반영: 행 하나의 이탈·대표 없는 판매편이 하루를 실패로 만들지 않게 라이브러리가 그 행만 버리거나 자기 행으로 두고
  센다(`flight_status_report`, forest는 수만 WARNING). 호출 폭주 방지로 `upstream_error` 60초 캐시, 공개 경로 날짜 창 ±1일,
  캐시 LRU 128, 동시 4·초당 4 공유 한도, 조회 45초 상한, GW 23(초당 제한)은 30초만 보류(22 일일 호출량은 1시간 그대로).
  krairport는 #17 drift guard 위로 rebase해 검증 표 `IIAC_FLIGHT_STATUS`로 키 이름 변경을 하루 실패로 잡고,
  `KrairportRateLimitError.provider_code`로 22/23을 구별한다. 인천은 S·E 실측 비교(GET 8회) 뒤 `inqtimechcd=S`.
## 2026-12-02 — 수집 필드 채움률 품질 게이트(휴게소 필드 이름 변경 사고 방어)

- 사고: data.go.kr 휴게소 표준데이터 필드 이름 변경(`roadRouteNm`·`roadRouteDrc`·`oltYn`·`lpgYn`·`elctyYn`) 뒤 python-krex-api가 옛 이름을
  읽어 약 6주 동안 `rest_area_references` 215행 전부의 노선·방향·주유/LPG/전기충전 여부가 null이었고 수집은 매번 성공이었다.
  파서 수정 python-krex-api#22, 핀 갱신 PR #324(별도). 이 작업은 수집기 쪽 방어선이다.
- `app/services/field_completeness.py`: 이번 배치로 저장한 행(`last_seen_at == 수집 시각`)의 선언 필드별 non-null 비율을 재고
  직전 성공 실행 기준선과 비교한다. 규칙 `all_null`(이력 없이도), `collapsed`(≥50%→≤1%), `dropped`(설정 `COLLECTION_FIELD_COMPLETENESS_MAX_DROP`,
  기본 0.3 초과 하락). degraded 필드는 기준선을 갱신하지 않는다. 보고서는 `collection_runs.field_completeness`(migration `0052_run_field_completeness`).
- 적용 원천: 휴게소 기준정보·휴게소 유가·휴게소 먹거리(코드·메뉴)·전국주차장·KRIC 역사 위치파일. 공항 주차·고속도로·오피넷·버스·항구는 후속.
- 표시: `/v1/forest/providers`의 `field_completeness_status`·`degraded_fields`·`error_code=field_completeness_degraded`(관리 홈 "확인 필요"),
  Dagster metadata·`error_code=FIELD_COMPLETENESS_DEGRADED`·run 태그 `kortravel/field-completeness`·고정 event 줄
  `forest_field_completeness_degraded`. 기본은 export를 막지 않는다. `COLLECTION_FIELD_COMPLETENESS_BLOCKING=true`면 degraded 배치를 되돌리고 실패로 남긴다.
- 문서 [collection.md](architecture/collection.md#필드-채움률-품질-게이트2026-12-02)·[data-model.md](architecture/data-model.md). ADR은 쓰지 않았다
  (임계치·필드·설정은 코드 리뷰 수준에서 바뀌고, 차단 여부는 설정 한 줄로 되돌린다).
- 검증: 새 시험 15건 SQLite·PostgreSQL 18(WSL uv, Python 3.13), PostgreSQL 18 `alembic upgrade`→`check`→`downgrade 0051`→`upgrade`,
  Node 26 컨테이너 admin vitest·type-check·lint, PR CI backend 전체(3,289 passed, 2 skipped)·alembic check·OpenAPI check·forest-admin.
  live E2E·운영 배포는 하지 않았다.
- PR #326 적대 리뷰 2인(차단 없음) 반영: 오류 문장 정책(`safe_error_message`)을 빼서 PR #329에 맡겼다(실행 기록은 다시 유형만).
  유가 `lpg_price`(조건부 `has_lpg`)·`route_code`·`service_area_code2`와 먹거리 코드 `service_area_code`를 선언에 넣었다(운영 68%·100%·99.7%,
  "늘 비어 있다"는 전제가 틀렸다). 운영 상태는 보고서가 있는 가장 최근 끝난 실행에서 읽는다(깜빡임 제거). 기준선 조회는 부분 인덱스
  `ix_collection_runs_field_completeness`. 같은 하락 연속 3회(`COLLECTION_FIELD_COMPLETENESS_REBASELINE_RUNS`)면 재기준선(로그),
  `all_null`은 고치거나 `COLLECTION_FIELD_COMPLETENESS_ACKNOWLEDGED_CSV`로 확인할 때까지 남는다. 차단 실패는 고정 코드
  `FIELD_COMPLETENESS_BLOCKED`, 전국주차장 차단 시험 추가, 철도 export는 실패 즉시 stale임을 문서에 바로잡았다. degraded는 `collection_outcome`을
  바꾸지 않고 run 태그로만 구분해 관리 화면에서 경고 톤 "품질 확인"으로 보인다(빨강·"부분 완료" 아님). mocked admin e2e
  `provider-field-completeness.spec.ts` 추가(라이브 E2E는 별도 준비).
- main(#329 원천 형식 변경 감지) 병합: 차단 실행이 실패 기록에 degraded 필드 목록을 남기도록 `schema_drift.run_error_message`에
  허용 목록 `OWN_MESSAGE_ERRORS`(`FieldCompletenessDegradedError`)를 더했다. 표에 없는 휴게소 코드(컬럼 null)는 게이트에서 결측으로 세되
  따로 degraded를 만들지 않는다(일부 행이면 첫 실행 판정 없음·이후 `dropped` 임계치, 전부면 `all_null`). 먹거리 op는 표 밖 코드 수와
  채움률 판정을 한 번의 output metadata로 싣는다.

## 2026-12-02 — 공휴일을 kasi `holiday_month()`로만 조회

- 소유자 결정: 공휴일 HTTP·파싱을 forest가 하지 않는다. kasi에 월 단위 엄격 조회 `holiday_month()`를 더하고
  (python-kasi-api PR #8 — 페이지 순회·`totalCount` 완전성·`dateName`/`isHoliday`/`locdate` 검증·요청 월 밖 날짜 거부,
  2026-12-02 실제 `getRestDeInfo` JSON/XML 응답 fixture) forest의 XML/JSON/raw-list 파서·`HolidaySourceResponse`·
  평문 http 상수를 지웠다. 공개 응답 모양·`source`(`kasi_holiday_info`/`sample_holiday_info`)·status 값·DB(`rail_service_days`) 계약은 그대로.
- 동작 차이: 형식이 어긋난 행이 있는 달은 일부 행을 남기던 것에서 행 0개 + `upstream_error`로, 오류 문구는
  `holiday API error: …` 대신 다른 상위 실패와 같은 `공휴일 API 응답을 읽지 못했습니다. KasiParseError`.
- kasi 핀은 PR #8 머지 뒤 main `132ff7c2`(forest main #324가 올린 핀·kor-travel-common 레지스트리와 같음). #8은 #9 schema-drift
  guard 위에 있어 키가 통째로 빠진 행은 `KasiSchemaDriftError`, `isHoliday`의 Y/N 밖 값은 `KasiParseError`로 같은 `upstream_error`가 된다.

## 2026-12-02 — 카카오 장소 위치 보강의 HTTP·파싱을 `python-places-api`로 이관

- `services/kakao_place_locations.py`의 직접 httpx 호출(`dapi.kakao.com/v2/local/search/keyword.json`)과 `documents`/`meta` 파싱을
  `placesapi.KakaoLocalClient.search_keyword(query, page=1, size=15)`로 바꿨다(digitie/python-places-api#1 머지된 main
  `2863c2b`에 고정). 대상 선택·일치 규칙(`choose_kakao_location`)·호출 예산·lease·영수증·지수 대기는 그대로다.
- 요청은 같다(query/page=1/size=15, `Authorization: KakaoAK`, 타임아웃 `api_timeout_seconds`, 재시도 없음). 키 헤더는 클라이언트 생성 때가
  아니라 요청마다 라이브러리가 붙인다.
- 실패 기록 방식도 같다: 실패 영수증 `parse_status="failed"`, `parse_error=예외 타입 이름`, HTTP 오류면 `status_code`. 달라진 값: 타입 이름이
  `HTTPStatusError`/`ValueError` 대신 `PlacesApiAuthError`·`PlacesApiRateLimitError`·`PlacesApiServerError`·`PlacesApiParseError`·
  `PlacesApiSchemaDriftError` 등이다(이 문자열을 읽는 코드는 없다 — 대기 판단은 `status_code`·`parse_status`만 본다). 성공 영수증 `status_code`는 200 고정.
- 형식 변경: 원천이 `documents`의 키(예: `place_name`)나 `meta.is_end`를 모든 행에서 빼면 예전에는 조용히 `unmatched`/`incomplete`로 남았다.
  이제 `PlacesApiSchemaDriftError` 실패 영수증이 되고 `provider_failed`로 센다. 숫자로 읽을 수 없는 `x`/`y`·`total_count`도 그 후보만 건너뛰거나
  `incomplete`로 넘기지 않고 호출 실패로 남는다.
- 한도(의도한 매핑): 카카오가 한도 초과를 HTTP 400 본문 코드(-10)로 줄 때도 `PlacesApiRateLimitError`이고, 영수증 `status_code`를
  **429로 남긴다** — 이 열은 "키가 한도에 걸렸다"는 판정(24시간 냉각·키 전체 문제)에 쓰이기 때문이다. 실제 HTTP 상태와 원천 코드는
  `body_text`(`{"http_status": 400, "code": "-10"}`)에 남긴다. 401/403/429처럼 바로 멈춘다.
- 형식 변경은 원천 전체의 문제로 다룬다(#329 규칙과 같은 도구): `PlacesApiSchemaDriftError`면 영수증 `parse_error`를
  `SOURCE_SCHEMA_DRIFT: …`(사라진 필드, 키 가림)로 남기고 실행을 바로 실패시킨다(실행당 영수증 1장, `collection_runs.error_message`에
  사라진 필드). 그 영수증은 대상별 지수 대기의 연속 실패로 세지 않고, 다음 실행에서 대기 없이 바로 다시 확인한다. 카카오 판정은 한
  응답의 모든 문서에서 키가 사라진 것이라 VWorld(서로 다른 대상 2곳)와 달리 첫 판정으로 원천 전체로 본다. 실행 실패 기록은
  `run_error_message`(형식 변경만 메시지, 그 밖은 예외 이름)로 바꿨다.
- 라이브러리 고정: digitie/python-places-api#1 머지된 main `2863c2b`(PR 마지막 head `dc8c706`과 같은 트리 — 적대 리뷰 반영:
  키가 예외 사슬·frame으로 새지 않음, 예외 pickle).

## 2026-12-02 — #329 적대 리뷰 2인 반영(형식 변경의 실패 범위)

- VWorld 좌표: 대상 하나의 drift는 그 대상 실패(대상 대기에 센다), 서로 다른 대상 2곳이면 원천 전체 → 실행 실패·영수증은
  `SOURCE_SCHEMA_DRIFT:` 접두어로 대상 대기 제외. 한 대상 특이 응답이 하루 실행·export 준비를 멈추던 실패 방식(11-04~23)을 피한다.
- KOMSA 좌표 drift는 해양 갱신을 멈추지 않고 `port_location_drift`로 센다. KRIC·HUmetro는 drift 난 제공기관만 막고(24시간, 영수증)
  다른 제공기관은 계속, 실행은 끝에서 실패, 시도는 묶지 않는다. SDK 필드 개명은 필드 이름을 담은 `SourceSchemaDriftError`.
- krex `ENVELOPE_DRIFT`는 한 번 재조회(빈 페이지 이상 대비), `SCHEMA_DRIFT`만 결정적. VadaHub는 맨 `ValueError`만 형식 오류.
- 가림은 `sanitize_upstream_error` + 키의 URL 인코딩 형태. Dagster failure metadata `error_code=SOURCE_SCHEMA_DRIFT`.
  미매핑 코드 수는 저장 함수 반환값. tasks.md `SCHEMA-DRIFT-ALERT-ROUTING-20261202`.
- 머지 순서: #329 → #326, krex 핀 올림 #324는 #329와 함께 또는 뒤.

## 2026-12-02 — 원천 형식 변경(schema drift) 감지: forest 직접 파싱·SDK→DB 매핑

- 계기: 휴게소 표준데이터 필드 개명(`routeNm`→`roadRouteNm` 등)을 python-krex-api가 옛 이름으로만 읽어 215건 노선·방향·주유소 여부가
  오류 없이 None이 됐고 휴게소 유가가 약 6주간 붙지 않았다(python-krex-api#22). 라이브러리 파싱은 라이브러리별 PR이 맡고, 이 저장소는
  forest가 직접 읽는 원천과 SDK 모델 → DB 행 매핑을 맡았다. 공항 주차·요금, 비행편, 공휴일, 카카오 장소 검색 파싱은 각 라이브러리로
  옮기는 별도 작업이라 건드리지 않았다.
- `app/services/schema_drift.py`: 응답 전체에서 선언 필드 키가 없으면 `SourceSchemaDriftError`(값 없음·처음 보는 키 최대 10개),
  라이브러리 `*SchemaDriftError` 판별, 수집 실행 기록용 `run_error_message`(drift만 메시지, 그 밖은 지금처럼 이름만).
- VWorld 장소 검색·주소 좌표 변환 응답 키 검사(`place_locations`), drift는 대상 하나의 실패가 아니라 실행 실패.
- KRIC 역 시간표 `getattr(row, name, None)` 제거(열차별 시간표의 기·종점만 명시적 null), 역 단위 격리에서 drift 제외.
- 휴게소 코드 분류·방향·계절: 표에 없는 SDK 코드는 컬럼을 비우고 `raw_item_json._unmapped_codes`에 원천 코드를 남기며
  `unmapped_code_count`(수집 결과·Dagster metadata·경고 로그)로 센다. 수집은 계속한다(소유자 결정).
- 실행 기록에 drift 메시지: 휴게소·공영주차장·버스·일반철도·KRIC 일반철도 역·KRIC 시간표·VadaHub(실행 기록에만).
- 예외 분류를 이름 비교에서 `isinstance`로: VadaHub 형식 오류(라이브러리 `SchemaDriftError(SchemaError)` 대비), 저장 이름으로
  대기를 정하는 KRIC·VWorld·KOMSA는 저장 때 기반 클래스 이름(`classified_error_name`).
- drift는 원천 전체 문제: VWorld 대상별 지수 대기에서 drift 영수증 제외, KOMSA 항구 좌표 보충은 drift를 실행 실패로,
  TAGO 버스·일반철도 요청 경로 로그에 drift 메시지.
- 고속도로 파싱 오류 재조회 분류를 문장 앞머리에서 `code`(`SCHEMA_DRIFT`·`ENVELOPE_DRIFT`)·`retryable`·계층으로(krex#23 대비).
- 문서: `architecture/collection.md` "원천 형식 변경 감지".

## 2026-12-02 — 공항 주차 현황·요금 해석을 python-krairport-api로 (parsers.py 삭제)

- 소유자 결정: 공항 주차 파싱은 forest 자체 parser가 아니라 python-krairport-api가 한다. SDK PR
  [#18](https://github.com/digitie/python-krairport-api/pull/18)에 `parse_parking_observation`·`parse_parking_lot`·
  `parse_parking_capacity`·`parse_iiac_parking_fees`·`parse_kac_parking_fee`·`iiac_parking_fee_raw_set`·`PARKING_SOURCE_URLS`를 더했고,
  `backend/app/services/parsers.py`(KAC/인천 현황·요금 parser, 미사용 `parse_kac_congestion`, `_safe_int` 등)와 `test_parsers.py`·XML fixture를 지웠다.
  남은 `parking_records.py`는 DB 주차장 식별자·이력 관측시각 정밀도·KAC 혼잡률·요금 규칙 행 모양만 갖는다.
- 조회도 SDK로: 주차 현황은 플래그와 무관하게 `parking_raw_set`(KAC B551178 https GW, 인천 B551177 https), 인천 요금은
  `iiac_parking_fee_raw_set`. 감사 라벨 `RawApiResponse.endpoint`는 SDK URL이다(옛 `http://` 라벨 → 실제 호출 URL). KAC 요금
  라벨은 24시간 호출예산 원장 키라 값이 그대로다.
- 오류: SDK `KrairportParseError`는 원문 행 `parse_status=failed`·`parse_error="<source> 원천 해석 실패: <메시지>"`와
  `CollectionRun.error_message`로 남는다(KAC 요금은 `kac_fee <공항>: KrairportParseError: <메시지>`).
- 값 의미 변화(누락을 0·현재시각·기본값으로 채우던 것 제거): 숫자 누락·`1,234`·`12.0`·시각 누락 행은 해석 실패, 인천 명칭에
  T1/T2나 알려진 종류가 없으면 해석 실패(예전 T1·`incheon`), 미매핑 KAC 공항은 SDK 공항표(포항경주 KPO 포함)로 식별, 인천 요금
  `source_updated_at`은 표별 최신 `datetime`(예전 응답 첫 행·없으면 수신 시각), 인천 주차장 명칭은 공백 정규화.
- 리뷰 반영(2인, blocker 없음·major 운영 위험): 인천 요금 실응답 1회(35행, 15개 표)를 SDK 시험 자료로 남기고 parser를 필수
  규칙만 엄격하게 바꿨다(모르는 표·문구는 건너뜀). 옛 parser와 새 parser는 실응답에서 같은 규칙 12개·같은 값이다.
  플래그 ON 거절 사유에 대표 해석 오류(`<예외 이름>: <메시지>`)를 싣고, 오류 문장에 예외 이름을 붙여 #329
  `mentions_schema_drift`가 SDK 형식 변경을 `SOURCE_SCHEMA_DRIFT`로 분류한다. 조회 실패는 `source="error"` 대신 원천 이름,
  플래그 OFF는 공항 범위를 먼저 거른 뒤 엄격 해석, KAC 요금 원장 키는 forest 상수로 고정, 요금 해석 실패는
  `error_code`·연속 실패 수·로그로 드러낸다.
- krairport 핀: SDK #18 머지 뒤 main `debdd64`(#16·#17·#18 포함)으로 재고정했다. #327도 같은 SHA로 맞춘다(나중에 머지되는 쪽이 lock 재생성).

## 2026-12-02 — 공항 상세(출도착·주차)와 도시철도 역 시간표 service export

- 소유자 정책(Map ADR-135 / PinVi ADR-086): forest 원천 상세는 PinVi 서버가 service export를 직접 읽는다. 다음 상세 둘을 더했다.
  `GET /v1/service/exports/airports/{iata}/flights?local_date=&direction=`, `/airports/{iata}/parking`,
  `/rail-stations/{identity_key}/timetable?date=&direction=`. 계약 `service-airport-detail.md`·`service-rail-station-detail.md`.
- 계산·원천 조회를 새로 만들지 않았다: 출도착은 공개 `/flights/status`의 `FlightStatusService`(같은 캐시), 주차는
  `/parking/current`(조회를 `services/parking_status.py`로 옮겨 공개 경로와 공유)·`/parking/outlook`·`by-weekday-hour`(사전집계),
  역 시간표는 `stored_rail_timetables`와 다음 열차 규칙(`upcoming_clock`으로 뽑아 공개 경로와 공유).
- 출도착 제공기관 보호: 공항·날짜 single-flight, 실패 뒤 60초 보류(공개 경로는 `upstream_error`를 캐시하지 않는다), 대기 20초 상한
  (조회는 끊지 않아 캐시를 채운다), 날짜는 오늘 ±1일. 새 503 code `FLIGHTS_UPSTREAM_UNAVAILABLE`·`FLIGHTS_RATE_LIMITED`.
- 주차 "평소 대비": 30분 이내 관측 + 같은 요일·시 표본 2일 이상 주차장의 합으로 현재·평소 점유율 차이 ±10%p.
- 일반철도: TAGO는 출발·도착역 쌍으로만 조회되고 역별 출발 원천이 없어 `kric_general_portal:` 키는 404
  `RAIL_STATION_TIMETABLE_UNSUPPORTED`.
- Docker(Python 3.12 + uv, Postgres 18) 시험·alembic check·OpenAPI 재생성.
- PR #323 적대 리뷰 2인(APPROVE_WITH_CHANGES) 반영: gateway에 상세 시트 경로(공항 출도착·주차, 역 시간표, 주유소 가격 분포)의
  별도 `limit_conn` 몫(8)을 두어 Map 일괄 paging 몫(6)을 굶기지 않는다(가격 이력은 Map 몫 그대로). 주차 요일×시는 사전집계만 쓰고
  없으면 `weekday_hour=null`(요청 경로 14일 Python 계산 제거). 비행편 single-flight를 `FlightStatusService`로 옮겨 공개 경로와 공유,
  오늘 아닌 날짜 캐시 30분, 예상 밖 제공기관 예외 → 503, 보류 중에도 공개 경로가 채운 캐시를 먼저 낸다, 앱 종료 때 진행 중 조회 취소.
  평소 점유율 분모를 지금 총면으로, 역 시간표는 철도역 export membership 확인·시간표 없음은 `source_status=ok`, 주차 필드
  `parking_lot_name`(공개와 같은 이름), 코드 있는 404 로그 INFO, 권장 timeout 출도착·주차 30초.

## 2026-12-02 — Map용 주유소 가격 등급·지역 비교 export와 인증 표시 필드

- PinVi 주유소 상세가 fuel web과 같은 등급 배지·링 게이지·시군구 분포를 보이도록 T4
  `GET /v1/service/exports/fuel-stations/{station_key}/price-distribution?product_code=`를 더했다. 공개 `price-distribution`의
  `price_distribution()`을 자연키(가격 이력과 같은 `station_lookup_statement`)로 부르고, 본문 `distribution`은 공개 schema 그대로다.
- 유종은 하나만 고른다(`product_grades[]`가 이미 파는 모든 유종 등급을 담아 전 유종 반환은 비교·분포만 중복). 생략 시 B027, 휘발유를
  안 팔면 화면 유종 순서로 첫 판매 유종. 표본 부족은 200(`sufficient=false`, `grade=null`), 공개 세대 없음은 503 `EXPORT_NO_HISTORY`.
- (첫 커밋의 일괄 주유소 export `is_electronic`·`is_kpetro` 가산 필드는 마지막에 뺐다 — 아래.) 계약: `service-fuel-station-detail.md`.
- 적대 리뷰 2인(APPROVE_WITH_CHANGES) 반영: 유종 다섯 값 enum(그 밖·소문자·빈 값 422), 이 경로 전용 문장 상한 12초(→503
  `EXPORT_QUERY_TIMEOUT`, Map read timeout 30초 권장), 기본 유종을 계산 전에 골라 계산 1회, 세대 없음은 새 code
  `EXPORT_NO_PUBLISHED_STATISTICS`(meta 없음), 404에 `STATION_NOT_FOUND`·`STATION_REGION_UNKNOWN`·`STATION_NOT_PRICED` code,
  현재 세대 가격 없는 주유소는 200 빈 등급 대신 404 `STATION_NOT_PRICED`. 세대 교체 ETag·stale 시험 추가.
- 소유자 결정: PinVi가 주유소 상세를 forest service export에 직접 부른다(Map 경유 아님). 가격 분포 응답에 최상위 `station`
  요약(이름·상표·`is_electronic`·`is_kpetro`, 같은 행 조회)을 더해 가격 분포 1회 + 가격 이력 1회로 시트를 채운다. 계약 문서를
  소비자 중립 이름 `service-fuel-station-detail.md`로 옮기고 가격 이력 사용법(최신순·`product` 선택·기본 30일)과 PinVi
  allowlist·토큰 전제를 적었다. 공개 유가 API(12307)로 돌리는 안은 검토 뒤 버렸다 — 그 gateway 동시 상한은 브라우저용이고 fuel web과
  나눠 쓴다. Map이 쓰지 않으므로 일괄 주유소 export의 `is_electronic`·`is_kpetro` 추가는 되돌렸다(배포 전이라 소비자 없음). 공개 경로·gateway 무변경.

## 2026-12-01 — 공개 유가 지역 칩 높이 32px

- 소유자 지시로 요약 패널의 지역 칩(예: "경기 용인시 1")과 해제(×) 칩의 보이는 높이를 44px → 32px로 줄였다(패널 12px 낮아짐).
  누르는 영역은 `::before` 투명 확장(위아래 6px, 패널 gap과 같은 폭)으로 44px를 유지한다. 운영 반영은 fuel web 이미지 배포 뒤.

## 2026-12-01 — 주차 보관 적재를 매일로, 밀린 분량은 1회 수동 backfill

- 소유자가 추천안(새벽 1회 수동 backfill 뒤 매일 실행)을 골랐다. 정기 cron만 매일 05:10 KST로 바꿨고 설정(240초 예산·하루치 배치)은 그대로다.
  하루 새 분량은 배치 하나(11-30 실측 117~166초)라 예산 안에 든다.
- backfill은 운영 담당이 launchpad에서 `max_batches: 60`·`max_buckets: 2016`·`dagster/max_runtime: 10800`으로 한 번 돌린다. 같은 `parking`
  run group이라 그동안 공항 수집이 대기열에서 기다려 실시간 관측이 빈다 — 소유자가 "조용한 시간"으로 감수했다. 나눠 돌려도 결과는 같다.
- live E2E 신선도도 추천안대로: 공항 관측 상한 20분(처음 15분으로 했다가 유가 수집 시간대 실측 약 18분에 걸려 올렸다), 진행 중이던 고속도로 run의 `partial_success` 종료는 정상. 5분 목표는 운영 대기열
  구조(공용 Dagster, `parking` run group 직렬화)로는 지켜지지 않아 spec을 운영 실제에 맞췄다.

## 2026-12-01 — 배포 뒤 확인 1차와 휴게소 먹거리 export smoke

- 주차 보관 첫 정기 run(11-30 05:10 KST): 공용 대기열에서 31분 기다린 뒤 336초 실행, 배치 2개(하루치 1,469·896 버킷, 166·117초)에서
  `time_budget`(240초)로 멈췄다. 남은 가장 오래된 대상 10-15. 매주 약 1.5일 적재로는 밀린 약 43일을 따라잡지 못하고 매주 약 5.5일씩 늘어난다 —
  소유자 결정으로 넘겼다. 그 시간 공항 run은 433초 대기·253초 실행, tick 두 개(20:46·20:51 UTC)가 합쳐졌다.
- PostgreSQL lock timeout 7일 6건은 모두 weather 표였다. Forest 0건.
- 돌발 빈 집합은 8일 6건, export `EXPORT_EMPTY_SET` 0건. 돌발 export 503은 하루 약 8건(약 6%), 모두 `EXPORT_INCIDENTS_NOT_CURRENT` —
  직전 돌발 수집 실패로 `last_error`가 남은 창으로 추정한다(같은 7일 고속도로 run 실패 원인에 DNS 실패 10건이 있다; 503 시각과 1:1 대조는 안 했다).
- 휴게소 먹거리 수집(첫 성공 11-28 00:40 UTC, 현재 표준 코드 586·메뉴 7,293)을 확인하고 `export_smoke.py` T1에 `/rest-area-food`를 넣었다.
  smoke 시험의 경로 수 상수는 `T1_ROUTES` 길이에서 계산하게 바꿨다.
- live E2E 20개 중 2개 실패(마지막 수집 run 나이 5분 초과, 고속도로 `partial_success`)를 LIVE-E2E-FRESHNESS-20261201로 남겼다.

## 2026-11-30 — 배포 전후 Forest pause·drain·restore 스크립트(T-DEPLOY-02)

- 소유자 결정: pause/restore·drain을 스크립트로 옮긴다. 관리자 UI 비밀번호는 바꾸지 않는다(T-SEC-UIPW-01 위험 수용으로 종료).
- Manager 최신 main 확인: `apply-core-candidate`는 Forest STOPPED·active run(QUEUED 포함, 출처 불명 포함)·worker 0을 검사만 한다.
- `scripts/dagster-forest-quiesce.py`: snapshot(덮어쓰기·이미 pause된 상태 거절, 0600) → pause(snapshot 뒤 변화 있으면 무변경 거절,
  재실행 가능, 사후 재확인) → drain(상한 넘으면 pause 유지·종료 3) → restore(기본값 추종은 reset, 명시 RUNNING은 start, 재실행 안전).
  Dagster 1.13.24 GraphQL 시그니처(`stopRunningSchedule(id)`·`stopSensor(id)`·`start*/reset*` selector, `canReset`)를 맞췄다.
- 검증: 가짜 공용 instance 시험과 고정 dagster-graphql 스키마 질의 검증, 운영에서 읽기 전용 `status`(Forest 23개 모두 명시
  RUNNING, active run 3·worker 4)와 읽기 전용 스키마 introspection(mutation 인자·결과 타입 일치). 실제 pause/restore 변경은 운영에서
  아직 실행하지 않았다 — 다음 배포에서 배포 담당이 처음 쓴다.
- 리뷰 반영: STOPPED가 하나라도 있으면 snapshot 거절(pause 잔재·기본값 변경), restore는 실패해도 끝까지 되돌린 뒤 2, 집합 변화는 2,
  drain 일시 실패 재시도, 오류 종료 코드 2로 통일, Manager와 같은 repository 판정. 런북에 집합 동일 조건·실패 처리·실행 사용자·receipt 추출.

## 2026-11-30 — 운영 compose 정렬 확인(DEPLOY-COMPOSE-DRIFT 완료)

- 배포 담당의 08:58 UTC 재배포(backend·code-server 재생성, frontend는 재생성 없이 384m 반영) 뒤 읽기 전용 확인: backend·code-server·frontend 메모리 상한이 main 값, 빠졌던 키 8개 존재(키 이름만),
  backend 실제 설정 export 5000·화면 1000ms, healthy·재시작 0·최근 30분 에러 없음, 공개 health 3곳 200.
- 호스트 앱 폴더 compose 두 파일의 sha256이 main과 같다. 다만 재생성은 여전히 Manager stdin 렌더(`config_files=-`)이고
  `.env.prod` 값은 보지 않았으므로, 런북의 금지는 "Manager `apply-core-candidate`가 기본, 호스트 compose 직접 재생성 절차는 없음"으로 완화했다(리뷰 반영).

## 2026-11-30 — 운영 compose 갱신 누락 확인(DEPLOY-COMPOSE-DRIFT)

- #314(37ebfcf3) 배포 확인 중, backend 컨테이너에 `SLOW_*`·`PLACES_*` 환경 키가 없음을 발견했다(키 이름만 확인). 새 임계는 코드 기본값으로
  동작한다(기동 뒤 fuel-stations 8.2초 → `slow_request`, 5초 미만 export → `export_request`).
- 원인 조사: 컨테이너는 렌더된 compose를 stdin으로 받는다(`config_files=-`). 호스트 앱 폴더 compose는 10-27(3f5160a0)·11-21 상태다.
  main 대비 backend 7개·code-server 1개 키가 없고, 호스트 파일에 없는 키 일부는 들어와 있어 렌더 원천은 배포 도구 쪽에서 확인해야 한다.
  빠진 키는 코드 기본값과 같아 동작 차이는 없지만 `.env.prod` 조정이 듣지 않는다. 컨테이너 키 구성은 main의 11-08~11-24 사이와 같아
  Manager 등록 compose 사본이 그 무렵에서 멈춘 것으로 보인다.
- 메모리 상한 `HostConfig.Memory=0`(backend·code-server·frontend): ADR-014 결정 11의 미결은 *값*이고 상한은 결정이다 — 같은 렌더 누락으로
  상한 자체가 빠졌다(P1). 처음 "결정 11 미결 drift와 같은 현상"으로 적은 것은 리뷰가 바로잡았다.
- 기록: tasks DEPLOY-COMPOSE-DRIFT(P1), 요청 로그 런북에 `printenv` 확인과 Odroid `force-recreate` 금지 주의.

## 2026-11-30 — export 전용 느린 요청 임계(EXPORT-SLOW-THRESHOLD)

- FUEL-STATIONS-EXPORT-SLOW 조사: `/v1/service/exports/fuel-stations`는 배치 소비(매시 1건 + 하루 약 8번 24쪽 연속, 쪽당 500행 약
  1.7MB)라 화면 응답 문제가 아니다. 소비자가 Map이라는 것은 요청 모양에서의 추정이다. 1초 화면 기준 때문에 정상 쪽이 2026-11-28 09:44~
  11-29 23:25 UTC `slow_request`의 83%(285/342)를 채워 화면 쪽 느린 요청을 가렸다.
- 변경: `SLOW_EXPORT_THRESHOLD_MS`(기본 5000)를 export 경로에만 적용. export는 전부 `export_request`로 남으므로 분포 정보는 그대로다.
  설정·compose·`.env.prod.example`·런북·성능 문서·시험(`test_export_uses_its_own_slow_threshold`).
- 남은 일: 소비자(Map으로 추정)가 수집 세대가 바뀔 때만 전수하도록(다른 저장소, 수집 시각 대조 미확인), 쪽 ETag는 선택.
  이 변경 전후의 `slow_request` 건수는 비교할 수 없다.

## 2026-11-29 — 공개 유가 시군구 통계 0.5초대 확인(FUEL-HISTORY-VERIFY 완료)

- 시각은 UTC(측정 2026-11-29 23:15 UTC = 11-30 08:15 KST).

- ea1c871d(#311) 배포 확인: 운영 backend 이미지 revision 라벨 ea1c871d, 컨테이너 코드에 `by_bytes`.
- 공개 GET 5회(`include_history=false`): 시군구 B027 0.56~0.93초(첫 회 1.85초), D047 0.51~0.67초, K015 0.44~0.75초. 배포 전
  0.9~1.8초, JIT-OFF 전 3~5초. 목록·기본 범주는 코드포인트(가나다)순이 됐다.
- backend `slow_request`(배포 후 342건) 중 유가 통계는 2건(기동 직후·측정 첫 회). 대부분은 `/service/exports/fuel-stations`
  285건(소요 최소 1.08·중앙 2.72·p90 4.62·최대 11.8초)이라 FUEL-STATIONS-EXPORT-SLOW로 남긴다.

## 2026-11-28 — 한글 collation 운영 진단(읽기 전용, 직접 실행)

- WSL SSH로 Odroid 공용 instance(`kor-travel-shared-postgres`, 11000)에 붙어 `scripts/diagnostics/collation-hangul-readonly.sql`과
  `pg_stat_statements`·EXPLAIN ANALYZE를 읽기 전용 transaction으로 실행했다. 쓰기 없음.
- 한글 키 4,600행 정렬 기본 11,678ms / C 442ms / ICU 1,093ms. 주유소 시도·시군구 묶음 1회 비교는 계획 미확인이라 판단에서 뺐다. 컬럼 단위 C는 유가 통계 `scope_key`
  둘만 가치가 있다. "시군구 가격 목록"·"지도 범위 시군구 목록"은 진단 시점 0.14·0.43초였다(형변환 join 가설은 틀렸다). 큰 평균의
  원인은 미확인 — 부하 겹침·캐시·generic plan 가설과 후속 확인 방법을 점검 문서에 적었다. 기록: `docs/audits/2026-11-28-hangul-collation.md` §6.

## 2026-11-28 — 공개 유가 시군구 통계: JIT가 아니라 한글 collation 정렬(FUEL-SIGUNGU-COLLATION)

- b96e40e(JIT-OFF) 배포 뒤 공개 GET 5회: 시군구 B027 1.40~1.77초, D047 1.02~1.48초, K015 0.87~1.32초(이전 3~5초보다는 낮지만
  목표 0.5초 밖), 시도 0.17~0.24초. Codex JIT A/B: 계획 비용 약 204로 `jit_above_cost` 100000에 못 미쳐 켬/끔 모두 `JIT:` 절이
  없다. JIT 가설은 기각(JIT-OFF는 무해해서 유지). 같은 문장 실행이 4.0·6.3·4.3초로 흔들리는 것은 호스트 부하 영향으로 본다.
- collation 진단(Codex, 읽기 전용): 한글 JSON 배열 `scope_key` 230개 정렬 노드가 기본 `en_US.utf8` 1.96초(첫 실행)·0.56초(반복),
  `COLLATE "C"`는 쿼리 전체 43ms. 인덱스 스캔은 0.8~400ms로 흔들려(첫 실행·호스트 부하) 절대값보다 같은 세션 비교가 근거다. 느린 부분은 DISTINCT의 Sort→Unique·`min()`·최종 ORDER BY였다.
- 변경: 정렬과 기본 범주 최솟값만 `COLLATE "C"`(SQLite는 기본 BINARY), CTE `DISTINCT` 제거(지정 범주 선택은 `LIMIT 1`,
  유종 ALL에서 여러 행이어도 한 값). 같음 비교는 기본 collation이라 색인 사용은 같다. 목록·기본 범주가 가나다순이 된다
  (예전 기본은 "전남광주통합특별시 강진군"). 시험 `test_page_orders_hangul_scope_keys_by_code_point_and_picks_the_first_by_default`.
- 정정: #308에서 운영 PostgreSQL을 "16(공용 16-alpine, 2026-11-28 16.9 확인)"으로 적은 것은 틀렸다. 16.9는 n150 시절 값이고,
  2026-11-28 운영 forest DB `version()`은 PostgreSQL 18.6(Debian, aarch64)이다. CLAUDE.md·architecture·shared-db-dagster·
  data-model·performance·ADR-018을 18로 되돌렸다. JIT-OFF 기록(아래 항목)의 "운영은 공유 PostgreSQL 16 alpine"도 같은 오류다.

## 2026-11-28 — Common 0.2.8·Python dev3 반영

- 공개·관리 UI의 Common 배포 산출물과 백엔드 Common 핀을 맞췄다. 관리 Dagster 실행 상세는 공통 오류 로그 필터를 사용하고 기존 처리 내역 조회와 취소·재시도 계약을 유지한다.
- 독립 리뷰 James의 필터 결과 접근성 지적과 Popper의 로그 조회 불가 표시 지적을 반영했다. 빈 결과와 조회 지연을 구분해 알리고 선택한 버튼의 초점을 유지한다.


## 2026-11-28 — ADR 범위 정리 2·3/3: 세부 이전과 사후 기록 ADR-018·019(ADR-SCOPE)

- ADR 17개 1,514줄 → 19개 1,087줄. ADR-013(258→127)·014(299→137)이 가장 컸다. 덜어낸 값·절차는 지우지 않고 옮겼다:
  export 운영 계약은 새 `docs/architecture/service-exports.md`, 014의 2026-10-13 설계 원문은 `docs/audits/`에 원문 그대로,
  004·005·009·016·017 세부는 data-sources·architecture·collection·performance·이미지 설계 문서로. 코드·테스트가 인용하는
  날짜 절("ADR-013 개정 2026-11-24" 27곳 등)은 같은 제목의 짧은 절로 남겨 anchor를 보존했다.
- 적대적 리뷰가 옮기는 과정에서 드러난 사실 오류를 잡았다(원래 ADR에 있던 것 포함):
  - export 경계: 2026-10-19부터 운영은 관리 gateway가 CIDR allowlist로 export를 backend loopback에 중계한다. 실제 경계는
    gateway CIDR + 토큰이다(옛 ADR은 "gateway는 export를 전달하지 않는다"). ADR-013 결정 2·ADR-014 결정 4를 상위 집합으로 정정.
  - 유가 24시간 창 네 번째 시작은 최대 45분 앞당겨진다(architecture.md의 15분 정정). collection.md의 "자동 재시도 금지"·
    "24시간 최대 3회 그대로"는 11-23 RetryPolicy·관리자 재시도 이후 틀린 문장이라 코드대로 고쳤다. 수집 30~50분 주석 → 실측 약 1.7시간.
  - 줄이는 중 뜻이 바뀐 결정을 되돌렸다: ADR-004 결정 2(typed 우선, 부족하면 raw + 자체 파서 — 주차 현황·IIAC는 아직 raw),
    ADR-014 결정 11(설계 리터럴, 운영 512m은 미결 drift), ADR-014 결정 6·9의 "소유자 결정 전 가정".
- ADR-018·019는 사후 기록이다. 원래 결정 근거가 저장소에 없는 부분(자체 DB 대비 비교, 공식 API 대신 브라우저 수집 이유)은
  "기록 없음"으로 적었다. ADR-018은 ADR-001(PG16·CI 동일)을 좁힌다 — 운영 공용 16, CI 18.

## 2026-11-28 — ADR 범위 정리 1/3: 기준·개정 규칙·목록 정정(ADR-SCOPE)

- 사용자 요청: ADR에는 되돌림 비용이 큰 아키텍처 결정만 담고 세부 구현은 명세·런북·PR로 분리한다(문서 부패 방지).
- 진단: 기준 문구는 이미 있었지만, 결정이 그대로인데 값·임계치가 바뀔 때마다 ADR 끝에 "개정·사실 갱신" 절을 덧붙여
  ADR-013(258줄)·014(299줄)가 살아 있는 명세가 됐다. 상태 칸에 진행 상황이 섞였고 목록은 ADR-017 누락·"다음 번호 017"이었다.
- 이번 변경: `docs/adr/README.md`에 3문항 체크리스트(비용·영향 범위·대안), 담는 것/담지 않는 것과 둘 곳 표, 개정 규칙
  (결정이 바뀔 때만 본문 수정, 결정 번호 유지·이동 표시), 상태 3종 고정. 010·014·015·017 상태 줄의 진행 상황은 tasks 참조로.
  CLAUDE.md의 "운영 PostgreSQL 18"을 16(공용 `postgres:16-alpine`, CI 18)으로 정정 — 2026-11-28 운영 진단에서 16.9 확인.
- 다음: 2/3 ADR-013·014 세부를 명세·런북으로 이전, 3/3 004·005·009·016·017 정리와 빠진 ADR(공용 DB·Dagster, OpiNet 브라우저 수집).

## 2026-11-28 — 공개 유가 시군구 통계 3~5초: PostgreSQL JIT 가설(JIT-OFF)

- 348048d 배포 뒤 공개 GET: 시군구 통계는 결과 없는 유종(ZZZZ)만 0.27초로 빨라졌고 실제 유종은 3~5초(TTFB) 그대로였다. #300의 0050
  인덱스 가설(범주마다 기본키 재하강)은 "빈 결과" 경로만 설명했다. 확인 기준을 ZZZZ로 둔 것이 원인을 가렸다 — 성능 확인은 실제 데이터 경로로 한다.
- 두 번째 가설(30일 범위가 모든 범주에 걸림)도 로컬 PG18 운영 규모 합성 데이터 EXPLAIN에서 기각했다(계획이 이미 `day = state.day`로 좁힘, 1ms). 수정 PR을 내지 않았다.
- 운영 읽기 전용 진단(Codex): 요청 4.0~5.7초 중 SQL 92~96%, pool 10~35ms. EXPLAIN 3.5초·계획 37ms인데 shared hit 351, 인덱스 스캔 4.6·11.1ms,
  CTE `Sort→Unique` 상위 노드 1.8초. 표 55MB·dead 6천 행, 공개 시군구 B027 230행·metrics 254KB. I/O도 행 수도 아닌 상위 노드 CPU — JIT 모양이다(운영 EXPLAIN의 `JIT:` 절은 아직 직접 보지 못했다).
- 로컬 x86 PG18에서 같은 문장: JIT 끔 2.3ms, 세 JIT 비용 기준을 0으로 강제하면 318ms(Inlining 69·Optimization 69·Emission 61ms, 시간이
  상위 Sort·Nested Loop에 붙음). ARM odroid에서는 초 단위가 될 수 있다(미측정). 운영에서 inlining·optimization까지 붙으려면 계획 비용이
  `jit_inline/optimize_above_cost`(500000)를 넘어야 하는데 로컬 비용은 약 490이다 — 운영 추정이 왜 그렇게 큰지(통계·bloat)는 운영 EXPLAIN 원문으로만 안다.
  운영은 공유 PostgreSQL 16 alpine이고, alpine 이미지도 JIT가 동작한다(리뷰 재현). 이 PR은 가설에 따른 무해한 변경이며 확정은 배포 뒤 측정이다.
- 수정: `app/db/session.py` API·수집 엔진 `server_settings`에 `jit=off`(연결 단위, DB 전체 설정·다른 서비스는 그대로). PG 시험
  `tests/test_db_session_jit.py`(`SHOW jit`, 세 기준 0에서 대조 연결은 JIT 절이 있고 앱 연결은 없음 — `COSTS OFF`면 JIT 절이 안 찍혀 쓰지 않는다).

## 2026-11-28 — 개인 유가 플러그인 VWorld 지도

웹 루트의 목록 전용 연결 누락을 수정하고 공식 AppBridge로 같은 위젯을 연결했다. fuel과 동일한 maplibre-vworld-react로 교체해 실제 PC/모바일 VWorld 지도·반경·가격 마커를 확인했다. WSL/Docker 집중검증·독립 재확인 완료, Native CI/이미지 적용과 Site 게시 결과는 별도다. [원인·검증·범위](reports/2026-11-28-fuel-plugin-vworld-map.md). Forest 운영 변경0.

## 2026-11-28 — 주변 유가 MCP Apps UI와 주유소 공유

네 유종 UI(등유 제외), 위치 동의·반경·가격/거리 정렬·지도/목록·지역 비교와 목적지 링크·공유를 구현했다. 로그인 없는 주유소 상세는 기존 fuel web의 고정 BFF 읽기와 저장 행 검증을 사용한다. 마이현대는 OS 장소 공유이며 차량 API·임의 deep link는 없고 실제 앱 수신은 미검증이다. WSL/Docker 집중시험과 두 독립 리뷰 수정·재확인, n150 PC/모바일 캡처를 마쳤다. [계약·검증·제한](reports/2026-11-28-fuel-mcp-app-ui.md). 다음은 최종 CI·소스 머지와 기존 개인 플러그인 게시 정산이다. Forest 운영 이미지·DB·수집·환경은 바꾸지 않았다.

## 2026-11-27 — 휴게소 먹거리 수집·export(REST-AREA-FOOD)

- PinVi 휴게소·고속도로 주유소 상세에 공식 메뉴를 보이기 위해(Map ADR-106: KREX 호출은 forest) 0615 휴게소코드정보와
  0502 휴게소 푸드메뉴를 하루 한 번 수집한다(`rest_area_food_collection_job`, 03:50 KST, `krex_rest_area_food`).
- `python-krex-api` PR #21(0502 경로 정정 `restBestfoodList`, 0615·0124 추가)을 핀했다.
- export `GET /v1/service/exports/rest-area-food`: 표준 코드 한 행에 메뉴 목록. 현재 집합은 마지막 성공 수집이 본 행 그대로다.
- migration `0051_rest_area_food`(표 2개). LLM 요약 없음(소유자 결정: 데이터만).

## 2026-11-27 — 공개 유가 지도 잔여 2건(FUEL-PUBLIC-MAP-RETRY-E2E·지도 유종 링크)

- FUEL-PUBLIC-MAP-RETRY-E2E 원인: 제품 배치 회귀도, 낡은 기대값도 아니었다. 시험이 외부 요청을 모두 막아 VWorld 타일이 전부 실패하고,
  지도 첫 idle에 "지도 타일 오류 · 목록 보기" 알림이 범위 요약 위 줄(`.map-feedback`, 34.5px)에 생겨 요약을 민다. 재조회 대기(측정 1)와
  성공(측정 2) 사이에 그 idle이 오면 34.5px로 실패한다. VWorld 키(`NEXT_PUBLIC_VWORLD_API_KEY`, 로컬 `.env.local`)로 빌드한 서버에서만
  재현되고, 키 없이 빌드하면 "지도 키 없음"이 첫 렌더부터 있어 두 측정에 같이 들어가 통과한다(f77de230 시험 추가 뒤 관련 코드 변화 없음 —
  빌드 키에 따라 결과가 갈렸다). 더미 키 빌드로 재현·확인했다.
- 수정: `e2e/public-fuel-isolation.ts`가 외부 요청은 막고 WMTS 타일만 1px 성공 이미지로 채워 6개 공개 유가 스펙이 공유한다. 부하 중
  public-fuel-ui2 "320px 가격 아이콘 하나"의 34.5px(같은 줄 두 상자를 차례로 재는 사이 알림 생성)와 public-fuel-map 첫 시험의
  "34px 어긋남" 주석도 같은 원인이었다. 공개 지도에는 목록 보기가 없어(`mapOnly`) 알림의 "· 목록 보기"를 빼고 "지도 타일 오류"로 쓴다.
- 병렬 부하의 또 다른 실패(새로고침이 "Internal Server Error"): `npm run start`의 `--hostname 127.0.0.1`로 띄우면 Next가 fuel proxy의
  rewrite를 다른 origin(`http://localhost:PORT`)으로 보고 자기 자신에게 HTTP로 다시 보낸다 — 그 연결이 `ECONNRESET`이면 500. `localhost`·
  `0.0.0.0`(운영 fuel-web)·생략은 내부 rewrite(`x-middleware-rewrite: /public/fuel`)라 운영에는 해당 없다. 시험 하네스 기준을 testing.md에 남겼다.
- 지도 유종 링크: 공개 지도 주소에 `?product=`(통계 화면과 같은 이름·코드)를 더했다. "지도에서 보기"·같은 최저가 "지도"는 그 가격의 유종을
  늘 싣고, 지도에서 오지 않은 통계 화면의 "유가 지도"는 링크가 정했거나 고른 유종만 싣는다(기본 휘발유는 싣지 않아 저장한 선택 그대로).
  지도는 `useSearchParams`로 읽어 그 유종 하나로 열고, 저장한 선택은 덮어쓰지 않는다. 지도에서 유종을 고르면 보이는 대로 저장하고 주소의
  `product`만 `replaceState`로 지워 새로고침·뒤로 가기가 링크 유종으로 되돌아가지 않는다. `from=map` 흐름·좌표·지역 선택 복원은 그대로다.
- 적대적 리뷰(James·Popper 독립, P0·P1 없음, P2 12건 모두 반영 또는 근거 기록):
  - James: 링크 유종이 조용히 평소 유종을 가림·첫 선택이 저장 값을 링크 유종 기준으로 바꿈(→ 트리거 "링크" 표시·접근 이름, 팝오버 안내와
    "저장한 유종으로 보기", 누르면 닫고 트리거로 초점), 기본 휘발유를 고른 것처럼 지도에 넘김(→ 링크가 정했거나 고른 유종만), 목록 보기 꼬리를
    정규식으로 떼어 문구가 바뀌면 조용히 깨짐(→ `MAP_LIST_HINT` 상수), 공개 e2e에서 타일 실패 경로가 사라짐(→ 타일을 일부러 막는 시험 375·1440).
    from=map에서 통계 유종을 바꾼 뒤 "유가 지도"가 옛 유종으로 돌아감은 소유자 요구(위치 복원)대로 두고 문서에 적었다. 저장 필터(지도 최저가)가
    링크 유종 하나에 적용됨은 직접 한 유종을 고른 것과 같은 규칙이라 두고 문서에 적었다. 지도 표시 불가 뒤 다음 행동 안내는 통계 단추가 늘 보여 두었다.
  - Popper: 원인·라우트 순서·WMTS URL·Next replaceState·hydration·하네스 주장은 확인. 시험 강도 지적 — 재조회 시험의 "타일 오류 없음" 확인이
    때를 못 맞춰 늘 통과(→ 지우고 위 타일 실패 시험으로 대신), 지도 키 없음 문구 떼기 미검증(→ vitest), 라우터가 늦게 따라오는 순간의
    `dismissedUrlProduct` 미검증(→ 늦게 갱신되는 useSearchParams 모의 vitest).
  - CI react-doctor: useSearchParams Suspense(→ page에 Suspense), MapQueryStatus 복잡도(→ `basemapNotices`로 분리).
- 재리뷰(같은 두 페르소나, P0·P1 없음, P2 모두 반영): 320px에서 "통계" 표시+조건 수가 유종 이름을 자름(새 e2e가 잡음 → 표시가 맨 앞 필터 아이콘 자리를 대신), 고속도로라 바꾼 휘발유를 고른 유종으로 넘김(→ 바꾸면 고른 것이 아님), 고른 휘발유가
  새로고침에 사라짐(→ 고르면 휘발유도 주소에 남김), 팝오버 첫 초점이 안내 단추라 안내를 건너뜀(→ `aria-describedby`·첫 초점은 첫 유종),
  저장한 적 없음·저장 불가에서 틀린 안내(→ 문구 분기), "링크"·"(으)로" 문구(→ "통계"·받침 계산), 320px 표시+조건 수 e2e, 타일 실패 e2e를
  키 빌드 기준 "지도 타일 오류" 정확 일치로, "저장한 유종으로 보기" e2e를 저장 이름 정확 일치로. 지도 → 통계 뒤 앞으로 가기에서 `from=map`이
  지워져 있어 "유가 지도"가 새 지도를 여는 것은 #301 재리뷰의 결정(표시는 첫 렌더에 읽고 지움 — 외부 사이트로 뒤로 가지 않게)이라 두었다.
- 검증: vitest(Windows Node 25에서 `fuel-price-distribution` "오전/AM" 1건은 main과 같은 ICU 차이), lint, type-check, react-doctor, build.
  격리 e2e(더미 VWorld 키 빌드, `--hostname localhost`) 공개 유가 6개 파일 320·375·390·1440px 전체 통과, 부하(10 workers × 3 fully-parallel)
  수정 전 2건 실패 → 1차 수정 뒤 222/222. 이후 같은 부하 재실행의 실패는 다른 에이전트 작업으로 CPU 93%인 때 시간 초과·context 정리
  초과였고 서버 로그에 오류가 없었다(4 workers·repeat 6 재실행 통과).

## 2026-11-27 — 유가 장기 추이 보류 P2 정리(FUEL-HISTORY-P2)

- PR #300의 보류·기각 P2를 모두 처리했다. 관리 `/fuel/statistics` 주·월 점은 툴팁·키보드 안내가 버킷 시작일 하루(`00:00 KST`)를
  보였다 → 실제 기록 범위·일수(`first_day → last_day KST · 기록 N일`, 유종마다 다르면 행마다). 공유 차트는 선택 필드 `span`만 더했다.
- 1년·모든 유종 표(약 1,825행)를 한 번에 그렸다 → 60행씩 쪽(표준 `OffsetPager`, 표 이름 `n/N쪽`, 쪽 안내 status, 터치 44px). 저장소에
  가상화 표 사용처가 없고 가상화는 native table role을 잃어 semantic table을 유지하는 쪽 나눔을 골랐다.
- 공개 추이 경로에 동시 상한이 없었다 → (리뷰 뒤) backend 동시 4건 + 12307 BFF·직접 합계 4(places와 다른 zone), 12301 4, 429 + Retry-After 2 problem+json(12307 CORS),
  응답 0.42~0.46MB용 256KiB 버퍼·임시 파일 없음. probe가 PR #300 template에서 11건 FAIL, 새 template 0 FAIL(WSL Docker).
- 0047·0050 오프라인 `--sql`이 `MockConnection.scalar`로 죽었다 → transaction 밖 DROP/CREATE CONCURRENTLY. 생성 SQL 순서 시험과 PG18에서
  실패한 CONCURRENTLY의 invalid 잔재(같은 이름 UNIQUE)를 바꾸는 시험, `0046:head --sql | psql` 실측(두 인덱스 valid, 버전 head).
- 휴게소 원천 가격(INTEGER) 1억 이상이 통계 point `NUMERIC(10,2)` insert를 넘쳐 공개 전체를 실패시켰다 → 그 값만 빼고 경고.
- 적대적 리뷰(PR #302, James·Popper 독립 실행, P0 없음) 반영:
  - Popper P1 오프라인 스크립트에서 CREATE 실패 뒤에도 `psql`(ON_ERROR_STOP=off)이 버전을 올림 → 버전 UPDATE 앞 `DO` 확인 문장(유효한
    인덱스가 없으면 예외), 문서에 `-v ON_ERROR_STOP=1`. P2 유효한 인덱스를 지우고 다시 만듦 → invalid 잔재만 이름 바꿔 지우고
    `CREATE … IF NOT EXISTS`(같은 OID 유지 시험). PG 시험 복구를 새 연결로·lock/statement timeout. PG16·PG18 모두 22 passed.
  - Popper P1 12307 BFF·직접 두 몫은 공개 BFF로 우회돼 외부가 12건 → 한 key 4건 + backend 동시 4건 초과 429(관리·공개 BFF 포함).
    P2 socket 버퍼를 메모리 계산에 포함·`keepalive_timeout 5s`·`reset_timedout_connection on`, 12301 전용 map, probe에 읽지 않는 연결·
    HEAD GET 확인·304 전달. P2 휴게소 2^31 이상은 수집 transaction도 실패 → 수집 저장 경계에서 범위 밖은 미제공(null), 문서 0022 정정.
  - James P2 pager 밑줄·표와 함께 가로 스크롤·아래쪽 배치 → pager를 표 위·스크롤 밖으로, 최신 날짜부터 정렬, 경계 쪽 초점 이동,
    안내 하나(건 단위), span 형식 검사, 주 버킷을 월요일 시작·first_day가 다른 mock과 정확한 hover 문구, 추이만 다시 조회 버튼.
    `IS_REACT_ACT_ENVIRONMENT` 전역 설정은 이 파일 모든 시험의 기존 관례라 그대로 두었다.
  - 재리뷰(P1 1·P2 다수): James P1 새 class `fuel-trend-table`이 주유소 이력 소형 표 CSS와 겹쳐 표가 160px 안쪽 스크롤·summary 28px →
    `fuel-long-trend-table`로 바꾸고 e2e에 안쪽 스크롤 없음·summary 44px. 다시 조회 초점 유지. Popper P2 backend 상한을 줄별(공개 6 =
    gateway 4+2, 내부 2)로 나눠 공개 부하가 관리 화면을 막지 못하게, 직렬화까지 자리 안. keepalive는 부분 완화로 문서 정정·probe에
    읽지 않는 연결 32건 메모리. 오프라인 확인 문장이 `_invalid` 잔재도 거절. 휴게소 0·음수는 예전처럼 저장(정수 아님·1억 이상·-2^31 미만만 null, 최종 확인에서 Popper가 하한 누락 지적).
  - 최종 확인: James 지적 없음, Popper P2 하한 하나 반영.

## 2026-11-27 — 공개 유가 지역별 통계 화면(FUEL-HISTORY-PUBLIC-UI)

- #300이 연 공개 경로(`statistics`·`statistics/history`)로 fuel web에 `/statistics`를 더했다. 관리 `/fuel/statistics` 파일은 다른 작업
  (툴팁·표 가상화·gateway 동시 상한)과 겹치지 않게 건드리지 않고 `FuelPriceChart`·`StatStrip`·`EmptyState`·`VirtualTable`만 재사용했다.
- 범위 4종·지역·유종·기간, URL 상태, 현재 값·최저가 주유소(공개 지도 링크)·기준 시각·반영 대기·36시간 오래됨, 기간 요약·추이·표,
  혼잡 자동 1회·Retry-After 대기 버튼, 응답 형식 검사. vitest(모델·화면·proxy·reader), 격리 e2e `E2E_PUBLIC_FUEL=true` 390·1440px 8건.
- 적대적 리뷰(James·Popper 독립) 27건을 모두 반영했다(PR #301 본문 표). 주요: 앱 안 이동으로 연 "지도에서 보기"가 전국 지도를 열었다
  (지도는 첫 렌더에 주소 좌표를 읽는다 → 새로 여는 링크), 뒤로 가기로 돌아오면 첫 요청 조건으로 돌아갔다(→ `useSearchParams`),
  고속도로 노선에 그 유종이 없으면 "통계 없음"으로 막혔다(→ 응답에 맞춘 지역으로 scope 결정·전체 노선 읽기), 운영 고속도로 자료의
  최저 184원·1,037원이 기간 최저가와 차트 y축을 망쳤다(→ 평균 70% 미만·160% 초과 제외, 운영 실제 범위 0.83~1.38 근거),
  "다시 조회"가 전체를 다시 받고 초점을 잃었다(→ 구역별·제목 초점), Retry-After HTTP-date·없음(→ 날짜 해석·3~6초·최소 5초).
  payload는 backend `include_history=false`로 30일 이력을 빼고, 클라이언트 1분 재사용·ETag 재검증을 더했다.
- 재리뷰(같은 두 페르소나): Popper는 P0·P1 없이 P2 5건, James는 P1 2건(지도에서 왔다는 sessionStorage 표시가 남아 "유가 지도"가 외부
  사이트로 뒤로 감, 고속도로에서 등유가 선택·비활성 동시) + P2 8건. 모두 반영: 표시는 `from=map` query(첫 렌더에 읽고 지움), 고속도로에
  없는 유종은 휘발유로 바꾸고 알림, 안내 이름은 앞서 받은 응답에서만(URL 글자 금지), 같은 최저가 목록은 펼칠 때 그 범주로 읽음,
  "노선 미제공" 표시 이름, 최저가 주유소 이상값 경고, 360px 미만 한 줄 지표, 평균 선만 기본(최저·최고는 켜기), 다시 읽는 동안 직전 값 유지·
  보이는 탭 1분 확인, 추이는 목록 뒤(동시 요청 1개), 강제 다시 읽기는 끝까지 읽은 뒤에 처리, JSON 아닌 200은 형식 오류.
- 격리 e2e `public-fuel-map.spec.ts`의 "자동 재조회 대기" 2건(375·1440)은 origin/main(47d62230) 빌드에서도 같은 34.5px로 실패한다
  (upstream을 닿지 않는 주소로 두어도 같다). 이 PR과 무관해 FUEL-PUBLIC-MAP-RETRY-E2E로 남겼다.

## 2026-11-26 — 유가 통계 장기 추이와 시군구 통계 읽기(FUEL-HISTORY-20261126)

- 소유자 요청: 지역 평균 등 통계를 수집 완료 시 저장해 빨리 보이고, 오래 보존해 긴 기간 가격 추이를 본다. 일별 통계(`fuel_statistics_daily`)는
  이미 영구 보존이었지만 30일 페이지만 읽었고 행마다 가격순 10곳 JSON이 있어 장기 읽기에 무거웠다.
- `fuel_statistics_history`(0049): 같은 키·typed 평균/최저/최고/주유소 수. 공개 transaction에서 그날 행 교체, 하루 첫 공개가 직전 공개일을
  일별 행에 다시 맞춘다(배포 중 옛 이미지 공개 대비). 기존 일별 행 31일 창 backfill(로컬 PG18 36일·3.6만 행·죽은 행 2배 표에서 0049+0050 4.7초).
  회당 지역 요약(`fuel_region_summaries`)은 노출하지 않았다(하루 3회 공개, 일별 정의와 충돌).
- API `/v1/forest/fuel/statistics/history`: 공개 state와 한 SELECT, 공개일보다 새 날짜 없음, 주·월 평균 = 일별 평균의 단순 평균,
  유종당 400점, 지정 bucket 초과·from>to·400개월 초과·scope_key 누락은 422 problem+json, weak ETag + `private, no-cache`.
  12301·12307 gateway, 공개 유가 BFF, 관리 BFF 허용 목록에 경로 하나 추가.
- 시군구 통계 2~3초(운영 공개 GET, 응답 없는 유종도 2.6~3.0초 → SQL): 현재 범주 읽기가 기본키 skip scan으로 범주마다 색인을 다시 내려간다
  (400일 합성: Index Searches 461·버퍼 3,494). 0050 `(source, scope, day, product_code)`로 1회·361버퍼. 응답은 동일. 운영 EXPLAIN은 권한 밖이라
  배포 뒤 공개 GET으로 확인한다(FUEL-HISTORY-VERIFY).
- UI: 관리 `/fuel/statistics` 기간 선택, 점이 많으면 최저·최고를 점선으로. vitest·격리 e2e(390·1440px).

## 2026-11-26 — 분석 사전집계 세대 시각 테스트 flaky 수정

- CI run 45627130633(1차, PR #298 문서 변경)에서 `test_refresh_generation_stays_before_first_snapshot_read`가 한 번 실패했다.
  원인은 테스트 계측이다: 시계를 NOW+11분으로 넘기는 `before_cursor_execute` listener가 엔진 전역이라, lifespan의 주차 이력 캐시
  재구성(기동 warmup 뒤 별도 session, 실패 로그에서 setup 중 시작·call 중 종료, 전체 적재·catchup 모두 `parking_snapshots`를 읽음)이 refresh
  시작 전에 읽으면 refresh가 `generated_at`을 잡기 전에 시계가 넘어갔다. 제품 코드(`refresh_default_analytics_cache`는 첫 읽기 전에
  `generated_at`을 잡는다)는 정상이다.
- listener를 검증 대상 refresh session의 연결로만 한정했다. 다른 session의 선행 읽기를 일부러 끼운 재현은 수정 전 실패·수정 후 통과했다.

## 2026-11-25 — Manager 자동 post-deploy warm·Common 예외 정정(MAP-CALL-FOLLOWUPS)

- kor-travel-docker-manager#651: `service-release apply-core-candidate forest --confirm`이 게시에 성공하면 lock·lease를 푼 뒤
  승인된 source-sha의 `post-deploy-warm.sh`를 자동 실행한다(상한 600초, 결과 JSON `post_deploy_warm`, 배포 성패 불변).
  소유자 결정(2026-11-25): 일정·sensor 복원 전에 돌아 주차 수집 공백이 는다(재사용 몇 초, 지문 변경 최대 약 8분) — 자동 실행을 기본으로 받아들였다.
  빼려면 `--skip-post-deploy-warm`. deployment.md·스크립트 헤더를 맞췄다.
- kor-travel-common#92: `openapi-exceptions.yaml` airport 항목을 현재 Forest에 맞췄다(M3는 export 503에만 `code`, N4 신규 등).
  M4(`request_id`) sunset 2026-12-31 연장 여부는 소유자 결정. `ci.yml`의 "Map vendoring" 주석을 ADR-013 결정 6에 맞게 고쳤다.

## 2026-11-25 — places `X-Limit-Applied`와 공개 per-client 제한 조사(MAP-CALL-FOLLOWUPS)

- backend `/v1/forest/features/places`의 목록 200 응답(재사용 페이지·상세, 낮은 축척 요약 제외)에 `X-Limit-Applied: <적용 limit>`을 붙인다.
  공개 gateway(12301·12307)는 판정 값을 upstream query 끝에 붙이므로 backend가 받은 값이 곧 적용 값이다. gateway는 통과만 시키고
  (location `add_header`가 12307 server 단위 CORS 상속을 끊는 문제를 피한다), 12307 `Access-Control-Expose-Headers`에 이름을 더했다.
  공개 유가·관리 BFF도 이 header를 넘긴다. OpenAPI 200 header 문서화, gateway-probe에 통과·위조·CORS 노출 검사를 더했다.
- 공개 places per-client 제한은 코드로 넣지 않았다. HAProxy 설정이 저장소 밖(OPNsense)이라 XFF 신뢰 근거가 관측 peer
  `192.168.1.1`과 Manager 문서 한 줄뿐이다. 운영자 확인 절차를 tasks.md MAP-CALL-FOLLOWUPS에 적었다.

## 2026-11-25 — Map 호출 개선 후속 정산(MAP-CALL-FOLLOWUPS)

- #293 gateway: CI `gateway-probe` job 추가(`scripts/gateway-probe.py`, 고정 digest nginx로 12301·12307 렌더링 비교·`nginx -t`·stub 동작 시험).
  12307 places location의 `proxy_temp` 기록을 버퍼 확대로 없애고 동시 상한을 걸었다.
- #294 export: T3 기준정보 artifact 입력 revision을 `RELEASE_SHA` 대신 본문 코드 지문(builder·관련 모듈 소스, page schema, 의존 버전)으로 바꿨다.
  관계없는 배포의 전체 무효화, API·code-server SHA 불일치로 head가 뒤집히던 문제, `unknown` SHA에서 경로가 꺼지던 문제를 없앴다.
  `/health`에 `reference_payload_fingerprint`, 배포 직후 준비는 `--expect-payload-fingerprint`(불일치 exit 4). 첫 배포에서 본문을 한 번 다시 만든다.
- #295 history: 원본이 바뀐 전체 재생성 결과를 버리지 않고 증분 기준으로 채택해 따라잡는다(update·delete·id 감소·늦은 commit이면 예전처럼 버림).
- #292: #277 배포 보류 해제와 `test_parking_history_rebuild_cost.py` flaky 수정.
- 각 PR은 적대적 리뷰(James·Popper)를 거쳤고 P0는 없었다. P1·P2 반영과 미룸 사유는 PR 본문에 있다.
- 남은 후속: Manager v2 warm 자동 호출, 공개 places per-client 제한, `X-Limit-Applied`, Common openapi-exceptions 항목, odroid 기준선 측정.

## 2026-11-24 — Map 호출 속도·실패 방지 개선 정산(MAP-CALL-REVIEW-20261124)

- 근거: [Map 호출 종합 검토](reports/2026-11-24-map-call-performance-reliability.md)(#272). 7개 영역 조사·반박 검증 뒤 개선 PR을 병렬 진행했다.
- 머지: #273 places admission, #274 T4 이력, #275 유가 신선도, #276 기준정보 prewarm, #277 export 오류 계약, #278 고속도로 저장 분리,
  #279 T1 export 성능, #280 gateway·관측, #281 이력 fallback·계측(#284 위로 축소), #285 고속도로 통계 diff·장기 복구, #289 places 후속.
  PR마다 적대적 리뷰(James·Popper)를 거쳤고 P0는 없었다. P1·P2는 각 PR 본문 '적대적 리뷰 반영' 절에 재현·수정·미룸 사유를 남겼다.
- 소유자 결정: Map이 not-current/소진된 busy 503을 받으면 "나이 기준 혼합"으로 처리한다. 제공 중 세대의 원천 나이가 데이터셋 경고선
  (유가 16h, 휴게소 유가 8h, 돌발 20분, 일 단위 2일) 안이면 초록 건너뜀, 넘으면 재시도 없는 실패다. Map #1549는 Map 세션이 #1542에 흡수한다.
- #277 배포 보류: export 경로 500→503 변경은 위 정책이 Map 운영에 들어간 뒤 배포한다. Map 세션 통보로 해제한다.
- 운영 측정 없음: 모든 성능 수치는 로컬·합성 측정이다. 배포 뒤 Server-Timing·`export_request` 로그·step metadata로 확인한다(보고서 §4.4).
- 사고: 첫 병렬 워크플로 중 수정 지시가 실행 중인 에이전트 사본을 하나 더 띄워 같은 worktree를 동시에 고쳤다. 워크플로를 멈추고
  에이전트를 하나씩 남겨 정리했다(실행 중 에이전트에는 메시지를 보내지 않는다는 교훈).

## 2026-11-24 — 전량 실패는 부분 성공이 아니다(ALL-FAILED-IS-FAILURE-20261124)

- 소유자 결정(2026-11-24): 부분 성공 기준값(고속도로 격리 5%, 공항 주차 격리 20%, 좌표 보강 '3건 이상이면서 50% 이상', 격리 주차장 직전 값
  유지 1시간)은 유지하고, **제공기관 전면 장애(대상 전부 실패)는 건수와 무관하게 실패**를 더한다. 감사(Map
  `docs/reports/2026-11-23-collection-failure-audit.md` §4 #13)와 #260 P1-3 후속.
- 좌표 보강(`_place_collection_error`): 이번 실행의 호출이 전부 실패하면(`provider_failed >= provider_calls`, 1/1 포함) run 실패,
  `error_code=ALL_SOURCES_FAILED`. 하루 호출이 1~2건이라 예전에는 VWorld·카카오가 완전히 죽어도 녹색 부분 완료로만 남았다.
- 카카오 실패 영수증의 재호출을 VWorld처럼 지수 대기(연속 실패 n번째 뒤 2^(n-1)일, 최대 30일, 401/403/429는 세지 않음)로 바꿨다.
  예전 1일 고정이면 결정적으로 실패하는 대상 하나가 새 규칙에서 매일 FAILURE를 냈다(적대 리뷰 P1). `backoff_skipped`도 싣는다.
- 공항 주차: 수집 결과에 `parking_sources_total`·`parking_sources_failed`(Map 경로 current 승격, 플래그 OFF 응답 수신 기준, 이미 걸린 KAC
  한도로 부르지 않은 KAC는 시도에서 뺌)를 싣고 성공·부분 성공 metadata에도 남긴다. 전부 실패면 사전집계 경보 처리 뒤 Failure
  (`ALL_SOURCES_FAILED`, `status=failed`, DB 상태는 `collection_run_status`, 원래 분류는 `source_error_code`). 예전에는 거절 원천의
  이력 전용 저장(`snapshot_count>0`)이나 요금 갱신이 `_has_collection_progress`를 통과시켜 SUCCESS + partial이었다.
- 관리자 콘솔: `ALL_SOURCES_FAILED` 고정 원인·대응, 시도·실패 원천 수와 VWorld·카카오 호출 수, 공항·좌표 단계 이름(이전에는 "등록되지 않은
  실행 오류"). vitest + e2e `dagster-all-sources-failed.spec.ts`(390·1440).
- 고속도로는 이미 보장됨을 확인(소통·돌발 모두 실패 → `status=failed`, 무효 행 전부 → 격리 거부). 문서 `architecture/collection.md`.
- 받아들인 비용·한계: 결정적 실패 대상 하나만 부른 날은 버스·항구 job FAILURE + export 준비 건너뜀(공항 job이 5분마다 준비), 호출 0건인
  날은 장애를 알 수 없어 녹색, DB 오류도 호출 실패로 센다(예전부터).
- 시험: `test_dagster_definitions.py`(1/1·2/2·호출 수 없는 실패 → 실패, 2건 중 1건 → 부분 성공, 공항 전 원천 실패 → 실패·한 원천 실패 → partial,
  필드 형식 검사), `test_parking_export.py`(Map·플래그 OFF 경로 원천 수, 한도 유예 KAC 제외, 거절 원천의 이력 진척),
  `test_kakao_place_locations.py`(지수 대기·키 전체 실패 제외).

## 2026-11-24 — 주차 통계 보관 적재 주 1회 정기 실행(PARKING-ARCHIVE-WEEKLY-20261124)

- 소유자 결정(2026-11-24): `parking_statistics_archive_job`(#259 문서 `parking-retention.md`)은 **보관 적재만** 주 1회 자동, 정리·원본
  삭제는 수동 유지(`prune_parking_raw` 계속 거부). 감사(Map `docs/reports/2026-11-23-collection-failure-audit.md` §2.2 "40일간 실행 0") 후속.
- schedule: 매주 월 05:10 KST, `coalescing_schedule`, `default_status=RUNNING`, `dagster/priority` 0, `dagster/max_runtime` 900초.
  유가(00:00, 보통 1~2시간·최대 3.5시간)·새벽 기준정보(02:30~04:45) 뒤. 5분 공항·고속도로와 매시 KRIC는 그 시각에도 돈다.
- 배치: 하루 공항 수집 2,016 버킷(14곳 x 144)인데 한 실행이 144 버킷이라 주 1회 한 배치로는 한 주의 1/14도 못 한다. op 설정
  (`max_batches`·`max_buckets`·`busy_retries`), 정기 run_config 50·2016·3, 수동 기본값 1·144·0(예전 그대로).
  `archive_parking_with_coverage(max_buckets=)`(1~2016). 배치 취소 시한은 run에 남은 실행 상한 기준.
- 공항 수집과의 관계: 보관 job은 예전처럼 공항과 같은 run group `parking`(상한 1)이다. 정기 실행은 새 배치를 240초 안에서만 시작해
  공항 run은 한 주기 안에서 늦어질 뿐이다. 처음 안(별도 run group + 공항 수집 lease 90초 대기 + 공항 run 양보)은 적대 리뷰에서
  버렸다 — 운영 Manager 설정에 새 group 상한이 없고, 공항 QUEUED를 기다리며 location 슬롯을 쥐는 우선순위 역전, 24시간 공항 hot
  path 변경이 문제였다.
- 결과: 마지막 배치 metadata + 합계(`batches`·`total_archived_buckets`·`total_global_buckets`·`busy_retries_used`·`max_batch_seconds`·
  `stop_reason`). 따라잡지 못하고 멈추면(`time_budget`·`max_batches`·`busy`) 성공 + 부분 완료 태그 + 경고(`oldest_pending_at`).
  `blocked`는 실패.
- 남은 위험(문서화): 처리량 미측정(미보관 행 탐색이 보관 이력에 비례), 첫 run이 운영 최초 비가역 backfill, `blocked` 경보가 Manager
  `schedule_no_success`에서 하루 뒤 풀림, 해소 절차 없음.
- 시험: `test_parking_archive_schedule.py`(달력·같은 시각 다른 schedule 없음·run_config·태그·group, 배치 이음·멈춤 사유·부분 완료 태그·
  busy 재시도·시간 예산·남은 상한 기준 시한·설정 범위, 정리 계속 거부), `test_parking_archive_observability.py`·
  `test_parking_archive_scope_metadata.py`·`test_parking_statistics_archive.py` 갱신.

## 2026-11-24 — 공항 통계 사전집계 갱신 지연 경보(ANALYTICS-REFRESH-ALERT-20261124)

- #271 이후 대시보드 묶음은 사전집계 갱신을 기다리는 동안 직전 사전집계를 내고, 사전집계 뒤의 새 적재가 40분(`DASHBOARD_REFRESH_GRACE`)을 넘기거나
  사전집계가 2시간을 넘기면 원본 계산(운영 ICN 25~30초, 504 위험)으로 떨어진다. 갱신 실패(`cache_refresh_failed`)·lock 경합 건너뜀(경고 로그뿐)이
  이어져도 알리는 곳이 없었다.
- 판정 하나(`analytics_refresh_health`, DB 상태만, 인덱스 질의 셋): 실제 공항의 기본 시계열 사전집계 중 가장 오래된 생성 시각과 그 뒤 적재된 가장 오래된
  관측의 나이. 15분(`ANALYTICS_REFRESH_WARN_AFTER`) 이상 `delayed`, 40분 이상 또는 사전집계 2시간 초과 `stale`, 관측은 15분 넘게 있는데 사전집계 없음
  `missing` — 셋이 경보. 대시보드 유예와 같은 술어(`collected_at > generated_at`). 미반영 적재의 `collected_at`이 run 초반에 찍히므로 느린 run은
  갱신 한 번 실패로도, 빠른 run은 3~4번 연속 실패에서 `delayed`가 된다.
- 알리는 곳:
  - 공항 수집 op가 갱신 뒤 같은 session으로 판정한다(15초 상한, 실패해도 수집 결과 그대로). 결과 metadata `analytics_refresh_status`·
    `analytics_pending_seconds`, 경보면 run 태그 `kortravel/analytics-refresh=<상태>` + `collection_outcome=partial`·`DERIVED_CACHE_DEFERRED` +
    한 줄 JSON 로그 `event=analytics_refresh_alert`. lock 경합 건너뜀은 `cache_refresh_skipped`.
  - run은 SUCCESS 그대로 — 처음 안(별도 점검 step을 Failure)은 적대 리뷰(운영) P1로 버렸다: 수집 성공 run을 FAILURE로 올리는 감사 §2.5 소음의 재발,
    Manager 경보가 원인(error_code)을 구분하지 못함, `schedule_no_success` critical 오발, step 프로세스 하루 288회 추가.
  - `/v1/forest/providers`에 `airport_analytics_cache`(선택 필드, `alerting` 포함, 판정 실패 시 null) → 관리 화면 홈 운영 상태 행·경보.
- Manager가 실제로 울리려면 Manager 쪽 규칙(run 태그 또는 providers `alerting`을 읽는)이 필요하다(소유자·Manager 후속).
- 시험: backend `test_parking_analytics_refresh.py`(상태 판정, 갱신 실패가 이어질 때 run SUCCESS + 태그·metadata·로그와 회복, 판정 실패 내성,
  lock 경합 건너뜀 기록, providers 필드·판정 실패 시 null), admin vitest `lib/analytics-refresh.test.ts`, admin e2e `analytics-refresh-alert.spec.ts`(390·1440px).

## 2026-11-24 — 30일 주차 이력 캐시 증분 갱신(PARKING-HISTORY-INCREMENTAL-20261124)

- 문제: `/v1/parking/history` 전체 응답용 30일 캐시를 수집마다 전량 재생성했다(55만 행 읽기·인코딩 + 85MB 본문 br·gzip, 운영 ARM 77~98초, 로컬
  0.25 CPU 22~37초 → 이번 측정 66~104초). 같은 프로세스라 수집 직후 다른 공항 요청이 함께 느려졌다(#271 측정 p95 3.0초, 운영 ICN 504 때 GMP도 504).
  재생성이 수집 주기보다 길어 `source_changed`로 게시하지 못하고 직접 SQL로 떨어지는 일도 이어졌다.
- 증분: 원본은 삽입 전용. 직전 읽기 최대 id 뒤 새 행이 닿은 (관측 시각, 주차장) 키만 찾고, 그 키의 옛·새 행을 전체 재생성과 같은 SQL
  (`history_rows_statement`, DISTINCT ON·live 우선·최신 수집)로 다시 골라 끼워 넣는다. 30일 창 밖은 잘라 낸다. 한 REPEATABLE READ transaction에서
  최대 id·행 수·본문을 읽는다. 늦은 낮은 id commit·삭제는 `count(*) WHERE id <= W` 불일치로, update·delete는 `pg_stat` 지문으로 잡아 전체 재생성.
  새 키 5만 초과(대량 이관)도 전체. 안전망: 마지막 전체 재생성 20시간 초과 + KST 03~04시면 전체 재생성.
- 날짜 조각: 항목을 범위마다 UTC 하루 단위 불변 조각으로 둔다. 증분은 바뀐 날짜 조각만 새로 만든다(55만 항목 전체 튜플 복사 0.3초 → 10~20ms).
- gzip 조각 이어 붙이기: 조각마다 독립 deflate(Z_FULL_FLUSH)를 한 번 만들어 보관하고 gzip 머리말·꼬리(CRC32 `crc32_combine`)로 조립한다.
  갱신 뒤 다시 압축하는 것은 바뀐 날짜와 첫 날짜뿐(예전 갱신마다 br 6 + gzip 9 전체 압축 약 7초 → 0.1초 안팎, x86). 크기는 같은 수준의 전체 압축과 같다. 캐시 적중은 gzip을
  받으면 gzip(br은 매 갱신 전체 압축이 필요해 gzip 미수락 클라이언트에만) — 공개 전체 이력은 br 1.2MB 대신 gzip 2.0MB를 받는다(소유자 확인 대상).
- 측정(로컬 합성 운영 규모 737,280행, 앱 0.25 CPU, #271과 같은 `bench_stats.py` 사이클, 호스트에 다른 작업 부하 있음):

  | 경우 | ICN 첫 요청 p50 / p95 | 다른 공항·현재값 p50 / p95 / max | 이력 갱신 1회 |
  | --- | ---: | ---: | ---: |
  | main(156bf5c) 1차 | 1.09 / 4.20초 | 1.20 / 6.80 / 11.42초 | 69~76초(전부 `source_changed`, 게시 못 함) |
  | main 2차 | 1.22 / 3.22초 | 3.07 / 9.14 / 13.69초(ReadError 1) | 100~104초(`source_changed`) |
  | 이 변경 | 0.34 / 0.70초 | 0.18 / 0.42 / 0.72초 | 증분 0.41~1.11초(전부 게시) |

  기동 직후 첫 전체 재생성은 그대로 55초(0.25 CPU)다. 측정 스크립트는 저장소 밖(scratchpad `bench_stats.py`·`bench.sh`)이고 throwaway 컨테이너만 쓴다.
- 시험: `test_parking_history_incremental.py`(무작위 수집 흐름 12 seed에서 증분 = 전체 재생성 bytes·순서·색인·gzip, 늦은 낮은 id commit 감지 → 전체,
  PG 실제 증분 = 전체, 조각 압축 재사용, `crc32_combine`), 기존 캐시 시험의 fake session을 REPEATABLE READ·한 문장 최대 id/행 수로 갱신.

## 2026-11-24 — 공개 분석 화면에 기간 분석 기준 시각 표시(ANALYTICS-BASIS-TIME-20261124)

- #271 이후 대시보드 묶음은 사전집계 갱신을 기다리는 동안(최대 40분, 원천 장애 시 최대 2시간) 직전 사전집계를 낸다. 화면에는 그 생성 시각이
  없어 늦은 통계를 알아볼 수 없었다(#271 받아들인 P2).
- backend: `DashboardAnalyticsResponse.analytics_generated_at`(선택, UTC) — 낸 네 기간 분석(임계 이벤트·임계 요약·요일 시간대·시계열) 중 가장 오래된
  생성 시각(사전집계면 `analytics_caches.generated_at`, 원본 계산이면 원본을 읽기 전 시각 = memo 기준). `analytics_age_seconds` — 서버 시계로 잰 나이.
- 공개 웹(parking-radar `/analytics`): 제목 곁에 "분석 기준 MM.DD HH:MM KST"(현황 화면의 "데이터 기준 시각"과 같은 형식, `<time>`). 나이가 30분 이상이면
  경고 톤 + "N분 전 집계". 나이는 서버 값 + 응답 뒤 흐른 시간(1분마다 다시 판정)이라 브라우저 시계가 틀리거나 재조회가 실패해도 맞다.
  수집(4~9분) + 갱신(운영 ARM 약 5분)이 한 job이라 평소에도 약 20분까지 늦을 수 있어 30분을 기준으로 했다(첫 안 20분은 리뷰에서 거짓 경고로 지적).
  좁은 화면에서는 제목 아래로 줄바꿈한다. 필드가 없는 이전 backend 응답에서는 줄을 만들지 않는다.
- 시험: backend `test_dashboard_reports_the_analytics_basis_time`(사전집계·유예·원본 계산 세 경로와 서버 나이), vitest `analytics-view.test.tsx`
  (정상·지연 톤, 브라우저 시계 어긋남, 필드 없음), e2e `analytics-basis-time.spec.ts`(320·390·1440px, 고정 응답, `E2E_PARKING_LAYOUT=true`).

## 2026-11-24 — 수집 직후 대시보드 통계 504 수정(DASHBOARD-STATS-OFFLOAD-20261124)

- 운영 배포 검증(odroid 8e9c6d07): 수집 직후 ICN `/v1/dashboard/analytics` 첫 요청이 backend 25.7~30.6초 → 프록시 10초 상한 504(2분 간격 25회 중 7회),
  같은 프로세스의 GMP 요청도 504. 30일 이력 캐시 재생성(77~98초)이 겹쳤다.
- 원인: 사전집계(`analytics_caches`)는 생성 10분 이내·그 뒤 같은 범위 새 적재 없음일 때만 쓰는데, 수집 commit 뒤 Dagster의 사전집계 갱신이 끝날 때까지
  (운영 ARM 약 5분) 모든 요청이 원본 계산(순수 Python, event loop 위)으로 떨어졌다.
- 수정: 대시보드 묶음만 갱신 유예(`refresh_grace`) — 사전집계 뒤의 새 적재가 모두 40분 안(수집 상한 30분 + 갱신)이거나 새 적재가 없으면, 2시간 안의
  직전 사전집계를 낸다. 유예보다 오래된 새 적재가 있으면(갱신 실패) 원본 계산. 원본 계산은 DB 읽기 뒤 계산을 thread로. 특수일 시각별 집계는 지난 날짜분 5분 보관,
  오늘(주말·공휴일)분만 매번 집계. `X-Analytics-Source` 머리말(cache·source·mixed). 갱신이 수집 lock 경합으로 건너뛰면 경고 로그.
- 버린 안: 30일 이력 재생성을 자식 프로세스(spawn)로 — 74만 행 pickling으로 재생성 7초 → 17~20초(x86 1 CPU), 수집 주기마다 `source_changed`로 게시 실패,
  다른 요청 p95도 나빠졌다. 이력 재생성은 thread 그대로, 증분 재생성이 후속.
- 측정(로컬 합성 운영 규모, 전용 throwaway PostgreSQL 18 2 CPU, 앱 CPU 제한): 15공항·64주차장·40일·5분 = 737,280행(30일 약 55만), 사이클마다 주차장별 관측
  1행 적재(수집 commit 흉내) 직후 ICN 묶음 1회 + 12초 동안 0.5초 간격 GMP 묶음·`/parking/current`, 이어서 Dagster와 같은 사전집계 갱신. 결과는 PR #271 본문 표.
- 적대 리뷰 2인(정확성: P0·P1 없음, 운영: P1 3건) 반영: 측정 추가, 주말·공휴일에 특수일 보관이 꺼지던 문제(오늘분만 매번), 유예 판정 여유(20→40분, 새 적재 없으면
  2시간까지), 경로 머리말·건너뛴 갱신 경고, 죽은 `_with_references` 제거. 받아들인 P2: 화면에 사전집계 시각 표시 없음, 공항별 commit 아님, 단독 timeseries route는
  엄격 조건 그대로, 원본 행 변환(`CompactSnapshot`)은 event loop에서.

## 2026-11-24 — 전체 이력 응답 이중 gzip 수정(HISTORY-DOUBLE-GZIP-20261124)

- 운영 배포 검증(odroid): `GET /api/backend/v1/parking/history?days=30`(limit 없음)을 `Accept-Encoding: gzip`으로 받으면 gzip이 두 겹이었다.
- 원인(재현: Next 16.4.6 `next start` + gzip을 내는 가짜 backend): `proxyFullHistory`가 backend 압축 스트림과 `content-encoding`을 함께 넘겼지만,
  Next는 route handler 응답의 `content-encoding`·`content-length`·`transfer-encoding`을 버린다(`send-response` FORBIDDEN_HEADERS). 머리말 없는
  압축 바이트를 Next 서버 압축(`compress` 기본값, gzip)이 한 번 더 감쌌다. br을 받는 브라우저도 br 위에 gzip이 덧씌워진 본문을 받았다.
  `Cache-Control: no-transform`은 next.config `headers()`의 같은 머리말이 먼저 박혀 route 값이 버려져 쓸 수 없었다.
- 수정: 무제한 이력은 next.config `rewrites`(beforeFiles, `limit` 없음)로 pages API `src/pages/api/full-history.ts`가 맡는다. pages API는 Node 응답에
  머리말을 직접 써 backend의 미리 만든 br·gzip 본문과 `content-encoding`·`content-length`를 그대로 넘기고, Next 서버 압축은 이미 인코딩된 응답을 건너뛴다
  (Next 16.4.6 재현으로 확인 — 정적 pages 경로가 App Router catch-all보다 먼저 잡히고 머리말이 보존된다). 같은 Node 수준 구현을 `src/lib/full-history-proxy.ts`로
  옮겨 App Router fallback(rewrite를 비껴 온 요청)과 공유한다 — fallback은 identity를 받아 스트림으로 넘기고, 압축 본문이 오면 풀고, 모르는 인코딩이면 502.
  pages 디렉터리가 생기면 `usePathname` 타입이 nullable이 되어 앱 셸에 `?? "/"`를 넣었다.
- 처음 안(전부 identity로 받고 Next가 gzip)은 적대 리뷰(운영 렌즈) P1로 버렸다: 공개 경로가 미리 만든 br 2.7MB 대신 요청마다 75MB 렌더 + Next gzip(약 5~6MB)이 되어
  2026-10-01에 3초 목표 때문에 도입한 사전 압축을 되돌린다.
- 시험: vitest `full-history-pages-route.test.ts`(br·gzip·identity 그대로 통과, `limit`·POST 404, 연결 실패 502 problem+json, rewrite 설정) +
  `backend-proxy-route.test.ts`(fallback). e2e `full-history-encoding.spec.ts`(gzip·br 한 겹, 압축 없음 퇴행 검출, 브라우저 fetch JSON — 운영에서 돌릴 수 있게
  비압축 요청은 하지 않는다). 로컬 재현(Next 16.4.6 `next start` + gzip 가짜 backend): 수정 전 빌드 e2e 3건 실패, 수정 빌드 3건 통과. 겹 수 2 → 1.
- 재리뷰(2인, P0·P1 없음) P2 반영: `?limit=`(빈 값)은 rewrite `missing`을 통과하므로 pages API가 404 대신 backend 응답(422)을 그대로 넘긴다.
  `verify-web-runtime.cjs`가 공개 웹 이미지의 pages 산출물(`/api/full-history`)을 확인한다. App Router fallback은 "도달 불가 방어"로 주석.
  e2e는 첫 관측이 25일보다 오래됐는지(질의 유실 퇴행)도 본다. 404 화면은 수정 전과 같다(상태 404, 같은 제목).
  받아들인 P2: HEAD도 backend GET을 열고 바로 끊는다(PR 전보다 짧게 점유), rewrite 대소문자 무시로 대문자 경로도 200, `/api/full-history` 직접 호출은
  같은 데이터의 별칭, 헤더 대기 상한은 번들별.
## 2026-11-24 — #263 사후 리뷰 후속: 격리 상태 표시·일시적 파싱 오류 재조회·주차 넘김 식별자 기준(ISOLATION-FOLLOWUP-20261124)

- #263(무효 행 격리·부분 성공)은 머지 전 적대 리뷰 없이 머지됐다. 사후 리뷰의 P1 1건과 P2 2건을 고친다.
- P1 운영 상태 표시: 공동 job의 공항 원천은 실행 상태(`partial_success`)만 보고 `collection_failed`로, 고속도로는 원천 상태(성공)만 보고
  성공으로 보였다. 격리가 늘 남는 행 하나 때문에 공항이 5분마다 영구히 실패로 보였다. 이제 `parse_isolated_rows`가 실행 오류 문장에서
  원천별 격리 행 수와 "다른 오류가 섞였는가"를 읽는다. 격리만 있으면 공항·고속도로 모두 상태 `partial_success`(공항은
  `shared_job_partial_success`), `isolated_rows=N`, 오류 코드 없음 — 관리 화면은 "부분 성공(격리 N건)"이고 확인 필요로 세지 않는다. 같은 job의
  격리 없는 원천은 성공이다. 격리 말고 다른 오류가 섞이면 지금처럼 실패다. 공개 collector-status의 실행 오류 표지도 격리만 있으면
  `rows_isolated`다. `ProviderCollectionStatus.isolated_rows`(선택 필드) 추가.
- P2 일시적 파싱 오류: #263이 `KrexParseError` 전체의 재조회를 껐는데 SDK는 잘린 JSON·HTML 게이트웨이 본문도 이 오류로 낸다. 재조회 생략은
  행 단위 결정적 실패(`KrexPartialParseError`)에만 두고, 그 밖의 `KrexParseError`는 빈/급감 집합처럼 한 번 다시 조회한다. 재조회 응답에서
  격리한 행이 있으면 그 격리 기록을 이어받는다.
- P2 주차 넘김: 격리 행 수로만 맞춰(빠진 수 ≤ 격리 수) 한 주차장의 실제 소멸과 다른 주차장의 무효 행이 겹치면 사라진 주차장을 최대
  1시간 내보냈다. 이제 격리 행 중 기존 parser가 식별한 `(airport_code, lot_id)`만 넘긴다. 용량 0(폐쇄)과 식별할 수 없는 행은 넘기지 않는다.
  고속도로 소통은 SDK가 무효 행의 식별자를 주지 않아 건수 기준 그대로다.
- 적대 리뷰(Popper·James) 반영: 공동 job 상태도 격리만 있으면 "부분 성공(격리 N건)"(`job_isolated_rows`), 격리만 있는 실행이 공항의
  최근 성공 시각을 앞당김, 격리 배지 경고 톤, 기존 parser가 해석하지 못한 행도 식별자(`parking_row_identity`)로 넘김(용량을 정확히 0으로
  보고한 행만 폐쇄로 제외), 모든 행 해석 실패(`failed to parse response record`)는 재조회하지 않음, 재조회도 실패하면 첫 파싱 오류를 남김(쿼터
  초과는 그대로), 공개 표지 판정 한 곳으로. 남긴 것(P2): 고속도로 소통 넘김은 건수 기준(SDK가 무효 행 식별자를 주지 않음), 격리 표시는
  해당 trigger의 최근 실행 기준, `unmapped_airport` 행은 식별할 수 없어 넘기지 않는다(#263은 넘겼다).
- 시험: `test_journey_api.py`(격리만/다른 오류 섞임의 상태), `test_forest_collection.py`(일시적 파싱 오류 1회 재조회·행 단위 실패 재조회 없음·
  재조회 격리 기록·`parse_isolated_rows`), `test_parking_export.py`(식별자 기준 넘김, 폐쇄·다른 공항 행은 넘기지 않음, 소멸+격리 동시),
  admin vitest `provider-status.test.ts`, e2e `provider-isolated-rows.spec.ts`(390/1440).

## 2026-11-24 — 고속도로·공항 수집의 무효 행 격리와 부분 성공(COLLECTION-PARTIAL-20261124)

- 배경(수집 실패 감사 2026-11-23 §2.3·§2.5 P1 #4, P2): odroid 14일 실패 중 공항 835건(IIAC 관측시각 표기)·고속도로 830건
  (`traffic flow response contains invalid records`)이 원천 일부 행 때문에 run 전체를 FAILURE로 올렸다. 읽기 전용 확인: 고속도로
  무효 행 실패 raw 11-09~15 840건(옛 메시지라 건수 없음), 0405 정상 집합 약 8,251행. IIAC 실패는 그 원천의 **모든** 행이 `.000` 표기
  였다(krairport #14가 고침) — 격리로는 못 받는 계약 결함이라 비율 상한에 걸려 지금처럼 실패한다.
- python-krex-api #20: 0405 일부 행 파싱 실패는 그대로 `KrexParseError`(`TRAFFIC_FLOW_INVALID_RECORDS`)지만 하위 클래스
  `KrexPartialParseError`가 유효 행·수신/파싱/불량 건수를 싣는다(기본 계약 불변). 이 저장소는 핀을 `6646be5`로 올린다.
- 고속도로: 무효 행이 5%(`HIGHWAY_MAX_INVALID_RATIO`) 이하이면 유효 행만 저장하고 원천은 성공, run은 부분 성공
  (`isolated_rows`, 오류 문장에 `received_rows/parsed_rows/invalid_rows`, Dagster `error_code=INVALID_ROWS_ISOLATED`). 넘으면 지금처럼 원천 실패.
  `_confirm_highway_payload`는 `KrexParseError`(무효 행·건수 불일치·목록 누락)를 더 이상 재호출하지 않는다 — 같은 응답은 같다. 빈/급감 재확인은 유지.
- 공항: `validate_parking_payload`가 행 단위로 검증한다. 무효 행(필수 필드 결측·SDK 정본 시각/수치 거부·기존 parser 미해석·용량 0·미매핑 공항·미래 시각)이
  20%(`PARKING_MAX_INVALID_RATIO`) 이하이면 그 행만 current에서 빼고 승격, run은 부분 성공. 집합 결함(완결 증거·건수·identity 중복·유효 행 0)은 지금처럼 거부.
  이력은 기존 관대한 parser를 행 단위로 적용(한 행 예외가 같은 원천의 이력을 지우지 않는다).
- 완결 집합 계약(ADR-013): current에서 빠진 주차장·구간은 소비자(Map)가 삭제로 읽는다. 무효 행의 identity는 알 수 없으므로 **직전 세대에 있었는데
  이번에 빠진 수가 격리 수 이하일 때만**, 관측이 1시간(`*_CARRY_FORWARD_MAX_AGE`) 안인 직전 current 행을 값·관측시각 그대로 새 세대에 넣는다.
  빠진 수가 더 많으면 실제 소멸이 섞인 것이라 넘기지 않는다(지금 동작). 계속 무효인 행은 1시간 뒤 빠진다.
- 관리자 Dagster 콘솔: `INVALID_ROWS_ISOLATED` 고정 사유와 "격리 행" 건수 표시(vitest + e2e `dagster-isolated-rows.spec.ts`).
- 범위 밖(부모 작업): `forest_collection_states` lock 재시도, max_runtime·priority, highway next_due 여유.

## 2026-11-24 — #262·#260 사후 적대 리뷰 P1 수정(POSTMERGE-REVIEW-20261124)

- #262(KAC 429 Retry-After)와 #260(좌표 보강 부분 성공)은 머지 전 적대 리뷰 없이 머지됐다. 사후 리뷰(Popper·James 렌즈) P1 4건 중 3건을 고친다.
- #262 P1-1: 같은 실행에서 KAC 429를 받은 뒤에도 요금 공항별 호출(최대 13곳, 호출마다 SDK가 Retry-After를 최대 3번 기다림)을 이어 갔다.
  `_kac_rate_limited`(이번 실행에서 KAC `KrairportRateLimitError`를 받았는가)로 주차 429 뒤에는 요금 루프에 들어가지 않고, 요금 429면 남은
  공항을 멈춘다(Retry-After가 없어도).
- #262 P1-2: 공개 인천 운항현황 조회(공개 HTTP 요청 안)가 SDK 기본 재시도로 429마다 최대 약 90초를 기다릴 수 있었다. 이 경로만
  `retries=1`, `max_retry_after=3초`. 대신 Retry-After가 있는 rate_limited는 그 시간만큼만(최소 30초, 최대 설정 backoff) 캐시한다
  (재리뷰 P1: 몇 초짜리 429 하나로 화면이 1시간 rate_limited가 되지 않게).
- #260 P1-4: 인증·쿼터·연속 장애로 남은 VWorld 실패가 그 순간 부른 대상의 지수 대기(1→2→4…30일)에 들어가 키 교체 뒤에도 하루 넘게
  막혔다. 키 전체 문제(`VworldAuthError`·`VworldRateLimitError`)는 대상 대기에 세지 않는다. 연속 장애로 멈춘 실행의 실패는 계속 센다
  (재리뷰 P1: 매일 같은 오류를 내는 대상이 셋 이상이면 장애와 구분되지 않아, 세지 않으면 지수 대기가 무력해지고 job이 매일 실패한다). 일 단위 대기에 2시간 여유(매일 조금 이른 실행이 하루씩 더 밀리던 경계). 대기로 건너뛴 대상 수 `backoff_skipped`를 op metadata에.
- 남긴 것(소유자 결정): #260 P1-3 — 평소 하루 호출이 1~2건이라 VWorld 전면 장애가 "실패 3건 이상 + 50%" 조건에 닿지 않아 run은 SUCCESS
  partial로 남는다. 한 대상의 결정적 실패와 제공기관 장애를 호출 1~2건으로는 구분할 수 없어 임계를 바꾸지 않았다. #262 P2(취소 시
  quota 예약 미기록, Retry-After 7일 상한 등)는 후속.
- 시험: `tests/test_airport_retry_after.py`(주차 429 뒤 요금 0회, 첫 요금 429 뒤 남은 공항 0회, 공개 조회 상한), `tests/test_place_locations.py`
  (키 전체 실패는 대기에 세지 않음, 2시간 여유, 중립 항목 streak).

## 2026-11-24 — 고속도로 돌발 0건 집합을 성공으로 게시하지 않음(INCIDENT-EMPTY-SET-20261124)

- Map n150 14일 재분류: `/v1/service/exports/highway-incidents/active`가 **0건 집합을 200으로 37회** 냈다(직전 최대 167~351건;
  11-10 03:03, 11-11 09:23, 11-15~11-23 다수, 11-23만 13회). Map은 이를 전국 돌발 전량 해소로 읽는다.
- 경로(코드 확인): KREX 실시간 문자정보(`/openapi/burstInfo/realTimeSms`)는 `count`와 목록을 주고 SDK는 `count=0`·빈 목록을
  "완결 스냅샷"으로 통과시킨다(`complete_sources`). `_confirm_highway_payload`는 완결 증거가 있는 원천의 빈 결과를 재확인 없이
  받아 `_store_incidents`가 행 없이 `last_success_at`만 올렸고, export는 `collected_at >= last_success_at`인 행(0개)을 정상 집합으로
  냈다. 완결 증거가 없는 빈 응답은 이미 재확인·거부했다(0건 교체 거부 33회가 그쪽).
- 수정: 돌발은 완결 증거가 있어도 직전 성공 건수(baseline)를 읽고, 0건이거나 4배 넘게 줄면 의심 결과로 보고 한 번 다시
  조회한다(적대 리뷰 P1: 0건 뒤 재조회 1건이 그대로 성공하던 구멍). 다시 받아도 비면(완결 증거 두 번이어도)
  실패로 기록한다 — 마지막 성공 집합과 `last_success_at`은 그대로, `last_error`가 남아 export는 503(not-ready)이다. 소통(traffic)과
  0건이 아닌 급감은 두 완결 응답이 같은 건수일 때만 받는다. 0건 실패는 문구
  `empty incident set after one re-fetch`로 따로 남겨 빈도를 셀 수 있다. 남긴 것(P2): 진짜 0건이 오면 빠져나갈 길이 없다(전국 scope라
  가능성 낮음), 0건이 이어지면 5분마다 2회 호출, Map 쪽 문서·`allow_empty_below_baseline` 경로 정리는 Map 후속. 옛 시험의 "완결 0건은 전량 해소" 계약은 운영 근거로 뒤집었다.
- 시험: `tests/test_forest_collection.py`(완결 0건 두 번 → 실패, 완결 0건 뒤 재조회 1건 → 성공),
  `tests/test_service_exports.py`(106건 뒤 완결 0건 → 503·마지막 성공 유지·다음 정상 수집으로 회복, 2건 → 1건 → 0건 → 503).
- 같은 export의 `ForestExportNotCurrent` 83회(11-09~23): export는 돌발 원천의 `last_error`가 있거나 마지막 성공이 30분을 넘으면
  503이다. 돌발 수집 실패(KREX 5xx·시간 초과·DNS 등)는 다음 성공(5~10분 뒤)까지 503이 되고, 고속도로 실효 주기 약 9분(기동 지연으로
  한 tick 건너뜀 — DAGSTER-RUNTIME-PRIORITY-20261124가 고친다)과 장기 정지(11-13 daemon 무음 2시간, 11-17 PG PANIC, 11-20 location 정지
  1시간)가 30분 창을 넘긴다. 이번 수정 뒤에는 0건 응답도 not-ready 쪽으로 옮겨 간다(0건 200 → 503).

## 2026-11-24 — 좌표 보강 일부 실패를 부분 성공으로(BUS-REF-PARTIAL-20261124)

- 수집 실패 감사(2026-11-23, Map 저장소 `docs/reports/2026-11-23-collection-failure-audit.md` §2.2·§4 #12)의
  "bus_reference: VWorld 보강 실패가 run 실패" 항목. odroid 읽기 전용 조회(Dagster GraphQL·`raw_api_responses` SELECT):
  bus_reference 최근 20 run 중 실패 7건 가운데 5건, place_location 실패 5건, maritime 실패 1건이 모두
  `enrich_new_reference_locations`/`collect_place_locations`의 `vworld_provider_failed=1`(호출 1건 중 1건)이었다. 원인은 한 곳 —
  철도역 1096의 주소 칸 `서울시 강서구 방화동 886 \n서해선 김포공항역 역무실`(줄바꿈 뒤 안내 문구)을 그대로 보내 VWorld가 매일
  `VworldServerError`를 냈고, 비네트워크 실패 하나에 수집 루프가 `break`해 뒤 대상도 막았다. 실패 TTL 1일이라 매일 03:30 bus job이
  먼저 이 대상을 만나 실패하고, 그 뒤 export 준비(`prepare_reference_exports`)까지 건너뛰었다. 나머지 2건은 TAGO 급감 재확인(별개, 정상 거부).
- 변경
  - `rail_address_query`는 주소 칸의 첫 줄만(공백 정리) 검색어로 쓴다. 입력 서명은 원문 그대로다.
  - VWorld 좌표 수집: 대상 하나의 실패는 그 대상만 실패로 남기고 다음 대상으로 간다. 인증·쿼터는 첫 실패, 그 밖은 연속 3건
    (`MAX_CONSECUTIVE_PROVIDER_FAILURES`)에 멈추고 `provider_blocked=1`. 실패 대상의 재호출은 연속 실패 n번째 뒤 2^(n-1)일(최대 30일).
    카카오도 같은 연속 실패 상한·`provider_blocked`(401/403/429)를 쓴다.
  - Dagster 판정(`_place_collection_error`): 실패는 예외로 끝난 수집, `provider_blocked`, 실패 3건 이상이면서 호출의 50% 이상,
    설명 없는 부분 성공. 그 밖의 호출 실패는 부분 성공 — run SUCCESS, `kortravel/collection-outcome=partial`, metadata
    `collection_outcome=partial`·`partial_parts`·`*_provider_calls/failed/blocked`, 경고 로그. bus/maritime 보강 op와 독립
    place_location/kakao job이 같은 규칙을 쓴다. 항구 기항지 조회 실패(`_reference_error`)는 바꾸지 않았다.
- 관리자 화면: Dagster 콘솔은 이미 partial 태그를 "자료 확인 필요 실행 · 부분 완료"로 보인다(표시 코드 불변). 해당 실행이 실패 목록에서
  부분 완료 목록으로 옮겨 가는 것을 e2e 고정 응답으로 확인한다.
- 검증: 관련 backend 시험 160건(WSL, PG18) 통과. 관리자 e2e `dagster-partial-outcome.spec.ts`+`dagster-retry.spec.ts` 5건을 n150(gate-slot,
  node 26.13.1 빌드·chromium)에서 통과. 적대 리뷰 서브에이전트는 포크 작업 제약으로 돌리지 못해 James/Popper 두 렌즈의 자기 검토로 대신했다.

## 2026-11-24 — 5분 job 실행 상한·큐 우선순위·고속도로 next_due 여유(DAGSTER-RUNTIME-PRIORITY-20261124)

- 감사(Map `docs/reports/2026-11-23-collection-failure-audit.md` §2.5 P1 #9·#11, §2.6 #9, §4 #12·#13):
  - 5분 job(공항·고속도로)에 4시간(`14,400`초) 상한이 붙어 있었다. coalescing schedule은 같은 job이 QUEUED·STARTED인 동안 tick을
    버리므로, 걸린 run 하나가 최대 48 tick을 막는다.
  - `dagster/priority`가 없어 공용 run 큐가 찰 때 실시간 현황과 하루 한 번 backfill이 같은 순서로 섰다.
  - 고속도로 `next_due_at` = 시작 + 300초에 여유가 없어, 다음 run의 기동 지연이 조금만 짧아도 "아직 이르다"로 건너뛰었다
    (odroid 14일 498 run `skipped`, 실효 주기 약 9분).
- 변경:
  - `JOB_MAX_RUNTIME_SECONDS`: 공항 1,800초(6주기 — 같은 run의 본문 준비 step까지 나눠 쓰고, 느리지만 끝나는 상류를 끊지 않게),
    고속도로 1,200초(4주기 — 조회·재확인 각 2x120초, 저장, claim 예약 1,140초를 덮음), 기준정보 본문 준비 180초(기존).
    나머지는 4시간 유지(유가 브라우저 3.5시간, 4시간 이상 주기, 이어 하기 backfill).
  - op 안의 cancellation deadline은 run **시작**부터 잰 실제 run 태그(`dagster/max_runtime`)의 남은 시간 − 60초다
    (`_run_deadline_seconds`; 못 읽으면 step 기준). step이 둘인 공항 run과 기동이 늦은 step도 run monitoring보다 먼저 끝나 실패를
    직접 기록한다. 인프라 재시도 sensor 정책도 job과 같은 상한을 쓴다(common sensor가 재시도 run 태그를 정책으로 덮으므로).
  - `JOB_PRIORITIES`(`dagster/priority`): 공항·고속도로 10, 유가·휴게소 유가·기준정보 본문 준비 5, 나머지 0. 공용 instance 큐 전체에서
    비교되는 값이라 음수는 두지 않았다(forest backfill이 다른 테넌트 뒤로 굶지 않게). Manager 문서에는 아직 테넌트 priority
    합의가 없다 — 소유자 확인 사항.
  - 고속도로 성공의 다음 예정: 정기 tick이 띄운 run은 **tick 시각**(`dagster/scheduled_execution_time`) + 300초 − 30초. 기동 지연이
    흔들려도 다음 tick run은 늘 예정 뒤라 건너뛰지 않는다. tick이 없는 실행(수동·in-process·관리자 재시도)은 예전대로 시작 + 300초.
    실패는 예전대로 실패 시각 + 300초(다음 tick 하나를 건너뛰는 자연 유예 — 결정적 오류의 재호출을 늘리지 않는다).
- 적대 리뷰(Popper·James) 반영: 공항 상한 900→1,800초와 run 시작 기준 deadline(P1 두 건), 90초 여유 대신 tick 기준(실패 경로는
  되돌림 — 라이브 e2e `next_due_at > now` 규칙 보존, 관리 화면에 지나간 예정 시각이 덜 보임), 음수 priority 제거, 문서 갱신
  (shared-db-dagster·dagster-recovery·architecture). 남긴 것(P2): 5분 job이 매번 상한에서 끊기면 정체 경보 대신 run FAILURE로만
  보인다(recovery docstring), op deadline 초과의 TimeoutError가 관리 화면에서 "요청 시간 초과"로 분류된다(이전부터).
- 시험: `tests/test_job_runtime_priority.py`(상한 범위·최악 경로, 우선순위, 재시도 sensor, run 시작 기준 deadline·fallback,
  tick 태그 읽기, tick 기준 예약·tick 없는 예약·실패 예약), `tests/test_dagster_cadence.py` 태그 갱신.

## 2026-11-24 — 상태 행 쓰기의 전역 직렬화 제거(COLLECTION-STATE-LOCK-20261124)

- 감사(Map `docs/reports/2026-11-23-collection-failure-audit.md` §2.5 P0 #2, §4 #5)와 부모 재분류: odroid 14일
  `UPDATE forest_collection_states` lock timeout 38건(공항 26·휴게소 유가 10·유가 2)이 **전부 11-18 23:25Z 이후**다.
- 근본 원인(코드 확인): b51afb2(0045 `places_input_revision`, 11-19 KST 배포)가 장소 입력 표마다 문장 trigger
  `kt_places_revision`을 달았고 `forest_collection_states`도 그 대상이다. trigger는 쓰기 문장마다
  `reference_export_input_revisions`의 `places.forest_collection_states` **한 행**을 UPDATE하고 그 잠금은 commit까지 남는다.
  이 표는 모든 수집기가 claim·성공·실패마다 쓰므로, 0045 전에는 자기 source 행만 잠그던 상태 쓰기가 수집기 전체에서 한 행에
  줄을 섰다. 상태를 쓴 뒤 저장을 이어 가는 transaction(고속도로 175초+, #258이 순서를 고침)이 있으면 다른 수집기의 상태
  UPDATE가 5초 뒤 실패했다. 024c808(0044 인덱스)은 잠금 경합을 만들지 않는다.
- 수정(0048 `states_revision_digest`): `forest_collection_states`의 trigger 4개를 지운다(component 행은 배포 중 옛 이미지가
  503을 내지 않게 남긴 죽은 행 — 적대 리뷰 P1). 장소 캐시(`place_map_cache`)는 이 표만 revision 카운터 대신 같은 REPEATABLE READ
  snapshot 안에서 표 내용 digest(`sha256(string_agg(row_to_json(s) ORDER BY source))`, 수십 행)를 읽어 캐시 키에 넣는다 — 어떤 상태 변화도 캐시를 무효화하는
  의미는 같고, 다른 표의 trigger·카운터는 그대로다. 이제 서로 다른 source의 상태 쓰기는 서로 기다리지 않는다.
- 재시도로 덮지 않았다. 처음 만든 SKIP LOCKED 재시도·보유자 로그 안(PR #261 첫 커밋)은 원인 확인 뒤 버렸다 — 직렬화 지점 자체가
  없어지면 같은 source 행의 쓰기만 남고 그것은 job별 단일 실행이라 경합 상대가 없다. 유가·휴게소 유가 op의 DB 일시 오류 재시도(#258)는 그대로다.
- 시험: `tests/test_collection_state_concurrency.py`(열린 상태 transaction이 있어도 다른 source 상태 UPDATE·INSERT가 200ms
  lock_timeout 안에 끝남, trigger 0·component 행 유지·다른 표 trigger 40), `tests/test_places_revision_cache.py`(상태 표 INSERT·UPDATE·DELETE·
  TRUNCATE가 여전히 캐시를 다시 만들게 함 — 기존 parametrize, migration 왕복은 head까지).

## 2026-11-24 — KAC 429 backoff·Retry-After와 유가 통계 정리 결과 가시화(COLLECTION-AUDIT-20261123 §2.5 P2)

- 근거: 수집 실패 감사(2026-11-23, kor-travel-map `docs/reports/2026-11-23-collection-failure-audit.md`) §2.5 P2
  "krairport 429 즉시 재시도", "prune 실패 비가시".
- krairport 429: python-krairport-api #15(`9ea20ef`)가 429·5xx·네트워크 재시도를 즉시 재호출에서 지수 backoff + jitter로 바꾸고,
  `Retry-After`(초·HTTP-date)를 존중하며 30초를 넘는 요구는 기다리지 않고 `KrairportRateLimitError.retry_after`로 돌려준다. 이 PR은 그
  커밋으로 핀을 올린다. 수집기(`CollectionService`): SDK가 이미 기다리고 포기한 KAC 429를 같은 수집에서 곧바로 한 번 더 부르지 않고,
  `retry_after`가 있으면 KAC quota 예약을 `시작 + max(설정 backoff(quota 표지일 때만), Retry-After)`로 정한다. Retry-After 없는 HTTP 429는
  예전처럼 예약을 만들지 않는다.
- 유가 통계 정리: `cleanup_fuel_statistics`가 지운 행 수만 돌려주고 실패는 예외 종류 한 줄로 삼켰다(호출자는 반환값을 버렸다).
  이제 `FuelStatisticsCleanup(deleted, outcome=done|budget_exhausted|failed, cause)`를 돌려주고, 실패·예산 소진은 가린 한 줄 경고로
  남긴다(유가 op가 이 logger를 Dagster event log로 넘긴다). 오피넷·휴게소 유가 결과와 op metadata에 `fuel_statistics_cleanup`·
  `fuel_statistics_pruned_rows`가 실리고, 관리자 실행 상세가 실패는 경고 안내, 예산 소진은 경고 없는 안내로 보인다. 정리는 여전히
  원천 성공과 분리한다(수집 결과 종류·run 성공은 바뀌지 않는다). #251의 배치 삭제·60초 예산은 그대로다.
- 남은 것: 정리는 여전히 저장이 성공한 수집 뒤에만 돈다(유가 수집이 연속 실패하면 정리도 멈춘다) — 이번 범위 밖.

## 2026-11-24 — 주차 통계 archive job의 schedule 부재는 의도(PARKING-ARCHIVE-SCHEDULE-20261124)

- 수집 실패 감사(2026-11-23 §2.2)의 "parking_statistics_archive_job: 코드에 있으나 40일간 실행 0" 항목. odroid Dagster GraphQL 읽기 전용
  조회로 run 0건을 확인했다. 의도 확인: `docs/architecture/parking-retention.md` 머리말("첫 단계는 … 수동 backfill만. 자동 schedule …
  수행하지 않는다")·op 주석("reader 전환 전 자동 schedule/삭제는 없다")·tasks T-PARK-RET-CURRENT("prune OFF·운영 삭제/스케줄 변경0").
- 결정: schedule을 추가하지 않는다. 근거(영구 통계 reader 없음, 원본 정리 차단으로 손실 없음, `blocked` 보류를 처리할 운영 절차 없음)를
  parking-retention.md "자동 실행 보류" 절에 남겼다. 자동 적재를 켜는 시점·원본 정리 자동화는 소유자 결정이다. 코드 변경 없음.

## 2026-11-23 — 공개 parking-radar 비율·관리자 look 정렬

- 소유자 요청("좀 더 비율좋게", forest admin과 같은 look). 대상은 공개 앱 `frontend/`(이름 parking-radar) 전체 셸과 현황 화면.
  지도는 없고 "레이더/게이지"는 주차장별 잔여 도넛(`ParkingPie`)이다.
- 이전 결함(n150 고정 응답 스크린샷 320/390/768/1440): 모바일 도넛이 카드 폭 전체(240px 원)라 주차장 4곳만으로 현황이 2,800px,
  요약 세 칸이 2열에 놓여 한 칸이 비었고, 카드마다 18~42px 퍼지는 그림자·16px 반경·베이지/주황 팔레트가 관리자와 달랐다.
- 변경: 색·형태 토큰을 관리자 값(forest-palette.css, 반경 6/8px, 컨트롤 36px, 그림자 없음, 7단 글자 크기)으로, 머리는 관리자
  상단 바 모양(한 줄 제목 + line 탭 + outline 새로고침), 필터는 관리자 /parking과 같은 `@kor-travel/ui/map-controls` 필터 바.
  배치는 `src/app/parking-public.css`(`.parking-public`)가 갖는다 — 관리자 `.parking-admin`과 대칭이라 관리자 화면은 바뀌지 않는다.
  도넛 카드는 도넛 6rem + 수치 옆 배치, 요약은 390px 이상 합계 한 줄 + 둘 반씩, 320px 한 열. 모바일 터치 표적 44px.
- 공유 `parking.css`에서는 더 쓰지 않는 `.control-band`·`.refresh-button` 규칙만 지웠다(관리자는 쓰지 않음). 다크 프로필은 유지
  (common tokens 다크 값, 브랜드는 관리자 파랑 계열).
- 시험: `tests/parking-public-palette.test.ts`(공개 토큰 = 관리자 팔레트), `e2e/parking-layout.spec.ts`(320/390/1440 넘침·44px·
  비율, `E2E_PARKING_LAYOUT=true` 로컬 미리보기에서만).
## 2026-11-23 — 관리자 Dagster 콘솔 "재시도" 감사 기록(FUEL-RETRY-20261123 UI)

- 이미 있던 "같은 작업 다시 실행"(실패·취소 run의 같은 job을 기본 설정으로 새로 launch, `kortravel/admin-retry-of`, 멱등 요청 ID,
  세션·origin 검사)을 "재시도"로 이름을 바꾸고 감사 기록을 더했다. 수집 job은 단일 op라 실패 단계부터 다시 하는 것과 같다.
- 감사: launch·retry run에 `kortravel/admin-actor`(검증된 세션 사용자) 태그(요청 시각은 run 생성 시각; 멱등 복구가 같은 launch 본문을 다시 보내야 해서 시각 태그는 두지 않는다), 모든 변경 요청(실행·재시도·
  취소·예약 시작/중지)에 컨테이너 stdout JSON 한 줄(`forest_admin_dagster_action`: 요청자·action·대상·요청 ID·결과 상태). 쿠키·
  Dagster 원문은 싣지 않는다. 실행 상세에 "재시도 원본"(링크)·"관리자 요청"(요청자·생성 시각)을 형식 검증 뒤에만 보인다.
- 실패 진단에 `OPINET_BROWSER_RESOURCE_POLICY`와 op metadata `auto_retry`(자동 재시도 여부)를 더했다. 유가 재시도가 8시간 예약에
  막히지 않는 것은 백엔드 PR(같은 task)이 맡는다.
- e2e `dagster-retry.spec.ts`(390·1440px, BFF 응답 고정).

## 2026-11-23 — 유가 수집 실패 원인과 자동 재시도(FUEL-RETRY-20261123)

- 운영 읽기 전용 조사(odroid Dagster run 기록·compute log·`forest_collection_states`·PostgreSQL 로그·`pg_stat_activity` 표본):
  유가 정기 run 11-11 07:00~11-23 07:00 36건 중 15건 실패(취소 1). 원인은 둘이다.
  - **13건 — 오피넷 브라우저 `resource policy failed command=Fetch.failRequest cause=Error`.** 모두 LPG 탭 수집 중(지역 검색
    문서 이동이 반복되는 구간)에 났고 python-opinet-api #29(11-20) 뒤에도 계속됐다(11-21 23:02 재개 run은 LPG 탭 18초 만에 실패).
    cause가 session 분리(`TargetClosedError`)가 아닌 protocol `Error`이고, 실제 Chromium에서 문서 이동이 만든 오류가 정확히 이
    형태(`Invalid InterceptionId`)다. 이미 폐기돼 전송되지 않은 이미지 요청의 차단 실패를 전국 수집 실패로 센 것이다.
    수정은 라이브러리(python-opinet-api)에서 했고 이 PR은 그 커밋으로 핀을 올린다. 실패 문장에 `reason=`이 붙어 다음 실패는 사유를 바로 본다.
  - **유가 1건(11-23 07:03)·휴게소 유가 4건(11-22 03:58·12:01, 11-23 04:06·07:27) — 상태 claim의 `lock_timeout`(55P03).**
    `forest_collection_states`의 문장 trigger(`kt_places_revision`, 0045)가 모든 상태 UPDATE에서 `reference_export_input_revisions`의
    한 행(`places.forest_collection_states`)을 commit까지 잠근다. 고속도로 저장 transaction이 성공 표시(상태 UPDATE)를 먼저 하고
    소통 수천 행·현재 상태를 쓰는 동안 그 행을 쥔다 — 11-23 09:58 표본에서 175초 이상. 그동안 다른 수집기의 상태 UPDATE는 5초 뒤
    실패한다(PostgreSQL 로그: 11-17~23 해당 행 lock timeout 36건, 그중 claim이 30건).
- 수정: 고속도로 성공 표시를 저장·통계 갱신 뒤 commit 직전으로 옮겼다(돌발은 저장 단계의 `collected_at`을 보존, ADR-013).
  trigger·places revision 계약은 바꾸지 않았다.
- 자동 재시도(같은 run 안의 Dagster step 재시도): 유가 op `RetryPolicy(max_retries=1, delay=300, 지수 backoff, ±jitter)`,
  휴게소 유가 op `RetryPolicy(max_retries=2, delay=60, …)`. 재시도는 `AUTO_RETRY_ERROR_CODES`(브라우저 시간 초과·resource policy·DB 일시
  오류)와 op 밖으로 나온 DB 일시 오류(SQLSTATE 57014·55P03·40001·40P01·연결 무효화)만 한다. 쿼터·차단·인증·파싱·전체 시간 초과는
  하지 않는다. run 상한(4시간)까지 2시간 이상 남았을 때만 한다. 다른 op는 바뀌지 않았다.
- 재시도의 예약 규칙: `collect(retry_failed_fuel=True)`는 직전 유가 시도가 **실패**였을 때만 정기 예약을 앞당기고, 예약 자체(다음
  8시간 tick)는 옮기지 않는다(성공·실패 표시도 `preserve_due`). 직전이 성공이면 그대로 건너뛴다. 브라우저는 체크포인트에서 남은 지역만 요청한다.
  관리자 콘솔 "재시도"가 다는 `kortravel/admin-retry-of` 태그도 같은 경로를 쓴다 — 그동안은 재시도 run이 8시간 예약에 막혀 건너뜀으로 끝났다.
- 공유 문제(관찰만): 같은 시간대 odroid load 20 안팎, 공용 PG checkpoint write 450~810초, weather export 정리 질의 statement timeout 하루
  270~950건. weather 수집 정체(11-22 08:4xZ~)는 이 저장소 범위 밖이다.

## 2026-11-23 — 공항주차장 통계 화면·API 속도(PARKING-STATS-SPEED-20261123)

- 운영 읽기 전용 측정: 공개 `dashboard/analytics` ICN 504(10초)·6.4초, GMP 2~5초, 특수일 패턴 ICN 5.8초. 원인은 특수일 패턴의 무캐시
  원본 계산, DB 분석 캐시가 수집 직후 갱신(약 5분) 동안 무효라 묶음이 네 번 원본을 따로 읽는 것, 행 변환 비용.
- 수정(결과 동일, 스키마·API 변경 없음): 특수일 패턴 PostgreSQL 집계, 묶음 miss는 21일 원본 1회 + DB 캐시와 같은 조건의 프로세스 memo,
  compact 행 NamedTuple, 시계열·요일 평균 루프 정리. n150 A/B 응답 31종 동일, ICN 묶음 hit 0.64→0.13초·miss 4.8→1.6초.
- 상세·후속: [보고서](reports/2026-11-23-airport-parking-statistics-speed.md).

## 2026-11-23 — 관리 e2e main 실패 18건 진단(n150)

- n150 격리 하네스(Next prod 빌드 + Playwright chromium, 백엔드 없음, E2E_MAP_WORKSPACE·E2E_FUEL_STATISTICS)로 main(ac70bdf)
  map-workspace·fuel-statistics·button-border-region-cards 79건 중 **18건 실패** 재현.
- **실제 결함(수정)**: (1) 공용 셸 0.2.3(#220) 채택 뒤 `.map-workbench` 높이가 옛 셸 기준 `100dvh - 9rem`이라 1440×900에서 지도
  아래 72px이 비었다 → `6rem`(상단 줄 3rem + 본문 위아래 1.5rem). (2) 유가 통계 비교표 범주 버튼을 누르면 응답을 기다리는 동안 초점을
  잃었다 — 열 정의를 렌더마다 새로 만들어 표가 셀을 다시 마운트했다 → `useMemo`.
- **낡은 시험(수정)**: 상세의 가격 이력 role=status와 겹친 strict 위반(:100 ×2, 알려진 :163 375px 간헐의 한 원인), 테마 전환 뒤
  재조회로 boundingBox가 null이던 375px 간헐(:163의 다른 원인), 통계 페이지 범주 article 제거(11-13) 뒤 단언, 도시철도
  `rail/stations` fixture(11-12), 상세 닫은 뒤 초점이 지도 canvas로 가는 기존 순서, embedded 작업면 1px 테두리(작업면 아래를 잰다).
- **남김**: 확장 지도에서 시간표·비교 anchor 왕복 4건은 실제 결함으로 보인다 — 확장 중 `html{overflow:hidden}` + 고정 작업면이라
  anchor 대상이 작업면 뒤에 깔리고 아무것도 스크롤되지 않는다(elementFromPoint가 작업면). 확장 중 anchor가 작업면을 접을지 등
  동작을 정해야 해서 고치지 않았다(시험은 그대로 실패). text200 확장 1건은 환경: n150 하네스는 VWorld 키가 자리표시자라 타일 오류
  경보 두 줄이 요약을 밀어낸다.

## 2026-11-23 — 회수 sensor 예산 시험을 가짜 시계로(플레이크 제거)

- `test_recovery_sensor_stall.py::test_slow_but_working_db_stops_gracefully_inside_budget`가 #248 CI(4a0df3e)에서 실패했다. 정상 종료
  (`stall:null`) 대신 `RecoveryMetadataUnavailable`: 줄인 metadata 상한 0.4초(실제 thread join) 안에 ephemeral Dagster instance의
  `get_run_by_id` thread가 끝나지 못했다(CI 부하). 시험 대상은 느린 DB의 예산 판정인데 실제 시간 상한 두 개(metadata 0.4초, 경과 3초)에 걸려 있었다.
- 수정(시험만): common `reconciliation_sensor`의 예산 시계(`kortravelcommon.dagster.monotonic`)와 느린 DB 대역의 지연을 같은 가짜 시계로
  돌린다. 운영 비율 그대로 예산 30·단계 8·정리 10 가짜 초, 실제 시간이 드는 metadata thread 상한은 20초. 단언은 가짜 시계로 정확해져
  "단계+정리 여유에 닿을 때까지 진행하고 정리 여유에는 들어가지 않았다"(작업 12~20 가짜 초)까지 본다.
- n150 반복(2코어 제한 + 바쁜 루프 2개): 고친 시험 40/40 통과. 옆의 실제 시간 시험 `test_hung_statement_and_dispose_end_before_budget_as_timeout_not_deadline`은
  두 시험을 함께 돌린 반복에서 40회 중 2회 실패했지만(수정 전·후 같음) 단독 반복은 40/40이다. 이번 범위에서는 바꾸지 않았다.
- 운영 코드 변경 없음.
## 2026-11-23 — 유가 통계 이전 세대 정리가 수집을 따라잡게(FUEL-PRUNE-BACKLOG-20261123)

- 운영 읽기 전용 측정: 오피넷 53세대 1.56M 행. 정리 DELETE의 `(4열) IN` 2,000개 튜플 계획만 3.2초라 15초 예산에 1배치(2,000행)만
  지웠다(pg_stat_statements 11-17 이후 수집마다 1회). 세대 하나는 약 3만 행이다.
- 수정: 하위 질의 IN 한 문장(계획 88 ms), 5,000행 배치·배치별 commit, 수집당 60초 예산(시계 주입 가능), 일회 따라잡기 스크립트
  `scripts/prune-fuel-statistics.py`. 스키마·API 변경 없음, migration 없음. 상세는 [유가 통계](fuel-statistics.md) "이전 세대 정리".
- 시험: `test_fuel_statistics_prune.py`(DELETE 매개변수 수가 배치 행 수와 무관, 오래된 세대부터, 예산은 배치 사이) n150 PostgreSQL 18.

## 2026-11-23 — #248 적대 리뷰 P1 후속(공개 유가 화면 전용)

- #248이 리뷰 P1 반영 전 상태(e9dedbe)로 머지돼 후속으로 넣는다.
- 유종별 등급(`product_grades`) SELECT를 시군구 주유소 키로 좁혔다. 예전에는 다른 유종의 전국 point를 읽었다. 읽은 point 행 수 상한을
  계획 회귀로 고정했다.
- 가격 아이콘: 신선도를 모를 때(첫 로드·요청 실패·필터 변경 직후 첫 응답 전)는 회색 "최신"·비활성 모양을 쓰지 않는다.
  조회 중이면 도는 아이콘(aria-busy), 실패면 물음표를 보이고, 누르면 이유 툴팁만 연다. 재조회 중에는 마지막 신선도를 유지하고,
  오래되면 sr-only status로 알린다. 막힌 이유도 불러오는 중·불러오지 못함·범위로 구분한다.
- 지도 밖 지역 카드는 탭 순서에서 뺐다(inert). 통계 대화상자 "해제" 뒤 칩이 사라지면 초점을 지역 이동 버튼으로 옮긴다.
- 지도 모서리 일괄 새로고침 제거(#248)는 그대로 둔다. 소유자 확인 중이다.

## 2026-11-23 — 공개 유가 가격 아이콘 하나·장소 정보 축소·고른 지역 파랑/해제·PC 상세 오른쪽 위·유종별 등급(공개 유가 화면 전용)

- 소유자 요청 1: "오래됨"과 "업데이트"를 유종·필터 옆 아이콘 하나로. 오래됨=빨간 ClockAlert(누르면 지도 범위 업데이트), 최신=회색 시계의
  비활성 단추. 비활성은 native disabled 대신 `aria-disabled`(포커스 유지, 저장소 Button의 진행 중 패턴과 같은 방식)로 두고 접근 이름·툴팁에
  이유(최신·필터 사용 중·보이는 주유소 1~9곳 아님·갱신 경로 없음)와 마지막 가격 갱신 시각을 쓴다. "아이콘 하나" 지시에 따라 지도 왼쪽 아래의
  업데이트 버튼(최신이어도 보이는 9곳 이하를 다시 갱신)은 없앴다 — 개별 주유소 상세의 업데이트는 남는다.
- 요청 2: 가격 상태 줄을 맨 위 줄로 합치고 장소 정보(유종별 평균·최저)를 한 줄로(지역 칩은 기존 e2e가 지키는 누르는 크기 44px 유지). 사용자가 고른 지역 칩은 파랑 채움. 칩 통계 대화상자와 지역 이동
  대화상자(고른 지역이 있을 때만, 확인 버튼 옆)에 "해제".
- 요청 3: PC(1024px 이상)에서 주유소 상세를 지도 오른쪽 위로(모바일은 그대로). 여러 유종이면 가격 줄마다 시군구 등급 안내("C+ 조금 비싸요").
  backend `station.product_grades`(추가 필드, 한 SQL)를 같은 한 번의 가격 분포 요청에서 읽는다(zod 기본값 []로 옛 API 호환).
- 적대 리뷰 반영: 신선도를 모를 때(첫 조회 중·실패) "최신"이라 하지 않음(확인 중/확인 못 함), 재조회 중 마지막 신선도 유지(깜빡임 없음),
  조회 중·실패 이유 구분, 오래됨 status 알림 복원, 지도 밖 원점 지역 카드는 inert, 통계 대화상자 해제 뒤 초점 대체(지역 이동 버튼).
- 관리 화면 무변경: 바뀐 컴포넌트는 publicFuel 경로에서만 렌더되고, 관리 e2e(map-workspace·fuel-statistics·button-border-region-cards)를
  main과 같은 하네스로 비교했다.

## 2026-11-23 — 공개 유가 작은 결함 묶음(favicon·지역 이동 기본 선택·제목·"기타" 중복·지역 이동 직후 옛 카드)(공개 유가 화면 전용)

- 4a favicon: fuel-web `/favicon.ico`가 404였다(아이콘 파일이 아예 없었다. proxy 허용 목록·gateway는 원인 아님). 관리 화면까지
  아이콘이 생기지 않도록 `public/`·`app/icon` 규약 파일 대신 `app/favicon.ico/route.ts`가 `FOREST_UI_MODE=fuel`에서만 주유기 ICO를
  내고(그 밖은 예전처럼 404), 공개 유가 페이지 metadata에만 아이콘 링크를 건다.
- 4b 지역 이동 기본 선택: 칩이 없으면(places 실패·대기) 목록 첫 항목(강원)이 골라졌다. 이제 칩 → 연 순간의 지도 중심을 담는 시군구
  (여럿이면 범위가 가장 작은 곳) → 범위 가운데가 가장 가까운 시군구 순으로 시/도·구/군/시를 함께 고른다(`lib/public-fuel-region.ts`).
- 4c 대화상자 제목 "이동하세요…" → "지역 이동".
- 4d 필터 브랜드 "기타": 로고가 없는 행에서 아이콘이 이름을 sr-only 글자·title 툴팁으로 다시 실어 행 글자가 "기타기타"였다
  (복사·읽기 모드·툴팁에서 두 번). 옆에 이름이 있는 이 자리에서는 아이콘을 꾸밈(`decorative`)으로 둔다. 다른 자리의 아이콘은 그대로.
- 4e 지역 이동 직후 옛 카드: fitBounds가 끝나면(moveend) 새 요청이 응답할 때까지 이전 zoom의 시/도 카드가 남았고, 카드 배치가
  화면 밖 원점의 카드를 화면 안으로 끌어와 가장자리에 몰렸다. 공개 유가에서만 카드 단위(시/도<8·시군구<10·상세)가 바뀌면 옛 카드를
  그리지 않고, 원점이 지도 밖인 카드는 끌어오지 않고 접는다. 관리 화면 지도는 그대로.
## 2026-11-23 — 공개 유가 places 504·가격 분포 지연 수정, 시도 이름 통일(공개 유가 화면 전용)

- 운영 읽기 전용 점검(release 90fe4500): zoom 7 places에 유종 여럿+상표+셀프+`include_viewport_sigungu`가 30초 504(3/3),
  가격 분포 주유소 기준 7.5~10초. 원인은 두 가지가 겹친 것 — (1) 새 공개 세대가 늘 마지막 자동 ANALYZE보다 늦어 계획기가 그
  세대를 1행으로 추정(실제 1.2만 행), (2) point→주유소 조인이 `CAST(id AS VARCHAR)`라 기본키를 못 써 중첩 루프 안쪽에서
  fuel_stations 전체를 point마다 다시 읽음. 상세·측정은 [유가 통계](fuel-statistics.md) "공개 세대 조인과 통계".
- 수정: 정수 기본키 조인(CASE로 원천 확인), 세대 시각을 InitPlan 매개변수로(`fixed_generation`, 통계와 무관한 추정),
  가격 분포는 세대 가격 색인(프로세스 캐시·single-flight), 주유소 가격은 기본키 앞부분으로. 공개 시 ANALYZE는 적대 리뷰(잠금·비용)로 넣지 않았다. 시도 화면 이름은 짧은 이름 하나(`SIDO_DISPLAY_NAMES`)로, 화면 안 시군구는 코드로 묶는다.
- API 스키마·OpenAPI·gateway·관리 화면 변경 없음. **migration 0047**(`(source, generated_at, product_code)` 인덱스, CREATE INDEX
  CONCURRENTLY): 추정이 맞으면 계획기가 PG18 기본키 skip scan을 골라 운영 9.2초였다. backend는 head가 정확히 맞아야 뜨므로 이전 이미지로
  롤백하려면 먼저 `alembic downgrade 0046_fuel_manual_refresh`. 값은 바뀐다: 시도 이름이 짧은 이름 하나로(지역 카드·이력 label 포함,
  지난 세대 저장 label은 읽을 때 맞춘다). 필터 켠 지역 카드에서 "경기도" 같은 정식 이름 검색은 더 맞지 않는다.
- 남긴 것(후속): 기존 `ix_fuel_statistics_points_generation`은 0047과 앞부분이 겹친다(정리 후보). 캐시에서 밀린 `fuel_stations`(57 MB)
  Seq Scan은 첫 요청을 느리게 할 수 있다(공개 시 주유소 속성을 point에 동결하는 안).
- 관찰(이번 범위 밖, 후속 task): `prune_fuel_statistics`(15초·2,000행 배치)가 수집 속도를 못 따라가 지난 세대 54개(1.56M 행)가 남아 있다.

## 2026-11-22 — 공개 유가 지역 칩 기본값 = 지도 중심 시군구, 유종·필터 변경 시 상세 닫힘(공개 유가 화면 전용)

- 소유자 요청: 지역 칩 기본값을 "주유소가 가장 많은 시군구"에서 **지도 중심 시군구**로. 유종을 바꾸면 열린 주유소 상세를 닫거나 새로 고침.
- 중심 판정: 경계 데이터가 없어 **가장 가까운 오피넷 주유소의 시군구**(근사)를 places의 새 opt-in query(`center_longitude`·
  `center_latitude` → `fuel_center_sigungu`)로 준다. 새 공개 경로·gateway 변경·migration 없음. 못 정하면(바다·옛 API) 예전 규칙.
  측정은 [유가 통계](fuel-statistics.md) "지도 중심 시군구".
- 상세: **닫기**를 골랐다. 이미 유종 변경이 선택을 지우고 있었고(`publicFuelActions` `clearSelection`), 유종을 바꾸면 마커·가격 라벨·
  통계가 새 유종으로 다시 조회되며 그 유종을 팔지 않는 주유소는 마커째 사라진다 — 상세만 새 유종으로 남기면 지도와 어긋난다.
  같은 이유로 주유소 조건(셀프·상표·지도 최저가) 변경도 닫는다(이번에 추가). 초점은 바꾼 컨트롤(팝오버 안)에 남고, 팝오버를 닫으면
  유종·필터 버튼으로 돌아간다(BODY로 빠지지 않음, e2e 고정).

## 2026-11-22 — 공개 유가 맨 위 유종·필터 한 곳·지역 아이콘·고른 지역만(공개 유가 화면 전용)

- 소유자 요청: "필터 버튼을 없애고 최상위 멀티 셀렉트에 필터 내용 포함. '지도 범위' 글씨 제거. 지역 버튼도 아이콘만 남기고 맨 위로.
  지역 목록은 선택한 곳만 표시하게."
- 해석·결정: 맨 위 "전체 유종" 다중 선택을 유종·필터 팝오버 하나로 바꿔 필터 서랍 내용을 모두 담았다(유종은 라디오 대신 여럿 고르는
  체크박스 — 원래 맨 위 선택이 다중이었다, 초기화는 유종까지). 지역 버튼은 아이콘(접근성 이름·툴팁)으로 맨 위 줄 첫 칸.
  지역 칩은 고른 시군구 하나만, 고르기 전에는 화면에서 주유소가 가장 많은 시군구 하나(지도 중심 판정은 추가 API가 필요해 하지 않음).
  지역 선택은 저장하지 않는다(새로고침하면 자동 표시). 서버 필터 의미·저장 키·관리 화면은 그대로, backend 변경 없음.

## 2026-11-22 — 공개 유가 지역 이동·주유소 필터(공개 유가 화면 전용)

- 소유자 요청("지역 선택기능과 필터를 스샷과 같이"): "이동하세요…" 시/도·구/군/시 대화상자와 오른쪽 필터 서랍(유종, 지도 최저가 ~N원,
  24시·셀프·자동세차·경정비·편의점·품질인증, 상표 목록·전체 선택·초기화). 모든 필터는 서버가 적용해 마커·개수·평균·시군구 통계·지도 최저가가 맞는다.
- 새 API `GET /v1/forest/fuel/area-catalog`, places/price-distribution 필터 query(추가 전용). 공개 gateway·BFF 허용 경로 추가. migration 없음.
- 제외: 직영(근거 필드 없음), 면세유·화물차 우대(필드 없음), 믿음·스마트(소유자 지시), 테마 선택(소유자 지시: 기능 자체 없음).

## 2026-11-22 — 공개 유가 시군구 가격 분포·주유소 등급(공개 유가 화면 전용)

- 소유자 요청: 지도에 보이는 시군구를 보여 주고 누르면 "{시군구} N개 {유종} 값 통계"(정렬 가격 곡선+구간 막대, 분포(%)·전국 대비
  토글, 툴팁, 최저·평균·최고와 시각)를 열고, 주유소 상세에서도 같은 그래프에 그 가격을 핀으로 꽂고 시군구·시도·전국 대비 등급을 보인다.
- 범위: 소유자 지시("fuel 에만 먼저 반영")로 공개 유가(`FOREST_UI_MODE=fuel`, fuel-web) 화면에만 붙였다. 관리 UI는 바뀌지 않으며
  단위 테스트가 관리 화면 미노출을 확인한다. backend는 추가 전용(기존 응답 바이트 불변: 새 places 필드는 `include_viewport_sigungu=true`일 때만).
- API: `GET /v1/forest/fuel/price-distribution`(새), places `include_viewport_sigungu`(새 opt-in). 공개 gateway·BFF 허용 경로에 추가.
  migration 없음, 사전집계 없음 — 공개 세대 point를 실시간 집계한다(측정은 [유가 통계](fuel-statistics.md) "시군구 가격 분포").
- 등급 규칙: 중간 순위 백분위 `100×(더 싼 곳+0.5×같은 곳)/전체`, `<10` A+ 제일싸요 … 그 밖 D 제일 비싸요. 시군구 표본 3곳 미만은
  그래프·등급 대신 안내 문구.
- 테마: 소유자 지시("테마 선택 기능 자체를 빼")를 확인한 결과 공개 유가 화면에는 원래 테마 선택기·저장 키가 없고 밝은 구성 하나로
  고정돼 있다(`.dark`를 켜는 코드 없음). 그대로 두고 e2e로 "선택기 없음"을 고정했다.

## 2026-11-22 — 공개 유가 범위 요약 상시 표시·내 위치 실패 수정

- 범위 요약의 접기 토글·닫기 버튼을 없앴다. 유종 선택과 유종별 평균·최저가를 처음부터(주유소 상세를 열어도) 늘 보인다.
- 내 위치 실패 원인: 앱 자체 6.5초 타이머가 클릭 순간부터 돌아 권한 창을 보는 시간까지 셌고(처음 방문자가 허용을 누르기 전에 실패 처리,
  늦게 온 위치도 버림), 단일 저정밀 6초 시도뿐이라 콜드 측위가 넘치면 곧바로 실패했으며, 거부·확인 불가·시간 초과를 한 문구로 뭉갰다.
  watch의 일시 오류도 점을 지웠다.
- 수정: 캐시·저정밀(60초·10초) → 실패 시 고정밀(15초) 재시도, 안전 상한 30초(늦게 온 위치는 반영), 오류별 문구와 다시 시도 버튼(거부 제외),
  HTTPS 아님·미지원 안내, 동시 요청 차단, watch는 권한 철회에서만 중단.
- 공개 유가 전용 Playwright 스펙 `e2e/public-fuel-map.spec.ts`(E2E_PUBLIC_FUEL=true, FOREST_UI_MODE=fuel 서버) 추가.
- "믿음주유소" 필터 요청은 보류: 원천 필드가 확인되지 않아(KPETRO_DP_YN은 2026-11-21 결정으로 "전산보고") 소유자 확인 대기.

## 2026-11-21 — 공개 유가 지도 정리·내 위치·주유소 인증 표시

- 범위 요약 머리를 고정 이름 "지도 범위" 토글(아이콘·화살표, 테두리 없음, 44px)로 바꿨다. 접고 펼쳐도 글자·폭이 바뀌지 않고 접으면 패널이 내용 폭만 쓴다.
- 주유소 상세 제목에서 로고와 겹치는 브랜드 글자를 지우고, 30일 추이 차트 높이를 절반(20rem→10rem, 모바일 17rem→8.5rem)으로 줄이며 y축 눈금을 줄였다.
- 내 위치 버튼으로 찾은 위치를 지도에 파란 점으로 표시하고, 이후 위치 변화는 점만 따라간다(카메라는 다시 옮기지 않는다).
- 오피넷 `KPETRO_YN`(품질인증)·`KPETRO_DP_YN`(전산보고)을 지도 장소 응답의 typed nullable 필드 `is_kpetro`·`is_electronic`으로
  추가했다(DB JSON 투영·Python 경로 모두, OpenAPI 재생성). `facilities`(부대시설)에는 넣지 않는다. 화면은 true일 때만 마커 로고
  왼쪽 위 아이콘(모양·색 모두 다름)과 상세 배지로 보여 준다. null은 미확인으로 두고 "아님"으로 표시하지 않는다.
- 적대적 리뷰(James·Popper), P0 0건. 반영: 인증을 facilities 문자열에서 typed 필드로 분리(계약 오염·배포 순서·NULL 보존),
  로고 없는 상표는 상세에 브랜드 글자 유지, 320~479px에서 유종 선택을 둘째 줄로, 인증 아이콘을 가격 라벨 반대편으로,
  전산보고 색을 파랑→주황으로 바꾸고 내 위치 점을 주유소 마커 위(z 6)에, 위치 추적 실패·재시도 실패 때 점 제거와 추적 해제,
  추적 갱신도 국내 범위 검사, 차트 모바일 기준을 기존 480px로 맞춤, 접힌 토글의 빈 열 간격 제거, 배지 설명을 화면 읽기에 전달,
  마커 hover 제목에 인증 포함, 내 위치 마커 생성·이동·제거 단위 테스트 추가.
  남긴 P2: 공개 유가 화면 전용 Playwright 스펙 부재(CI는 비라이브 e2e를 돌리지 않음), 위치 정확도 원 미표시,
  추적 끄기 버튼 없음, 136px 차트에서 다유종 tooltip이 차트를 많이 덮을 수 있음, 상세 차트 절반 높이는 admin 상세에도 같이 적용.
- 검증: 타입·lint·doctor 0, 단위 707개, 의존성 정책 일치, 빌드 통과, OpenAPI `--check` 대상 재생성. 공개 gateway 실데이터
  (인증 필드만 가로채 추가)로 412·320px 화면을 확인했다. 로컬 backend는 PostgreSQL이 없어 해당 테스트가 skip되며
  `test_place_map_validation`의 5건 실패는 main에서도 같은 로컬 시간대 차이다. backend는 CI(PostgreSQL)에서 확인한다.

## 2026-11-20 — 버튼 테두리 굵어짐(FS-7.8)·유가 지역 카드 목록 삭제·셸 제목 잔여분

## 2026-11-20 — Fuel 지역 카드 portal 수명 전이 오류 수정

- 실제 N150 live-upstream 브라우저의 `b750` 정적 chunk/stack을 앱 `useFuelRegionCards.position()`으로 대조했다. 지역 카드 host만 남고 portal label이 없는 확대 전이에서 `offsetWidth`를 읽어 예외가 발생했다.
- label이 붙은 host만 측정하고 host와 측정값을 함께 보존하여 배치 인덱스가 섞이지 않게 했다. 기존 child-list MutationObserver가 label 부착·재부착 때 재배치하며, 선택·가격·클러스터·API 동작은 바꾸지 않았다.
- 실제 예약된 hook의 host-before-label, label 제거/재부착 및 다른 준비된 카드 매핑을 재현한 테스트는 기존 코드 RED(`offsetWidth`) → 수정 코드 GREEN이다. 관련 13개 테스트, 타입 검사, 대상 lint, Doctor 0건을 확인했다. 새 이미지 빌드·배포는 아직 실행하지 않았고 진행 중인 canonical SDK 입력은 변경하지 않았다.


## 2026-11-20 공개 유가 지도 통합 후보

fuel.digitie.mywire.org는 Odroid12308, fuel-api.digitie.mywire.org는12307을 사용하는
별도 fuel-web·fuel-api-gateway 쌍으로 구성한다. 기존 Forest DB·읽기 API12302와
관리자 지도 컴포넌트를 재사용하고 DB·수집기·migration은 추가하지 않는다.
FOREST_UI_MODE=fuel은 첫 서버 렌더부터 제목·관리 메뉴를 제외하고 전체 화면
지도와 내 위치·범위 유가·유종 필터·주유소 상세 및 저장 가격 이력을 제공한다.
위치 권한 거절·시간 초과·서비스 범위 밖에서는 현재 지도 범위를 계속 표시한다.

유가 단독 상세 경계는 실제 줌10이다. 다른 교통 종류는 기존12 경계를 유지하며
희소한 유가 마커는 더 낮은 축척에서 개별 표시하되 같은 좌표의 선택 경로와 밀도
제어를 보존한다. 공개 BFF와 nginx는 유가 읽기 경로만 허용하고 관리자 인증 정보나
쓰기 요청을 전달하지 않는다. 의존 버전·lock·공통 UI/tokens 산출물은 바꾸지 않는다.

소스 검증: backend 실제 PostgreSQL42건·실제 nginx39사례(상류 stub)·BFF8건 통과.
UI lint·typecheck와 새 위치·클러스터 시험을 확인했으며, 공유 심볼릭 링크 캐시의
기존 React 중복11실패는 원문을 보존하고 통합 후보의 깨끗한 locked 설치에서 검증한다.
깨끗한 설치에서 관리자 전체690건(83파일)을 통과했고 React Doctor0이슈를 확인했다.
실제 지도 query와 gateway의 종류 지정이 충돌하는 422를 재현해 fuel 단독을 kind로
맞췄으며 수정 전 실패·수정 후 통과와 실제 PostgreSQL parser 추가2건을 확인했다.
기존 Escape 시험은 포커스 복원의 비동기 완료를 기다리도록 고쳤다. 공개 지도는
목록 전환·불필요한 전체 화면 전환을 제외하고 필터·요약·상세 닫기의 겹침을 조정했다.
정확한 최종 CI·정상 이미지·ARM 검증·공식 적용·실제 tile decode 및 외부 HAProxy
연결은 이후 증거로 확정한다. 아직 운영 배포 완료를 주장하지 않는다.


- 공통 셸 채택(#220) 위의 잔여분이다. 버튼 테두리가 굵어지는 원인은 전역 `button` 규칙(globals.css `@layer base`의 `font: inherit`)이 아니라 로컬 `buttonInteractionClasses`의 `outline-solid`였다. tailwind-merge가 공통 recipe의 `outline-none`을 지운 채 `outline-style: solid`가 쉬는 상태에도 남아 기본 굵기(medium=3px) currentColor outline이 1px 테두리 위에 그려졌다. 포커스 때는 0.2.2의 `focus-visible:border-ring`까지 겹쳤다. 래퍼에서 outline·ring 조정을 지우고 공통 0.2.3의 outline 2px·offset 2px 하나만 남겼다. 공개 앱 달력 날짜 버튼의 덧댄 3px ring도 지웠다.
- 유가 지도 "지역 카드 모두 보기 (n)" 토글과 목록을 지웠다. 공간이 모자라 접은 지역 카드도 마커 버튼은 탭 순서에 남고(접근 이름에 전 유종 가격) 키보드 포커스 때 카드와 원점에 같은 2px 링을 보인다.
- 제목 형식 잔여분: 셸 첫 서버 렌더가 메뉴 라벨을 써서 hydration 뒤 "교통 - 홈"→"교통 - 운영 홈"처럼 제목이 바뀌고 설명이 늦게 나타나던 것을, 메뉴 href별 정본 `PAGE_HEADINGS`(admin-nav)를 셸과 각 페이지 `PageHeader`가 함께 쓰게 고쳤다. rail 브랜드의 앱 설명 문구(`kor-travel-forest admin`)는 `교통`으로 줄였다. 확장 지도에서 상단 바를 숨기는 규칙은 header가 main 밖으로 옮겨져 `html:has(...)`로 고쳤고, 정확 제목을 찾던 e2e 5곳은 `교통 - 페이지`로 맞췄다.
- n150 Chromium의 수정 전(main)·후 상태별 computed style과 스크린샷(PC1280·모바일390)은 PR 본문에 남긴다. 새 e2e `button-border-region-cards.spec.ts`. 운영 배포는 하지 않았다.

## 2026-11-20 — Forest fullshared Python 소비자 후보

## 2026-11-20 — 앱 pip wheel cache 범위 정렬

- backend의 두 앱 설치 RUN만 기존 Geo649 방식의 locked cache로 전환한다. SOABI·glibc·실제 GDAL 버전으로 하위 경로를 분리하며 locked export/--no-deps/pip check를 유지한다.
- GDAL·apt·Playwright·stdlib RUN과 base pin은 원문 그대로다. 기존 no-cache 명령의 shell RED 뒤 cache/env·4개 ABI 조합·8개 음성 제어·기존 컴파일 순서의 focused GREEN을 확인한다.
- 이는 소스 준비다. 실제 warm-cache hit/시간 개선·새 이미지 적용은 아직 미측정이며 진행 중 e908 빌드와 무관하다.

canonical4a801에서 실제 사용하는 shared lock 전체를 Common75의102개 catalog와
대조해 사용95개를 정확 버전에 맞췄다. 미사용 package를 추가하지 않는다. HTTPX2와
HTTPCore2는2.16.2, MCP는 기존2.3.0이며 신규49개 조사 목록 중 사용11개도
primary metadata의 버전과 같다. Dagster1.13.24/PG0.29.24, 기존 Python>=3.12와
Docker Python3.12, UI canonical pack/catalog/워크플로 순서는 유지한다. 기존 backend
정책 checkout만 병합된 Common75의 검증 immutable8a0ec23으로 고정했다.

Common Python67efe의 정본 package tree, KASI4259/VWorld3b174/KREX894의 canonical
main을 사용하고 Opinet은 이미 최신11f1a874로 고정돼 있어 유지한다. VadaHub의
filelock<4 상한이4.2.12를 실제 거절해 upstream PR20의169f339 후보를 소비한다.
이 후보는 기존3.x를 유지하며<5만 허용하고 모든 SDK src 바이트를 유지한다. 같은
storage21건은3.32.7/4.2.12 양쪽에서 PASS이며 새3건은 실제 다른 프로세스 lock의
put/versions/recover timeout·원문/manifest 보존·해제 후 재개를 확인한다. SDK20의
정확 CI·독립 검토·canonical main 편입 전에 이 소비자를 merge/배포하지 않는다.

최종 설치본 CPython3.12.13에서 source/lock/installed strict CLI191개 판정/실패0,
pip check·locked offline 확인·Alembic upgrade/check·OpenAPI PASS. 실제 격리PG의
API·Opinet checkpoint/실패격리·stream 다중 fetch·artifact copy·KREX/VadaHub·Dagster
recovery 집중89건 PASS(57.63초)다. 먼저 F 의존 환경의180초 중단/후속-11은 보존했고,
같은 source/lock·주요 Python/SQLAlchemy native bytes의 ext4 의존 환경에서 확인했다.
원래 실패의 FS/kernel 원인은 미확정이며 PASS로 바꾸어 쓰지 않는다. Python app/DTO/
SQL/schema/수집 정책·release fingerprint와 frontend는 편집하지 않는다. 새 일반 Ruff/
mypy gate는 만들지 않으며 기존 backend manifest/CI/testing에 해당 gate가 없다.
정상 이미지/native/실제 수집·운영 UI·성능/SDK apply는 이번 source 검증에 포함하지 않는다.

## 2026-11-20 — 실제 사용하는 백엔드 공유 라이브러리 정렬 후보

- SQLAlchemy/asyncpg/FastAPI/Pydantic(core·settings 포함)/Alembic/HTTPX/Uvicorn exact 축과 Common Python e289를127개 lock에 반영했다. Dagster/호스트 profile·unused psycopg3는 변경하지 않는다.
- 실제PG migration/check·OpenAPI·새 다중 fetch 창4,099행 byte 계약 PASS, 기존 COPY/HTTP 고유105개 정산 PASS다(원 timeout 보존, 실패 새 시험/미완6개만 재검증). 최초 시험/NTFS cache 실패를 별도 보존했다.
- 현재fa204 운영 SDK621·20복원·auth/map/5폭·6PNG는 수용했고 cold10.829초는 미해결이다. 이 의존성 후보의 build/SDK/성능 성공은 아직 주장하지 않는다.
- 상세: [정렬과 검증 경계](reports/2026-11-20-used-backend-stack.md).

## 2026-11-20 — Opinet 자동 POST 중복 대기 수정 소비

- 최신 canonical mainfa204 기준으로 `python-opinet-api[browser]`를 실제 producer PR28 merge `11f1a874937a93f931350571179911d1505dafb3`에 고정했다. 기존 f58과 producer 직전 main d3b의 전체 tree는 동일하며, 새 producer는 검증된 자동 POST의 없는 조회 버튼용 추가 대기만 제거한다. 실제 선택 throttle·수동 fallback·DOM/scope·오류/재시도/취소/체크포인트 계약은 유지한다.
- uv lock을 갱신했고127개 패키지 metadata 중 Opinet Git SHA만 바뀜을 확인했다. 앱 Python·UI·Dockerfile·동시성·timeout은 변경하지 않았다.
- 실제 새 library module SHA를 확인한 WSL/ext4 consumer 집중13건(기존 timeout/query 설정·무작위 대기·저장 재개·SQLSTATE·파일 오류·취소)이 통과했고 offline `uv lock --check`도 통과했다. producer의5개 정확 CI와 부모 단일 좁은 검토는 이미 통과했다. 이 consumer의 정확 CI/머지/새 정상 이미지/native/운영 수용은 후속이다.
- 230지역·2탭의 완전 자동 재사용 가정에서 평균230초 대기 감소 모델일 뿐, 운영92분 전체 원인이나 실제 개선율을 주장하지 않는다. 현재223 SDK가 끝나기 전에는 재배포하지 않으며 Weather274 실제 병합·배포를 우선한다. 새 crawl·provider 동시성 변경은 없다.

## 2026-11-19 — 기준정보 본문 저장의 native COPY 후보

- 같은 AsyncSession transaction에서 asyncpg 공개 COPY를400행씩 사용한다. JSON 재해석 없이 canonical 문자열을 전달하고 기존 bound/예산·원자성·40001/55P03 처리·다른 driver 경로를 유지한다.
- 실제PG 집중10PASS·최종 전체 handler 각3교대 쌍/본문·ETag·14guard 동일,1466 wall570→390ms·40001216→872ms.1466 CPU는1.9% 증가했고 운영1초 수용은 미입증이다. [범위·증거·한계](reports/2026-11-19-reference-artifact-copy.md).
- Rawls A/Lovelace B는 최종4개 source/시험 SHA에 집중해 PASS했다. 기존 df878 image/일정은 유지하며 정확CI 후 정상캐시/native·SDK621·실제 응답으로 수용한다.

## 2026-11-19 — 주차 이력 DB 수신의 event loop 점유 축소 후보

- PR220 mergeabbf 기준으로 load_snapshot만 공개 SQLAlchemy stream/2,048행 partitions를 사용한다. stdlib NamedTuple·이번 구성의 공항 코드 재사용으로 일반 streaming의 메모리 증가를 줄이고, 실패·취소 시 cursor/session을 닫아 부분 게시를 막는다. SQL·순서·필터·최대 ID·신선도/폴링 계약은 유지한다.
- 로컬 관련21PASS·PG1SKIP. 격리 실제PG50만+중복1천 행의 최종 import 코드와 기준 함수는 두 SQLAlchemy shape·70.86MB 전체 본문이 같았다. 새 프로세스 한 쌍의 event loop 최대981→114ms·RSS498.0→475.4MiB이며 HTTP p95/운영 첫1초 완료를 뜻하지 않는다. [원인·검증·한계](reports/2026-11-19-history-fetch-yield.md).
- 다음 한 작업은 두 집중 독립 리뷰·정확 CI 후 정상 캐시/native·SDK·실제 응답 수용이다. 현재220의 배포/기존 영수증은 보존한다.

## 2026-11-19 — 공통 관리자 셸 0.2.3 정본 채택 후보

- 기준은 실제 SDK618 배포·원20 복원·인증/지도/공개5폭 수용을 마친 main5a28이다. 219의 최초 rail200은3237.456ms로1초 미달, 304x5 p95는89.557ms로300ms 통과였다. 기존 이미지·캐시·영수증과 역사적 측정은 보존한다.
- Common producer0e2a3f5의 main-push artifact14500111373에서 UI0.2.3/tokens0.1.4만 채택했다. 양쪽 vendor·package/lock·private parking-ui exact version·catalog 원장을 함께 정렬하고 두 workflow의 guard/common-ref를 d644632 전체 SHA로 고정했다. 다른 산출물과 backend는 변경하지 않는다.
- 관리자는 공통 AdminShell을 사용한다. PC 저장형 접힘 레일과 모바일 drawer, 단일 “교통 - 페이지” 상단 제목·설명·액션을 연결한다. 기존19경로·breadcrumb/meta·POST 로그아웃·대시보드 캐시 삭제·본문 입력을 보존한다. 공개 화면의 공통 팩도 같은121개로 맞추며 사용하지 않는 toast는 추가하지 않는다.
- WSL Node26.13.1/npm12.0.1의 lock-only와 양쪽 bundled/canonical dependency guard, 집중49개 시험, 공개/관리자 TypeScript와 변경 파일 lint를 통과했다. 전용 F 의존성 공간과 기존 캐시를 사용했다. 전체 npm ci·빌드·브라우저 수용은 CI/정상 이미지 후속이며 이 소스 채택을 운영 배포 완료로 표시하지 않는다.
- 다음은 정확 CI와 독립 두 focused 검토다. 새 이미지의 자연 API 재시작 뒤 최초 rail 요청과 승인된5초49Hz nonblocking profiler를 한 번 함께 기록한다. cache 강제 삭제·추가 수집·현재 warm 요청은 하지 않으며 cold1초 달성은 실제 결과로만 판정한다.

## 2026-11-19 — 이력 변환의 협력 실행 간격400행

- 실제 main3af 위에서 from_rows의 400행마다 sleep(0)을 호출한다. UTC 재사용과 모든 행/인덱스 구성은 유지한다.
- 같은500k 행·prepared rail ASGI 3쌍에서 최초700.22→258.19ms(63.13%감소), background CPU+7.25%/wall+10.83%였다. 최종 상수 코드도 690.31→281.07ms(59.28%감소), background CPU+5.59%/wall+8.75%로 확인했다. SQL18과 본문/ETag/artifact/history bytes/index는 같다.
- [성능 설계·측정 경계](architecture/performance.md#주차-이력-변환-중-api-스레드-실행-기회-2026-11-19)에 비용과 control을 함께 기록했다. 운영 성능 수용을 주장하지 않는다.
- 집중29PASS/실제PG 전용1SKIP이며, bounded peer 실행·399/400/401/800 경계와 기존 UTC/naive/KST/+05:45/NY fold 회귀를 포함한다. 핵심 Ruff와 새 시험 Ruff는 통과했고, 대상 source의 기존 I001/BLE001 두 건은 기준3af와 같다. 운영·SDK/DDL·기존218 빌드 source/이미지/영수증은 본 작업에서 변경하지 않았다.

## 2026-11-19 — 주차 이력 생성의 중복 시각 변환 제거

- 운영 c43 철도역 GET(1000건)은4.30초였고, 같은5초 프로파일의 별도 백그라운드 스레드는 주차 이력 생성과 UTC 변환을 계속 수행했다. 이 표본을 최초 cold18.73초의 단독 원인으로 단정하지 않는다.
- `ParkingHistorySnapshot.from_rows`에서 인덱스·JSON이 같은 UTC 변환 값과 장소 식별자를 재사용한다. 기존 pydantic-core JSON 인코더·행 순서·공항/주차장 필터·폴링/신선도·SQL은 유지한다.
- 실제 SQLAlchemy Row 동일 입력10만 건6회 교대 비교에서 전체 응답/필터/index는 동등했고, 생성 CPU 중앙452.04→338.03ms(25.22%감소), 벽시계452.11→340.22ms였다. 로컬 생성 구간 수치이며 운영 API 목표 달성을 뜻하지 않는다.
- 기존+신규 집중23PASS/실제PG 전용1SKIP. 신규5개 시간대 회귀는 이전 코드에서3행6회 변환으로 실패했고, 수정 후 응답 바이트·UTC·필터·경계·행당1회 변환을 통과했다. 정확 CI·독립 두 리뷰·컨테이너 검증과 정상 이미지 배포는 후속이다.

## 2026-11-19 — 완전한 장소 입력 revision과 조기 bytes 재사용

- 0045는10개 입력 표의 모든 statement 변경을 기존 counter 표의 표별 vector로 추적한다.
  같은 RR·실제 trigger/관계·조회조건·provider·시간 경계를 확인한 뒤 기존 검증 완료 bytes를
  DB payload/DTO 구성 전에 재사용하며 generated_at은 매번 새로 만든다.
- 로컬4379개/2835863바이트에서 full SQL6/page_builds1 → warm SQL1/page_builds0,
  warm5개 중앙38.98ms·CPU16.33ms·전체 본문 동등이다.
  실제 운영1초 수용은 미입증이며 현재 defc 운영을 바꾸지 않았다.
- 관련158개+lifespan8개 PASS(중복 없는166개), Alembic/OpenAPI PASS.
  실제 mutation/시간/RR race/trigger 정의/DDL 원복·독립 writer를 검증했다.
  [입력 감사·작업량·한계](reports/2026-11-19-places-price-projection-cpu.md)를 따른다.
- 다음은 정확 PR217 CI와 부모/Banach delta 수용이다. efda root에 바인딩한 정상 캐시
  빌드의 역할별 source 증거를 사용하며 운영 DDL/배포는 아직 실행하지 않았다.

## 2026-11-19 — 호환 전이 의존성 정렬

- MapLibre GL6.17의 geojson-vt를 호환 범위 안의 6.3.1로 고정하고 기존 Concierge와 registry SRI를 맞췄다. 직접 라이브러리 버전·Common 산출물·RN exact style-spec은 유지한다.
- Node26.13.1/npm12.0.1 lock-only와 고정 Common canonical/toolchain guard를 확인했다. 전체 설치·빌드·운영 적용은 하지 않았고 정확 PR CI는 별도다.

## 2026-11-18 — Common 표 너비 수정 정본 채택과 빌드 캐시 후속

- [Common PR68](https://github.com/digitie/kor-travel-common/pull/68)의 모바일 표 min-width 수정이 포함된 UI0.2.2·tokens0.1.3을 채택한다. Geo는 toast0.1.2도 같은 producer 산출물로 맞춘다. 각 앱이 기존에 쓰던 Common 패키지를 갱신했다.
- 실제 main-push producer `706aaa7821588dfca72f660c9161f56be2d0445f` / [CI44313659808](https://github.com/digitie/kor-travel-common/actions/runs/44313659808)의 artifact14430019630 원본을 사용했다. ZIP SHA256 `f6f8d7832426a6b5a76c6a300583550fe56fb6be7d8d6738397c4fbf29322700`, SOURCE_SHA·각 pack SHA256/SRI·내장 policy를 대조했다. vendor 출처는 각 `vendor/COMMON-RELEASE.md`와 `common-artifacts.json`에 연결한다.
- guard/catalog는 불변 candidate `5c1b3857e9af060d30ec776157760fb9e9c13ded`로 맞췄다. 이 catalog의 main 편입 확인 전에는 소비자 merge·배포를 진행하지 않는다. package/lock은 Node26.13.1/npm12.0.1로 갱신했고 실제 canonical dependency guard가 통과했다. lock-only 작업의 ignore-scripts는 설치·실행 검증을 대신하지 않는다.
- Forest는 3c20ab35 최신 이미지 적용과 화면 검증을 완료했다. rail304 p95 120.999ms·요청별 payload build 0은 확인했으며 places 중앙값2633.468ms와 TRN04 INCONCLUSIVE는 후속 과제다. 내부 parking-ui의 Common exact version과 npm file 의존성 lock metadata도 함께 갱신했다.
- npm 다운로드 캐시 `kor-travel-web-npm-v2`와 앱별 Next 캐시 mount를 정상 Dockerfile build RUN에 추가했다. `--prefer-offline`·engine-strict를 사용하고 설치 lifecycle을 실행한다. Geo의 실제 ARM 무네트워크509개 설치·495개 해시·전용 Next24개 검증은 완료됐고, 이 소비자 커밋의 실제 이미지/native 검증은 다음 단계다. 다른 앱의 빈 Next 캐시는 첫 빌드부터 자체 결과를 축적한다.
- 실제 PR CI와 수동 정책 workflow의 common uses/common-ref를 함께 맞췄다. 최초 CI는 수동 workflow만 갱신된 상태에서 옛 정책으로 검사해 실패했으며, 전체 frontend guard 호출의 pin 일치를 확인했다.
- 전체 CI에서 기존 Docker URL 순서 시험 1건이 캐시 mount의 다중행 RUN 표기를 찾지 못해 실패했다. 기존 시험을 논리 명령 기준으로 갱신하고 실제 cache RUN·기존 RUN 모두 통과, ENV를 build 뒤로 옮긴 변형과 주석만 있는 변형은 거부함을 직접 확인했다. 실제 기존 시험 본문을 실행한 근거이며 전체 pytest 재실행 결과로 집계하지 않는다.
- 다음 검증: 정확한 PR CI, 정상 캐시 이미지 빌드·native 검사, SDK 배포, 실제 모바일/PC 표 너비·수평 스크롤·지도·인증 수용. 이번 소스 채택만으로 새 이미지 적용 완료를 표시하지 않는다.

## 2026-11-18 — 장소 읽기 정렬·covering index 후보

- 기준3c20에서 주유소(last_seen_at DESC,id DESC)와 돌발 최근 후보의 covering index만 추가했다.
  ORM·0044 migration·기동 head를 맞추고 조회/DTO/cache/최근24시간 의미는 유지한다.
- 실제 PG의9개 동등성+2개 잠금/원복 시험11개 PASS. 생성 중앙33.82ms·삭제30.98ms,
  두 번째 index 잠금 실패 약2.05초에서 첫 index와 version도 원복했다. 일반 transactional DDL,
  lock2초/각 statement120초이며 부모 SDK pause/drain 후 적용한다.
- [원인·검증·한계](reports/2026-11-18-places-read-indexes.md). 운영 DDL/HTTP/빌드/배포는 하지 않았다.
  관련 PG 집중84+lifespan8=92개 PASS·alembic upgrade/check PASS. 운영1초 수용은 미완이며 다음은 정확 CI와 부모의 두 독립 검토다.

## 2026-11-18 — 돌발 전체 이력 출처의 index walk

- 부모의 실제 cold 계획에서 출처 옵션 조회가 돌발 전체 이력을 순회하는 비용을 확인했다. PostgreSQL 돌발 분기만 기존 source 선두 index의 recursive CTE 탐색으로 바꿨고 과거 전체 출처·NULL·빈 표·Unicode·즉시 갱신 계약을 보존했다. DDL·TTL·다른 종류 변경은 없다.
- 기존 로컬 이력355,935행의 source 조회는25.60→8.51ms·동일 출처 SHA, 돌발 index처리tuple355,935→1개+종료 탐색이다. 운영/HTTP 개선율과1초 달성은 미입증이며 [별도 SQL 후속 근거](reports/2026-11-18-places-runtime-followup.md)를 따른다.

## 2026-11-18 — 장소 입력 일치 검증 재사용과 TRN03 비용 계수

- 다중 장소도 기존 바이트 일치 검증 결과를 재사용한다. 합성 교대 중앙값 277.5→256.7ms·CPU 98.5→73.6ms·SQL6·데이터 SHA 동일이며 cold CPU 약10ms 증가는 남는다. 운영1초는 미입증이다.
- 요청별 ContextVar에 페이지 구성·큰 지문 계산 계수만 추가했다. 작은 ETag hash는 제외하고 기존 신선도·JSON·손상 검증을 유지한다. [범위·시험·다음 수용](reports/2026-11-18-places-runtime-followup.md). 운영 실행과 TRN04 변경은 없다.

## 2026-11-18 — 실제 2146 places·참조 읽기 중복 비용 보정

- 운영 분해에서 돌발만 650ms 상한에 걸렸고, 로컬 큰 이력에서 같은 최근 이력의 중복 window를 확인했다. 최신 ID 집합을 공유하고 참조 handle/artifact metadata를 한 번 읽어 warm304 SQL 7→5개로 줄였다. 기존 최신 행·DTO·cursor·손상 검증은 유지한다.
- 합성 places 중앙값 545→392ms·데이터 SHA 동일, WSL/Docker PG 집중 각각70개 통과다. CPU 개선·운영 목표 달성은 입증하지 않았고 TRN04는 INCONCLUSIVE다. [원인·측정·한계](reports/2026-11-18-runtime-read-2146.md). 운영·DDL·CI 변경0이다.

## 2026-11-18 — PR198의 11월13일 수용 기록 문서 충돌 정리

- PR198 원 head `a1a15674a6e9d7422294e19dbb9f13905abe465e`의 문서5개를 main `2146d8ef6023c2f59fd34e9c6f1f24b8663fcc23` 위에 정리했다. 11월15일·11월18일 기록은 유지하고, 누락된 11월13일 배포·정규 수집·화면 수용과 당시 실패·한계를 복원했다.
- 아래 11월13일 수용은 당시 이미지·schema0042·원20일정에 한정한다. 이 PR은 문서만 정리한다. 별도로 부모가 11월18일 05:48:29 UTC에 최신2146의 core·관리자 SDK 적용/검증, schema42→43, 원20일정 복원·비선택 보존을 완료했다. 로그인·로그아웃401·PC 세로메뉴·모바일375·공개5개 폭과 실제 주차 수치/그래프 캡처를 확인했으나, 통합 장소4.56~8.27초·철도304 p95 410.85ms로 읽기 성능 수용은 미달이다. 과거 수용을 이번 성능 성공으로 소급하지 않는다.

## 2026-11-18 — Node 26.13.1 툴체인 전환

- 소유자 결정(2026-11-17)과 Common T-029 채택 커밋 `0dec9543c8c8730ce7b05837f2fbe6c31d4ede65`(Common PR65)에 맞춰
  `.nvmrc`, 공개·관리자 두 프론트의 `engines.node`와 lock, CI `node-version`, Node Dockerfile 두 개를 26.13.1로 올렸다.
- Dockerfile은 기존 Alpine 변형을 유지하고 공식 다중 아키텍처 index digest
  `node:26.13.1-alpine@sha256:6bd9ab43c0ec0190ca7b2d193906cb8b7edf6e7f4afa43ddeccd6452710bffb5`로 고정했다.
  Node 26 번들 npm은 11.20.0이므로 각 stage의 npm 12.0.1 설치를 유지한다.
- `ci.yml`·`common-frontend-policy.yml`의 Common guard 호출과 `common-ref`를 같은 채택 커밋으로 맞췄다.
  lock은 정확 툴체인(`npm@12.0.1`/`node@26.13.1`) lock-only로 재생성했고 root engines 외 변화는 없다.
- 배포는 하지 않았다. 다음 배포 때 두 웹 이미지가 새 base로 다시 빌드된다.

## 2026-11-18 — 읽기 관측·다중 지도·참조 304 후보

## 2026-11-18 — TRN03 precise revision·CI fake-engine 보정

- 공용 PG의 무관 commit 6회가 모두 MVCC 키를 바꾼 부모 증거를 반영해 입력별 epoch/revision으로 교체했다.
  0043이 9행·7표·36 statement trigger를 추가하며 원본 transaction과 함께 commit/rollback된다.
- 실제 다른 DB commit 뒤 fingerprint 0, head/source 변경 뒤 1→0, no-op/raw/주소 실패 metadata 제외,
  수동 UPDATE·주소·codes·registry·signed-zero·자기 TX 미메모·누락503·삭제/TRUNCATE를 확인했다.
- WSL/Docker PostgreSQL 집중 각각83 PASS. 이전 CI의 fake sync_engine=None 4FAIL은 실엔진 listener를
  유지하는 경계 수정 뒤 실제 계수/안전로그와 함께 각각6 PASS. OpenAPI 일치·Ruff·문법·diff 정상이다.
- 다른 DB commit을 섞은 합성304 5회는 fingerprint/페이지읽기0·중앙값42.5ms. 운영 수용으로 확대하지 않는다.
  [최종 계약과 이력](reports/2026-11-18-read-performance.md). 운영/배포/Map/N150/캐시 변경0이다.


## 2026-11-18 — 주차 재구성 시작/종료 관측 보완

- 부모 운영4681 baseline의 health86/p95138.4ms·airports86/p95217.1ms는 모두200이나 시작 marker가 없어
  TRN04판정으로 쓰지 않는다. rebuild만 UTC start/finish·monotonic duration·rowcount·짝ID·상태를 기록한다.
- WSL/Docker 주차 캐시 집중각18PASS/PG전용1SKIP. 무변경무로그·변경폐기·실패·취소도 짝을 보존한다.
- [표본 대조 방법](reports/2026-11-18-read-performance.md). 실제 운영 변경/전체시험반복0,
  01~03배포 뒤 부모가 관측하고TRN04전환을 결정한다.


- Map PR1505 §8 T-READ-TRN-01~03: 안전한 느린 요청 로그와 Server-Timing, 정확한 총계/제한 투영/출처 UNION,
  본문 조회 전 조건부 응답과 MVCC 가시성 지문 메모를 구현했다. 기존 mutable-input 무효화 회귀를 보존한다.
- 합성 동일 DTO의 SQL26→6, CPU697→166ms, 응답966→254ms 및 800개 참조 warm304 42.5ms/페이지읽기0.
- 넓은 PG135PASS/1FAIL의 key-share XID 원인을 고친 뒤 WSL/Docker 집중 각38PASS.
  운영/전체CI 수용으로 소급하지 않는다. [근거·원실패·대기 작업](reports/2026-11-18-read-performance.md).
- T-READ-TRN-04는 합성52만 행 재구성 간섭만 측정하고 운영 p95 채택 조건 전 구조 변경0.
  부모 Weather 선행 순서를 유지하며 draft PR까지만 작성한다.

## 2026-11-17 — 공통화 재조사 계획 포인터

kor-travel-common이 다섯 저장소를 다시 조사해 계획을 냈다(Common `docs/plan/commonization-plan-2026-11-17.md`, 적대 리뷰 2회 반영, Forest 조사 기준 `60095379`). Forest 몫은 Common `T-434`·`T-435`·`T-436`·`T-437`·`T-482a`·`T-482b`이며 `docs/tasks.md`에 포인터 한 항목과, 공통화와 별개인 보안 헤더 점검 항목 하나를 뒀다. 현재 상태와 다음 한 작업은 바뀌지 않는다. 문서 전용이고 코드·운영 변경은 0이다.

## 2026-11-17 — 읽기 성능 계획 포인터

Map 저장소가 Map·weather·forest의 읽기 경로 검토와 작업 목록을 한 문서로 정리했고, forest 쪽 요청 네 건(`T-READ-TRN-01`~`04`)을 `docs/tasks.md`의 `T-READ-PLAN-20261117`로 가리킨다. 코드는 main `60095379`를 읽기만 했다. odroid에서는 2026-11-17 03:38~03:46Z에 읽기 전용으로 부하와 컨테이너 mount·프로세스만 확인했다 — CPU idle 0%(Dagster run 작업), backend는 uvicorn 1개 RSS 405 MB(한도 512 MB), PG 데이터가 있는 NVMe의 남은 공간 1.9 GB. 한 시점의 표본이며 forest endpoint는 호출하지 않았다. 제품 코드·설정·운영 변경0. `docs/resume.md`의 현재·다음 작업은 바꾸지 않았다. [계획](https://github.com/digitie/kor-travel-map/blob/main/docs/reports/2026-11-17-read-performance-plan.md).

## 2026-11-15 — 독립 검토의 통계 경고·예약 복구 보정

전체 CI43675611381이 성공한 후보 `893a2694ebb0e7d6cbfcb4edf0993ec84c85a2c0`을 James·Popper가 독립 검토했다. P0/P1은 없고 James의 공통 시각·미해결 예약 두 건과 두 리뷰어가 확인한 유가 통계 게시 경고 누락을 수정했다. 원본 성공 상태를 유지하며 게시 지연만 경고한다. 실제 경계 WSL/Docker·원 모집단 보존을 확인했고 최종 정확 CI·두 delta 검토·머지는 [PR204](https://github.com/digitie/kor-travel-transport/pull/204)와 [보고서](reports/2026-11-15-dagster-admin-resilience.md)에 정산한다. 이미지·실제 수집/액션·환경·스키마 변경0이다.

## 2026-11-15 — Dagster 상세·액션과 부분 장애 회복

실행·단계·처리 건수·안전 원인과 상태별 액션을 관리자에 연결했다. 부분 저장과 다음 주기 대기를 전체 실패로 증폭하지 않고 경고로 구분하며 전체 원천·저장 장애는 실제 실패로 보존한다. 선택적 분석 캐시와 완전한 고속도로 응답의 중복 조회도 정리했다. [계약·검증·한계](reports/2026-11-15-dagster-admin-resilience.md). 정확 CI·독립2검토·머지는 이번 PR 원장을 따르며 빌드·운영 배포·실제 액션 실행0이다.

## 2026-11-15 — 수집 반복 실패 복구·관리자 원인 상세

후보1589727의 전체 CI 성공 뒤 James/Popper 독립 검토에서 P0/P1=0·P2 각1건이었다. 인증·할당량/선언 건수 원인이 일반 오류로 가려지는 두 지적을 반영하고 WSL/Docker 집중8개를 확인했다. 최종 정확 HEAD CI·delta 수용·머지는 PR202 원장을 따른다.

실제8352행 중 방향 공백1행의 전체 파싱 거부를 공급자 PR19/main894ea64로 해결하고 검증 제품af045fa를 정확 pin했다. 실제 SDK→DB 저장과 안전 Dagster metadata·관리자 상세를 통합한다. 바다허브 공식 파일 첨부 metadata 부재는 이전 정상본을 유지하는 별도 외부 계약 문제다. 정확 최종 CI/머지는 이번 PR 원장을 따르며 운영 이미지·서비스·DB·스케줄 변경0이다. [근거와 한계](reports/2026-11-15-collector-reliability.md).

## 2026-11-14 — 관리 UI를 map 공용 디자인으로 정렬(최신 main 위 재적용)

- PR200(`codex/forest-user-journeys`)의 map UI 정렬이 main과 160개 파일에서 충돌해, 최신 main에서 새 브랜치로
  다시 적용했다. 원칙은 main 기능·데이터 흐름·테스트 계약 유지, 화면(로그인·메뉴·셸·UI 컴포넌트·페이지 구성)은 map 기준이다.
- 셸·메뉴는 map 레일(lg 이상 16rem, 미만은 상단 메뉴 띠)로 바꾸고 main의 새 경로(일반 주차장·시간표 조회·공항 주차장)를
  메뉴에 넣었다. main의 Geo 드로어 셸 CSS는 제외했다. `FilterCombobox`·`InfoButton`은 main 구현(공통 Radix,
  단일 선택·외부 검색어·아이콘)을 유지했고 map 복제 다중 선택 콤보박스는 쓰지 않는다.
- 레거시 `.grid:not([data-slot])` 3열 규칙 삭제, `FilterField` 형제 label, 로그인 오류 문구(401 외 공통 사전)를 반영했다.
- main 셸 CSS가 주던 지도 작업면 높이와 명시 확장을 map 셸용 규칙으로 옮겼고, 접힌 레일 링크의 이름·툴팁과 저장소 차단 시
  접힘 반영을 보완했다. 정렬 때 지웠지만 main 화면이 쓰는 레거시 규칙 87개를 되살렸다.
- 검증: 타입 0, lint 경고 0, 단위 495개, react-doctor 0, 공통 의존성 정책 일치, 빌드 통과. 비라이브 e2e 27개 스펙을
  최신 main과 같은 로컬 조건(목 응답·테스트 전용 로그인 값)에서 비교해 이 브랜치에서만 실패하는 테스트는 0건이다
  (실패 이 브랜치 119 · main 146, 대부분 main에서도 실패하는 기존 스펙). 드로어 전용 셸 테스트·스펙은 map 셸 계약으로 바꿨다.

- 적대적 리뷰(hostile-review.md) — James(프론트/UI)·Popper(운영/계약) 독립 실행, P0 0건.
  - 반영(P1): main `tokens.css` 삭제로 사라진 legacy 별칭(`--ink --panel --line --color-rule --danger --color-panel`,
    유가 차트 높이)을 `forest-palette.css`에 기존 토큰 참조로 되살렸다. shadcn이 배경색으로 쓰는 `--muted/--accent`를
    글자색으로 쓰던 legacy 규칙은 `--text-secondary/--brand`로 바꿨다(출발 시각·유가 라벨이 배경색과 같아지던 문제).
    `sanitizeLocalPath`가 `/.//evil.com`처럼 정규화 뒤 `//`가 되는 경로를 막는다. 로그아웃은 main과 같은 일반 폼 POST로
    되돌려(스크립트 없이 동작, 303 대기 중 오판 없음, 오류 이중 낭독 제거) 쓰이지 않던 탭 간 로그아웃 모듈을 지웠다.
    좁은 화면 로그아웃 아이콘 버튼은 coarse 포인터에서 44px다. lg 미만 지도 작업면은 `100dvh - 8rem`으로 줄여 지도 밖
    스크롤 영역을 남겼다. `weather-visual-parity.spec.ts`를 map 셸 셀렉터로 바꿨다(20/20 통과). 반영 뒤 비라이브 e2e
    재비교: 이 브랜치 실패 107(이전 119) · main 146, 이 브랜치에서만 실패하는 테스트 0건. resume.md에 드로어 결정 대체를 남겼다.
  - 반영(P2): 오류 화면 sessionStorage 예외 처리, 자동 새로고침 키 접두어를 forest로, 문서 레일 폭 16rem 정정,
    없는 테스트를 가리키던 주석 정리.
  - 머지: 리뷰 반영 HEAD `49e66f6` CI 전부 통과(backend 18분36초·frontend·forest-admin·common-policy×2) 뒤 사용자 지시로
    n150 live E2E 없이 머지했다. 운영 환경 수용은 미검증이며 다음 배포 때 live E2E로 확인한다. PR200은 PR201로 대체해 닫는다.
  - 남긴 P2(후속): 데스크톱 작업면 높이의 헤더 고정 가정(9rem), `:has()` 미지원 브라우저의 확장 모드, 접힘 레일
    hydration 뒤 폭 변화(main과 같음), 로그인 성공 직후 버튼 재활성(공용 LoginForm), 오류 화면 스택 노출(내부망 ADR-003
    범위), 쓰이지 않는 ConfirmDialogProvider, status-label 등 새 모듈 단위 테스트, CI에서 비라이브 e2e 미실행,
    coarse 포인터의 InfoButton(24px)·주소 갱신 버튼(32px) 터치 크기(main 기존 컴포넌트).

## 2026-11-13 — 새 이미지·정규 주차 수집·신고 화면 최종 수용

- PR196은 정확 CI/두 독립검토 뒤 main49c1688로 머지했다. 제품dcbe의 API/CS8a9d38e7·관리자588b36d3를 실제 반영하고 schema0042·원20복원·5역할/Managerhealthy·최종 첫Inv03ce 실제0/Main0/cgroup부재/68자식 종료를 확인했다. 앞선 부모1과 build/helper 실패는 보존하며 성공 이미지 재빌드0이다.
- 정상 공항 수집10567/10569는 각44개 DB 저장·공식SUCCESS였다. 김포/김해/제주가11월3일에서11월13일로 복구됐고 인천도 최신화됐다. 실제 김포 분석API 관측 버킷과 PC1440/mobile375 날짜·line canvas를 확인했다. 수동 수집/재집계/backfill/원본삭제0이다.
- ALL5유종/각10순위/극값 툴팁·PC/mobile 타일24개·오른쪽 갱신·overflow/pageerror0을 수용했다. 항공편 출도착 중복 오류·과거 자료 공백은 별도 한계다. [최종 기록과 원실패](reports/2026-11-13-reported-runtime-regressions.md).

## 2026-11-13 — 신고된 지도·유가·주차 수집 회귀

- 웹 d9/API·CS4998의 실제 버전 차이를 확인해 기존 d9 이미지를 정상 G/R로 반영했다. ALL5유종/95개 저장 일별행·실제 극값과 PC/mobile24정상 타일을 확인했고 사용자가 타일 해결을 확인했다. 원 첫 부모1과 R2실제done·70자식 종료·원20복원·환경/다른서비스 보존은 별도 원장으로 남겼다.
- KAC 구 주소 연결 거부와 IIAC 실제 `.000` strict 파싱 실패를 분리했다. 공식15158681 활용신청 뒤 실제00/25행을 확인했고 SDK14를 두 독립검토/CI4성공 뒤 main6b81cc7로 머지했다. Forest는 검증 제품b146을 소비한다. 이 진단을 정규 수집 저장 성공으로 바꾸지 않는다.
- 동결 point 기반 구 전국/고속도로 전체 Top10·필터 PC/글씨200%·분석60초/복귀 재조회·숨김 차트 경계 수정과 집중 WSL/Docker를 정산 중이다. 실제 새 이미지/정규 공항 수집/화면 날짜의 최종 수용은 아직 남았다. [원인·완료·한계](reports/2026-11-13-reported-runtime-regressions.md).

## 2026-11-13 — CI 최적화 PR194와 주차 line 최종 통합

- PR194는 backend1915PASS/2SKIP/54subtests·903.19초(15분03초)와 전체 CI 성공 뒤04:00UTC에 main12c65b9로 머지됐다. PR192/Weather232 실제 머지도 부모 관측으로 정산한다. 서로 다른 runner/표본의 시간을 코드 단독 개선율로 쓰지 않는다.
- PR191은 최신 main194를 정상 merge하고 충돌 문서4개에서 양쪽 기록을 보존했다. 차트 frontend03d9/9510 bytes와 main194 backend/admin/CI를 유지한다. 새 QA·검토·빌드·운영0이며 이 최종 통합 HEAD CI는 아직 대기다.

## 2026-11-13 — PR192 머지 후 주차 line 문서 통합

- PR192가 main3ed6335로 머지된 뒤 PR191은 실제 dirty였다. 검토된9510을 먼저 정상 push하고 최신 main을 정상 merge했다. 충돌 문서4개 양쪽을 보존했고 공개9510/backend·admin3ed 제품 bytes는 유지한다. 새 시험·빌드·운영0이다.
- 9510 원 CI43359111183과 새 통합 HEAD의 CI를 구분한다. 상세 버튼 머지 완료와 PR191 최종 CI/머지 대기를 정산하며 기존 검증은 반복하지 않는다.

## 2026-11-13 — 자정 항공편 설명창 경계 보정

- 추가 독립 P2의00:00/23:59 설명창 잘림을 Chromium PC1440/mobile375 정상/4배축8개 bbox RED와 unit2FAIL로 재현했다. 설명창 중심만 최대 폭의 반폭120px 안쪽으로 제한하고 시계열/항공편 위치·label·엔진은 유지했다.
- 같은 실제8개 bbox GREEN과 캡처를 확인했다. browser/server각0·오류/외부요청/문서 overflow0이며 기존 전체184·브라우저 전체를 반복하지 않는다. [근거](reports/2026-11-13-parking-lines.md).

## 2026-11-13 — PR191과 최신 main 정상 병합

- sourcefix43038e1을 고정한 뒤 공항 PR189/유가 PR190이 머지된 main b3c9942를 정상 merge했다. 충돌 문서4개는 양쪽 이력과 최신 완료/미완 상태를 보존했다. 부모의 backend/유가 제품과 주차 line 수정은 각 소유 범위 그대로 유지한다.
- PR189/190 main 반영과 T-FUEL30-MERGE 완료를 정산하고 PR191 최종 리뷰/CI/머지 및 PR192 CI 대기를 구분한다. 운영·생산 빌드·수집0이다.

## 2026-11-13 — PR191 CI fixture와 가시 항공편 정보 보정

- c554의 실제 두 frontend CI는183개 중182PASS/1FAIL과 unhandled2였다. jsdom에 없는 ResizeObserver/matchMedia로 Canvas가 view 시험을 중단한 원문을 보존하고 HistoryView의 시각 엔진 경계만 mock했다. 날짜/API/초점 oracle은 유지한다.
- 별도 P2는 가시 툴팁의 날짜·항공사·상태 누락이었다. 실제 가시 DOM RED1을 보존하고 기존 전체 KST label을 안전한 React 텍스트로 표시했다. WSL view4→공개 전체184→Docker14를 순차 통과했으며 엔진·시간 범위·의존성·운영/build0이다. [근거](reports/2026-11-13-parking-lines.md).

## 2026-11-13 — PR191 부모 통합과 공통 표 계약 보정

- PR189의22888을 정상 merge하고 충돌한 문서3개 양쪽을 보존했다. 빌드22파일·Node22.23.1/npm12.0.1/strict 계약은 부모 그대로이고 lock 비루트 그래프·직접 의존성은6e0와 같다.
- 통합 guard가 새 native 표2곳을 거절해 그 표현만 공유 VirtualTable로 고쳤다. 공개/관리자 공통 guard·타입0, 변경 lint·두 파일 Doctor0, 새 표 WSL/Docker각2PASS다. 기존21개·브라우저·full Doctor는 반복하지 않았고 line/engine/CSS는 유지한다.
- 원 guard/CLI/pack 보조 실패와 부모의 기존 EOF 경고는 [정산](reports/2026-11-13-parking-lines.md)에 남긴다. 추가 작업·리뷰·머지는 부모의 최신 우선 작업 완료 뒤이며 운영/build0이다.

## 2026-11-13 — 주차 이력·하루 흐름의 공식 ECharts line 전환

- 공유 history/daily의 실제 SVG 데이터 선을 EvilCharts ECharts line으로 전환했다. 관측0/null 단절·특별일·KST marker_at·날짜/방향/확대·hover/click/native 키보드 경로를 보존했다. daily가 명시적 결측을 건너 연결하던 부분은 null gap으로 고쳤다.
- source/installed43파일 패키지, 양 앱 타입/전체 lint/Doctor78·232파일0, 최종 순차 WSL21/Docker21, 실제 Chromium PC1440/mobile375·dispose/overflow/오류0과 캡처를 검산했다. 기존 실패와 지연 적재/테이블/선택 비용 경계는 [정산](reports/2026-11-13-parking-lines.md)에 있다.
- 기존 PR189 checkout과 운영/수집/빌드/DB/키/의존성은 변경하지 않았다. stacked Draft PR의 CI/두 리뷰/머지는 부모 범위다.

## 2026-11-13 — CI 표본 생성 반복 조회 제거

- 실제 health1건의 setup11.799초 중 seed11.320초를 확인했다. lot/source/시간 범위별 projection1회로 바꿔 같은 시험의 seed0.651초·setup1.220초를 관측했다. 원본4테이블 전체 해시·ID·JSON·시각/재실행을 보존한다.
- 초도 WSL SQLite/PG18·전체 저장소 Docker의 집중4개씩을 보존했다. 리뷰 P1의 소스 루트 의존 workflow 거울 시험1개만 제거하고 최종 의미 회귀3개를 WSL PG18·backend-only `/app` Docker에서 확인했다. workflow는 main push+PR로 중복을 제거하고 전체 시험/기존 job 이름을 유지하며 durations25를 남긴다. 새 exact CI/머지는 미완이고 운영·빌드0이다. [정본과 원 실패](reports/2026-11-13-ci-sample-seed.md).

## 2026-11-13 — 상세 버튼 임베디드 P1 수정

- 독립 검토에서 embedded-map 소비가 누락된 것을 확인했다. 원b5의 workspace-only9조건을 embedded 증거로 쓰지 않고 보존했다. 실제 class375/coarse RED44px→앱 고유 forest-map-detail selector 후GREEN32px다.
- embedded12·독립9조건을 실제 Common DOM/정확 소비 class로 나눠 검산했고 header/info/portal32/16·키보드/포인터/overflow0이다. 실제 공공주차 페이지 E2E 회귀도 추가하고 타입/lint/guard0을 확인했다. 전체 로그인 E2E·빌드·운영은 미실행이다. [원장](reports/2026-11-13-detail-buttons.md).

## 2026-11-13 — 상세 버튼32px 우선 반영

- 상세 닫기·접기·정보/주소와 포털 닫기를 PC/모바일32×32px, SVG16px로 통일했다. 앱 상세 범위 CSS만 바꾸고 공용 라이브러리/지도 컨트롤/데이터 로직은 유지한다.
- 실제 Chromium1440/375/320font200·3종9조건의 측정/포인터/키보드/overflow0과 타입·lint·Common guard0을 확인했다. 기존 E2E 크기/키보드 회귀를 보강했으며 전체 로그인E2E/빌드/운영은 미실행이다. [근거와 캡처](reports/2026-11-13-detail-buttons.md).

## 2026-11-13 — 유가 후보와 main 빌드 계약 통합

- 유가 후보2da65ed와 main의 PR187 merge4b24e0d를 정상 merge했다. 충돌 문서3개에서 양쪽 이력과 미완 gate를 보존했다. 제품 API/차트 로직은 유지하고 Node/npm·strict 설치·non-root 빌드 계약을 함께 소비한다. OpenAPI --check·타입·공통 의존성 guard0, 좁은 빌드 계약4개·Node runtime fixture19개를 통과했다. Fuel/사양 런타임 diff0·lock 비root 그래프 동일이며 root에는 main engines만 추가됐다. 원 DrvFS 모드 실패와 환경 보정은 [유가 원장](reports/2026-11-13-fuel30-evilcharts.md)에 정산했다. 빌드·운영·수집 실행0이다.

## 2026-11-13 — 유가 API 사양·공식 차트 CI 후속

- CI43331656574의 OpenAPI stale/backend1과 vendor Doctor8경고/admin1을 원문으로 확인했다. James P1의 정식67경로 사양을 명시 in-memory SQLite에서 생성하고 --check·lifespan 사양2개를 WSL/Docker 각각0으로 정산했다. 운영/기본 DB 연결은0이다.
- 공식 line helper의 StrictMode callback 두 번 실행을 실제 브라우저 두 클릭4회로 재현했다. event snapshot에서한번실행하도록 바꾸고 LazyMotion/m·loading EffectEvent를 적용했다. 고정 compound 선언1곳/utility export4곳만 Root 승인한 정확 규칙 주석 예외이며 광역ignore/게이트완화0이다.
- 추가 회귀2개 WSL/Docker각PASS, 최종타입/lint0·full Doctor243파일0진단·skipped0이다. 실제 StrictMode callback2회·Loading표시·PC/모바일 캔버스를 확인했다. [원 실패와 후속](reports/2026-11-13-fuel30-evilcharts.md). 제품/사양f4cc5aa, 기존24/47시험은보존·중복합산0이다.

## 2026-11-13 — 유가 30일·전체 유종·공식 EvilCharts

- 사용자 요청12~15의 API/집계/화면을 구현했다. ALL 단일 snapshot 조회, 일별 실제 극값·그날 최저가 링크, 정상 세대 가격순 10곳과 주소 보존, 30일 개별 관측을 추가했다. 기존 자료에 없는 순위·극값은 미제공이며 알려진 최저가 한 곳은 유지한다.
- 통계는 그래프 우선·컴팩트한 필터 행·전체 유종 표로 바꾸고, 주유소 상세는 현재 가격→차트→연락처/근거→관측값 표로 정리했다. 공용 상세의 차트 엔진은 필요할 때 적재한다. 원본/과거/성공 cohort/영구 통계 정책·DB 스키마는 보존했다.
- SQLite/WSL PG18/Docker PG18 각24개와 admin WSL/Docker 각47개, TypeScript와 vendor 포함 strict lint 오류0/경고0, 실제 Chromium PC1440/mobile375 fixture를 확인했다. native 키보드/범례 접근성도 정산했다. 동일 시험은 합산하지 않는다.
- 제품03c0f39와 주석만 변경한800177d를 Draft PR190으로 push했다. 공식 line의 소비자에 없는 lint 지시문2개만 일반 주석으로 정산했고 주석 제거 JS SHA가 같음을 검산했다.
- [구현·누락/실패·화면·검증 원장](reports/2026-11-13-fuel30-evilcharts.md). 빌드·운영 배포·수집·수동 게시·정리0, main 머지 전이다.
## 2026-11-13 — 공항 후보와 main 빌드 계약 통합

- PR189의 cf905ac5에 main4b24e0d(#187)를 정상 병합했다. 충돌은 문서3개였고 양쪽 이력을 보존했다. 앱 로직은 cf905와 같으며 Node22.23.1/npm12.0.1·strict 설치·nonroot Dockerfile·workflow/scripts는 main을 유지한다. 새 이미지/운영 변경은 없다.
- public/admin 의존성·공통 산출물과 public/시험/admin 타입 검사를 모두 통과했다. 두 lock의 설치 그래프는 cf905와 같고 scripts/engines는 main과 같다. 기존 기능 시험은 소스 동일성으로 보존하며 새 통합 CI는 별도로 확인한다.

## 2026-11-13 — PR189 CI 원문 확인과 hydration·Motion 보정

- 원 frontend CI43329668779/job131570919657은 이번 변경의 Doctor warning5개로 실패했다. 두 full-motion import는 실제 LazyMotion/m 경로로, 현재 시각 JSX는 결정적인 server snapshot을 쓰는 useSyncExternalStore 시계로 고쳤다.
- 두 upstream compound 선언 크기만 정확한 Doctor 전용 주석과 근거/provenance로 예외를 남겼다. 전역/vendor 디렉터리 제외·gate 완화0이며 최종 full/no-cache Doctor70파일 warning0이다.
- 집중 WSL/Docker각8·타입/lint와 Chromium156 PC1440/mobile375의 실제 로딩 overlay/종료 dispose/숫자/키보드/overflow0을 확인했다. 원 CI·fixture 실패와 경고는 [정산](reports/2026-11-13-airport-charts-flow.md)에 보존한다. CI/머지는 부모 범위이고 운영/production build0이다.

## 2026-11-13 — PR189 키보드 상세 수치 경로 보강

- James P1에 따라 요일/특수일 수치표 각 셀에 native details/summary를 넣어 평균뿐 아니라 최저·최고·관측 수도 키보드로 얻도록 했다. 그래프와 같은 DTO/설명 함수를 쓰며 빈 관측은 0으로 만들지 않는다.
- P1 WSL 13개/TypeScript/lint가 통과했다. Chromium156 PC1440/mobile375에서 실제 Enter 상세 열기와 같은 정밀 숫자·overflow0을 확인했다. 첫 fixture dev server SIGTERM143은 보존하고 후속 정상 종료는 browser/server각0이다. [정산](reports/2026-11-13-airport-charts-flow.md).
- 제품197418c의 선행 Docker public56/admin13은 CLI0이며 P1 집중 Docker13도 CLI0으로 완료했다. 운영/빌드/수집0, 기존 두 자체 SVG 시계열은 별도 후속이다.

## 2026-11-13 — 공항 주차 EvilCharts와 열린 통계 화면 갱신

- 주차 현황/항공편 화면의 잔여·사용면 파이와 P1/P2 동심원, 요일·특수일 시간대 히트맵을 공식 EvilCharts ECharts 기반으로 구현했다. 0/결측/불일치와 원 관측 시각을 보존한다.
- 분석 탭 전환 시 요청을 취소하고 고속도로 통계의 표시 중 60초 저장 자료 갱신/복귀 재조회를 추가했다. 기존 화면은 시계만 갱신해 새 수집분을 읽지 않았다.
- 잘못된 항공편 변경 시각의 예정 시각 fallback을 추가했다. 정상 API는 datetime|null 계약이므로 운영 빈 응답 원인으로 단정하지 않는다.
- 기존 공항 캐시/고속도로 저장 강건성은 격리 회귀로 확인하고 중복 재개발하지 않는다. 빌드·배포·수집/환경/보관 정책 변경0. [상세와 검증](reports/2026-11-13-airport-charts-flow.md).

## 2026-11-13 — 빌드 후보와 PR188 main 통합

- 검토된6a0fc0fa와 현재 main e88f5b73의 충돌은 journal/resume/tasks 세 문서였다. 격리 worktree에서 양쪽 기록과 미완 gate를 보존하고 이미 머지된 #180/188의 오래된 머지 대기를 정리했다.
- main의0037 보호 코드·회귀 코드·data-model·완료 목록은 bytes 그대로 유지했다. 기존 빌드 코드·Dockerfile·C11/vendor·지도 assertion/timeout은6a와 같다.
- 기존 빌드 계약115개와 main의 mock-only 거절4개, 총119개가 격리 Python3.13.14에서 통과했다. 실제 PostgreSQL·두 세션·DDL·이미지·브라우저·운영 검증은 실행하지 않았다.
- 별도 확장 Ruff 검사에서는 main이 이미 가진 스타일3개(I001/SIM117/PIE807)를 관측했다. 해당 Python 파일에 불필요한 스타일 수정을 섞지 않고 보존했으며 전체 backend lint PASS로 표시하지 않는다. 검토된 빌드 helper/시험 Ruff는 통과다.
- 6a의 push CI/원문과 source3 리뷰를 유지한다. 이 통합 head는 새 exact CI·원2 bounded 재검토 뒤 판단하며 강제 push/reset/배포는 하지 않았다.

## 2026-11-13 — 제한 umask의 directory mode로 인한 관리자 startup 실패 수정

- 동일15da 이미지·기본 USER/CMD의 startup-only 진단에서 EACCES scandir /app/public/fuel-brands, PID1 exit1·OOMKilled=false를 수집한 뒤 own CID만 제거했다. HTTP/browser 수용은 재실행하지 않았고 원124/R2 NOTPASS를 유지한다.
- 실제 Git archive directory0775와 생성 context0700을 대조했다. tarfile data_filter는 directory mode를 적용하지 않아 producer의 umask077을 상속했다. 이는 문서화된 표준 동작이며 Python 라이브러리 버그로 처리하지 않는다.
- data_filter의 경로·링크·파일·소유자 보호를 유지하면서 private build context directory에만 tar_filter가 산출한 안전한 archive mode0755를 적용한다. 외부 source/host chmod·USER 변경·Dockerfile·기존 이미지 수정은 하지 않는다.
- 실제 Git archive/umask077 회귀는 수정 전1FAIL, 수정 후 작은 전체 계약115PASS다. private output/context root0700 유지·하위 directory의 비소유자 read/traverse·context metadata 변경 차단을 확인했다. 실제 새 image/startup/HTTP/browser PASS는 아직 아니다.
- d65/source2와 원 리뷰·실패·C11 bytes는 보존한다. 새 child commit의 원2 검토·exact CI·새 normal image 수용 뒤에만 다음 적용을 판단한다.

## 2026-11-13 — B-TRBUILD-P2-01의 OCI CSV 출력 경계 수정

- OCI exporter 옵션을 stdlib csv.writer로 직렬화한다. 파일 생성 전 역할별 dest를 단일 CSV 필드로 준비하고 Docker output mode의 argv는 그대로 유지한다.
- FakeDocker도 prefix 제거 대신 CSV 필드를 읽게 했다. 정상/쉼표/인용부호/중복 dest 회귀는 원15da에서 3FAIL/1PASS, 수정 후 전체 작은 계약114PASS다. 실제 Git와 OCI archive/digest를 검사하며 실제 OCI 이미지 export는 실행하지 않았다.
- 실제 설치 Buildx v0.34.1의 bake --print도 사용했다. daemon socket을 존재하지 않는 task 경로로 지정한 print-only 대조에서 원15da는 쉼표·quote 실패/중복 dest가 repo 내부로 해석됐고, 수정 후 네 경우 모두 의도한 repo 밖 dest 하나였다. Docker build·컨테이너·운영 호출0이다.
- 공식 CSV 규약과 후행 dest 해석은 [Buildx exporter 원본](https://raw.githubusercontent.com/docker/buildx/v0.29.0/util/buildflags/export.go)을 참고했다. stdlib 직렬화는 공개 runtime 의존성을 추가하지 않는다.
- 실제15da Docker-mode 관리자 이미지의 normal build PASS와 원 file probe124/created·Node 미시작 상태는 별도 보존한다. 설치 C11/worker/cache/HTTP/지도 수용은 NOTRUN이며 이 후속 소스의 PASS로 소급하지 않는다.
- B 조건부 원문·기존 bdb/15da·T-DOWNGRADE-GUARDS-20261113 P2 OPEN은 유지한다. 새 원2 재확인·exact CI·실제 merged source 이미지/공식 수용은 미완이다.

## 2026-11-13 — 빌드 종료 대기 취소 회수와 실제 Common guard 연결

- A-TR-BUILD-P2-01의 stdout EOF 뒤 최종 wait 중단을 재현했다. 최종 wait도 기존 취소 처리 안으로 옮겨 소유 process group만 TERM·제한 대기·필요 시 KILL·reap한다. 정상 종료에서는 kill하지 않는다.
- EOF 회귀는 원 bdb2에서 2FAIL/1PASS, 수정 후 3PASS다. 작성자 전체 격리 범위는 Python110PASS(두 모듈108+기존 관리자 계약2)이며 Python3.13.14의 작은 시험이다. 실제 Docker 취소나 production Python3.12 검증으로 확대하지 않는다.
- redaction 후 줄마다 flush해 종료 대기 중에도 진행 로그가 보이게 했다. 관측 fixture에서 원문 비밀 sentinel은 출력되지 않았다.
- reusable uses/common-ref를 실제 merge36e4d285ea926b9d8c20da4221ade86ebf74c04d로 고정하고 생산 Node Dockerfile 두 경로를 연결했다. 두 설치 anchor는 기존 frontend matrix가 각각 검사하며 별도 도구 anchor는 없다. parking-ui source package는 설치 정본이 아니므로 변경하지 않는다.
- bdb2 공개 이미지의 원 runtime124는 NOTPASS로 보존한다. I/O 조건 회복 후 승인된 한 번의 R2는 같은 이미지·120초 budget·기본 node 사용자에서 파일/config/cache·C11 153파일·기본/공유 start HTTP를 통과했다. 이 후속 commit의 새 이미지 결과로 쓰지 않는다.
- bdb2 원본 리뷰/원문은 유지하며 최종 원2 재검토·exact CI·관리자 이미지/지도 E2E·ARM·merged source 정상 이미지 및 공식 수용은 미완이다. 신규 build/install·운영·SDK·DB·Map 작업은 하지 않았다.

## 2026-11-13 — 정상 build target·archive 재현성과 B6 역할 경계 보강

- 공개·관리자의 production target은 runner이며 builder target은 Docker 호출 전에 거절한다.
  실제 image Config.User=node 검사를 유지하고 backend/CS/legacy gateway의 UID는 바꾸지 않는다.
- git archive에 core.autocrlf=false를 명시했다. 실제 Git fixture의 canonical LF와
  잘못된 target/CLI 선택을 음성 대조했다. 실제 NTFS/새 이미지 수용 결과로 확대하지 않는다.
- 비활성 소유 legacy dagster-gateway와 현재 외부 nginx forest-api-gateway를 구분했다.
  전자는 legacy-disabled-owned-artifact로 기록하며 후자의 pinned ID/template/source hash는
  기존 SDK508 paired-role receipt 정본을 따른다. custom nginx·Forest OCI 강제·적용 코드는 추가하지 않았다.
- 최신 작은 Python 계약107PASS. cee70의 runtime FS fixture19PASS 소스는 그대로다.
  2db/100·cee70/103과 M30 원문/호환 bytes는 보존한다.
  실제 Common ref·원2리뷰·full QA·새 역할 이미지/proxy/worker/browser 수용은 아직 미완이다.
  설치·heavy build·운영·SDK·SSH·DB·Map 작업0이다.

## 2026-11-13 — B4 웹 production runner와 non-root 소스 구현

- 2db591f/100PASS를 그대로 보존하고 같은 branch에서 B4를 추가했다.
  공개 앱을 별도 runner로 바꾸고 공개·관리자 모두 USER node를 사용한다.
  runtime file list/config/tsconfig/public worker·기존 npm/직접 next start와 공유 parking-ui 설치는 보존한다.
- 권한은 이미지의 .next·node HOME cache에만 조정한다. host chmod·ENV·backend/CS/gateway UID는 바꾸지 않았다.
  이 역할별 CI-33 처리와 full node_modules 유지 이유는 [ADR-017](adr/017-web-production-runner-non-root.md)에 기록했다.
- 실제 파일·누락 config/entry·worker 변조·깨진 parking 경로·root/잘못된 npm/release·cache 권한을
  구분하는 runtime probe/작은 fixture를 추가했다. 새 실제 image/HTTP/browser 수용은 아직 미실행이다.
  기존 native QA를 새 이미지로 확대하지 않는다.
- 작은 검증은 Python 계약103PASS와 Node runtime 파일/권한 fixture19PASS다.
  실제 image/config loader·서버·HTTP/auth/worker 실행 수용과 구분한다.
- 실제 Common guard ref·새 역할 이미지 QA·원2리뷰·exact CI 후 한 최종 PR/merged source 이미지로 인계한다.
  중간 apply·설치·heavy build·SDK/SSH/DB/Map 작업0이다.

## 2026-11-13 — build-only 소스 후보와 추적 지도 E2E oracle 수정

- 7aec와 PR180 merge110d의 tree389164 동일을 확인하고 dirty B1 bytes를 보존해
  feature branch를110d로 fast-forward했다. reset/stash/rebase는 사용하지 않았다.
- Node22.23.1/npm12.0.1·strict install·Make를 채택하고 기존 Node Alpine/Python slim/uv/nginx
  계열을 유지해 공식 digest를 고정했다. release ARG/ENV는 실제 build revision으로 결박한다.
- tracked archive/COPY·입력 hash·architecture·실제 image ID/OCI/default release wrapper와
  기존 prebuilt 계약을 추가했다. 실제 적용 정본은 기존 Manager/런북이다.
- WSL Python3.13.14 격리 unit100개 PASS. production Python3.12 full gate나 실제 Docker/
  worker ABI 결과가 아니다. 첫35PASS·설정 경고1과 중간99PASS/1FAIL 원문도 보존한다.
  중간 실패는 새 시험이 기존 multi-line ENV를 단일 line으로 가정한 오류였고,
  실제 logical ENV를 파싱하도록 시험만 보정했다. 최종100PASS/경고0과 구분한다.
- 새 wrapper/시험 Ruff·AST·Make dry-run·lock graph/SRI 불변 검사가 통과했다.
  기존 prebuilt helper의 BLE001은 baseline에도 존재하여 별도 유지한다.
- tracked 지도 E2E는 C11 wrapper·panel/제목/overflow/Escape·실제 opener focus로 교정했다.
  제품/C11/CSS 수정0이며 browser는 QA 담당에게 인계한다. 과거7aec FAIL은 보존한다.
- T-DOWNGRADE-GUARDS-20261113 P2 OPEN과 B1~B6 미완 gate를 별도로 등록했다.
  Common 실제 guard ref·fresh Linux/양 architecture·원2리뷰·exact CI는 미완,
  B4 packaging은 별도 후속이다. 운영/SDK/SSH/DB/Map 작업0.
  [구현·검증 경계](design/2026-11-13-normal-image-build.md).

## 2026-11-13 — 유가·철도 원장 downgrade 경합 보호

- #180은 main `110d663316c23007d3cd803b7849fe45393b18e7`에 이미 머지됐다. 과거 통합 후보의 실패와 미수용 UI 기록은 그대로 보존한다.
- 후속 P2였던0037의 빈 검사/DROP 경합을 수정했다. PostgreSQL 비AUTOCOMMIT READ COMMITTED에서 두 원장을 고정 순서로 배타 잠근 뒤 빈 상태를 확인한다. 잠금 대기는5초이며 유가 통계나 철도 호출 원장이 있으면 거절한다. upgrade·런타임 API·수집 경로는 바꾸지 않는다.
- 격리 수준 거절·잠금 실패·두 연결의 실제 writer commit 경합을 다루는 회귀 코드를 추가했다. 함수 직접 호출 시험이므로 Alembic 버전 보존·부분 DROP rollback·마지막 빈 검사 후 writer 차단의 실행 증거로 사용하지 않는다.
- 사용자 지시로 빌드·테스트·브라우저·운영 DB·배포 실행은0이다. 시험 실행은 외부 담당 범위이며 통과를 주장하지 않는다. James/Popper 독립 정적 리뷰는 새 확정 지적 없음이다.

## 2026-11-12 — 장기 미처리 PR 21건을 #180으로 통합

- 사용자 우선 지시로 열린23건의 Git 포함 관계를 확인했다. 오래된21건은 전체 HEAD가 #180 조상이므로 중복 종료하고 원 브랜치를 보존했다. #180은 main 대상 통합 후보4c06, #186은 별도로 남긴다.
- 최신 main과 충돌21곳을 해소했다. 공개/관리자/공통 정책 CI·로컬 backend15·타입 검사는 통과했으며 백엔드 전체 CI·UI·리뷰·머지는 진행 중이다. 로컬 전체1건 timeout과 QA 환경 실패를 보존하고 시험의 모듈 로딩 위치만 보정한 집중4건을 확인했다.
- 이번 정리는 운영 변경0이며 신규 차트·성능 변경은 섞지 않는다. [PR별 근거와 남은 절차](reports/2026-11-12-pr-consolidation.md).

## 2026-11-10 — #179 새 이미지·120개 좌표·Map export 수용

제품4998226의 API1688e6ad·수집기64ec62a2를 반영하고 원20일정·환경/키·schema0042·다른 역할을 보존했다.
기존 KRIC 자연 종료 뒤 배포 최초1be6ea1d 실제0/done·소유 자식326개 종료와 Manager 정상까지 확인했다.
첫 공식job의 제공자 응답 예외 FAILURE/3건 저장은 보존하고, 실패 주소를 재호출하지 않은 후속job은 SUCCESS/117건 추가 저장이다.
총120건(일반116/도시4), export 빈 좌표173→53과 여수엑스포를 DB·Map 소비 연결1000+466개/304로 대조했다.
남은53건은 주소 부족14·미제공/불일치36·제공자 오류1·기존 부분/범위 좌표2다. CPU 표본과 실제 개선 완료는 구분한다.
[실제 원장·남은 원천과 실패](reports/2026-11-10-rail-address-coordinates-179.md). Weather3bc/캐시는 별도 PR221에서 완료했다.

## 2026-11-10 — #179 주소 기반 역 좌표 보강 구현

기존 장소 수집기에 원천 상세 주소가 일치하는 역 좌표 보강과 철도 전용 op config를 추가했다. WSL/Docker PG18 각각101개·새 lint0을 확인했고 재수집 보존·새 export/구 cursor 경계를 검사했다. 새 이미지와 실제 보강 job은 아직 미완이다. CPU는 서버 본체5%대·주요 자식58~59%의 제한된 표본이며 quota/worker를 바꾸지 않았다. [근거와 다음 단계](reports/2026-11-10-rail-address-coordinates-179.md).

## 2026-11-10 — 본문 개선 새 이미지·0042 실제 수용

제품7a5d0c4의 API74e235b7·수집기89b77f19와0042를 반영했다. 원 수집 자연 종료·구 cursor466개 동일·
원20복원·다섯 역할/Manager healthy·정식 준비job SUCCESS·HTTP200/304와 전체1466개 지문을 확인했다.
운영 첫 수용 GET3.9575초/3044.0156초이며, 격리 유휴1.179/1.464초·준비 후1.382/1.200초와 구분한다.
미준비7.556~8.903초·조건부 비용은 남는다. 원 배포 부모1은 보존하고 재교체 없는 completion firstad793607 실제0으로 정산했다.
전체 CI backend는 최신 관측에서 진행 중이며 두 UI job은 성공이다. [실측·실패·정본 SHA](reports/2026-11-10-reference-artifact-improvement.md).

## 2026-11-10 — 본문/handle 분리 구현·집중 검증

사용자 승인으로0042 불변 본문·유한 handle FK·JSON 묶음 저장·주소 투영·기존 수집 뒤 준비를 구현했다.
WSL migration/모델·lifecycle 검증과 보정된 동시 조회·Dagster 시험, Docker PG18 41개가 통과했다.
원 실패 로그와 겹친 시험은 별도로 보존한다. 운영은 d0c9010/0041 그대로이며 다음은 ARM64 비교와 새 배포다.
[변경·검증·한계](reports/2026-11-10-reference-artifact-improvement.md).

## 2026-11-10 — 최초 본문 구성 상세 분석·CI 완료

사용자 지시대로 추가 수정 전에 원인을 측정했다. 운영 source는 RR 읽기 전용, 쓰기는 같은 장비의 정확 소유 PG fixture에서만 수행했다.
최초9.651/9.908초에서 전체 구성8.746/8.950초, 주소·저장·입력 해시 비용과15분 epoch/본문 수명 결합을 확인했다.
운영 SELECT 실행 계획은 기존 인덱스를 사용했고 입력 지문 집계가 약1초였다. 분석 first2259181f 실제0·자식11개 종료·전용 PG 제거·
운영5CID/이미지/healthy 불변을 검산했다. 새 제품 수정·이미지·수집0이며 [상세 분석과 한계](reports/2026-11-10-reference-cold-build-analysis.md)를 작성했다.
원 CI42727647602도 backend1813통과·2생략·54 subtest와 frontend/관리자 성공으로 정산했다. 추가 시험·재실행0이다.

## 2026-11-10 — Forest 성능 개선 이미지 실제 수용

제품d0c9010의 API5bee4f97·수집기37f45393를 정상 Manager G/R에서 반영했다. 기존 수집 자연 종료·원20복원·
다섯 역할/Manager healthy·schema0041·환경/다른 서비스 보존과 두 first Invocation 실제0·자식95개 종료를 확인했다.
실제1466건 두 페이지·1108역 동일 항목 해시·200/304/인증404를 수용했다. 단일 조건부4.624→1.807초·카탈로그4.071→2.442초며
최초 전체 구성12.426초는 남는다. p95·코드 단독 개선율이 아니다. 제품 CI는 frontend/관리자 성공·backend 진행 중으로 별도 후속이다.
문서만 정산하며 제품 runtime 재빌드·추가 수집·새 리뷰·main 병합은 하지 않는다. [원장·한계](reports/2026-11-10-forest-performance-pr210.md).

## 2026-11-10 — Weather PR210 참고 Forest 조회 개선·집중 검증

PR210이 닫힌 미병합 설계 문서임을 확인하고 실제 Map 철도 export의 첫10.027초/조건부304의4.624초를
관측했다. 같은 RR 국소 측정에서 전체 DTO13SQL 대비 DB 입력 지문1SQL 경로를 구현하고 상태·주소·
저장 매핑·수동 좌표·cursor를 검산했다. 초기 회귀65통과·계측 wrapper1실패와 후속 기대값 실패를
보존했고, WSL20개/보정1개·Docker PG18 집중21개가 통과했다. 철도 카탈로그의 같은 결과를 유지하며
Core 투영의 국소 CPU 비용 감소도 확인했다. 겹치는 시험·운영 개선율로 합산하지 않는다.
운영 이미지·수집은 아직 바꾸지 않았다. [작업 기록](reports/2026-11-10-forest-performance-pr210.md).

## 2026-11-10 — PR177 최신 이미지 실제 수용

사용자가 이미지를 올리라고 명시해4dac82d의 API b9ac0d18·수집기22f47ac5를 새로 빌드·교체했다.
71앱 파일·의존성 지문·실제 명령을 검산했고 API/gateway health와 철도·유가 조회200,
schema0041·개별 환경/키·원20복원·다섯 역할 healthy·location/Manager healthy를 확인했다.
원 배포 부모1은 신규 MCP Settings 필드에 대한 전체 지문 가정이 원인이었다. 기존 필드 값과
RELEASE_SHA 외 실제 환경이 같음을 확인한 별도 completion 부모0으로 재교체 없이 마감했다.
모든 소유 자식 종료·잔여PID/cgroup 부재와 원 실패를 보존했다. 기존 유가 SUCCESS와 공항/고속도로
FAILURE를 구분하며 강제 취소·재수집·DB 변경·다른 서비스 중지·백업/복원·prune는 하지 않았다.
[실제 이미지·최초Invocation·실패 원장](reports/2026-11-10-pr177-image-release.md)을 따른다.

## 2026-11-10 — PR177 전체 CI 마감

수정7ff7b52의 [CI42604663260](https://github.com/digitie/kor-travel-transport/actions/runs/42604663260)가
backend/frontend/관리자 모두 성공한 것을 확인했다. Backend1793통과·2생략·33경고·54 subtest 통과,
2026.77초이며 의존성 설치·migration·Alembic/OpenAPI 확인도 성공했다. live-e2e 생략은 기존
실제 배포 수용과 별개로 유지한다. 원 CI42590864342 실패를 삭제하거나 성공으로 바꾸지 않았다.
CI 대기 task를 완료로 옮기고 PR/체크포인트에 결과를 정산했다. 문서만 갱신하며 제품36dd849의
새 이미지 빌드·재배포·재수집·DB 변경·main merge는 하지 않았다. PR177은 Draft로 유지한다.

## 2026-11-09 — PR177 재확인과 테스트·문서 정정

최신 b9a4e28의 CI42590864342에서 frontend/관리자는 성공했지만 backend는1790통과·2실패·2생략이었다.
새 일반철도 op가 함께 실패한 경우와 MCP 추가 뒤 gateway 전달 블록5개를 WSL에서 재현했다.
각 수집 op를 선택해 예외·전체 event log의 키 가림을 따로 검증하고, gateway는 블록 개수 대신
health/공개 API/일반철도/export/MCP의 실제 전달 포트를 검사하도록 바꿨다.
WSL Python3.12와 Docker Python3.12에서 관련87개가 각각 통과했다. 같은 시험 결과는 합산하지 않는다.
DB/네트워크 수집을 실행하지 않았고 Docker 검증은 네트워크 없는 일회성 컨테이너로 종료했다.
첫 로컬 시도는 보조 Python3.13 site-packages가3.12 기본 경로보다 앞서 native 모듈 import에 실패했다.
기존3.12 의존성 경로를 먼저 지정한 재현·검증과 구분하며 재설치하지 않았다.
현재 data-model/export 문서의 TAGO 설명과 미완 표기도 KRIC 실제 수용으로 정정했다.
원 CI 실패는 보존하고 후속 전체 CI는 별도 확인한다. 제품36dd849와 운영 이미지·원본·일정은 그대로다.

## 2026-11-09 — KRIC 일반철도358건·Map1466건과 세 서비스 복구 완료

제품36dd849의 API3123a377/CS5d8a50fc를 적용하고 기존18개 서비스/원20상태를 복구했다.
Weather/Geo/Forest Manager healthy다. 정식 c56323f9/앱8603 성공·신규358건과 기존1108행 지문 동일,
실제 Map peer1466건 두 페이지200/304·전주/순천/익산/안동 DB/API 좌표를 검산했다.
사용자가 승인한 대기1건만 priority0→10으로 바꿨고 기존 KRIC 시간표의 자연 종료·그룹1을 보존했다.
새358건의 좌표 미제공160건·기존13건을 보존하며 Map 적재/주간 예약은 담당 후속이다.
Docker daemon nil-pointer panic 뒤 systemd 재시작이 동시 중단의 직접 원인이었고 촉발 경로는 미확정이다.
[최종 원장·실패 이력](reports/2026-11-09-kric-general-rail-reference.md), Draft PR177/SDK14. 추가 재빌드·수집·main merge0.

## 2026-11-09 — 서비스 복구 수용, KRIC 정식 수집 대기

새 API3123a377/CS5d8a50fc(제품36dd849) 적용과 기존18개 서비스 복구를 완료했다.
세 앱 Manager healthy·원20일정·기존 도시철도1108 지문/원16CID·환경/마운트가 같다.
R2 first245a419f는done/Main0/CG부재, 원 두 종류의 실패도 보존한다.
공식 rail_reference_collection_job c56323f9는 기존 순서로QUEUED이며 제출0을 저장 성공으로 바꾸지 않는다.
다음은 같은job358역 저장/Map 대조다. [정본](reports/2026-11-09-kric-general-rail-reference.md).

## 2026-11-09 — KRIC 일반철도·KTX 및 서비스 복구 진행

최신 인간 지시로 TAGO 미배포 후보를 KRIC으로 대체했다. 공식397행/358역·좌표198역과 목표4역을 확인했고 provider WSL/Docker291개·mypy 통과다. 공유서비스18개 중지는 장애이며 복구가 승인됐다. 다음은 최소 API/CS 이미지 적용 뒤 기존서비스 복구·공식수집·Map 수용이다. [상세](reports/2026-11-09-kric-general-rail-reference.md).

## 2026-11-09 — TAGO 일반철도 역 보강 구현

KRIC 도시·광역철도1108건에 없는 일반철도 역을 기존 SDK의 TAGO API로 보강하는 source와
동일 Map export의 합성 집합을 구현했다. source별 원자 게시·기존 KRIC/코드/cursor 보존과
실패/급감 보호를 검증 중이다. SDK·schema·웹 변경은 없으며 새 이미지 실제 반영은 아직 미완이다.
[설계·시험·운영 상태](reports/2026-11-09-tago-general-rail-reference.md).

소유권 세션 수정 후 집중11개도 WSL/Docker PG18 각각 통과했다. 빌드 첫Root는 Docker1,
R2는 운영 healthy 검사에서 실패·종료했다. 같은 기존 CID들의 중지와 Docker 서비스04:45 UTC
재시작을 실제 읽기로 확인했고, 공유 DB/Dagster·다른 앱까지 포함돼 복구 범위를 확인 중이다.
이미지 교체·공식 TAGO 수집은 미실행이며 두 첫Invocation failed/Main0/cgroup부재를 보존한다.

## 2026-11-09 — Map 철도·해운 기준정보 운영 활성화

API·수집기의 `FOREST_MAP_CURRENT_ENABLED=true`와 기존 철도·해운 수집 flag/예약 활성 상태를 확인했다.
같은 이미지를 재사용하고 기존 수집 자연 종료·원20복원·Manager healthy·두 운영 부모 실제done0을 수용했다.
공식 기준정보 수집을 각1회 제출해 철도1108·항구753건의 승인집합을 만들었고, 실제 Map 호스트에서
전체페이지200/고유identity·source_status=ok·조건부304를 확인했다. 좌표null은 철도13·항구611건이다.
해운의 후속 위치 보충job은 아직 실행 중이며 기준정보 commit 성공과 구분한다. Map 적재·주간 예약은
담당 후속으로 남긴다. [실제 결과와 경계](reports/2026-11-09-map-reference-activation.md).

## 2026-11-08 — 유가 MCP 외부 HTTPS 연결 수용

`https://forest-api.digitie.mywire.org/mcp`를 기존 서비스 토큰으로 연결할 수 있게 반영했다. 기존 gateway 이미지만 재사용해 gateway역할만 교체했고 API/수집기/Weather/DB·원47일정과 raw export 제한은 유지했다. 실제 TLS·두 프로토콜/도구2개·반경/전국/좌표 시군구를 검산했으며 토큰 없음/오류404·기타 쓰기/관리/raw export 차단도 확인했다. WSL/Docker gateway39개씩·원source권한 정산·두 첫 부모done/Main0/cgroup부재·Managerhealthy를 기록했다. 토큰 값은 문서/Git에 넣지 않는다. [연결법과 실제 한계](fuel-mcp.md).

## 2026-11-08 — 같은 API의 유가 검색 MCP 실제 반영

제품a3fbb4e/API857b507b를 같은12302 `/mcp`에 반영했다. 반경·전국·좌표 시군구5유종과 독립 반경 산술 PASS, 기존108 distribution/provider138파일·CS/웹/gateway/Weather/원47일정·DB0041을 보존했다. 공개 gateway는 미개방이다. [실제 계약과 한계](fuel-mcp.md). 원장SHA 5ae25e420f2e850d0495604fab09f065fcf19152b8c509f03cfd14a3c703deb9.

## 2026-11-08 — 같은 API의 유가 검색 MCP 구현·집중 검증

`codex/forest-fuel-mcp-20261108`에서 FastAPI `/mcp`의 읽기 전용 반경·전국/시군구 도구를 구현했다.
좌표는 호출자가 제공하며 DB 거리/집계와 현재 성공 공개 세대·영구 통계를 사용한다. 원본/과거 통계·
provider 핀을 보존하고 기존 token/실제 peer 및 별도 gateway MCP CIDR로 보호한다. 기본 비활성화다.
Python3.12 PG18 WSL·Docker 각각22개, 실제 socket SDK legacy/modern 및 격리 Nginx GET/POST를 검증했다.
기존95개 의존성 버전/17개 provider 파일을 보존한 신규16개 추가 경로도 검산했다. 최초 protocol/SQL 열과
GET 기대값 실패는 원장에 보존했다. [도구·설정·인계](fuel-mcp.md), 정본 `forest-fuel-mcp-20261108/plan.json`.
제품 `a3fbb4e9dca25e059efaef1d59d81d4885206366`을 [stacked Draft PR175](https://github.com/digitie/kor-travel-transport/pull/175)로 인계했다.
ARM64 CPython3.12 신규16 wheel의 잠금 SHA 검산도 완료했다. 실제 이미지·HAProxy·공개 URL·운영 활성화는 Root 후속이다.

## 2026-11-08 — 남은 조회 지연·대표 카드 겹침 수정

2026-11-08 남은 조회·대표 카드 후속3이미지와 마지막 Weather 웹 전용 수정을 실제 배포하고 n150 PC/모바일·Manager/원47상태/첫 부모 종료로 수용했다. [보고서](reports/2026-11-08-remaining-read-and-overlap.md)에 실제 HTTP/이전 실패·한계를 정산했다. 정본 SHA 04a0622ca18995913794218d73ed0591040c532e1978fe8bd6a46ddb71502786. 전체1초/원천 stale는 남는다.

2026-11-08 첫3역할 배포는 실제0으로 완료했으나 HTTP current503/일부 카드 입력·복합 모바일 수용 실패를 보존했다. 실제 재현에 따른4키집합 조회/배열 목록·summary 입력/명시 접기 후속을 검증했으며 새 이미지 반영이 남았다. [원장](reports/2026-11-08-remaining-read-and-overlap.md).

대표 카드의 원 좌표·전5유종을 보존하며 화면상 충돌을 분리했다. 공간 부족 시 지도 내부의 한정된 스크롤 목록으로 모든 대표를 읽고 선택한다. 원점 연결·키보드 접근을 보존하며 WSL/Docker37개씩·타입/린트·실제저장DTO15지역 Firefox fixture를 검산했다. 아직 새 UI 이미지 배포 전이다.

실제 새 이미지·Manager/일정·HTTP·n150 PC/모바일 결과는 배포 뒤 별도로 정산한다. 기존 실패와 속도 목표 미달은 유지한다. 원장 weather-forest-remains-20261108/plan.json, UI 원문 fuel-region-overlap-20261108/manifest.json. 새 리뷰/SDK설치/백업복원 게이트는 추가하지 않는다.

## 2026-11-08 — 대량 유가 지도 새 이미지 실제 반영

최종 n150 Firefox157 PC/모바일 지도·확대 경로·선택 가격/그래프·logout303·자식 종료를 수용했고 실제 캡처를 검토했다. MAP-LARGE-20261108은 완료 목록으로 이동했다. 남은 전체1초/카드 겹침은 보고서에 유지한다.

제품 a8869693b84bf615007c17efb60e47b7a13984bf를 API·수집기 이미지11418aa1에 반영했다. API67e9174c/수집기dee4b424 healthy·포트12302/12306·schema0041/SDK18864a3/키·다른 환경·웹/다른 서비스 보존·원20일정 복원·Manager healthy를 확인했다. 첫Inv3cad34a9fdb7423b96c7bfa9d29d283e는 실제done/Main0/cgroup부재이고 전체84자식 종료0이다. 실제5,000곳7.36MB HTTP는12.79→4.36/4.03초, 화면 범위756곳은3.89→1.31/0.93초이며 각각 항목 SHA가 같았다. 이는 단일 순차 표본이며 cache hit/cold/p95/코드 단독 개선율로 해석하지 않는다. 1초 전체 응답 목표와 기존 카드 겹침/신선도 지연은 남는다. PC·모바일 최종 관측은 아래 보고서에 별도 정산한다. [실제 결과](reports/2026-11-08-large-fuel-map.md).

## 2026-11-08 — 대량 유가 지도 집합 투영·완료 검증 재사용 구현

사용자 추가 지시로 실제16~21초인5천 장소 경로를 개선했다. 단일 fuel PG 요청은 집합 JSON 투영과 같은 전체 DTO 검증을 사용하고, 실제 DB JSON 전체 바이트가 같을 때만 완료 검증 결과를 재사용한다. source 읽기/metadata 갱신은 매 요청 유지해 TTL/반영 지연이 없다. 필드·좌표/시각/NULL·유종 필터·schema·SDK·웹은 유지한다. codec은 최대2건/worker에서 실행하며 WSL/Docker PG18각36·후속5 통과와 전체 바이트 SHA 동일을 확인했다. Native 구간 재사용1.8~2.3초는 운영 HTTP/p95가 아니다. 아직 새 이미지 반영 전이며 기존 Weather Root의 자연 종료 뒤 이어간다. [구현·검산·한계](reports/2026-11-08-large-fuel-map.md).

## 2026-11-08 — Forest 추가 조회 개선 이미지 배포·실제 수용

제품22d53a4를 API/수집기eb0d0392에 반영하고 원20복원·Manager healthy·schema0041/SDK/환경·다른 역할 보존·첫Inv6ece 실제done/Main0/cgroup부재·전체87자식 종료0을 확인했다. HTTP8요청200과 PC1440/모바일375 대표 카드·선택 가격·overflow/로그아웃을 수용했다. 모바일 원 assertion 실패 원인은UNKNOWN으로 보존하고 같은 이미지의 별도R2 PASS를 구분했다. 실제 지도5,000곳16.22/20.86초는 기존12~13초보다 느렸고 국소 CPU 개선을 HTTP 개선으로 과장하지 않는다. 1초 목표와 카드 겹침/갱신 지연은 미완이다. 정본 SHAb6922904182173e4c8cc8fe6300243a40ce5ff86b1d1a993bb31396b28fac286. [결과·한계](reports/2026-11-07-read-next.md).

다음 운영 작업은 Weather 기존 수집 자연 종료 후 승인 최대60초 reader 캐시의 API 배포다. Forest는 완료분을 재빌드·재검증하지 않는다.

## 2026-11-07 — 추가 조회 개선 구현·집중 검증, 새 배포 진행

사용자 추가 요청으로 Forest의 부모/장소 좌표 이중 검증 구성과 Weather의 JSON UTF-8 크기 중복 계산을 줄였다. 값·검증·상태/신선도·예산을 보존한 국소 전후 검산과 Forest WSL/Docker PG18각26개·Weather각40개를 통과했다. 겹침은 합산하지 않는다. Weather5초 초과 원 관측과 wall이 좋아지지 않은 cohort batch 후보를 보존했고 timeout 확대/추정 index 변경은 하지 않았다. 새 이미지·실제 배포는 아직 완료 전이며 기존 수집 자연 종료 정책을 유지한다. [근거와 남은 실제 단계](reports/2026-11-07-read-next.md).

## 2026-11-07 — 조회 성능 세 회차 실제 배포·수용 완료

제품aeff45/API·수집기 이미지791eb754를 실제 반영했다. 기존 KRIC f124dfa4의 공식 SUCCESS 자연 종료·worker 부재 후 수집기를 교체했고 다섯 역할 healthy·원20일정 복원·schema0041·SDK/키/환경/다른 서비스 보존·Manager healthy를 확인했다. 첫Invd6dc715d는 실제 done/Main0/cgroup부재, 전체271개 소유 자식도 실제0·종료다. Weather 세 회차 완료 원장과 함께 최종 정산했으며 새 리뷰/머지·백업·복원·migration·prune는 없다.

실제18GET200·Firefox157 PC1440/375의 선택 평일 시간표488행/첫막차·유가 전유종 대표값/선택 가격 DTO-DOM·overflow0·로그아웃303·브라우저 종료를 수용했다. 대량 지도12.28/12.90초는1초 목표 미달이며 p95/cold·코드 단독 개선율 보장은 아니다. 갱신 지연/대표 카드 겹침·기관 자료 없음·Weather stale/미제공과 원 실패는 유지한다. 유가 이력 로딩 중 PNG를 새 그래프 완료 증거로 쓰지 않는다.

정본 final-acceptance.json SHA `d6babc0574fa684e525aa166249d9f6c7c2ee2bf49dcca3dac1cb4ad1294caab`. 승인된 세 회차 후속의 다음 운영 작업은 없고 자동 후속을 종료한다. [최종 결과·한계](reports/2026-11-07-read-max-optimization.md).

## 2026-11-07 — 세 회차 새 이미지·API 반영, 수집기 자연 종료 대기

제품aeff45의 API/수집기 공용 이미지791eb754를 실제 빌드하고 API CIDf00d0540에 우선 반영했다. 원 첫 보조 빌드의 Docker 실행 전 경로 표현 오류·failed 종료를 보존했으며 별도R2는 done/Main0/cgroup부재·native/SDK/키 검산을 마쳤다. 새 API의18GET200·유가 목록1,000곳3.90/1.87초·지도5,000곳12.28/12.90초를 관측했다. 수집 정지/부하 상태가 달라 코드 단독 개선율·p95로 과장하지 않고1초 목표 미달을 유지한다.

Firefox157 PC1440/375에서 선택 평일 서울역488행·첫차/막차 API-DOM·overflow0·로그아웃303·브라우저 종료를 확인했다. 유가 화면도 PC/모바일 대표 카드15/12개의 전유종·선택 주유소 가격을 DTO-DOM으로 대조했고 잘못된 role locator의 원 FAIL을 별도 보존했다. 단일 Root1577adcb3e/첫Invd6dc715d는 원20 pause 후 기존KRIC의 자연 종료를 기다린다. CS 교체·원20복원·Manager·최초 부모 실제 종료 전이므로 전체 배포는 아직 수용하지 않는다. [실제 결과와 한계](reports/2026-11-07-read-max-optimization.md).

## 2026-11-07 — 조회 성능 세 회차 구현·집중 검증 완료

3회차는 시간표를 읽을 때 전체 active1,108코드 ORM을 만들던 것을 필요한 기관·노선의 Core 투영으로 줄였다. 특정 노선14개 이름의 같은 SHA에서 조회 wall290→15ms·CPU120→10ms였으며 전체 HTTP 보장은 아니다. WSL SQLite12·격리PG18 WSL14·Docker14개를 통과했고300역5개 SQL·행선지·부산 시각·달력/stale 규칙을 보존했다. 전용 PG는 종료·제거했다.

앞선 중첩 가격 모델·목록 Core 투영까지 세 회차 코드는 완료했다. 다음은 같은 SDK/의존성·schema0041·웹/환경/다른 서비스를 보존하는 최소 새 API/수집기 이미지와 실제 운영 수용이다. 아직 운영 반영 완료가 아니며 기존 수집은 자연 종료를 기다린다. [전후 검산과 폐기한 후보](reports/2026-11-07-read-max-optimization.md).

## 2026-11-07 — 조회 성능 2회차 Core 투영 검증

유가 목록의 응답 전용 주유소/가격 ORM 객체6,000개를 열 투영으로 제거했다. 실제 READ ONLY PG18 교대 검산은 같은1,000곳/5,000가격·같은 SHA에서 identity map6,000→0·CPU867→775ms였다. WSL SQLite·WSL PG18·Docker PG18의 API 회귀2개씩과 ORM 재생성 방지 검사를 통과했고 소유 PG를 정산했다. 국소 측정이며 운영 HTTP 수용은 아직이다.

UTC LRU 후보는 새 datetime 객체의 hash 비용을 포함하니 더 느려 채택하지 않았다. 인라인 후보도 차이가 없어 원 helper를 유지했다. 다음은3회차의 역 시간표 이름 조회 범위 개선이며 새로운 리뷰/백업/SDK 설치를 추가하지 않는다. [근거와 폐기한 후보](reports/2026-11-07-read-max-optimization.md).

## 2026-11-07 — 조회 성능 세 회차 시작·1회차 가격 모델 개선

Weather 세 회차 실제 배포 수용 뒤 Forest를 시작했다. 운영 기준 유가 목록1,000곳7.00~7.64초·지도5,000곳20.74~22.19초, 역 카탈로그2.37~2.94초·일반 주차장1,000곳3.09~3.82초를 확인했다. READ ONLY 프로파일에서 SQL5회 약2.18초와 Python 모델 생성30,001호출4.79초를 분리했다.

첫 개선은 유가 중첩 모델의 Python 생성 반복을 없애고 부모의 같은 C validator를 쓰는 것이다. 고정 ARM64 DTO5,000×5 교대 측정의 wall2678→2292ms·CPU1861→1698ms와 출력 SHA 동일을 확인했다. WSL SQLite·WSL PG18·Docker PG18의 동일 API 회귀2개씩·새 Ruff 진단0을 확인했다. 운영 HTTP 개선율이나 최종 배포 성공으로 표현하지 않는다. 다음은 나머지 병목을 측정·개선하는2·3회차이며 원본·기존 통계·키·일정/다른 서비스는 유지한다. [측정과 선택지](reports/2026-11-07-read-max-optimization.md).

## 2026-11-03 — 키 없는 전국주차장 파일 수집·운영 화면 수용 완료

사용자의 “파일이라 key 불필요” 지적에 따라 공식 다운로드 화면의 공개 파일 경로를 확인하고 SDK18864a3·Forest f60b023에 반영했다. SDK에서 키가 설정돼 있어도 다운로드에는 보내지 않으며 전체 건수·페이지·다운로드 상한·전후 메타데이터를 검산한다. 원문·복합 식별·충돌 공통값 투영·0041 원자 게시를 유지한다. SDK WSL/Docker32개씩·ruff·mypy, 소비자 PG18 WSL/Docker14개씩·lock 검사를 통과했다.

R2 빌드997556e2ab/첫Invocatione33427a3eef24108a388cf26e38c525c와 배포7805f2ba09/첫Invocation2f2d4c04aa894e22911b1e83622dd268은 실제0/Main0/cgroup부재·소유 자식 종료다. API·수집기만 이미지e7cdd88e로 교체하고 다섯 역할 healthy·원20개 일정 복원·Manager healthy를 확인했다. 웹/다른 서비스/키/환경/DB 스키마 변경은 없다. 기존 수집은 자연 종료를 기다렸으며 취소하지 않았다.

공식 수집61213dad/앱5730 SUCCESS로 원문18994행을 보존하고18992시설을 저장했다. 독립 건수·원문2페이지·충돌2개·0면18곳·좌표 미제공751곳과 목록/상세/검색/커서/지도 집계/인증export를 검산했다. Firefox157 PC1440·모바일375의 DTO-DOM·선택 마커·타일·넘침0·오류0·로그아웃303·자식 종료와 실제 PNG를 확인했다. PC의 숨겨진 모바일 필터 버튼을 기다린 최초 관측/로컬 continuation1은 보존했고 PC 관측만 수정했다. 지도 로딩 중 첫 PNG도 보존한 뒤 상세·network idle 후 별도 지도 캡처를 확인했다. 앱 재배포·재수집은 없었다.

원 OpenAPI403·키 대기 오판과 첫 keyless 빌드 BASE 참조 오류도 보존한다. 키 활용신청·등록은 이 파일 수집에 필요 없다. 새 증거 원장 parking-keyless-final-evidence.json SHAe12db4ade9cd7352753604bd8819c9ce3a6eab95a28d1f3f8e25685c1fcf1676과 [최종 보고서](reports/2026-11-03-parking-owner-read-performance.md)에 정산했다. 백업·복원은 SKIPPED_BY_USER이고 prune·자동 복원·새 리뷰·PR 머지는 없다. CI 전체 backend는 최종 관측에서 진행 중으로 남기며 집중 검증·운영 수용과 혼동하지 않는다.

## 2026-11-03 — Map·원 라이브러리 비공개 키 대조

사용자 지시에 따라 Map과 원 라이브러리의 로컬 비공개 설정을 확인했다. Map의 legacy 변수 KRTOUR_MAP_DEBUG_UI_DATAGOKR_SERVICE_KEY·KRTOUR_MAP_DATA_GO_KR_SERVICE_KEY·KRTOUR_MAP_ADMIN_DATAGOKR_SERVICE_KEY와 python-datagokr-api의 DATA_GO_KR_SERVICE_KEY는 모두 현재 Forest 유효 키와 같았다. 기존 확인에서 빠졌던 Map 변수명까지 포함해 대조했으며 다른 후보 키는 없었다. 같은 키를 실제 수집기의 SDK와 로컬 원 라이브러리에서 각각 한 번 조회했고 모두403이었다. 키 값·URL·오류 본문은 출력하지 않았고 비공개 후보 파일은 Git 밖600 권한이다. 유효한 다른 키가 없으므로 환경 변경·재배포·공식 수집 재제출은 하지 않았다. 앞서 확인한 공급자 키 미등록 오류와 활용신청·등록 확인 필요 상태를 유지한다.

## 2026-11-03 — 성능·주차장 이미지 반영 정산과 외부 등록 제약

Weather 읽기 성능539d6c87/4c349d4c와 Forest API·수집기dc7a9ff/6c2f187b·관리 화면604b10d/9b8b7ad0를 실제 반영했다. Forest 원20개 일정 복원·PG18/0041·다섯 역할 healthy·Manager 정산을 확인했다. 기존 KRIC 수집은 자연 종료했고 취소하지 않았다. 관리 화면만 바꾼 최종 부모f0df6bcfea/최초Invocation1ad0fab7e94242d5a2f2de5de1e27f26은 실제0/Main0/cgroup부재·자식 종료다.

공식 주차장 수집c25937b9/앱5580은 공급자403/SERVICE_KEY_IS_NOT_REGISTERED_ERROR로 실패했다. 과거와 같은 키·형태·Settings 전달을 확인했으며 사용자에게 전국주차장정보표준데이터의 활용신청·등록 확인 또는 Git 밖 비공개 키 파일 PATH를 요청했다. 등록 확인 전 재시도하지 않는다. 완료본이 없어 공개 목록200 빈 자료·인증export503·전체 데이터 수용NOT_READY를 유지한다. 보존18994행→18992시설/충돌2개의 오프라인 검산은 운영 적재 성공이 아니다.

실제 화면에서 발견한 최초 실패 안내와 PC 검색 폼 간격을 수정했다. WSL/Docker 각각8개 통과 후 Firefox157 PC1440·모바일375에서 안내·넘침0·오류0·로그아웃303·자식 종료를 확인했다. PC 검색 영역63.25px다. 첫 화면 관측은 안내를 목록 내부에서 찾은 잘못된 locator로 실패했고 원문을 보존했다. feedback 영역만 보정한 별도 관측으로 확인했으며 추가 앱 배포는 없었다. [증거와 남은 범위](reports/2026-11-03-parking-owner-read-performance.md)를 따른다.

## 2026-11-03 — 양 앱 읽기 성능 반영·일반 주차장 원천 검산

Weather API539d6c87/schema0036과 Forest7a406e5/이미지22b4139의 읽기 성능 수정을 실제 반영했다. Forest는 참조 인덱스·중복 압축 공유·reference 단일 읽기·분석 cache 일괄 조회다. 합성 측정과 실제 응답을 구분한 [기록](reports/2026-11-03-parking-owner-read-performance.md)을 따른다. 주차장 첫 공식 수집은 원천 번호 충돌로 실패해 미완 집합을 게시하지 않았다. SDK 기관 alias 두 개와 복합 식별·충돌 공통값 투영을 수정하고 실제18994원문→18992시설/충돌2개·원문 보존 및 PG18 WSL/Docker13개씩을 검증했다. 수정 이미지6c2f187b는 빌드 완료다. 인간이 선택한 기존 수집의 자연 종료 뒤 API·수집기만 교체하고 초도 수집·화면을 정산한다. 새 이미지·UI 수용이 모두 끝났다고 기록하지 않는다.

## 2026-11-03 — 일반 주차장 기능 이식과 반복 읽기 개선

Map의 자료를 가져오는 방식 대신 기존 SDK로 직접 수집·저장·조회하는 기능을 Forest에 이식했다. 기관 코드 충돌 방지·0041 기준정보·완료 세대 원자 게시·공개/인증 API·일반 주차장 화면을 추가했다. 공항 실시간 잔여면은 보존한다. 주차 이력의 범위별 참조 인덱스·동시 압축 공유, reference 단일 순회, 분석 cache 일괄 조회를 구현했다. PG18 WSL/Docker·프런트 집중 회귀와 측정은 [작업 기록](reports/2026-11-03-parking-owner-read-performance.md)에 기록했다. 운영 수치로 환산하지 않으며 새 이미지·초도 수집·실제 화면은 후속이다.

## 2026-11-02 18:38 KST — VWorld 서버 반영·후속 완료

## 2026-11-02 전체 PR 새 이미지 반영 완료

제품 소스 `f22364dc08c94c4be88ade88cf635728d94c8272`의 새 이미지를 운영에 반영했다. 웹부터 교체한 뒤 수집 자연 종료·migration·API/수집 서버 교체·원 일정 복원·Manager metadata 정산을 마쳤다. Firefox PC/모바일 실제 결과와 범위는 [통합 배포 기록](reports/2026-11-02-all-pr-images-release.md)에 정리했다. 백업·복원과 추가 독립 리뷰는 사용자 지시로 생략했다.


- 서버 4역할의 실제 Settings 입력 일치와 healthy, Forest 원 일정 19개 복원, 기존 웹·다른 환경·서비스 보존을 확인했다. 후속73b533ba37/최초Invocationc8ea81c16ac0434da047a6438ef5c166은 실제0/종료/Main0/cgroup 부재다. 양 앱 Manager adopt/verify/show healthy와 전용 one-shot metadata를 확인했고 migration·DB·SDK 변경은 없다.
- Forest API61804a5c/CS676d3580은 같은0d861d09에서 키 한 값만 교체했다. Weather API19ba900f/3f1236bf와 새로 관측된 CS4a48f58a/739b1b77의 기존 새 키를 유지했으며 재생성하지 않았다. 원 웹·첫 서버 실패와 변경된 Weather 일정 카탈로그를 보존했다.
- 앞서 수용한 두 웹·PC/모바일 4개 타일 검사·철도2357저장/967기관자료없음·유가30119개 집계 결과를 합쳐 정산했다. 백업·복원은 사용자 지시로 생략했으며 추가 외부 수집·정리·원본 삭제는 없다. [최종 결과·증거·남은 범위](reports/2026-11-02-rail-opinet-vworld-followup.md).

## 2026-11-02 — 철도 초도 조회 정산·VWorld UI 반영

- 전국 활성1108역의3운행일3324개 최초 조회를 모두 정산했다. 저장2357개/제공기관03 자료 없음967개, 미시도·대기·현재 오류0이다. 마지막 공식9da0d5d2/앱5220 SUCCESS와 기존 대표역 PC/모바일 수용을 결합했다. 자료 없음은 실제 운행 중단으로 해석하지 않는다.
- 실제 UI 소스Forest191·Weather b896와 의존성을 유지해 키 입력만 바꾸는 두 이미지를 BuildKit 비공개 입력으로 빌드·반영했다. Firefox157 PC1440/모바일375 네 화면에서 새 키 이미지 타일·지도 픽셀·오류 배너 없음과 세션/자식 종료를 확인했다. Git 변경·최근 커밋의 입력값 노출은 없었다.
- 웹 부모는 후속Manager adopt weather의 잘못된one-shot 작업명 때문에실제1로 종료했다. 웹 반영 성공과 원 부모 실패를 구분해 보존했고 중복 교체하지 않았다. 별도 서버 반영에서 전용 작업명으로 보정하며 기존 Weather 수집의 자연 종료를 기다린다. 서버 키 소비·최종metadata·일정 복원·부모 종료는 아직 완료가 아니다. [증거와 현재 상태](reports/2026-11-02-rail-opinet-vworld-followup.md).
- 서버 첫 반영은Weather 새 키의 실제Settings2개·healthy·원 일정 복원 후 Forest 일정 보호ContractError로 실제1/종료했다. 새로 관측된 Weather 일정 카탈로그와 실제 수집기739b1b77을 보존한 고유 후속73b533ba37이 Forest19개 일정만 일시 중지하고 기존 수집의 자연 종료를 기다린다. 이미 반영된 두 웹과 Weather 서버는 재교체하지 않는다. 외부 일정 보호를 약화하지 않았으며 원 실패·UNKNOWN도 보존했다.

## 2026-11-02 — 동시성 시험 자료 수정 후 CI 성공

- b328a73의 CI41394935767에서 backend·frontend·forest-admin이 모두SUCCESS다. CI live-e2e는SKIPPED이며 기존 실제 Firefox157 PC/모바일 수용과 구분한다. f01의 원 실패는 보존했고 운영 소스/이미지f01/0d861d09를 재빌드·교체하지 않았다.
- 남은 철도 초도 수집13f527fd/앱5215가 정상 진행 중이다. VWorld 입력은 철도 정산 뒤 반영할 비공개 후속으로 유지한다.

## 2026-11-02 — 이번 수집분 유가 통계 운영 수용·동시성 시험 자료 정렬

- API/수집기f01af803·이미지0d861d09를 배포하고 원 일정19복원·Manager current healthy·실제 부모0/최초 Invocation 종료/Main0/cgroup 부재를 확인했다. 다른 서비스·환경·관리 UI/gateway CID·스키마0039는 보존했다.
- 구 통계30229건 중 이전110개 가격을 제외한30119건으로 같은 성공 세대를 정정했다. 원본 최신 가격 서명과 과거 지역2388행·일별8391행 지문이 같고 외부 재수집·cleanup0이다. 독립 산술 불일치0, Firefox PC/모바일의 전5유종/시도80·시군구1114행 API-DOM 대조·세션/자식 종료를 통과했다. 타일 오류는 별도 VWorld 후속이다.
- CI41386404264의 frontend/admin은 성공, backend는1572통과·2제외·1실패였다. 기존 동시성 시험에서 미래 세대 가격 시각이 이전 값인 문제를 Docker 재현하고 collected_at 자료만 정렬한 뒤 WSL/Docker PostgreSQL18 각2건 통과했다. 제품 코드나 운영 이미지를 다시 바꾸지 않았다.
- 철도81b79292/앱5209 SUCCESS와 휴일749역 저장을 확인했다. 초도 미시도638운행일과 VWorld 양 앱 적용은 남겨 둔다. [실제 증거](reports/2026-11-02-rail-opinet-vworld-followup.md).

## 2026-11-02 13:20 KST — 집계 이미지 빌드 완료·기존 수집 정상 종료 대기

- 이번 성공 수집분만 반영하는f01af803의 ARM64 이미지0d861d09를 실제0으로 빌드하고 최초 Invocation 종료·Main0·cgroup 부재를 확인했다. 첫 실패의 Docker 레이어 한도 원문은 보존하고 별도 단일 레이어 빌드로 해결했다.
- 단일 배포fabb1f0d62가 정상G/R에서 원 일정19를 일시 중지하고 기존 작업을 자연 drain 중이다. 아직 운영 적용/통계 정정 완료가 아니며 작업을 중복하거나 중단하지 않는다.
- 직전 철도39dccec5는SUCCESS로 종료했고 휴일 저장이651역으로 늘었다. 전체 초도 미시도937개 운행일과 제공기관 자료 없음은 남은 항목으로 유지한다. 비공개 VWorld 입력은 이 작업 뒤 적용한다.

## 2026-11-02 — 다른 지역 저장 관측·오피넷 이번 수집분 집계 수정

- 다른 지역의 평일 저장은1108역 중1077역,31역은 제공기관 자료 없음이었다. 토요일/휴일 초도 조회는 기존 정기 run39dccec5/앱5199가 이어받고 있어 전체 완료로 표시하지 않는다. 대구94역·광주20역은 세 운행일 저장됐다.
- 서울역·수원·반월당·녹동·판암·개화6역의 실제 PC1440/모바일375,24개 운행일 API-DOM 행/시각/첫차·막차가 통과했고 세션/자식 종료를 확인했다.
- Opinet09:16 KST의 실제 성공5169/공식9a9734ad에서 보유 최신가격30229건·지역1194행·일별 통계·공개 포인터·지도 API-DOM은 기존 정의로 일치했다. 추가 감사에서110건이 이전 관측값임을 확인했고 인간은 이번 성공 수집분만 집계를 선택했다.
- 새 기준은 collected_at=성공 세대만 포함한다. 같은 세대의 구 모집단은 원자 정정하고 정상 재시도는 쓰지 않는다. 원본·지난 세대는 유지하며 migration·외부 재수집·cleanup을 추가하지 않는다. WSL/Docker PostgreSQL18 관련9개씩과 현재 세대 정정 실패/보존/재시도2개씩을 통과했다. 운영은 아직984/f807이며 새 소스는 배포 전이다.
- 다음 한 작업은 새 백엔드 이미지를 빌드하고 기존 worker의 정상 종료 뒤 API·수집기에 반영해 현재 성공 세대를 정정·검산하는 것이다. 원 일정19·환경·다른 서비스는 보존하고 새 리뷰/백업·복원 게이트를 만들지 않는다.
- VWorld 입력은 비공개로 보관했으며 값은 Git·문서·로그에 쓰지 않았다. 시간표/Opinet 작업을 마친 뒤 Weather·Forest에 적용하고 실제 타일을 확인한다. 현재 지도 타일 오류와 통계 수치 대조 통과는 구분한다. 자동후속이15분 간격으로 이 채팅에서 이어받는다.

## 2026-11-02 — 부산114역 실제 저장·PC/모바일 수용

- API·수집기98470cb/SDK8d52a10/이미지f8078d9·PG18/0039·원 일정19·Manager current healthy를 확인했다. 관리 UI191ecf4·gateway·환경·다른 서비스는 유지했다. 빌드·배포·요청 부모는 각각 실제0·Main0·cgroup 부재와 최초 Invocation 종료를 확인했다.
- 부산1호선40역·2호선43역·3호선17역·4호선14역, 합계114역 모두 평일·토요일·휴일342개 저장표가 있다. 수정 전 실패34역/102개 기준을 새 파서로 저장했고 현재 부산 오류·대기는0이다. 원 오류40건과 취소된 run5153의 실패 이력은 보존한다.
- 다대포해수욕장은 KRIC195/원천95를 구분해 평일169·토160·휴154행, 고촌은 평일290·토276·휴258행을 실제 저장했다. 두 역의 Firefox157 PC1440/모바일375에서 전체 행·시각·첫차/막차·원천·SVG·가로 넘침 없음·로그아웃303·브라우저 자식 종료를 확인했다. 고촌의 익일00:42 막차도 API-DOM 일치한다.
- SDK261개·mypy·WSL9개·Docker PG18 9개·lock 검사가 통과했다. SDK CI 두 실행은 성공했고 Forest984의 frontend/admin은 성공, backend 전체 CI는 최종 관측 시 진행 중이다. Draft PR171/SDK13은 머지하지 않았다.
- 단일 공식 수집8c515b1c/CollectionRun5159는 다른 기관 카탈로그를 계속 수집한다. 전국 전체1108역의 모든 운행일 완료와 배포 후 새 Opinet 성공 세대의 발행은 아직 확인하지 않았다. 다음 한 작업은 기존 수집의 이어받기 관측이며 재배포·백업/복원·새 검토 게이트를 만들지 않는다. 백업·복원은 SKIPPED_BY_USER다.
- [실제 반영·증거·남은 범위](reports/2026-11-01-rail-daily-fuel-deployment.md). 정본 원장은 C:/Users/digit/.codex/tmp/forest-rail-daily-fuel-regions-20261101/nov2-final-evidence.json, SHA256 e458caf7b1ddc3626e710ed5be368fd37377cea4228c908f4c1f27531760c5e9다.

## 2026-11-02 — 부산 연장역 공식 코드 구분

- KRIC195~199와 부산교통공사 웹95~99의 다섯 역명을 양쪽 공식 자료로 확인했다. SDK8d52a10의 명시적인 KRIC 조회를 소비하며 저장 키·행선지 코드는 KRIC로 보존하고 원천 웹 코드를 수집 원문에 따로 기록한다.
- 같은 페이지 범례에만 있는 행선지와 막차 안내 script 제외도 유지한다. 기존 시간표와 실패 이력은 보존한다.
- SDK261개·mypy·파서100%, 소비자 WSL9개·Docker PostgreSQL18 9개·lock 검사가 통과했다. 실제 다대포해수욕장 공개 원천은 웹95/참조195로 평일169·토요일160·휴일154행이며 제공된 한 방향만 읽었다. 운영 저장·화면 결과는 배포 뒤 별도 기록한다.
- 사용자는 기존 수집a8f5eb04 한 건의 정식 취소를 허용했다. SAFE_TERMINATE 요청은 한 번 접수됐고, 다른 작업에는 종료 권한을 확대하지 않는다. 백업·복원은 생략한다.

## 2026-11-02 — 남은 공식 시간표 범례 오류 보완

- 기존 지도·전용 조회 UI·일일 저장·영구 지역 유가 요약은 유지한다. 전체 CI69bcead 두 실행이 성공했다.
- 후속 실제 관측은 부산80역/세 운행일 저장, 나머지34역의102개 운행 기준 오류를 보였다. 일부 방향의 행선지가 빈 접근성 글자로 오고 같은 페이지 범례에만 있다.
- SDK의 정확한 course-mark 범례 연결을 pin2b140fb로 소비하며, parser_revision으로 기존 실패만 한 번 복구한다. 운영 DB 초기화·새 migration·환경/일정 변경은 필요 없다. 진행 중 수집a8f5eb04는 중단하거나 중복하지 않는다.
- 유가 요약은2세대2388행 보존과 공개 포인터를 확인했다. 수집 세대 시각과 배포 이후 수집 성공 여부는 구분한다.

## 2026-11-01 — 최종 철도 저장·UI 운영 확인

- API/수집기 c378338·SDKb05e454·관리 UI191ecf4·PG18/schema0039·원 일정19·Manager current 정상.
- 부산 공식 시간표와 막차 script 처리·파서 버전별 복구를 실제 저장으로 확인했다. 신평 평일 368행·토요일 342행·휴일 327행, 실제1440/375 화면 대조·캡처·자식 종료를 통과했다.
- 전체 역 초도 채움과 다음 성공 Opinet 세대의 실제 발행 관측은 진행 항목이다. 백업·복원은 사용자 지시로 생략했다.
- [실제 증거·현재 이미지·미완 범위](reports/2026-11-01-rail-daily-fuel-deployment.md).

## 2026-11-01 — 수정된 파서의 같은 시간대 복구

이전 파서 오류로 실패한 배치는 새 파서의 복구를 정시 재시도 제한과 구분한다. 같은 파서·정상 배치의 중복, 인증/할당량 오류 보호, advisory lease와 HTTP 예산은 유지한다. 구 버전 오류만 허용하는 조건과 기존 보호 조건의 WSL8개·Docker PG18 8개 회귀를 통과했다.

## 2026-11-01 — 공식 막차 안내 파서 수정

- 신평·하단·당리의 원 실패와 동매의 정상 저장은 구분해 보존한다. SDK에서 막차 안내용 script/style의 본문을 시간표 글자에서 제외하며 실행하지 않는다.
- migration0039의 nullable provider_revision은 기존 실패를 초기화하지 않고 수정 전 파서 오류만 새 파서로 한 번 다시 조회하게 한다. 같은 파서 실패의 24시간 보호·원천 인증/할당량 오류 24시간 보호·정상 저장본 24시간 재사용을 유지한다.
- WSL SDK248개·mypy, 소비자 회귀8개를 통과했다. 운영 UI·공식 저장 재확인은 새 백엔드 적용 뒤 정산한다. 관리 UI 코드는 같아서 이미지 재빌드는 하지 않는다.

## 2026-11-01 — 부산 공식 시간표 저장 보완

- KRIC가 자료 없음(03)을 반환한 부산 역은 SDK의 부산교통공사 공식 원천으로 조회한다. 인증키와 HTML 파서는 backend에 재구현하지 않는다.
- 한 역의 양방향을 모두 받은 뒤 평일·토요일·공휴일을 원자 저장한다. 각 HTTP를 기존 500회/5초/3시간 예산에 포함하고 24시간 재사용한다. 실패는 이전 정상 시간표를 보존한다.
- migration0038의 원천 구분 기본값은 kric다. 기존 자료 없음 이력을 삭제하지 않으며 새로운 원천의 첫 조회만 허용한다. 저장된 분 단위 출발시각과 24시 이후 서비스 시각을 API·화면에서 유지한다.
- SDK WSL 247개·mypy, 소비자 WSL 관련 49개와 Docker PostgreSQL18 관련 7개·UI 6개가 통과했다. 채워진 schema37→38과 기존 no_data 보존·Alembic check도 확인했다.
- 운영 이미지와 실제 부산 DB 저장·화면은 다음 배포에서 확인한다. 현재 수집 worker는 중단하지 않는다.

## 2026-11-01 — 철도 지도·일일 시간표·영구 지역 유가 요약 운영 반영

철도 묶음 해제 줌·노선 문자/색 마커·기본 역 표시·SVG 새로고침·간결한 시설 표시를 수정하고
별도 시간표 조회 화면을 추가했다. KRIC 역별 24시간 호출 원장과 이어받기, 조회 경로의 일반철도
일일 갱신, 수집 성공 세대의 지역 유가 요약·영구 이력을 구현했다.

API/수집기0593577/이미지4b7f, 관리 UI4f407cd/이미지4a939, 같은 DB0037을 반영하고
원 일정18개 복구·새 일일 일정·Manager current healthy를 확인했다. 실제 Firefox 다섯 너비에서
노선 문자/색상·기본 역·저장표364행·현재일 서울부산87편/첫차막차·지역5유종 카드·넘침 없음을 확인했다.
선택 버튼 대비 문제는 관리 UI CSS 한 줄로 보완했다. 지역 요약1194행과 일반철도 일일 작업 SUCCESS/저장을 확인했다.
도시철도 초기사전 채움은 실행 중이며 제공자의 자료 없음 응답을 정상 저장 성공으로 바꾸지 않는다.

CI 백엔드1561건/2skip·프론트엔드/관리 UI 성공, Docker UI371건·PG18 관련118건/3skip·최종 범위45건,
SDK210건/2skip·92%를 확인했다. 백업·복원은 사용자 지시로 생략했다.
원 시험 실패와 SDK 이전 커밋 잔존으로 발생한 실제 시작 실패·후속 복구 실패도 보존했다.
[실제 반영·캡처·한계](reports/2026-11-01-rail-daily-fuel-deployment.md),
[계약](design/2026-11-01-rail-daily-fuel-summary.md), [유가 확장 검토](reports/2026-11-01-fuel-analysis-feasibility.md).

다음 한 작업: 실행 중인 도시철도 보충 수집의 실제 커버리지를 정산한다.
## 2026-11-01 — 지역 유가 카드 5유종 동시 표시

지역마다 카드 하나에 모든 유종을 표시하고 ‘평균’ 문구를 제거했다. 관리 UI만 운영 반영하고
실제 PC/모바일 시도·시군구의 가격 DTO/DOM과 고배율 전환을 확인했다. API·수집기·다른 서비스는 유지했다.
원 실패와 이미지 재사용을 구분해 보존했다. [검증·실제 이미지·캡처](reports/2026-11-01-fuel-region-products.md).

## 2026-10-31 — 운영 반영 뒤 실제 역 상세·유가 지도 확인

API·관리 UI·gateway를 교체하고 두 수집기·기존 일정·환경 설정·DB를 유지했다.
실제 PC/모바일에서 공식 역 1,108개·저장 시간표364행·전체 시간표/첫차·막차 버튼과 시설 안내를 대조했다.
유가 지역 평균·주유소 수의 실제 응답/화면 일치와 시군구·고배율 전환을 확인했다.
Weather 상세·지도까지 최종 화면6건을 통과했다. 잘못된 이전 pause 검사·metadata 역할명·가려진 지도 라벨 클릭 실패는 보존했다.
백업·복원은 사용자 지시로 생략했고 미제공 자료를 채우거나 수동 수집하지 않았다.
[실제 반영·검증 원장](reports/2026-10-31-ui-live-deployment.md).

## 2026-10-31 — 배포 전 실제 중계 경로 누락 보완

새 지역 평균·공식 코드 역 API의 컴포넌트/mock 시험과 별개로 BFF 허용 경로가 빠져 있음을
실제 URL 조합 시험3개에서 재현했다. 읽기 경로만 중계와 공개 gateway에 추가하고 쓰기 경로 거절은 유지한다.
진행 중인67bfb 이미지 빌드는 보존하며, 새 소스의 수정 이미지가 준비되기 전에는 운영 교체하지 않는다.

## 2026-10-31 — 역 편의정보와 시간표 펼침 화면

노선도는 생략하고 출구정보 대신 확인된 시설별 상세·주소·전화 안내를 표시했다.
기존 SDK의 저장 파일 시설 파서를 공식 코드 목록에 연결했으며 미기재를 시설 없음으로 확정하지 않는다.
Firefox375/750에서 전체 시간표/첫차·막차 버튼을 실제 클릭한 상태로 비교용 예시 화면을 캡처했다.
[변경 범위와 캡처](design/2026-10-31-metro-code-detail.md#추가-반영--편의정보와-시간표-펼침-캡처). 운영 변경은 없다.

## 2026-10-31 — 공식 코드 정본 역명·도시철도 상세

KRIC 코드 파일과 역사 응답에 역명이 함께 있음을 확인했다. 코드 행 ID로 저장 시간표를 읽는 API와
첨부 화면의 행선지별 예정·전체 시간표·첫차/막차 상세를 추가해 위치파일 매핑이 없어도 조회한다.
실시간 도착·노선 순서·출구별 미저장 자료는 만들어 내지 않는다. 기존 위치 매핑은 좌표 보조 자료로 보존한다.
WSL/Docker backend40 PASS/기존 PG잠금1 SKIP, UI4 PASS와 타입·lint·Next 빌드·Firefox375/750 예시 캡처를 확인했다.
[데이터소스·계약·미완 경계](design/2026-10-31-metro-code-detail.md). 운영 반영은 없다.
## 2026-11-12 — 지도 로딩 문구의 작업면 내부 배치

- M9(9aebd199)와 같은 tree의 실제 NoJS 관측에서 기존 p.loading은 y887·높이110.5px였고, 높이를 모두 쓰는 지도 div 뒤에서 부모 overflow clip과의 교집합이0이었다. Playwright isVisible은 true였다. 근거는 비공개 validation/forest-M9aeb-map-loader-nojs-r2-20261112/final-receipt.json(SHA256 6a10df33c1a92dc6c0cba701b584716a5fe86cf2b1a638254935f67aed835609)이다. 별도 CommonMapReadout의 실제 대체 안내는 측정하지 않아 전체 피드백 부재로 확대하지 않는다.
- sealed vworld-map-web1.0.3의 loadingSkeleton 주석은 overlay라고 설명하지만 실제 구현은 높이100%인 지도 div 뒤에 전달받은 ReactNode를 sibling으로 반환한다. 자동 배치 계약이 모호한 상태에서 앱이 제공한 일반 문단의 배치를 앱 통합 책임으로 교정하며 upstream 버그로 단정하지 않는다.
- 기존 공통 MapStage 안의 map-primary를 기준으로 전용 status 문구를 절대 배치하고 기존 공통 색상·간격 토큰을 사용한다. 전역 .loading·공통 패키지·SSR 작업면·메뉴·키·env·인증·backend·Map 앱은 변경하지 않는다. 지도 초기화 시간이 개선됐다는 주장은 하지 않는다.
- 기존 PC1280·모바일375 NoJS 회귀에 실제 문구의 Range text rect와 viewport·overflow 조상 padding-box 교집합을 기록하고 99% 이상 노출 및 role=status를 검사한다. SDK mock이나 가짜 초기 상태를 추가하지 않는다.
- 실행 전59a에서 색상 별칭의 의미가 혼동될 수 있어 로딩 문구를 명시적인 --color-muted-foreground로 정리했다. app/tokens.css의 :root 재정의도 있으므로59a의 실제 전경·배경 동색을 재현한 것은 아니다. NoJS 첨부에 computed color/backgroundColor를 함께 기록하고 두 값이 다름을 검사한다. 이는 동일색 회귀 검사이며 실제 4.5:1 대비 증명이 아니다. 실제 PNG·전후 실행 검증은 대기다.
- 검증 상태: 구현·diff 검토와 git diff --check를 완료했다. 로컬 설치·빌드·테스트는 실행하지 않았으며 N150 기존 warm NoJS baseline의 전후 검사와 새 정확 소스 QA는 부모/Mendel 후속 실행 대기다. 새 소스의 성공·독립 리뷰·CI·배포 수용을 이전 결과로 소급하지 않는다.

## 2026-11-12 — 늦은 역 목록 응답의 상세 초점 탈취 교정 중

- PR185의 첫 후보 bf937d1은 단위453·관리자/공개 프런트 CI·정책 검사·원 두 소스 리뷰를 통과했다. 초기 작업면 회귀는 기존 코드2건 실패, 새 native/Alpine 각2건 통과이며 PC 높이832px·모바일783px를 확인했다.
- 첫 브라우저 결과는 native43 PASS, Alpine42 PASS/1 FAIL이다. Alpine375px의 주소 지도 이동 후 상세 초점 단언이 실패했다. 첫 실패 원문과 원래5000ms 단언을 보존한다.
- 관측 하네스의 최초 실행은 대상 선택식 오류로0건 수집이었다. 선택식만 교정한 원래375px 단독 검사1회는 통과했으나, 기록에서 상세 초점967ms 뒤 출발역 입력칸이1161ms에 초점을 가져가는 현상을 확인했다. 단독 통과로 앞선 실패를 소거하거나 최초 운영 지도 높이0의 원인을 확정하지 않는다.
- 초기 검색어 채움은 자동 초점 요청과 구분한다. initialDepartureName만 revision0으로 두고 명시적인 initialStationIntent와 사용자의 재지정 요청은 기존 양수 revision을 유지한다. 실제 공통 Combobox를 사용하는 지연 catalog·재마운트 회귀2건은 기존 코드에서 실패했고, 수정 후에는 이2건과 명시적 출발/도착·동일 역 재지정3건이 모두 통과했다.
- 새 정확 소스의 전체 검사·native/Alpine·원 두 재검토·CI·머지·새 ARM 이미지·정상 실제 수용은 미완이다. 기존 M885의8 PASS/1 FAIL과 별도 운영 진단 실패를 보존하며 Common/Geo 최종 출판은 후속 수용 뒤 진행한다.
- 공통 패키지·lock·vendor·공개 웹·backend·인증·키·DB 및 Map 앱은 변경하지 않는다. 이번 수정은 앱의 초기 렌더링과 초점 의도 교정이며 라이브러리 버그로 판정하지 않는다.

## 2026-11-12 — 역 지도 작업면의 초기 HTML 누락 회귀 대응

PR184의 Geo형 메뉴는 실제 M88566f7d/image5ffe49로 배포해 PC 세로 레일·모바일 드로어와 실제 폰트·지도·로그아웃을 검증했다. 첫 실제 정상 세션은8 PASS/1 FAIL이다. 역 연락처 검사가 region 가시성에서 실패했고, 별도 정상 단독 진단1회에서도 API200/65건과976×0px 영역을 확인했다. 두 정상 세션의 로그인·로그아웃은 각각1회이며 실패와 cleanup0 원문을 보존한다.

역 안내는 ForestMap을 ssr:false 동적 import로 감싸고 기본 교통 지도는 같은 컴포넌트를 일반 import한다. 지도 작업면이 JavaScript 실행 전부터 유지되도록 후자와 일치시키는 최소 수정 후보를 만들고, PC1280·모바일375에서 JavaScript를 끈 실제 HTTP 페이지의 작업면 높이·지도/목록 탭 회귀를 추가한다. 현재 검증 전이며 성공으로 기록하지 않는다. x64 동적 child의 정상 표시와 운영 정적 JS13·CSS1 일치는 별도 관측이고 운영 실패의 라이브러리 원인을 확정한 것이 아니다.

패키지·lock·공통 산출물·업무·인증·키·DB와 Map 앱은 그대로이며, 새 source의 검증·원 두 적대 리뷰·CI·머지·ARM 이미지·공식 관리자 적용·정상 실제 수용이 남는다.

## 2026-11-12 — Forest 메뉴를 Geo 드로어·세로 레일로 정렬

- 요청: 모바일 메뉴를 Geo와 같은 왼쪽 드로어로, PC 메뉴를 세로 레일로 유지한다.
- 구현: 공통 AppMenu 19개 경로와 기존 Zustand 접힘 선택을 유지하고 기존 공통 Radix Dialog로 모바일 모달을 구성했다. 자체 focus trap·Escape·body 스크롤 잠금 구현을 추가하지 않았다.
- 검증: 현재 후보의 실행 검증·원 두 리뷰·CI·머지·새 이미지 적용은 미실행이다. 이전47a 운영 수용과 새 후보를 분리해 기록한다.
- 원 A/B의 첫 소스 지적은 같은 잔존 모바일 row CSS다. 원문과 첫 후보를 보존하고 해당 규칙 제거·992/993px 및 짧은 화면 회귀로 수정한다. 새 소스의 검증은 별도로 수행한다.
- 경계: 공개 웹·backend·인증·DB·Geo/Map 운영·키·패키지와 vendor bytes는 변경하지 않는다.

## 2026-11-12 — 일반 모바일 화면의 메뉴 높이 확장 교정

ee45는 단위451·타입·린트·Doctor0·의존성 검사와 native 브라우저39개에 통과했다. 별도 스크린샷 점검에서는 768px 시간표 화면의 메뉴 영역이 불필요하게 길어지는 문제가 남았다. 실제 격리 브라우저에서 화면 높이900→1100px일 때 메뉴282.75→382.75px, 로그아웃의 세로 위치 변화도 확인했다. CSS의 모바일 바깥 행을 auto minmax(0,1fr)로 지정한 한 override에서는 메뉴171px가 두 높이에서 같고 로고·로그아웃 중심도 정렬됐다. 이 수치는 기존 빌드에서 CSS 가설을 검증한 결과이며 새 소스의 전체 수용으로 전용하지 않는다.

모바일 전체 화면에 해당 행 구성을 적용하고 중복된 지도·공항 전용 선언을 정리했다. 지도 외 화면 검사에는 같은 폭에서 화면 높이를 바꿔도 메뉴 높이가 유지되는 단언을 더했다. 공통 산출물·제품 JavaScript·인증·데이터는 바꾸지 않는다. 원 리뷰와 ee45 실행 결과는 보존하며 새 정확 소스의 검증·독립 검토·CI·배포는 별도로 진행한다.

## 2026-11-12 — 격리 탐색 테스트의 Playwright 반환 계약 교정

db58 소스는 집중40·전체 단위451·린트·Doctor0·의존성 검사에 통과했으나 Page.route가 Promise<Disposable>을 반환하는 현재 Playwright 타입과 undefined 모의 반환값이 달라 타입 검사가 실패했다. native 빌드·브라우저·Alpine은 시작하지 않았고 실패 증거는 보존한다. 테스트 대역이 dispose와 Symbol.asyncDispose를 제공하게 수정했다. 제품 코드와 주소 격리 검사·단언은 그대로이며 이 새 소스의 타입 검사와 브라우저 검증은 별도로 확인한다.

## 2026-11-12 — 모바일 탐색 독립 리뷰 후속 수정

첫 strip 소스 b043은 전체 단위435·타입·린트·Doctor와 기존 native 브라우저28개를 통과했으나, 새 메뉴10개 중5개가 활성 항목 중앙 오차82~82.5px로 실패했다. Alpine은 시작하지 않았고 원 실패와 소유 서버 종료 증거를 보존한다. 원 A는 scrollIntoView의 문서 세로 스크롤 영향, 원 B는 실제 caller baseURL과 환경변수의 불일치에 따른 모의 응답 경계 누락을 각각 P2로 지적했다.

후속 소스는 메뉴 컨테이너의 가로 scrollTo만 사용하고 폰트 완료와 ResizeObserver의 폭 변경을 반영한다. 실제 caller baseURL·경로의 loopback origin을 먼저 검증하고 쿠키·API 모의 응답·절대 탐색을 같은 origin에 결박한다. 네트워크 없는 잘못된 caller/경로 부작용0 단위 검사와 긴 화면의 높이 변경 회귀를 추가했다. 새 소스의 실제 재검증과 각 원 리뷰어의 closure는 아직 미완이며 b043의 성공·실패 수치를 새 소스에 전용하지 않는다.

## 2026-11-12 — Forest 모바일 공통 탐색 패턴 대조·수정

현재 운영 관리자 소스와 실제 테스트의 실패 증거를 고정한 뒤 모바일 UI 일치 작업을 시작했다. 다른 6개 앱의 확정 머지 소스와 실제 UI0.2.0 AppMenu를 대조했으며, 공통 RW-9·UX-G1.2는 상단 가로 strip을 기본으로 하고 Geo의 drawer를 옵션으로 허용한다. Forest에는 기본 strip을 적용한다.

공통 AppMenu·Button으로 19개 기존 경로와 로그아웃 POST를 유지한다. 앱 셸은 1023/1024px에서 전환하며 활성 링크의 수평 스크롤과 reduced-motion, 데스크톱 레일 접힘·복구·접근 가능한 링크 이름을 연결한다. 접힘 상태는 다른 앱과 같은 앱 전용 localStorage 키에 저장하고 Zustand 저장소는 인스턴스별로 생성한다. DOM용 메뉴와 소비자 하단 탭바의 프로필을 혼합하지 않는다.

이 변경은 backend·auth·schema·라이브러리 lock/vendor를 수정하지 않는다. 기존 실제 VWorld 응답 실패와 테스트 하네스의 768px 브레이크포인트 오판은 성공으로 바꾸지 않고 보존한다. 사용자가 Geo 실사용 키의 Forest 사용을 지시했으므로 키 출처 조사와 입력 조치는 별도 운영 증거로 남기며 키·URL 원문을 출판하지 않는다. 이 시점의 새 소스 검증·독립 2인 리뷰·CI·머지·배포는 아직 미완이며 이전 초안의 성공 수치를 이 소스에 전용하지 않는다.

## 2026-11-12 — 관리자 운영 기능 보존의 독립 리뷰 후속 수정

- e2a 소스를 검토한 두 독립 리뷰에서 공식 안내·전화 링크, 클러스터 집계 갱신의 포커스, 일반철도 작업 표시명 누락을 확인하고 해당 동작과 회귀 테스트를 복원했다. 존재하지 않는 지역 유가 경로는 성공 계약이 아닌 차단 계약으로 유지한다.
- 같은 교정 테스트의 수정 전후 대조는 25통과·4실패 → 29통과다. 초기 테스트 환경의 act 대기 오류와 실제 DOM 정체성 실패를 구분해 보존하며 단위 테스트를 실제 브라우저 수용으로 확대하지 않는다.
- 근접 좌표의 서로 다른 클러스터를 유지하는 검사와 격리 브라우저의 주소·공식 안내·전화·실제 VWorld Marker 검사를 추가했다. 모의 세션·응답은 loopback 서버 전용이며 운영 로그인 검증과 분리한다.
- 후속 소스의 정확한 검사·재리뷰·운영 인수는 [PR182](https://github.com/digitie/kor-travel-transport/pull/182)와 최종 수용 기록으로 연결한다. 공통 라이브러리·vendor·lock과 백엔드·DB 스키마는 이번 후속 수정에서 바꾸지 않았다.

## 2026-11-12 — Forest C11·Scope2 새 native/Alpine gate 수용

## 2026-11-12 — 운영 관리자 기능을 C11 공통 UI 위에 보존하는 후보

- 운영 관리자6bd와 C11 머지936의 공통 조상59를 기준으로 주차장 기준정보·철도 독립 시간표·역 지정 의도·도시철도 운행 기준·유가 지역 카드의 UI 기능을 합성했다. backend·DB0042·인증·공통 패키지와 lock/vendor는 변경하지 않았다.
- 기존 C11 지도 작업면·목록 왕복·시간표 앵커·비동기 요청 취소 계약을 유지하며, 새 역 선택은 기존 공통 Radix combobox를 확장했다. 운행 기준·차종은 공통 Select, 주차 검색은 RHF+Zod를 사용한다.
- N150 첫 후보는 타입·guard 통과, unit412통과/7실패/미처리오류1건·lint1건·Doctor17건이었다. 실패 원문은 보존했다. Radix 탭 입력과 jsdom scrollIntoView fixture를 교정한 다음 후보는 타입·lint·집중38개 통과이며 Doctor6건이 남았다. 이후 품질 분리와 최종 전체 검증은 별도 진행한다.
- 이 커밋은 검토를 시작할 불변 소스 후보다. 최종 전체 unit·브라우저·빌드·Doctor·CI와 독립 A/B 검토는 아직 미완이다. 관리자936 이미지는 캐시 준비 전용으로 활성화하지 않는다. Public936 공식 적용은 Aquinas 소유다.

- Fresh native public4/admin18, 별도 Alpine public4/admin18 모두 PASS·skip/flaky0.
  실제 이미지153/263파일 exact, 소유 서버/컨테이너 종료·active0을 확인해 N150 슬롯1을 반환했다.
- 원 admin17/1은 dynamic ForestMap 마운트 전 isVisible=false로 모바일 필터 열기를 생략한 E2E race다.
  기존 분기 앞에 toBeAttached assertion1개를 보강한 뒤 전체18을 두 경로에서 통과했다.
  제품 runtime·기존 assertion·timeout·retry는 그대로이며 첫 실패/trace를 보존했다.
- 기준 ef7 원A/B source/package PASS·신규0, 일반/중앙 CI SUCCESS.
  실제 backend CI1548PASS/2SKIP는 기존 WSL1511/39·Docker1508/42와 구분한다.
- 추가 test/docs 커밋 CI·리뷰 delta·부모 PR181 merge 뒤 기존 공식 배포로 새 이미지를 반영한다.
  필요한 own backend/code/gateway 재시작은 source/locks/same-schema 조건 아래 승인 범위다.
  G/current receipt/pin·secret을 보존하며 DB/RustFS/global daemon lifecycle·새 migration은 제외한다.
- [최종 실행 검증](reports/2026-11-12-forest-c11-validation.md). 현재 운영 변경0.

## 2026-11-12 — Forest C11 인수·설치 동일성 확인

- 부모의 C11 manifests/lock/UI/tokens/Scope2 변경을 인수했다. public153/admin263 파일이 원본 tgz와
  exact이며 installed/external canonical guard를 다시 통과했다. 미사용 fix1 vendor는 참조 부재 확인 후 제거했다.
- 부모 최신 전체 public164/admin356·type/lint·Doctor0/0 및 최종 guard PASS 원문 해시를 기록했다.
  초기 harness 실패도 보존했다. common PR49 최초 릴리스 bytes는 변경하거나 다시 pack하지 않았다.
- 중앙 workflow exact55 pin을 포함한다. 새 Scope2 native/Alpine build·각 경로 browser4/18은 N150 슬롯 대기,
  현재 PR181 CI·독립 리뷰 delta·merge·부모 go 이후 배포는 남는다. backend 전체는 source 불변이라 반복하지 않았다.
- [C11 검증 원장](reports/2026-11-12-forest-c11-validation.md). symlink와 다른 작업자 프로세스·cache·DB/RustFS를 보존했다.

## 2026-11-12 — Forest c9 checker-only 최종 동기화·전체 로컬 검증

- c8 native/Alpine build·unit164/356·각 CSS 경로 browser4/18과 실제 Pretendard 로드를 통과했다.
  backend도 WSL1511PASS/39SKIP·Docker1508PASS/42SKIP·각 exit0을 회수했다. 원 실패는 별도 보존했다.
- 부모/직접 tar 비교로 c9 UI/tokens의 checker만 변경됨을 확인하고 동일 원본·원장·lock·실제 설치를 갱신했다.
  installed/external canonical 양쪽 PASS, 금지 reexport/import()/require 차단10개 PASS다.
- exact2c 외부/설치 checker bytes와 runtime 소스 차이0건을 검증했다. 관리자 source 목록에 lib만 추가했다.
  checker-only로 전체 UI build/browser를 반복하지 않았다. backend205파일 해시/mtime도 유지했다.
- 부모 workflow는 보존·커밋 제외, 다른 repo·사용자 cache·DB/RustFS는 변경하지 않았다.
  독립2리뷰·CI·PRmerge·부모go 후 실제 새 image 배포는 남는다.

## 2026-11-12 — Forest c8 단일 pack·CSSfix4·native 검증

- 부모 원본 UI/tokens/CSS와 관리자 core/web을 실제 설치 파일까지 같은 bytes로 맞췄다.
  devDependency CSSfile+루트 override를 적용했고 양쪽 원장/canonical/source guard가 통과했다.
- WSL unit164/356·lint/type·Doctor0, n150 clean install/build와 native browser4/18이 통과했다.
  모바일/PC Dialog 경계·Tab 순환·Escape 복귀2개를 추가하고 실제 Pretendard 로드를 확인했다.
- backend WSL 전체1511PASS/39SKIP·exit0을 회수했다. Docker backend 전체는 유지한다.
  backend205파일 해시·mtime을 보존했고 종료된 본인 fixture만1.91GB 정리했다.
- Docker Hub TLS 원 실패를 보존하고 동일 cached Node base를 n150에 전달해 frontend Docker를 재시도한다.
  c9는 부모 checker-only 후보를 기다리며 runtime/CSS 동일성 입증 뒤 빠른 설치/guard로 연결한다.
- 부모 workflow와 다른 repo/에이전트/cache, DB/RustFS lifecycle은 수정하지 않았다. 전체 릴리스·운영 배포는 미완이다.

## 2026-11-11 — Forest 상세 중간 관측과 지도 버전 계약 갱신

- 구현53a8082 뒤 Doctor 공개/관리자0/0·unit164/356·Chromium4/16을 확인했다.
- WSL backend 전체92% 실패1건의 노드는 지도 vendor의 이전web1.0.1/core1.0.0 기대값이었다.
  현재web1.0.3/core1.0.1로 두 assertion만 갱신하고 별도 WSL/Docker 각각1PASS·exit0을 확인했다.
- 수정 전 WSL 전체는1510PASS/39skip/1FAIL로 종료했다. 별도 통과와 합쳐 전체 PASS로 표시하지 않았다.
  종료된 본인 fixture만 경로/사용 프로세스 확인 후2.04GB 정리하고 수정본 WSL 전체를 별도 시작했다.
  교정 Docker 전체도 진행 중이며 원 잘못된 환경의 Docker 진단 중단 기록은 보존한다.
- 최신 관측 JSON·로그는 validation/forest-*다. c7 pack·리뷰·CI·병합·배포는 남는다.
  부모 소유 workflow·다른 에이전트 경로·DB/RustFS는 변경하지 않았다.

## 2026-11-11 — Forest Doctor 전체 warning0와 소비자 회귀 개선

공개6/관리자48 경고를 baseline으로 유예하지 않고 상태 소유권·도메인 조회 수명·표현 컴포넌트로 분리했다.
버스 검색 수와 역 초안 dirty의 자식 effect 통지를 제거하고 날짜별 시간표 scope·지도 초기 카메라/겹침 선택을 정리했다.
비컴포넌트 export를 순수 모듈로 옮기고 HTTP 상태 처리·기존 조회 계층·RHF/Zod/Zustand 실사용을 유지했다.

c6의 타입·ESLint·Doctor 전체 warning0, 공개164/관리자356 WSL·격리 Docker 단위와 관리자 Chromium16개를 통과했다.
독립 응답 표시2·버스/공항4 회귀를 추가했다. 분리 중 빈 상세 element가 모바일 검색을 가리는 문제도 실제 브라우저로
재현하고 undefined/null 계약을 복구했다. 공통 탭2회귀도 부모 수정 소비 후 통과했고 앱별 monkeypatch는 없다.

루트 디스크 고갈로 기록이 불완전해진 backend 실행을 성공으로 보고하지 않았다. 전용 임시 DB/캐시로 WSL 및 Docker 전체를
별도 재실행 중이며 최종 결과는 아직 없다. 본인 생성물만 절대 경로를 검증해 이동/정리하고 다른 에이전트·기존 사용자 cache는
건드리지 않았다. 새 canonical c7과 root c6 pack의 차이는 통합 blocker로 기록한다. 부모 reusable workflow는 별도 보존·커밋 제외다.
독립 Forest 리뷰·원격CI·PR/머지·운영 배포는 미실행이며 최종 부모go 순서를 유지한다.
[검증·배포 계획](reports/2026-11-11-common-ui-validation.md), [Doctor 검증](reports/2026-11-11-react-doctor-findings.md).

## 2026-11-11 — 공통 Radix·VirtualTable 통합 소비자 후보

기존 clone/branch와 미커밋 forest 초안을 보존해 공개·공유 parking-ui·관리자를 이관했다.
부모 후보4 UI0.2.0/tokens0.1.1과 web1.0.3/core1.0.0 동일 tgz·원장을 소비한다.
버전 exact·nested override, 공통 프리미티브/표, 폼·상태·폰트 실사용, ESLint10 지원 plugin 구성과
소스/산출물 guard·Doctor CI를 연결했다. 기존 API/인증/수집/DB/RustFS 정책은 변경하지 않았다.

검증 중 발견한 공통 Tabs 방향/선택 및 비활성 forceMount 회귀를 부모에게 보고했다. 앱별 monkeypatch는 없다.
첫 후보 WSL 공개164/관리자350 단위와 두 타입/lint/build/guard, Docker 두 build는 통과했다.
Chromium 로그인·폰트·지도 다중 필터6개도 통과했다. 후보4도 두 WSL/Docker unit·타입/lint/build/guard를 통과했다. 실제 Chromium은10통과/공통 회귀2실패다.
전체 backend WSL은 아직 실행 중이며 성공으로 보고하지 않는다. 후보별 검증은 아래 원장에서 구분한다.
Doctor는 오류0이지만 전체 warning 차단에서 공개6/관리자48 경고가 남아 실패한다. 무시 baseline으로 숨기지 않았다.

현재 통합 후보이며 완료 릴리스가 아니다. 독립2리뷰·원격CI·PRmerge·이미지 배포는 미실행이다.
최종 부모go 이후에만 승인된 정본/이미지 ID로 순차 배포한다.
[검증·구체 배포 계획](reports/2026-11-11-common-ui-validation.md),
[Doctor 잔여 진단](reports/2026-11-11-react-doctor-findings.md).

## 2026-10-29 — 유가 차트 단절 기준 안내 정합성

정식 James 리뷰는 약48시간 차이의 관측도 한국 날짜가 연속이면 선이 연결되는 P2를 재현했다.
실제 가격/시각을 보존하는 기존 달력 날짜 기준은 유지하고, 정보 버튼과 설계 문서를
‘한국 날짜 기준으로 관측이 전혀 없는 날’로 명확히 했다. 경과24시간의 단절이라고 안내하지 않는다.
이는 단절 알고리즘/API 변경이 아닌 문구 보완이며 최종 증분 검토·CI는 별도 확인한다.

## 2026-10-28 — 요금 갱신 간격 독립 검토와 PostgreSQL 검증 보완

KAC 요금은 자체 공항별 raw 영수증을 기준으로 성공24시간·실패4시간 동안 재조회를 유예하고,
SDK 즉시 재시도는0으로 제한했다. 독립 사전 검토12회귀와 경계 probe에서 P0/P1은 없었다.
수동 삽입한 미래 시각 또는 `parsed`·HTTP0·오류문구가 공존하는 모순 영수증을 정상 성공으로
유예하는 P2는 보류한다. 정상 writer는 자체 현재 시각을 기록하고 성공 시 오류를 비우므로
실제 생성 경로는 확인되지 않았다. 시계·원장 이상을 드러내는 후속 보강으로 남기며, 이상 행을
무조건 재호출하게 바꿔 호출 예산을 우회하지 않는다. `LIMIT 1`은 반환 행 수 제한이며 물리적
역사행 스캔량 보장은 아니다. 운영 계획·지연 측정 없이 새 인덱스를 추가하지 않는다.

새 경계 시험의 하드코딩된 SQLite 연결을 기존 `test_settings`의 명시적 opt-in·시험별 초기화
경로로 바꿨다. 최종 PG18 증분·Docker 전체·CI는 진행 중이며 기존 WSL1527개 결과와 구분한다.
로컬 실제 PG18/API/BFF·새 Next·Firefox375/1440의 유가/요금 통합6항목은 통과했고 소유 자원을
정리했다. 시험 DB 결과이며 운영 배포·자연 주차 통계·앱 백업 완료가 아니다.

## 2026-10-28 — 유가 이력·주차요금 전체 UI 보완 착수

사용자의 전체 UI 수정 후 새 릴리스 결정을 반영했다. 미구현 두 UI를 유예한 운영 확정은 하지 않는다.
주유소 브랜드·7일 차트/API와 주차요금 수집·선택·계산을 병렬 보완한다. 기존 운영의 실패 원장을 유지한다.
로컬 Firefox fixture의 375/1440 차트·브랜드 로딩은 확인했으며 운영 데이터/API 수용과 구분한다.
공항 요금 수집 OFF 및 특정 주차장 요금의 잘못된 공통 저장, 24시간 이후 기본요금 재부과를 발견해 수정 중이다.
공급자 필드 의미는 형제 SDK에서 개선한다. [근거·계약·완료 조건](design/2026-10-28-fuel-history-fee-completion.md).
전체 WSL/Docker·CI·두 리뷰·배포·실제 새 관측·앱 백업 검증은 아직 완료되지 않았다.

## 2026-10-28 — 철도 안내 역의 출발·도착 지정 단계 A

- 안내의 provider/provider_id를 지도 선택 참조로 유지하고, 상세의 작은 출발/도착 지정 버튼으로 기존 TAGO 이름 검색에 연결했다.
  지역/실제 후보는 직접 확인하며 같은 이름·유일 후보도 자동 확정하지 않는다. 반대역·날짜·차종·지도 상태를 유지한다.
- 원본 RED5실패를 보존한 뒤 WSL/Docker 각각14통과와 WSL 타입·린트·빌드 exit0을 회수했다.
  첫 Docker QA 포장 실패와 새 QA전용 ignore 보완을 구분한다. 제품 의존성·backend·SDK·DB·운영 변경0이다.
- 실제 Next/Firefox의1440/375 대역 미리보기32항목을 통과하고 세션·소유 자식을 정리했다. 운영/API 성공과 구분한다.
  독립 두 리뷰·최종 CI·실제 VWorld/운영 데이터 수용은 미완이다. 단계 B·시설 데이터도 별도 미완으로 유지한다.
  [변경·반례·실행 원장](reports/2026-10-28-rail-guide-station-intent.md).

## 2026-10-28 — 철도 지도 역→시간표 연결 사전 조사 문서

- source3f/실SDK pin의 안내·예정표/시설 범위와 공식 웹·Android/iOS 설명을 대조했다.
  이름/거리 자동 매핑 대신 기존 TAGO 후보의 명시 확인과 외부 API의 같은 확정ID 검증을 설계했다.
- 비재진입 TAGO 공용lock의 dependency 순서·누적 시간 예산 P2를 별도 문서 packet에서 보완했다.
  원R1 조사/리뷰를 보존했고 새 정합성2회를 수행했다. 정확dfd7de5의 독립 SOURCE_PASS를 회수했다.
- 후속은 작은A/B 구현이며 현재 코드·provider·DB·운영 변경0이다.
  [조사](research/2026-10-28-rail-guide-connection.md),
  [설계](design/2026-10-28-rail-guide-timetable-connection.md),
  [검증 경계](reports/2026-10-28-rail-guide-research-validation.md).

## 2026-10-28 — 0037 옛 snapshot 격리의 downgrade 명시 거절

- d733 CI 성공 뒤 독립 James의 P1을 실제 PG18.6에서 확정했다. RR3/SERIALIZABLE3은 version SELECT 후
  writer가 commit한 행을 옛 snapshot의 빈 검사로 보지 못해 DROP했다. d733/12집중/CI·원 실패는 불변이다.
- PostgreSQL의 실제 READ COMMITTED와 비AUTOCOMMIT transaction만 허용하는 최소 guard를 넣었다.
  같은 격리 반례의 WSL21/Docker21 PASS·actual0·wait0·source/runtime106/Git10 동일·자식 종료를 회수했다.
  첫 미지원 fixture3실패와 AUTOCOMMIT의 기존25P01 거절을 실제 행 소실6건과 분리했다.
- 네 DB dump·disk volume을 보존한 뒤 정확 소유 PG/network만 정리했다. 새 정확 CI·두 증분 리뷰는 남으며
  reader/정리/운영 활성화는0이다. [격리 반례·환경·한계](reports/2026-10-28-parking-0037-isolation-guard.md).

## 2026-10-28 — 0037 빈 표 downgrade의 동시 commit 소실 보완

- 독립 리뷰의 P1을 새 PG18.6 세션에서 실제 재현했다. 원833 제품의 RED2는3 FAIL/5 PASS이며
  세 표 각각 마지막 빈 검사 뒤 INSERT·COMMIT한 행이 DROP됐다. 첫 fixture7실패는 별도 보존했다.
- 모든 대상 표를 같은 Alembic transaction에서 고정 순서로 먼저 ACCESS EXCLUSIVE 잠그고
  빈 상태를 재검사한다.5초 잠금 timeout·기존 행 거절·DDL/version rollback·SQLite 분기를 유지했다.
- 새 회귀 WSL12/Docker12 PASS·actual0·독립 wait0·원 child 종료·source/runtime 전후 동일을 회수했다.
  네 DB dump와 disk volume을 보존하고 소유 PG/network만 정리했다. 원833의310+6·CI를 새 head 전체로 세지 않는다.
- 다음 gate는 새 정확 CI와 두 독립 증분 리뷰다. reader/운영 backfill/복원 보호·원본 정리는 미완이며
  main push·머지·운영/prune0이다. [실제 반례·환경·검증 한계](reports/2026-10-28-parking-0037-downgrade-lock.md).

## 2026-10-28 — 주차 보존 현재 수용과 main3f 통합 후보

- PR161 c763의 정확 CI와 James/Popper SOURCE_PASS, 원 d2 전체의 정상 종료를 회수했다.
  원 c763/WT/실패·집중·전체 원장은 보존하고 새 전용 branch에 main3f516을 합친다.
  문서 충돌은 양쪽 정책·이력을 보존했으며 collection/Dagster 자동병합은 새 결합 검증·두 증분 리뷰 전이다.
- 162 pure pattern/163 단일snapshot DB adapter의 CI와 집중은 성공했지만 실제 API/cache/outlook는
  아직 이 reader를 호출하지 않는다. 새 통합 source의 집중/CI·두 리뷰와 후속 reader 전환이 남는다.
- 원본48시간·통계영구는 미완이다. backfill/coverage·history48h/cursor410·정밀도·현재/Map export·복원
  gate와 검산 후 정리가 모두 필요하며 prune/자동 schedule/운영 변경은0이다.
  [재개 감사와 다음 순서](reports/2026-10-28-parking-retention-resume.md).
- 아래 기록은 각 작성 시점 이력이다. “회수 중/다음 한 작업/미검증”을 현재 정산과 혼동하지 않는다.

## 2026-10-28 — 3f 후보 이미지 수용·cutover 실패 후 원복 정산

- main 8d80은 검증 빌드3f 대비 문서 아래 8개 경로만 바뀌었고 문서 밖 629개 mode/kind/blob이 같다. 실제 이미지·격리 UI39·CI의 source 표시는 3f로 유지한다.
- 원 aggregate 빌드 timeout을 보존하고 완료된 backend/frontend ID를 재사용한 admin 후속 빌드와 세 ARM64 이미지 계약·소유 정리를 수용했다. 별도 공식 공용 plane 수렴은 두 서비스 healthy·drift 0이다.
- cutover29f의 원인은 UNKNOWN, 8b36은 FD9 점유로 prebaseline 실패했다. c051은 Forest 18 pause 뒤 PG drain 실패·18 restore 기록을 남겼지만 부모 복구 후 검증에서 ContractError와 native_restored=false를 남겼고 세부 발생 지점은 UNKNOWN이다. 별도 두 관측95c18에서 전체 47 원 ID/상태·기존 5개 역할·DB35 보존을 수용했다.
- 읽기 전용 재현으로 PG 기본 socket5432 실패와 실제 포트11000 성공을 구분했다. r9 포트·복구 진단 소스의 두 리뷰와 순수 44개 통과는 실행·배포 성공이 아니다. 기존 원 실패는 모두 보존한다. 후속 fresh 사전 검사366d47ec가 `pg_command_contract`로 차단해 새 55aa의 launch·root·unit 생성 및 native·DDL·runtime 변경은0이다. r9 권한 중지 뒤 r10 사전 검사도 거절됐고 30f5 launch0을 보존한다.
- 실제 GUC 분류ce00에서 누락된 pg_stat_statements.max 한 이름을 확인해 r11 문자열 하나·교차 핀만 추가했다. 순수65개·두 소스 리뷰는 수용했지만 실제 새 배포가 아니다. r11의 02:21:06–11Z fresh 검사는 canonical G의 ManagerMutationActiveError로 PG·원47 현재 검사 전 차단됐다. 4999 launch/root/unit·native/DDL/runtime 변경0이며 당시 owner는 UNKNOWN·강제 해제0이었다. 이후 G는 별도 이미지 검증 unit 소유로 확인됐고 중복 배포를 대기한다. 02:24:58–25:12Z 관측은 기존 4d 다섯 역할 CID/image/start·healthy, DB35와 plane 두 CID/image/start·healthy 유지 범위다. 내부 파일/env 전수·원47 현재 상태의 새 검산은 아니며 이전95c18을 새 fresh PASS로 확대하지 않는다. 그 관측 당시 별도 unit의 담당자·진척·결과는 미확정이었고 우리4999는 launch0/HOLD였다.
- 이후 명시 승인된 조율과 상대 응답으로 단일 최종 배포 담당을 확정했다. 이쪽4999는 계속 미실행/HOLD이며 G 해제 뒤에도 경쟁 배포하지 않는다. 상대 SDK/web 검증을 우리 독립 수용으로 세지 않고 단일 담당의 실제 배포·원47 복원·UI 결과를 별도 수용한다.
- PR155 약 93%는 격리 amd64 저장·commit CPU/wall이며 RSS는약 3 MiB 증가했다. 운영 공개35·수집/백업 smoke·ARM 전체 job 비용은 미완이다.
- [완료·미완과 원장](reports/2026-10-28-production-3f-rollout.md)을 구분한다. 이번 문서 작업의 추가 운영 호출은0이며 아래 일지 전문은 작성 당시 이력으로 유지한다.

## 2026-10-27 — 지난 10일 Codex PR 상세 리뷰의 통합 수정

- 2026-10-17 이후 머지된 Codex PR 51건(#83~#143)을 리뷰했다. 고칠 20건(T01~T20)은 PR 하나
  (`review/codex-10d-forest`)로 묶었고, 보류 19건과 기각 3건은 PR 본문에 근거와 함께 남겼다.
  보류에는 운영 관리자 UI 비밀번호 회전(소유자 조치)이 있다. 이 PR은 그 값과 줄을 다루지 않는다.
- high: T01 Map current 플래그와 수집 범위(공항·인천·고속도로 노선/구간)를 API와 code-server가
  `x-forest-scope-environment` 앵커 하나로 읽는다. 플래그를 켜도 API export가 503으로 남거나 scope hash가
  어긋나지 않는다. T02 Map 모드 주차는 엄격 검증·급감 guard를 current 승격에만 건다. 거절된 원천의 이력은
  플래그 OFF와 같은 parser로 저장하며, provider 추가 호출은 없다.
- 설계 변경 두 건: T04 export snapshot은 생성 cache epoch의 끝+15분까지 유효하고, GC는
  `FOR UPDATE SKIP LOCKED`로 다른 freeze가 지우는 victim을 건너뛴다. T05 자동 code-server rollback은
  스키마가 후보 head였고 실패가 code-server 단계일 때만 한다. 그 밖에는 forward-fix 배너를 낸다.
  code-server 냉기동은 compose healthcheck 창(start_period+interval+timeout)인 700초까지 기다린다.
  근거는 [교통 current 문서](map-traffic-current-export.md)와 [배포 런북](runbooks/deployment.md)에 있다.
- 나머지: T03 플래그 OFF 기준정보의 엄격 identity 해제, T06 주차 CSS `@scope`→`:where()` nesting(특이도
  보존), T07 관리자 지도 카메라 prop 되먹임 제거, T08 고속도로 통계 노선별 재조회·표본 표기, T09 KAC 할당량 원장 노출 정리,
  T10 로그인 상태별 문구, T11 모바일 메뉴 disclosure, T12 이미지 안 pytest 수집 오류, T13 호스트 검증
  timeout의 sudo 하위 정리·원인 토큰, T14 odroid 잔재, T15 VadaHub 주간 갱신, T16 429 Retry-After·안내 범주
  사전 검증, T17 플래그 직후 head 부트스트랩, T18 유가 통계 지연 가시성, T19 관리자 CI lint, T20 문서 정정.
- 운영 미배포다. `FOREST_MAP_CURRENT_ENABLED`는 계속 false이고, 머지·배포는 소유자 승인 뒤에 한다.

## 2026-10-28 — 소통 배치 PR155 코드·후보 UI·격리 성능 수용

정확65a/main8bc의 CI6 SUCCESS와 두 제품 리뷰·실제 후보 UI39를 통과해 PR155를 main c19d6bc로 정상 머지했다.
기존3bf Next 산출물은 입력244개와 새65a source/복사 영수증으로 재사용했고 새 컴파일0이다.
PG18/schema36·Common c289/frozen106에 결박한 UI39는28.967초/exit0·API15/tile40·오류0이며 소유 자원을 모두 정리했다.
격리 amd64 PG18의8,300고유 관측 AB/BA/AB에서 구간별 원본·후보6회의 전체 행 digest가 일치했다(총18측정).
저장·commit wall 중앙값은92.69~92.95%·client CPU는92.97~94.02% 감소했다. 표본 RSS는2,968/3,428/3,324KiB 증가해 메모리 감소가 아니며 서버 RSS·운영 ARM 효과는 미측정이다.
첫 mux/API 종료 기록 누락과 SDK 역할 준비 실패·제어된 새 UUID 성공 이력을 보존한다.
[실측 표·스코프·원장·남은 운영 수용](reports/2026-10-27-traffic-store-batched-prefetch.md).
이 문서는 코드 머지 뒤 문서 전용으로 정산하며 운영 배포·원본 삭제는0이다. 아래는 각 작성 당시 이력이다.

## 2026-10-28 — 소통 배치 후보에 PG18/schema36 main8bc 합성

main8bc를 정상 merge하고 주차 영구 통계 선행 저장·원본 삭제 차단·prebuilt 배포 및 PG18/schema36 계약을 그대로 채택했다.
batch 제품/회귀·Common c289/lock·프론트 입력은 유지했다. journal/resume 양쪽 기록과 main 전문을 보존했다.
직전3bf CI6 SUCCESS와 b2fbb Next build/정리는 그 소스의 수용이며, PG/API/browser는 미기동이다.
새 source/lab에서 frontend-input 동등/산출물 재사용 영수증과 PG18/schema36 하네스 두 리뷰를 준비한다.
운영·재빌드·CPU 실험·원본 삭제는0이다. [최종 준비 기준과 검증 한계](reports/2026-10-27-traffic-store-batched-prefetch.md).

## 2026-10-27 — 소통 배치 후보에 준비 기준 main5c823 합성

준비 시점 최신 main `5c823c4`의 자동 역 연결 API/UI를 정상 merge하고 upstream6개 런타임 파일을 그대로 채택했다.
batch 제품·회귀의 import/UTC와 Common c289/lock/schema35는 보존했다. journal/resume 양쪽 추가와 main 전문을 유지했다.
직전516의 CI6 SUCCESS/live2 SKIPPED·c289 SQLite32통과는 그 소스의 이력이다. 후보 build/PG/API/browser는 미기동이다.
새 합성 HEAD의 CI·두 리뷰·fresh Next/동일 API39 UI를 다시 결박한다. CPU/RSS 실험·운영·이미지 변경은0이다.
[동결 기준·기존 증거·남은 수용](reports/2026-10-27-traffic-store-batched-prefetch.md).

## 2026-10-27 — 소통 배치 후보에 최신 Common c289 합성

최신 main `abd4084b`를 정상 merge해 Common c289의 pyproject/lock·핀 회귀를 그대로 채택했다.
journal 충돌은 양쪽 prepend와 기존 본문 전체를 보존했다. batch 제품/회귀는103a blob 그대로다.
제품1788/문서103a의 PG15·Docker15와 전체 행 동등은 Common e746 환경의 역사적 수용이다.
새 c289/head의 실제 환경·CI·두 리뷰·후보 API/UI 검증 전이며, 기존 venv·원 실패·한계를 보존한다.
CPU/RSS 실험·운영 접근·이미지 변경·수집 실행은0이다. [정산·남은 검증](reports/2026-10-27-traffic-store-batched-prefetch.md).

## 2026-10-27 — 소통 관측 exact pair 배치 조회 후보

최신 main을 보존한 전용 branch에서 `_store_traffic`만400개 단위로 조회·flush하도록 구현했다.
SQLite803입력/801고유의 신규·정정·재확인 전체 행 digest가 같고 SELECT 관측은801→3이다.
이는 SQLAlchemy dispatch 관측이며 서버 DML·운영 CPU/RSS 감소가 아니다. 원 필드/첫 중복/UTC·KST/
current OFF·기존 commit fence를 보존한다. [변경·원 실패·미수용 범위](reports/2026-10-27-traffic-store-batched-prefetch.md).
Python3.13.14·frozen lock의 SQLite 집중 회귀84통과/1건너뜀(324.52초), 격리PG15통과18.48초와801/8,300전체 행 동등을 수용했다.
PG8,300개 각SELECT/쓰기 dispatch8,300→21을 확인했고 소유 CID/label/volume1 정리를 통과했다.
첫 PG 준비의 CRLF export 검사 실패(DB 생성 전)와 원 raw 결과도 보존한다.
CPU/RSS·Docker 회귀·CI·두 리뷰·live UI·운영 수용은 미완이다.

## 2026-10-28 — 2B 단일 snapshot DB 어댑터 후보

첫 내부 pattern reader(PR162)를 유지하며 별도 WT에서 DB 입력 어댑터를 추가한다. archive와 raw를
별도 SQL로 읽을 때 중간 backfill 발행으로 양쪽에서 관측이 빠질 수 있어 한 UNION ALL statement로
읽는다. 전국도 공항별 PK 시간 범위·seal PK 등가 LATERAL/OFFSET0 탐색을 사용하며 새 index/DDL은 없다.
raw 원문은 archive가 있는 요청 절단 경계에만 반환하고 그 외 미봉인·새 id 후보는 compact 필드다.
980의 실제 PG8회귀는8 PASS/actual0·9.19초다. 제품이 같은a0의 reader/query2파일은 WSL/Docker
각20 PASS+48 subtests·F/E/skip0·actual0·독립wait0(14.40초/11.98초)이다.3만 요청 밖 stat의
ANALYZE 전후×literal/일반준비4계획에서 실제 PK 조건·행/불필요필터 제한을 검산했다.
834 LF파일/106패키지·Git10 전후 동일·원 child/CID 잔여0·두 DB schema37/client0·PG OOM/max0·
OpenAPI check0이다. 최종 집중 원장 SHA `d1d8fd5d76d708b86b4ef1c6fcd6d135dd55e3e31ad1f9f6fbb127c9a944f390`.
이것은 전체·실제 API/cache/bundle/history/calendar/outlook의 수용이 아니며 독립 리뷰도 미완이다.
원본 삭제/운영 전환0이다. 기존 caller transaction·격리수준·commit/lease를 바꾸지 않는다.

## 2026-10-28 — 2B 첫 pattern reader 순수 동등성 후보

별도2B WT에서 P1/P2 수정350을 기반으로 내부 pattern reader와11개 DB 없는 회귀를 추가했다.
archive의 count/sum/min/max와 최근 raw를 배타 병합하며7/14/21/28/90일의 세 scope·archive-only/
혼합/중복 포함45경우 및 가중치/KST/경계/변조/재수신을 기존 세 분석과 비교해 통과했다.
복구할 원본이 없는10분 내부 절단은 사유·해상도를 가진 명시 예외이며 정확값이나 빈 성공으로
숨기지 않는다. 기간 coverage는 unknown이다. 제품/회귀가 같은b8의 LF Docker 네트워크 없는 순수
회귀도11 PASS·actual0·독립wait0이며832파일/106패키지·Git10·원자식/CID 종료를 확인했다.
WSL0.602초·Docker0.748초이고 실제 DB/API/캐시/묶음 응답 연결은 미검증이다. API reader/history·
캘린더·outlook·원본 삭제/자동 schedule/운영 변경은0이다.
[범위·후속](reports/2026-10-28-parking-reader-transition-review.md).

## 2026-10-28 — 161 독립 리뷰의 최초 최신 요약 P1·전국 membership P2

원 d2 전체는 별도 동결 소스/DB에서 변경 없이 회수 중이다. 별도 수정 WT와 private PG16
(2GiB/1CPU·disk volume·internal subnet/ports0)의 새 DB에서 d2제품+새10회귀는6 FAIL/4 PASS,
actual1·F만6/E0/skip0으로 재현했다. 원 RED source/DB/JUnit·자식 종료를 보존한다.

최초 summary가 없는 lot의 지연 수집은 기존 raw의 더 최신 observed/id를 가리지 않도록 전체 raw의
current 승자와 최대 collected watermark를 읽어 초기화한다. 동일시각 id/source·seed/수집 lease의
양순서·512 범위 밖 lot을 검증한다. 첫 global seal은 bucket의 기존 공항 proof 전체를 읽고
proof가 있는데 raw가 사라진 공항은 airport_raw_missing blocked로 남긴다. 미집계 proof 대기는 유지한다.
수정 d0e43ee의 같은10회귀는10 PASS·actual0·skip0, JUnit `3ca17afba27eb62423c696fa5f44293902bbba454e59a75713ae638dc80fc4b2`이며
원 자식 종료를 확인했다. 최신 main8bc를 별도 수정 WT에 합친26b92b5는 CI PostgreSQL18/server·client
관련 두 파일만 추가됐고 앱/의존성/DDL은 d0와 같다. 정확350의 넓은16파일 집중은 WSL/Docker
각277 PASS+6 subtests·F/E/skip0·actual0, Docker wait0으로 끝났다. WSL649.13초·Docker740.41초,
830파일/106패키지·Git10/CLI 전후 동일·원 child/CID 잔여0·두 DB schema37/client0·PG OOM/max0이다.
OpenAPI check0이며 집중 최종 원장 SHA는 `fbdaacba7c8fdb863b47537194b3ef5690cf639b297e21ef5e916440f53037b5`다.
이는 PG16/native QA이고 main Dockerfile의 PG18 client 이미지 빌드 수용과 다르다. 새 head CI/독립 리뷰는 미완이다.
원 d2 WSL 전체는1466 PASS+6 subtests/2skip·actual0으로 종료했고 같은 d2 Docker 전체는 순차 회수 중이다.
원본 삭제·reader/운영 변경0이며 d2 whole은 이 수정이나 PG18 이미지의 검증이 아니다.

## 2026-10-28 — 2A 99의 seal 후보 계획·보존 guard 집중 수용

정확99de06f의 관련9파일은 WSL152 PASS+6 subtests PASS/44.24초·Docker152 PASS+6 subtests
PASS/55.12초(F/E/skip0, JUnit tests158/testcase152), actual0·독립Docker wait0이다. 별도707의
더 넓은17파일237 PASS+6 subtests는 원래 source 범위로 보존하며99 전체 검증으로 확대하지 않는다.
829 source/locked106·Git10 동일성과 실행 중 Docker 지문을 검산했다. 707의 plan RED와 같은 DB의
read-only GREEN 및 새10000통계/900원본 DB의 PK등가 Rows1×900을 구분해 보존했다.
영구전국10000행·보류1행·latest1행의 각 실제 downgrade exit1과 데이터/schema37 보존도 확인했다.

첫9fb의 fixture/action 실패와707의 실제 전역 스캔 RED·모든 원본 source/DB/log를 보존한다.
2A는 여전히 reader/원본 정리·자동 schedule·운영 변경0이다. 새 whole·CI·독립 리뷰·정책 전체 수용은
별도이며 자동 전체 재실행은 하지 않는다. [모델·계획 경계](architecture/parking-archive-coverage.md),
[독자 전환18반례](reports/2026-10-28-parking-reader-transition-review.md).

## 2026-10-28 — 2A 707 집중 회수와 영구 seal 전역 스캔 P2

정확707의 두 집중은 각237 PASS+6 subtests PASS(JUnit tests243/testcase237), F/E/skip0·actual0,
WSL208.34초·Docker304.69초와 독립 Docker wait0을 회수했다. 소스829/locked106·Git10 및
실행 중 Docker 지문을 검산했고 자식·컨테이너는 종료했다. 기존9fb 실패는 별도로 보존한다.

이후10000개 영구 통계/900개 원본의 소유 DB EXPLAIN에서 적격 후보의 sealed EXISTS가
hash용 전체 PK Index Only Scan(10000행/loops1)으로 바뀌는 실제 P2를 확인했다. SQL의 PK
등가 조건만으로 bounded 실행을 보장하지 못했다. 원707 source/계획/DB/집중 원장은 보존한다.
공항·전국의 해당 EXISTS에 OFFSET0만 추가하고 통계 유무/두 scope의 실제 계획 회귀를 추가했다.
새 수정 소스 집중·실제 계획 GREEN/유데이터 downgrade 검산은 아직 미완이다. 새whole/운영/삭제0이다.

## 2026-10-28 — 2A 초기 집중 실패 보존과 관측·최신 main 통합

2A의9fb 집중은166 PASS/7 FAIL·actual1이며 성공으로 수용하지 않는다. 기존 fixture가 새 전국/보류
테이블을 초기화하지 않아6실패·job action 기대1실패였고, 통과한 사례도 잔존 상태 영향을 배제하지
못하므로 수정한 최종 소스를 새 nonce DB에서 관련 집중 전체로 다시 검증해야 한다. 9fb source·로그·
JUnit/DB는 보존했다. c7/a1a/40f 및 최신main 통합70a의 통과 결과와 혼합하지 않는다.

40f 관측 보완과 통합70a를 별도2A WT에 병합하며 공항/전국의 status·선택 창·검산/발행 extrema를 구분한다.
전체 결과가 전국 no_new_rows로 덮이지 않게 하고 blocked는 commit 뒤 Dagster 실패 metadata로 남긴다.
이 병합 후 새 소스 QA는 미완이며 원본 삭제·API reader 전환·자동 schedule·운영 변경0이다.

## 2026-10-28 — 주차 보존 c7 전체 회수·2A 저장 보완과 P2 해소

정확c7의 WSL 전체1334 PASS/2 SKIP·Docker1330 PASS/6 SKIP, 실제 exit0과 원 child/컨테이너 잔여0을
회수했다. 소스804·locked106/Git10·원WT clean c7·디스크2GiB PG의 OOM/max0을 확인했다.
초기c7 WSL wrapper 실패의 UNKNOWN과589 OOM 무효화 원장·이전 tmpfs PG/세 dump는 따로 보존했다.
정확c7의 push/PR CI backend/frontend/admin은 success, live-e2e는 skip이다. 독립 리뷰 정산·운영 수용은 별도다.

후속 별도WT의0037은 전국 동시각 cohort·검산 membership seal·보류 상태와 lot별 latest 파생값을 추가한다.
기존 API reader·자동 schedule·원본 삭제는 바꾸지 않는다. 순수 회귀와 실제 DB 회귀를 분리한다.
독립 리뷰 P2인 오래된 보류 bucket의 후속 날짜 정체와 +05:45 UTC floor 오차는 별도 c7 RED2개를 보존하고
2A에서 해소한다. 첫 경우는 별도 UUID DB에서 두 번 적격 집계0, 두 번째는 순수 기대18:20/실제18:15였다.
새 nonce GREEN·migration/조회계획·읽기 전환·48시간 정리 수용 전에는 정책 완료로 보고하지 않는다.
[저장 보완](architecture/parking-archive-coverage.md), [reader/API 경로와 반례](reports/2026-10-28-parking-reader-transition-review.md).

## 2026-10-28 — PR156 관측 보완의 최신 main 문서 병합

정확40f의 CI backend/frontend/admin은 모두 SUCCESS이며 live-e2e는 skipped다. c7 전체와
관측 코드 a1a 집중 WSL119/Docker119는 각 원래 소스의 증거로 유지한다. 별도 작업트리에서
main f647411을 병합했고 충돌은 journal/resume/tasks 세 문서뿐이었다. 양쪽 기록을 보존한다.
주차 foundation·관측 제품/회귀는40f, 철도·관리자·공식 배포 도구는 main의 blob을 각각 검산한다.
새 병합 head의 집중·CI·증분 독립 리뷰는 별도이며 새 전체·운영 변경·원본 삭제는0이다.
2A의 전국/latest·UTC offset/보류 정체 보완은 이 PR에 섞지 않고 원본48시간 정책도 미완이다.

## 2026-10-28 — c7 전체 회수와 Dagster 주차 통계 결과관측 보완

c7 WSL1334 PASS/2 SKIP·Docker1330 PASS/6 SKIP의 actual exit0·원 child/컨테이너 잔여0,
소스804/locked106/Git10 동일·디스크2GiB PG OOM/max0을 회수했다. c7의 두 CI backend/frontend/admin도 성공이다.
589 OOM 무효화·초기c7 WSL UNKNOWN·기존 tmpfs/세 dump는 별도로 보존하고 성공에 합산하지 않는다.

독립 리뷰에서 주차 통계 op가 업무 dict만 반환해 busy/not_audited도 관리자에게 SUCCESS만 보이는 P1을 확인했다.
별도c7 기반 WT에서 실제 Dagster SUCCESS5개가 metadata status 누락으로 실패하는 RED를 재현했고,
status/coverage/counts/cutoff/선택 창·검산/발행 extrema를 event와 scalar INFO 로그에 남기도록 보완했다.
순수 Dagster GREEN5와 a1a의 실제 PG 포함 WSL119 PASS·Docker119 PASS(F/E/skip0, actual exit0)를 회수했다.
양쪽 migration/check0이며 busy/무신규 SUCCESS의 not_audited·부분 검산/신규 발행 범위를 확인했다.
새 CI·증분 독립 리뷰는 별도 수용한다.
query/model/schema/API reader/원본 삭제·운영 변경은0이다. 두 P2(오래된 보류 정체·UTC offset floor)는 별도2A에서 추적한다.
기존 전체는 c7 검증이며 관측 보완 head 전체로 확대하지 않는다. [정산](reports/2026-10-27-parking-statistics-archive.md).

## 2026-10-27 — 주차 legacy 덮어쓰기 차단·전체 QA 무효화와 R2 준비

영구 통계가 있는 DB의 SQLite PK 이관·HTTP upsert/중복 삭제를 같은 transaction lease로 거절한다.
HTTP는 외부 조회 전과 첫 쓰기 전 재검사하고, SQLite는 sequence 조정까지 중간 commit을 없앴다.
별도589 스크립트의3회귀 RED와 새 디스크 기반2GiB DB의 집중52개 GREEN을 확인했다.
589 전체 두 실행은 512MiB/tmpfs PostgreSQL OOM·재초기화로 무효화됐으며 PASS가 아니다.
본인 pytest만 SIGINT 각1회로 회수했고 실제 exit1/JUnit·잔여0·기존PG/세 dump를 보존했다.
최소 PATH의 Python3 누락도 별도 QA 원인으로 재현해 새 이미지의 deploy84개/1건너뜀을 확인했다.
schema35 dump의 거절·통계 보존과 schema36 옛 dump의2→1 통계 손실 가능성도 합성 DB로 구분했다.
전체 R2·최신 CI·두 리뷰·읽기 전환/최종48시간 정리는 미완이다. [근거와 한계](reports/2026-10-27-parking-statistics-archive.md).

## 2026-10-27 — 주차 원본48시간·통계영구 정책의 선행 저장 후보

사용자 보존 정책을 ADR-015로 기록하고 원본/캐시/영구 통계의 수명을 분리했다. 추가 전용0036,
10분 충분통계·동시각 공항 합산·원관측 이벤트와 수량/hash 검산, 수동 Dagster backfill을 구현했다.
기존 읽기 전환 전의 원본 삭제는 항상 거절한다. 별도 PostgreSQL에서 migration/check와 집중22개,
SQLite 초기21개/1건너뜀, PK 등가 탐색 계획과 데이터가 있는 downgrade 차단을 확인했다.
초기 합계 기대 오기·SQLite concat 오류·QA 계약 파일 누락·이전 Hash Anti 계획의 원본도 보존한다.
전체 시험·CI·독립 두 리뷰·읽기 전환·실제48시간 정리/운영 수용은 미완이다.
[검증 원장과 한계](reports/2026-10-27-parking-statistics-archive.md).

## 2026-10-27 — 공식 배포 자식의 strict 사전 빌드 handoff

외부 controller 뒤에서 공식 backend 자식이 다시 빌드·1800초 drain하던 P1을 별도
`deploy-prebuilt`로 보완했다. 최신 state 내용/시각·원본 CID·run5·worker·소유 STOPPED를
재검산하고 busy면 sleep0·교체0으로 거절한다. 관리자 두 역할도 별도 고정 ID/baked
release 검사 뒤 build/pull 없이 교체한다. strict EXIT의 CS 자동 rollback은 부모에게
맡기며 기본 deploy/prepare 동작과 다음 일반 배포의 이전 이미지 복구 호환을 유지했다.

WSL 집중158통과·Docker157통과/rsync부재1건너뜀,12,000파일 합성scan0.27~0.31초를
확인했다. 제품 전체/실제 UI는 반복하지 않았다. 운영 SSH/HTTP/Docker·일정·DB 변경0,
merge/배포0이다. 정확 CI·두 독립 리뷰와 새 controller 소비·운영 검증은 후속이다.
Draft [PR #159](https://github.com/digitie/kor-travel-transport/pull/159)을 생성·채팅 연결했으며
구현 소스는 `2edae13356c1f3f9471f5992a882004c03bcbef4`다. CI는 기록 시점 진행 중이다.
[설계](design/2026-10-27-prebuilt-deploy-handoff.md)와
[실행 결과·고정 소스](reports/2026-10-27-prebuilt-deploy-handoff.md)를 남겼다.

## 2026-10-27 — 자동 역 연결 후보의 최신 main 통합 검증 중

API 후보 `875ed9a`와 최신 main `abd4084`를 별도 작업트리에서 통합한다. API 서비스·DTO·route·
회귀·OpenAPI와 PR151의 운영 정산 및 PR146의 Common pin `c289b462` 변경을 보존했다.
그 뒤 Popper P2의 없는 target을 거짓 연결로 세는 손상 입력을 재현해 automatic/manual 모두
기존503으로 거절하는 최소 보강과4개 RED→GREEN을 추가했다. 기존 Common `e746e4b8`의875
전체 R2는 WSL1344/2skip·Docker1340/6skip의 실제 exit0과 자식 종료를 회수했다. 이 결과를
새 pin 검증으로 확대하지 않으며 최초 전체 exit UNKNOWN도 별도 보존한다.

관리자 UI PR153의 `d36fb53`는 초안 충돌 복구·목록 재조회 중 편집 보호를 포함한다. UI317개·
WSL/Docker 타입/lint/빌드·375/1440 화면과 backend875를 쓴 실제 로컬 통합3개는 통과했다.
이는 운영 적용이나 새 Common pin 검증이 아니다. 다음 한 작업은 새 c289 runtime의 설치 pin·
집중60/health 회귀·전체 R3 준비 조건을 확인하는 것이다. 이후 CI·수정 delta 두 리뷰가 필요하다. UI PR은 별도이며
자동 매핑 운영 preview/적용·저장 FK/요일별 시간표 수용은 미완이다. 운영·provider·수집/job 변경0.
[API 설계·기존 검증](reports/2026-10-27-rail-automatic-refresh.md).

## 2026-10-27 — backend Common pin 최신 main 재핀

- PR #146: `kor-travel-common[dagster,reverse-address]` pin을 `e746e4b8`→`c289b462`(Common main, Common #48 머지)로 올렸다.
  사이 Common의 Python 변경은 공용 daemon 전용 `daemon_pool`의 workspace 갱신 주기 opt-in(Common #44)뿐이고
  Forest는 `daemon_pool`을 쓰지 않는다. 설치 CLI(`http_health`·`build_bytecode`)의 SHA256은 그대로다.
- `uv.lock`은 backend Dockerfile이 고정한 uv 0.11.21의 `uv lock`으로 재생성했다(source rev 2줄, revision 3 유지).
  같은 uv의 `uv lock --locked`·`uv export --locked`와 uv 0.13.5의 `uv lock --locked`가 통과했다. 0.13.5로 재생성하면
  revision이 3→5로 함께 바뀌어 고정 uv 쪽을 택했다. GitHub CI는 uv 0.13.6의 `uv sync --locked`로 통과했다.
- 검증: GitHub CI(head `aaa3c04`) backend 1274 passed·2 skipped, frontend·forest-admin 성공.
  n150 CI-parity(python:3.12·postgres:16)는 sync·alembic upgrade/check·OpenAPI 통과, pytest 1234 passed·6 skipped·36 failed다.
  36건은 모두 이미지에 node가 없어 실패하는 `test_node_health_probes.py`이며 기준선 main `d7c36c3`도 같은 환경에서 같다.
  node 22.23.1을 넣으면 head에서 그 파일과 `test_health_cpu_contract.py`가 54 passed다. Dockerfile 설치 경로 중 pin이 닿는
  단계(python:3.12-slim, uv 0.11.21 `uv export --locked` → `pip install --no-deps` git `c289b46`)도 따로 재현해 설치 commit·
  CLI 두 모듈 SHA256·실행을 확인했다. 전체 이미지 빌드는 하지 않았다.
- 적대 리뷰 James/Popper(head `aaa3c04` 기준, 이후는 문서 정리와 최신 main rebase만): P0/P1 없음. 반영한 P2는 `Common #44` 표기,
  uv 버전 서술, `reverse-address-refresh.md`의 옛 "현재 Common pin" 문장(→당시)과 새 pin 문장의 시제다.
- 반영하지 않은 P2와 근거:
  - `packages/kor-travel-forest-admin/frontend/vendor/README.md`의 옛 Python pin `430a9e9` 현재형 서술과 dev.9 항목 부재:
    이번 작업은 소유자 지시로 frontend·vendor를 건드리지 않는다(UI dev.9 채택은 #141 범위). 별도 문서 정리로 남긴다.
  - `docs/runbooks/deployment.md`의 "Dockerfile은 `uv.lock`이 아니라 `pip install -e`" 서술: 현재 Dockerfile은
    uv 0.11.21 `uv export --locked`로 설치한다. 이번 변경 전부터 있던 별건이다.
  - 관리자 live E2E의 로그인 화면 단언(`e2e/shadcn-ui.spec.ts`의 `data-slot=card`·`aria-invalid`,
    `e2e/forest-admin.spec.ts:72`의 서버 오류 문구)이 #67 이후 Common LoginForm 구조와 맞지 않는다. 이 PR과 무관한
    기존 상태이며 별도 수정이 필요하다. hydration 준비 경계 자체는 Playwright `fill()`·`click()`의 enabled 대기로 처리된다.
  - `docs/resume.md`는 다음 한 작업이 바뀌지 않아 진행 중인 다른 문서 PR과의 충돌을 줄이려 갱신하지 않았다.
    브랜치 이름 `chore/common-latest-forest`는 요청자 지정이며 CI는 pull_request로 돌았다.
    live E2E UI는 UI 변경·배포가 없어 실행하지 않았다.
- frontend·vendor·LoginForm(UI dev.9는 #141로 main 반영)은 건드리지 않았고 운영 배포는 하지 않았다.
  운영에는 다음 Forest 이미지 빌드·배포부터 새 pin이 들어간다.

## 2026-10-27 — 4d 운영 배포·늦은 항공편 성공과 자연 통계 갱신 수용

PR147의 운영 `4d49610b2083fd0a30bc5e6afcca0036889044d4`에서 정확5역할/API/admin/schema35,
새 상태12,628개·Forest18 원상복원·외부/환경 보존·builder STOPPED·정확 invocation 종료와 G 해제를 확인했다.
초기 SCP0775 guard 실패와 별도 stdin0600 성공은 각각 보존한다. Native/Firefox375/1440은 실제200·
365그룹마커=DOM365, 분리8초 재생은 추가 flight GET0으로6.2초 이후 pending→성공을 확인했다.
Firefox375 map/fuel 타일18/18·38/38·565px 작업면도 확인했으나 map401/최종fuel PNG 조회 중 등 한계를 남긴다.
자연 예약 SUCCESS3개의 원본 finish→job end는74.552/75.936/83.055초이며 캐시 commit 시각은 아니다.
최종14공항·58범위·232행의 TTL과 최신 원본 반영을 함께 검산했다. 중간 TTL 유효/최신 세대 미반영0/14 원본도 보존했다.
main의 PR150/a15에 이어 PR149 exact536도 WSL1314통과/2건너뜀·Docker1310통과/6건너뜀·794파일 불일치0·
CI6개·두 SOURCE 재확인 후10:14 UTC main ca59458로 머지했다. 149·150 모두 운영 미포함이며
별도 자동 참조 core는 설계/개발 중·운영0이다. 최초 주차 콜드 지연과
전체 지도·철도·유가 상위 task는 닫지 않는다. [정확 증거와 남은 범위](reports/2026-10-27-flight4d-production-acceptance.md).
아래 기록의 미배포/다음 작업은 당시 이력이며 이번 성공으로 원래 실패를 삭제하지 않는다.

## 2026-10-27 — 저장 자동 매핑의 별도 backend API 후보 당시 이력

149와150을 포함한 main ca59458을 기존8파일 바이트·UI150 보존 검산과 함께 통합했다.
저장 입력만 계산하는 pure/DTO·DB 서비스와 backend GET/POST·OpenAPI를 연결했다.
ImportError RED1·API404 RED1 뒤 WSL 집중56개(pure11·기존25·실제PG11·새API8·기존API1)가 통과했다.
RC 잠금 대기 뒤 새 revision 거절·양방향 lease 배제·변경 FK 쌍만·수동 원문 보존·교환·
예외/취소/제약 실패의 원자 rollback과 no-op 쓰기0를 확인했다. Next proxy/UI·전체/CI/두 리뷰는
미완이며 실제 운영 영향/매핑 적용·저장 시간표 수용과 분리한다. 운영/provider/job 변경0이다.
[설계·남은 검증](reports/2026-10-27-rail-automatic-refresh.md).

## 2026-10-27 — 경의중앙선 복합 식별 표기 차이 후보 당시 이력

아래 후보 단계의 미완 게이트는 당시 기록이다. 위 정산의 최종 소스 검증·머지와 운영/FK/시간표 미완을 구분한다.

관측된 서울역823 원문과 KR/K4/P313 catalog의 기관·노선 표기 차이를 RED로 재현했다.
Forest의 복합 비교키에만 KR/K4 범위 별칭을 적용하고 정규화 뒤 양쪽 중복·다른 기관/노선·
manual 점유·번호 분기·raw 보존을 검증한다. WSL 인접4파일62통과/1건너뜀 뒤 음성3추가를 포함한
초기 매핑22통과, network=none의 Docker 집중65통과/1건너뜀을 확인했다. 추가 경계에서 별칭 모호성이
번호 fallback으로 우회되는 RED2를 재현해 해당 namespace에서만 거절하고 최종 매핑25통과를 확인했다.
앞선 집중 수치는 이 추가 보호 전 결과다. WSL/Docker 전체 backend·
전체 CI·두 리뷰·머지·운영 수용은 각각 별도이며,
직접 code crosswalk나 실제 시간표 성공으로 확대하지 않는다.
[세부 근거와 남은 검증](reports/2026-10-27-rail-composite-alias.md).

## 2026-10-27 — 주차 최초 UI와 전국 캐시의 추가 수용

3691 운영 배포의 별도 최초 Native375 분석은 HTTP200/12.971초, 후속 Firefox375는0.876초였다.
비행편365개 마커의14.767초 성공 응답을6초 client 제한이 버리는 결함을 재현해 PR147로 분리했다.
공개 HTTPS UI32의 성공은 이 별도 최초 Native 시나리오의 실패를 덮지 않는다.
새 baseline 이후 네 예약 run의 원본 저장→job 종료는105.370/86.421/95.672/87.484초였고,
최종14공항·58범위·232개 캐시가 최신 원본을 반영했음을 확인했다. 중간 계산 중 표본도 보존했다.
다음 한 작업은 PR147의 검증·머지·배포와 실제 늦은 성공 표시 수용이다. Weather는 정기 수집 자연 종료를
기다리며 교체·일정 복원·실제 지도 수용을 이어간다. 전체 철도·유가·지도 과제는 열어 둔다.
[추가 배포·최초 UI·전국 갱신 원장](reports/2026-10-27-parking-cache-rollout.md),
[철도 연결 읽기 조사](reports/2026-10-27-rail-flow-audit.md).

## 2026-10-27 — 최신3691 운영·공개 UI32와 자연 수집 갱신 수용

#141·#138·#139와 #144를 포함한 최신 main3691을 공식 배포했다. Forest18일정만
일시 중지·자연 drain 후 다섯 역할 healthy·schema35·API/admin full SHA·실제 CS a7 정본
read-only·설치 원본 해시를 확인했고 일정과 builder STOPPED를 복원했다. Weather/공용
plane은 그대로다. 공개 HTTPS UI32는90.054초에 통과했다(보호 GET401·소유 자원 정리 포함).
로그인 공통 dev.9의 실제 SSR/hydration 수용과 코드 CI·두 리뷰·머지를 완료했다.
첫 자연 run3080/2713b386의14공항44개와 김포24cache 관측 뒤, baseline 후의 자연
두 실행3082/3084와 새 김포10개·기본4metric24cache·6범위 갱신을 엄격 검산했다.
첫 비교 incomplete는 보존했고 실제 cron은5분/KST/RUNNING이다. 첫 CPU30초 시도는
이미 완료된 job이라 측정0회였다. 후속 자연 실행 중에는 고정 API/CS/공용 daemon의
실 counter36.10~36.14초 CPU·cache 포함 메모리 현재값을 관측했다. RSS·peak·전후 감소율과
개별 job 원인 귀속은 미확정이다. 다음 한 작업은 같은 조건의 효과 비교와 별도 주차 UI 성능 수용이다.
analytics 표시와 flight 대기 분리 후보를 기록했으며 이번 소스는 바꾸지 않았다.
[배포·UI·관측 원장](reports/2026-10-27-integrated-production-rollout.md). 아래 진행 중 절은 당시 이력이다.

## 2026-10-27 — Manager caller 합성 CI의 명령별 기한 검증 정정

최신 main의 registry 검증 기한60초를 #139에 합치면서 기존 회귀가15·30초만 허용해
CI가1실패/1273통과/2건너뜀으로 종료했다. 같은 실패를 격리 재현했고, 허용값 나열 대신
hostname15초·registry60초·show30초를 각 정확한 명령과 함께 검증하도록 고친다.
제품 코드·기한·응답 상한은 바꾸지 않는다. 새 정확 head의 CI와 두 리뷰를 다시 확인한 뒤
머지하며 원실패와 운영미배포 상태를 보존한다.

## 2026-10-27 — PR133의 역사적 배포 기록 복구

최신 main의 다른 문서를 보존하고 원 Draft133 `ec6b9ffcd00995d167c017821a920c4008cf0d22`의 미흡수5문서 내용을 옮겼다. 아래 2026-10-25 기록의 운영 소스는 PR129/main a93dfba이며 오늘의 새 Forest 배포·재수집 수용을 뜻하지 않는다. 원 run·검증·재개 실패와 ZIP 재사용 정정, 62분/30분 미달 과제는 [당시 원장](reports/2026-10-24-vadahub-ferry.md)에 보존한다. 이번 작업은 문서 복구뿐이며 운영 실행은 없다.

# 2026-10-27 — 주차장 배포 완료·자연 통계 갱신과 실제 성능 한계 확인

- `7f01b0133dad73843ce61444830b1020cfd32f0a`를06:59:52 KST에 배포했다.
  다섯 역할 healthy·schema35·Forest18개 원상복원·소유 builder STOPPED·공용 daemon RUNNING이다.
  전환 직전10,509개 상태를 보존했으며 이전 복구의10,476개 이후 새 artifact33개도 유지했다.
- 첫 상태 복사 실패에서는 새 CS의 `/opt/dagster` 부모 부재를 확인했다. 원본10,476개와
  이전 이미지를 먼저 복구하고21:31 UTC에18개 일정을 재개했다. umask077·없는 부모의
  격리 Docker 실패→수정과 두 독립 리뷰를 거친 뒤 새 실행의 공식 전환을 완료했다.
  중간 약15시간 관측 공백은 소급 복구됐다고 주장하지 않는다.
- 실제 Firefox/Chromium 주차 네 뷰/분석 네 탭과 지도 타일을 확인 중이다.
  최초 Firefox375 분석504·초기 유가지도30px 변화는 원본에 보존한다. 로딩 완료 뒤
  유가지도375는565px→목록→지도565px를 유지했고 Firefox 실제 타일·줌·출처 링크를 확인했다.
  최초 달력 opening20→21도 새 격리 Firefox1440에서 실제 통과했으며 과거 UNKNOWN을 덮지 않았다.
- 자연 run `901d48dc-95ad-486f-9cc8-33cbc936ee3e`는07:02:15→07:13:29 KST SUCCESS다.
  원본14공항44개·김포5개 저장 후 김포 기본 분석 캐시0→24행을 확인했다.
  원본 수집 약25초와 캐시 계산 약9분을 분리했으며 5분 주기를 넘는 성능 문제의 수정을 진행한다.
- Weather 수집은 자연 종료를 기다린다. 실제 모바일 작업면615px·상세 오버레이를 확인했지만
  마커 배치504와 정보 없는 상태의 구름 오표시를 찾아 별도 수정한다. 현재 수집·이미지 교체와 구분한다.
- [실행·복구·수용 원장](reports/2026-10-26-parking-production-rollout.md). T-PARK-01/02와
  전체 지도·철도·유가 후속은 완료로 바꾸지 않는다.
- 문서 PR142는 두 번 정리하고 상대 링크184개·공백 검사를 확인했다. Popper의 독립 리뷰는
  지적0개, James의 P2 세 건은 상세 단언의 async 오류·로그아웃/정리 증거·배포 상태의 시제 분리로 보완했다.
  새 baseline 이후 자연 run3023의 적재/캐시 갱신도 별도 확인했으나 파생 약395초는 성능 미완으로 남긴다.

# 2026-10-26 — instance path 정규성 경계 보강

- 선행 `//` 회귀1실패를 보존한 뒤 caller에서 거부했다. 최종 집중122개20.89초·Ruff 통과이며
  [이전121개와 새 경계](reports/2026-10-26-manager-host-instance-caller.md)를 구분한다. 실제 운영 변경은0이다.

# 2026-10-26 — Manager instance 정본 caller 구현, 운영 미실행

- 공식 remote 배포가 Manager show 네 필드를 검증해 기존 instance 환경변수에 전달하도록 연결했다.
  독립 경로/미준비 실패를 거부하고 cutover·교체·rollback 전에 같은 정본인지 다시 확인한다.
- 합성 집중121개20.42초·Ruff를 통과했다. 전체 앱/정확 lock·독립 리뷰2·두 호스트 effective
  mount/digest 운영 수용은 별도 미완이며 Draft 상태다. [상태와 한계](reports/2026-10-26-manager-host-instance-caller.md).
- Forest138/원본 dirty를 보존했고 설치·SSH·PG·build·서비스·수집은0이다.

# 2026-10-26 — Manager 호스트별 instance 소비 연동 설계

- Manager559의 읽기 전용 `dagster-instance-config show --json` 네 필드 계약을 외부 Forest
  공식 배포 caller에 전달하는 작은 후속 작업을 분리했다. n150 6 / Odroid 5의 기존 상한을 보존한다.
- [접점·실패 경계·검증 계획](reports/2026-10-26-manager-host-instance-caller.md)을 기록했다.
  제품은 아직 변경하지 않았고 기존138·원본 미커밋 변경을 보존했다.
- Manager 준비/CLI 최종 핀·파일 권한/동시성 계약 확정 뒤 구현한다. SSH·PG·build·서비스·배포 0이다.

## 2026-10-26 — 원본 JSON scalar 국소 후보 구현

Draft PR #138에서 `_plain_json` 정확 builtin 조기 반환6줄과 계약31개를 추가했다.
원본/후보 actual module31PASS, 교대3쌍 CPU 중앙값은 scalar79.1%/중첩25.0% 감소했고
JSON bytes는 동일했다. 함수 전용 합성 계량이며 전체 수집·ARM·RSS 개선을 주장하지 않는다.
구 로컬 provider import 실패와 추가 계량 검사 실수는 별도 보존했다.
[정확 범위·환경·미완 gate](reports/2026-10-26-plain-json-scalar-cpu.md).
두 독립 리뷰·정확 CI·live UI·머지·운영은 미완이며 과거 기록은 아래에 유지한다.

## 2026-10-26 — 원본 JSON scalar CPU 후보 준비

정확 builtin scalar만 조기 반환하는 `_plain_json`의 국소 후보를 격리 브랜치에서 조사한다.
[설계·검증 경계](reports/2026-10-26-plain-json-scalar-cpu.md). 현재 문서 초안뿐이며
함수 의미 대조·국소 계량·제품 변경·CI·live UI·운영 적용은 미완이다. 원래 관측 표본을
전체 수집 CPU 효과로 해석하지 않고 기존 실패·운영 기록을 유지한다.

## 2026-10-26 — 로그인 공통 dev.9 고정과 단위 검증

[채택 보고서](reports/2026-10-26-login-hydration-common-adoption.md)에 정규 tarball/source/무결성을 고정했다.
기존 dev.8 대비 archive의 로그인 JS·버전 metadata 두 파일만 바뀌고 기존 vendor는 남긴다. 앱 인증 구현·세션·배포 설정·CPU138/Manager139는 변경하지 않았다.
원 1FAIL/1PASS 뒤 앱 회귀2PASS, 잠긴 offline 재설치/전체frontend284PASS·타입·lint를 확인했다. 로컬 시험의 HTTP대역과 Root 소유 실제 Next/UI 검증은 분리하며 후자는 미완이다.

## 2026-10-26 — 공통 로그인 준비 경계 채택 설계

[채택 보고서](reports/2026-10-26-login-hydration-common-adoption.md)에 native POST /login 관측과 SSR·hydration 준비 경계만 기록했다.
Common47의 개발 산출물 채택은 기존 CPU/Manager PR과 별도이며 제품·운영은 아직 바꾸지 않았다.

# 2026-10-26 당시 — 공항 주차장 통합 릴리스 빌드·배포 진행

- 사용자 지시로 main `71a551ef7fa29957be018294363063e1870be011`의 빌드·배포를 시작했다.
  제품은 기존 수용 코드 `1e50dbc`와 같으며 현재 운영 `a93dfba`에서 갱신한다.
- 첫 실행은 운영 텍스트 63개의 CRLF/LF 차이를 사전 guard가 거부해 staging 전에 중단했다.
  내용 차이 0을 입증하고 shell exact·두 env strict를 유지한 새 `-r2` 실행을 두 리뷰어가 수용했다.
  비운영 39회귀를 독립 재실행했으며 원래 실행 기록은 보존했다.
- 운영 다섯 역할·이전 이미지·소스·schema `0035_ferry_reference`와 타 컨테이너 52개의 기준 상태를
  보존한 뒤 Forest 전용 제한 builder로 backend→frontend→admin 순서의 빌드를 모두 exit0으로 완료했다.
  `-r2`는 교체 전 계약 확인에서 중단돼 `UNKNOWN_NO_PAUSE_PERFORMED`로 종료했다.
  child 종료·일정 미중지는 확인됐으며 builder 원상복원이 미확정인 상태에서 원인과 후속 절차를 진단한다.
  실제 원인은 마운트 배열 순서 false guard였으며 수정 `-r3`의 비운영50개·두 리뷰 뒤 재개했으나 호스트 검증 exit2로 멈췄다.
  최초 내부 예외는 미확정이다. PR140은 내부 Manager 기한30→60초만 고쳐 WSL/Docker각107개·최종 두 리뷰·필수 CI를 통과했다.
  PR backend1203통과·2건 건너뜀 뒤 main `7f01b013`으로 머지했고 이 새 SHA의 정식 배포를 준비한다.
  빌더 정리 첫 실행은 살아 있는 Weather171의 G holder 경합으로 작업 전에 종료했다. 타 작업은 중지하지 않았다.
  기존 Weather 자식·잠금 종료 뒤 새 cleanup-r2가 05:56:29 UTC에 빌더 원래 STOPPED 복원을 완료했다.
  controller c59fe0a·비운영40개·두 최종 리뷰 PASS, 실제 정리 exit0·일정 변경0·fresh foreign53개와 Forest 보호 자료 전후 불변을 확인했다.
  아직 일정 중지·운영 교체·실제 새 UI/자연 tick 수용은 완료하지 않았다.
- [배포 실행·검증 원장](reports/2026-10-26-parking-production-rollout.md).

# 2026-10-26 — 공항 주차장 통합 코드 수용과 검증 인계

- SDK PR12와 Forest PR134·135·136의 검증 소스·CI·James/Popper 최종 코드 PASS와 머지를 정산했다.
  통합 코드 정본은 main `1e50dbc93a86818285a9de22a983d9fb5aa7fb9d`이며 예상 통합 tree와 전체 diff0이다.
  `/parking`의 네 뷰/분석 네 탭·기존5분 job의 분석 갱신·SDK 공동운항 보존을 [통합 원장](reports/2026-10-26-parking-admin-integration-acceptance.md)에 연결했다.
- 소비자 WSL1168통과/22건 건너뜀·exit0, PG1182통과/2실패/6건 건너뜀·exit1을 원본 그대로 보존했다.
  공유 pytest bytecode의 WSL `co_filename` 경로를 분리하고 같은 두 assertion을 pycache prefix만 격리해2통과시켰다.
  전체 PG 성공으로 바꾸지 않았으며 캐시 PR134의 독립 exit0/최종 건수 미회수도 별개로 남겼다.
- 실제 UI5 PASS/Firefox1440 첫 opening1 UNKNOWN, SDK 최초 실제6GET/473편과 최종 재생의 추가GET0·353마커를 구분했다.
  소유 PG·미리보기만 정리됐고 로그·원본·스크린샷은 보존했다. 로그 회수와 WSL/Docker pycache 경로 격리를 실패 패턴에 추가했다.
- T-PARK-UI-01의 코드 이식만 완료 아카이브로 이동했다. T-PARK-01/02의 자연 수집 시각/운영, 성능·공식 요금·실기기와
  Map 전체 소비자·철도·유가 등은 열린 상태다. 실제 배포/DB/instigator 기록은 변경하지 않았다.
- 기존 지도 현재 상태의 대기 문구를 Common46·Weather170·Forest132 최종 CI/두 리뷰·머지로 정정했다.
  중간268/272/190은 이력으로 두고 Map/다른 소비자·실기기·운영 후속은 [지도 원장](reports/2026-10-25-map-workspace-layout.md)에 유지했다.

# 2026-10-25 — 공항 Dagster 수집과 분석 캐시 연결 복구 진행

- 실제 job 두 번 실행 뒤 current5/기본 시계열80의 불일치를 정상·부분 성공 모두 재현했다.
  기존 job의 원본 commit 뒤 분석 갱신을 연결하고, 파생 실패 rollback·원본 보존·0건 정상 tick 복구를 검증한다.
- 캐시는 scope의 새 collected_at/10분 만료를 확인하며 재집계는 기존 airport advisory key를 쓴다.
  사전 리뷰의 실제 예외 종류 소실을 재현·보완한 뒤 WSL 집중102건/PG 전용1건 건너뜀과
  격리 PostgreSQL Compose122건, 기존 migration/check를 통과했다.
  WSL 전체·CI·두 독립 리뷰·운영 시각 대조는 아직 완료하지 않는다.
- [범위·실패 재현·동시 적재·검증 원장](reports/2026-10-25-parking-analytics-refresh.md).
  frontend·새 schema/provider·운영 수집/스케줄·빌드/배포는 변경하지 않았다.

# 2026-10-25 — 지도·목록 왕복의 검색 상태 보존

- James가 `fb423e4`의 버스 목록에서 검색어·전체 검색 선택이 지도 왕복 뒤 초기화되는 회귀를 확인했다.
  목록 내부 상태의 단위 실패와 실제 `서울`/전체 검색3행→왕복 후 빈 검색어의 브라우저 실패를 보존했다.
- 공용 목록 Panel만 `keepMounted`로 보존하고 목록 상세는 해당 view에서만 렌더링한다.
  숨긴 상세의 중복 마운트·추가 조회를 막으면서 기존 map Panel/SDK 재마운트와 활성 상세별 ref·초점 복귀를 유지한다.
  초기 숨긴 버스 검색의 연결 요청0회, 왕복 뒤 추가 catalog/연결 요청0회·검색어/전체검색/3행·보이는 초점을 확인했다.
- WSL2 타입/lint0·38파일275단위와 Chromium/Firefox 375/1440px 핵심4개를 통과했다.
  초기 개발 모드의 catalog 효과 재실행을 고정1회로 가정한 fixture는 초기 요청 수를 기준으로 왕복 증가0회를 검사하도록 고쳤고,
  실제 검색어 소실 실패를 별도로 재현했다. 숨긴 Panel DOM 보존에 맞춰 geometry locator만 활성 stage로 좁혔으며 치수·카메라 단언은 유지했다.
- 배편 검색/비교 유지·상세/주소/SDK 등 영향 회귀와 새 CI/Docker·독립 재리뷰는
  [PR132](https://github.com/digitie/kor-travel-transport/pull/132)에서 정산한다. 이전 `fb423e4`의273단위/116브라우저 결과는 새 소스의 최종 통과로 이월하지 않는다.

# 2026-10-25 — 공항 주차 분석용 항공편의 공동운항 조회 복구

- KAC 실제 공개 100행의 `fid` 공유를 SDK 중복 오류로 거부하던 원인을 분리했다.
  SDK PR12의 `(fid, flight_id)` 식별·공동운항 교차 검증을 소비하고 실제 중복/페이지 guard는 유지한다.
- 실제 SDK 김포 하루 조회는 재시도/redirect 없이 GET6회·473편을 완료했다.
  추가 외부 호출 없는 기존 API 재생은353마커·편명473개와 방향/예정시각 다중집합 일치를 확인했다.
- 이전 pin의 정상3사례와 최초0a 후보의 요청 공항/방향 API3사례 RED 뒤 최종d6 pin의 집중21개 GREEN을 확인했다.
  SDK의 요청 공항/방향 P2를 shared validator에서만 수정했으며, 최종 SDK의 실제473행 재생은 추가외부GET0이다.
  [계약·회귀·실제 수용 범위](reports/2026-10-25-parking-flight-codeshare.md).
  최초후보 전체 실행은 소유 검증 후 대체·보존했으며, 최종 전체·CI/두 리뷰·SDK main 포함 확인은 PR에서 정산한다.
  운영 수집/빌드/배포는 변경하지 않는다.

# 2026-10-25 — James 재리뷰의 실제 목록 표시 건수 보완

- `7014ce4` 사전 재리뷰에서 검색 전 숨긴 도시철도 역/버스 터미널이 목록 건수에 포함되고,
  항구61개 중60개만 렌더링해도61건으로 표시되는 P2를 확인했다. 기본 place행0/건수1의 단위 실패와
  Metro·고속/시외버스0/1·항구60/61 브라우저 실패를 보존했다. 첫 Metro 준비 조건은 접힌 필터의 숨은 option
  locator 오탐이어서 실제 catalog 조회 완료를 count1로 확인한 뒤 같은0/1 실패를 별도로 재현했다.
- 숨긴 기본 장소는0개로 세고 각 custom 목록의 실제 후보 행 수를 전달한다. 버스는 가까운 터미널과 출발/도착 검색의
  렌더링 행 수만 더하며, 자식의 안정된 count setter로 검색·연결 결과·언마운트를 반영한다.
  항구는 상위60개 표시 제한과61개 전체 검색 결과 안내를 구분한다. 비교 최대5개·조회 모집단·지도 마커 수는 유지했다.
- 일반철도는 기본 place행과 빈 안내, 고속도로는 기본 place행과 전체 소통 구간 목록이라 기존 합산 계약을 유지했다.
  WSL2 타입/lint0·38파일273단위를 통과했다. 확대한 양 브라우저 영향 회귀와 새 CI/Docker·독립 재리뷰의
  최종 결과는 [PR132](https://github.com/digitie/kor-travel-transport/pull/132)에서 정산한다.

# 2026-10-25 — 지도 작업면 사전 리뷰의 항구 상세·목록 건수·철도 빈 검색 보완

- PR132의 `83cf7f1`에 대한 James/Popper 사전 리뷰에서 좌표 없는 항구의 상세 진입 소실과 목록 건수0,
  도시철도·일반철도의 정상 빈 검색 안내 소실을 확인했다. 수정 전 브라우저 실패를 별도 보존했다.
- 비교 checkbox와 독립된 상세 버튼을 추가해 좌표가 없거나5개 비교가 찬 뒤에도 전화·주소·시설·출처를
  공용 상세에서 읽도록 했다. 필터된 custom 목록 수만 전달하고 지도 좌표 수/추가 feature 수와 합산하지 않는다.
- 철도 목록은 조회 중·실패에는 해당 상태를 유지하고, 성공 뒤 조건에 맞는 역이 없을 때만 normal flow의 안내를 표시한다.
  도시철도 재조회는 이전 실패 상태를 해제한다. 실제 역 행이 있을 때 안내가 첫 행을 덮지 않는 회귀도 확인했다.
- WSL2 타입/lint0·38파일272단위와 Chromium/Firefox 375/1440px 수정 경로16개가 통과했다.
  초기 브라우저 fixture의 로딩 문구 차이와 검색어가 실제 항구명에 포함된 오탐은 제품 실패와 구분해 보존했다.
  `83cf7f1`의268단위/190브라우저·실제 API/타일 증거를 새 후보의 최종 통과로 합산하지 않는다.
- 새 후보의 영향 경로 검증·Docker·CI·두 독립 재리뷰는 [PR132](https://github.com/digitie/kor-travel-transport/pull/132)를 정본으로 정산한다.
  [재현·수정·증거 경계](reports/2026-10-25-map-workspace-layout.md). backend/API·DB·공용 패키지·운영 빌드/배포는 변경하지 않았다.

# 2026-10-25 — 공용 지도 작업면 9경로 적용 진행

- 79d9630의 전체 작업면114개는 통과했으나 실제 SDK9/10 결과에서 viewport 재조회 표시의4px 차이→resize→중심 이동을
  재현했다. 공용 건수 badge를 조회 중에도 그대로 재사용하는 한 줄로 치수를 유지했다. 초기 viewport 응답 대기도 같은
  실패여서 초기 pan 준비 문제로 덮지 않았다. 보류 API·응답 후 실제 중심/geometry 단언을320/375/문자200%에 추가했다.
- 실제 묶음659의 computed z3이 SDK corner z2보다 높았고 앱 z6은 legacy layer라 적용되지 않았다. fixture도 실제 묶음을
  zoom/출처 중앙에 겹쳐 computed[2,2]/hit=false를 재현한 뒤 기존 z6/coarse44 규칙만 unlayered 영역으로 옮겼다.
  현재 후보의 WSL 타입/lint·268단위와 실제 SDK16개는 통과다. 기존 전체여정24·작업면114·CI/James/Popper는 별도 마감한다.
- PR132의 첫 후보78efe는 전체 작업면112개 중110개 통과/초점2개 실패였다. 목록→지도 전환 중 공유 ref를 이전 Panel이
  비우는 원인을 새 단위 실패로 재현해 map/list ref를 나눴다. PC 공항 select→모바일 접기→상세 닫기의 숨은 opener 반환도
  브라우저 실패로 재현해 가시성 검사를 추가했다. 같은 자동 초점/주소/Escape 단언으로 양 브라우저8개를 확인했다.
- 네이티브78efe 검증의 stage y259·SDK zoom29px·출처 마커 침범을 반영해 지도 전용 모바일 여백20px를 줄이고
  coarse zoom44px와 지도 내부 control stacking을 보완했다. 실제 엔진/주입 타일에서 y239/h565·44×44·출처 hit=true를 측정했다.
- Common a74ac80/정규 vendor71d9f6ce를 고정한 현재 후보는 WSL 타입/lint·36파일268단위 통과다.
  전체9경로/실SDK의 최종 수용, Docker/CI와 James/Popper는 [PR132](https://github.com/digitie/kor-travel-transport/pull/132)를 정본으로 별도 마감한다.
- 머지된 PR131/main `c027ace` 위에서 Common dev.8을 고정하고 교통/유가/고속도로/철도/도시철도/버스/공항/배편의
  9개 지도에 동일 작업면·접는 필터·공용 상세 슬롯을 연결했다. 지도 전용 shell의 남은 높이를 전달하고 중복 고정 높이를 제거했다.
- 검색 결과를 목록으로 옮기고 시간표/비교는 후속 문서 흐름에 보존했다. 공항 기본 주차/항공편 우선순위, 배편 최대5선택,
  외부 places의 자체 API 금지·highway detailKey·Escape/열었던 컨트롤 복귀·지도 카메라 왕복을 유지하는 범위다.
- WSL 타입/lint·36파일265단위를 확인했다. 첫 비유가 fixture48개와 주입 raster 타일의 실제 SDK 카메라8개는 초기 결과다.
  가로/문자200% 잘림을 재현해 같은 DOM의 명시 확장·유가 단위/시각 압축·선택 시 범위 접기를 보완했다.
  이후267단위와 Chromium 핵심4개·출처popup resize2개·확장anchor/배편5선택10개는 중간 결과이며 최종 핀 전체 수용으로 세지 않는다.
- 최종 Common `f15511a2`/vendor `866aca74…`에서 WSL 타입·lint·267단위와 Chromium/Firefox 핵심10개를 확인했다.
  전체9경로·기존여정/유가·실SDK·Docker/CI/두 독립 리뷰는 아직 마감하지 않았다.
- [후보·전후 치수·증거·남은 게이트](reports/2026-10-25-map-workspace-layout.md). backend/API·DB·운영 이미지 빌드/배포는 변경하지 않았다.

# 2026-10-25 — 공항 주차장 관리자 뷰 이식

- parking-radar의 현황·분석 4탭·과거조회·요금계산을 정본 소스에서 재사용해 관리자 `/parking`에 연결했다.
  공항/주차장 선택·15초 저장 상태 확인·방문한 탭 상태를 유지하며 기본 현황은 분석 API를 조회하지 않는다.
- 내부 `file:` 패키지와 관리자 단독 설치 경계를 정하고, 인증 GET 네 경로와 origin·JSON·4KiB 제한의 요금 계산 POST만 연결했다.
  공개 앱 네 라우트는 유지한다. 공항·주차장 query로 항공편과 왕복하며 수집 이력과 실제 공항 수집 job 실행 목록을 연결한다.
- 두 번째 요금 주차장 초기화·KST 09시 기본값 오류를 WSL에서 먼저 재현해 수정했다. 실제 브라우저의 분석 폭26px과
  375px/200% 달력 범위 이탈도 재현했다. 빈 자료 `—`와 실제0대 관측을 구분하고 오래된 관측·미지원·실패를 유지한다.
- WSL 공개 앱137개·타입·웹 빌드, 요금 KST/UTC6개와 관리자 단독 설치와 최신 main 위282개·타입/lint·웹 빌드를 확인했다.
  양 브라우저26개·coarse4개를 통과했으며 정상 빈 공항의 무한 pending과 분석 초기 빈 안내도 재현·수정했다.
  최신 main 위 코드4007a9d의 저장소 설정30개·Turbopack 개발375px1개도 통과했다. Docker/CI/두 독립 리뷰를 마감 중이다. 중간 통과와 최종 수용은 [원장](reports/2026-10-25-admin-airport-parking.md)을 따른다.
  운영 이미지 빌드·배포·DB/수집 변경은 하지 않았다.
- 독립 James의 d6aab36 리뷰 뒤 선택 조회/배경 갱신의 영구 로딩과 갱신 잠금 소유권을 실제 Promise 순서로 재현·수정했다.
  coarse320 달력 넘침·월 이동44px와 스크롤된812px 화면의 첫날 조회→달력 이동도 재현했다.
  열린 picker 동안 결과 높이만 예약하고 다른 범위 값은 숨기며, 빈값/오류·닫기까지 검증했다.
  후속 WSL 공개142개·관리자 단독 설치282개/타입/lint/웹 빌드, 전체34UI와 개발coarse2개는 새 소스의 증거다.
  이전 Docker282/137은 기존 소스로 보존하고 새 Docker/CI·두 재리뷰·실자료 대조는 PR135에서 정산한다.
- 7d42의 부모 Docker에서 기존 60ms 실시간 주기 시험이 상태 조회1회로 실패했다. 90ms 이벤트 루프 정체로 같은 실패를
  재현한 뒤 해당 시험만 기본15초×2 가상 시계/act/화면·timer 정리로 보완했다. 제품·lock·vendor·브라우저 시험은 동일하며,
  후속 WSL와 작성자 1CPU/network-none Docker의 공개142개·테스트 타입을 통과했다. 부모 독립 게이트는 새 커밋으로 다시 정산한다.

# 2026-10-25 — 관리자 UI 작은 수정 첫 묶음

- Weather와 병렬로 Forest의 공용 토큰 navy/dark 연결과 단일 stage 테두리, 유가 상부 요약·선택 상세 압축,
  주소/출처 팝업, 실가격 추이 우선·가정 계산 접기를 적용했다. 서버 집계/기존 API와 Common dev.7은 유지한다.
- WSL2 Linux Node에서 타입/lint·첫 후보 Vitest250개를 확인했다. 육안에서 요약이 초기화 오류를 가리던 회귀는
  오류 영역 전달로 수정했고 관련 단위17개·최종 단일 실행의 Chromium/Firefox fixture UI22개(유가18·기존 삽입 도시철도4)를 확인했다.
- 추가 지연 점검에서 가격은 첫 화면에 보이지만 하단 경고는 509/571px 떨어진 문제를 확인했다. 가격 바로 아래에
  `갱신 지연`/가격 갱신 시각을 붙이고 통계 세대 기준·개별 가격 관측 시각을 구분했다. 판매 여부 설명은 `i`로 옮기고 목록 경고는 유지했다.
  James의 coarse 선택창30px/재조회 시 팝업 초점 소실 P2도 재현·수정했다. 최종 WSL 타입/lint·Vitest258개와
  Chromium/Firefox fixture32개를 확인했다. 기존 메뉴 fixture는 클라이언트 KPI 확인 후 클릭하도록 순서만 보강했다.
  실제 타일/운영 API·운영 이미지 빌드/배포는 실행하지 않았다. 최종 CI/독립 리뷰는 PR 정본을 따른다.
- `606f582`의 James 사전 차이 리뷰에서 가격 있는 장소와 빈 통계가 함께 오면 지연 경고가 사라지는 경로를 찾았다.
  유효/빈 가격 갱신 시각의 단위 실패2건을 재현하고 정상 응답의 가격 상태를 통계 항목 존재와 분리했다.
  통계 없음·조회 중/실패의 이전 상태 숨김을 유지했다. WSL 타입/lint·Vitest263개와 Chromium/Firefox fixture36개를
  단일 실행으로 다시 확인했다. 해당 후보의 CI·최종 독립 재리뷰를 통과로 세지 않는다.
- [범위·검증·미완 항목](reports/2026-10-25-admin-ui-compact-batch.md),
  [PR131](https://github.com/digitie/kor-travel-transport/pull/131).

# 2026-10-25 — 웹·Android/iOS 이용 흐름 조사와 개선 설계 문서

- 오피넷·로드플러스·지도/내비·철도/도시철도·버스·공항·날씨 앱의 공식 설명/공개 화면/후기를 조사했다.
  직접 관찰한 정적 화면·개별 후기·코드·운영 미검증을 구분한 [조사 보고서](research/2026-10-25-mobility-ux.md)를 작성했다.
- 기존 admin 구조를 유지하면서 Map 공용 외곽·프로젝트 톤·유가 추이/조건·역→시간표·주차 이력/분석·상호 연결을
  보완하는 [설계·작업·수용 계획](design/2026-10-25-mobility-improvements.md)을 작성했다. 새 진단 콘솔은 설계 범위가 아니다.
- 주차 job 부재가 아니라 수집 경로별 분석 갱신 차이, 이미 존재하는 overlay·품질 flag·서비스 이력을 확인했다.
  실제 운영 원인 확정·기능 수정·DB/스케줄 변경·빌드/배포는 수행하지 않았다.
- 사용자 지시의 문서 한정 예외: 두 차례 정리·독립 적대 리뷰 1명 후 CI 결과를 기다리지 않고 머지한다.
  두 차례 정리·Popper 1명의 Weather P2 수정·재검토 PASS(잔여 지적 없음)를 마쳤다.
  [검토 기록](reports/2026-10-25-mobility-design-review.md), [Transport #130](https://github.com/digitie/kor-travel-transport/pull/130),
  [Weather #168](https://github.com/digitie/kor-travel-weather/pull/168). 문서 작성/검토만 완료 처리하고 기능 작업은 백로그에 남겼다.

# 2026-10-25 — VadaHub 배포·실수집·공개 화면 수용

PR129/main a93dfba를 배포하고 native run c8b70929-ba1a-4528-a662-b9b744f4bb9d의
SUCCESS·643건 저장을 확인했다. 오늘 정기 실행도 성공했고 공개 배편 화면375/1440px·
검색·출처·기존 인천 시간표·로그아웃과 release SHA 확인이 통과했다.
5개 역할 healthy·schema0035·공유 volume·18개 instigator 복원·공용 plane 불변도 재확인했다.
최종0198e5d의 CI1179·관리자248·웹130, Docker1175와 James/Popper 독립 수용을 기록했다.

Buildx 조회 옵션과 archive CRLF/LF 캐시 차이로 교체 전에 중단·재개한 실제 절차 및
749개 파일 bytes/실행 비트 정렬 증거는 [운영 원장](reports/2026-10-24-vadahub-ferry.md)에 둔다.
유가 export200도 유지한다. 새 지연이 적용된 전국 수집은 오늘 약62분이어서30분 성능 목표는
완료로 처리하지 않고 T-OPINET-30에 남겼다.

# 2026-10-24 — VadaHub 배편 통합 진행

최신 배포 요청을 받아 SDK4bc0164의 항로·시설·공식터미널을 원천별로 연결했다.
실제 공개643행과 부분 실패/취소의 성공본 보존·누락만 재개하는 WSL90개 검증을 통과했다.
DB 조회 전용 API·출처/시점/결측 상태·검색/페이지 UI와 migration0035를 추가했다.
최종 검증·리뷰·머지·배포는 [원장](reports/2026-10-24-vadahub-ferry.md)에 기록한다.

WSL PostgreSQL 전체1171개/2skip과 관리자246개·기존 웹130개/Docker130개·실제
375/1440px2개를 확인했다. 실제 Dagster 합성 실패에서도 정상3개 commit·native Failure·
orchestrator ID 연결을 검증했다. Docker가 lock을 무시하던 의존성 설치를 고정 export로
바꾸고 GDAL native 층을 소스 변경 캐시와 나눴다. 운영은 아직 교체 전이며 최종 수용은
[PR129](https://github.com/digitie/kor-travel-transport/pull/129)에 이어 기록한다.

독립 리뷰에서 James의 전화번호·조사연도 검색 누락, Popper의 이전 원천 오류 뒤 DB 저장만
실패했을 때 정상 ZIP 재다운로드, 실패 기록 오류가 원래 취소를 가리는 P2를 재현·수정했다.
최근 ZIP을 먼저 파싱·검증하고 실제 불량일 때만 다시 받으며 종료 기록 오류에도 최초 취소를
보존한다. 저장 오류·종료 기록의 rollback/get/commit 실패 주입을 포함한 집중 회귀14개를 통과했다.
최종 수정 SHA의 CI·Docker·독립 재리뷰와 운영 수용 결과는 PR129에 기록한다.

## 2026-10-24 — 일부 목록 조회 상한 안내 복구

- 독립 UI 리뷰의 목록 상한 누락을 수정한다. 목록 모드의 현재 선택 응답이 `truncated=true`일 때만 기존 건수 옆 안내 버튼으로 해당 종류·상한을 확인한다. 긴 상시 문단·중복 건수·지도 안내는 추가하지 않고 API 조회도 늘리지 않는다.
- [검증과 범위](reports/2026-10-24-list-truncation-notice.md). 원본/운영 배포 작업 트리는 보존하고 별도 feature에서 검증한다. 최신 main PR126을 통합하고 목록 추가 건수·focus·controlled view를 보존했다. 관리자 248건·타입·lint·build·backend 계약11건 PASS이며 통합 exact CI·두 리뷰·schema0034 운영 UI/배포는 대기다.

# 2026-10-24 — 이용 목적 중심 교통 관리자와 모바일 지도 점검

- 최종 실행 소스 `19cabb8d602643ee77515169276bc0c47532b84f`의 CI40058502811에서 backend1108개·2skip,
  기존 웹/관리자 UI가 모두 통과했다. James(화면/포커스)와 Popper(DB/호출 보호/운영)의 독립 최종 리뷰에서
  잔여 P0/P1/P2는 없다. WSL 관리자243·ITS6·관련 회귀25(1skip), Docker 관리자243·PG집중24도 통과했다.
- 순수 UI는 PR127/main34f8fab이며 통합 담당이 빌드한다. Common PR45와 krits PR4도 main에 머지했다.
  신규 API/ITS는 schema0034와 함께 소비해야 하며 이 작업에서 운영 API·DB·수집기를 교체하지 않았다.
- WSL 종료로 중단된 로컬 전체 검사는 성공으로 세지 않는다. Docker 전체 검사도 새 QA DB의0034 migration을
  먼저 적용하는 순서로 보완했다. 전국 버스 전체 연결/미확인 터미널 좌표와 실제 운영 수용은 미완료다.

- ITS 선택 노선 경로/속도는 `python-krits-api`에서 검증하고 API/지도/목록/상세로 연결했다.
  실제73도로·경부361경로와375/1440px UI2개, 관리자235개·ITS/철도/startup17개 PASS다.
- GeoJSON worker 영구 pending을 재현해 Map의 worker/shared 배선을 재사용하고 Docker public 복사를 보강했다.
- 추가 사용자 지시로 순수 UI는 별도 서브에이전트가 기존 운영 API 호환분을 선별해 먼저 검증·배포한다.
  기존 통합 배포가 진행 중이면 겹치지 않으며 ITS API·schema·수집기 배포는 분리한다.

- 홈·메뉴·운전자 통계·철도/버스/공항 이용 흐름을 재구성했다.
- TAGO 승인 키로 실제 일반철도 시간표를 확인하고 정상 응답 캐시를 추가했다.
- KRIC 시설 파서/실패 격리와 코레일 공개 역 안내를 provider SDK에 연결했다.
- 제목 옆 안내 버튼·모바일 접는 메뉴·지도 우선 배치·주소/작업 실행 링크를 추가했다.
- 검증 결과와 전국 연결/선형 지도 등 미완료 수용은 [기록](reports/2026-10-24-forest-user-journeys.md)에 둔다.
- 통합 담당이 빌드/배포하므로 이 작업은 운영 컨테이너·DB를 교체하지 않았다.
## 2026-10-24 — 기존 API 호환 UI main 머지 완료

순수 UI PR127은 main `34f8fab120dc5013a74c4b8759883e8357ba86e9`에 머지했다.
빌드 담당이 이 SHA로 진행하도록 본인 후보 빌드를 정상 취소하고 잠금을 해제했다. 운영 컨테이너 변경은 없다.
[검증·범위](reports/2026-10-24-ui-first-release.md).

## 2026-10-24 — 공통 지도 작업면 채택 후보

Map 기준 필터/종류 아이콘/보기 탭/건수+실제 좌표·줌/지도 위 상세를 common dev.7로 연결했다. 교통지도 안내 문단을 사용자6번에 따라 삭제했다. Forest225·공용54·반응형UI2 PASS, 독립 리뷰 반영. Firefox 운영 실제 타일·확대 PASS를 정산했다. 배포용 빌드는 사용자 지시로 중단했고, [6~11번 개선](forest-user-journeys-2026-10-24.md)을 이어간다. [검증](reports/2026-10-24-shared-map-ui.md).

## 2026-10-24 — Firefox VWorld 타일 긴급 수정

Firefox에서 타일 0건을 재현하고 라이브러리 원본의 비표준 protocol→HTTPS 변환을 고쳤다.
web1.0.1·정확 source pin·lock을 채택하고 Firefox 실제 타일·확대 회귀를 추가했다.
사용자가 현재 운영 호스트의 관리자 웹만 교체하도록 승인했다. [검증·배포 기록](reports/2026-10-24-firefox-vworld-tiles.md).
## 2026-10-24 — 오피넷 수집·저장 재개 보완 중

main PR126/fbdcd98의 ITS·철도·schema0034를43b20f1에 일반 merge해 보존했다.
작업트리 갱신과 겹친 집중 검증은 부분 결과를 폐기한다. 새 provider 의존성을 uv.lock에
맞추고 자체 테스트 DB만0034로 전진한 뒤 고정 archive·새 이미지로 다시 검증한다.
운영 DB·컨테이너·스케줄은 변경하지 않는다.

43bde97 전체 CI1140 PASS/2 SKIP 뒤 James 공식 리뷰는 지적 없음, Popper는 저장 잠금의
연속 timeout이 자기 실행 종료까지 롤백하는P2를 재현했다. 부모는 원래 취소가 후행
DB 오류로 바뀌는 경계도 추가 재현했다. SQLite4 FAIL/4 PG SKIP, 실제 PostgreSQL의
독립 잠금 보유를 포함한8 FAIL을 확인하고 b089c26에서 실행 종료를 먼저 확정한다.
source 잠금·후속 성공 fencing은 유지하며 원래 오류/취소를 보존한다. PostgreSQL8 PASS,
완료 결과의 provider 재호출0·예약 유지·잠금 해제 뒤 저장 재개를 확인했다.
최종 집중 회귀·Docker·UI·전체 CI·두 독립 재리뷰는 PR123에서 정산한다.

main의 UI 선행 머지를 통합한 f1d13b7 전체 CI는1139 PASS/2 SKIP/1 FAIL이었다.
실패는 이미1.0.1로 갱신한 VWorld web tarball을 기존 backend 계약 테스트가1.0.0으로
기대하던 불일치다. WSL에서1 FAIL을 재현하고 기대값만 정합해 해당 모듈11 PASS를 확인했다.
수집 runtime·provider·UI 패키지 고정은 바꾸지 않으며 최종 전체 CI·두 리뷰는 PR123에서 정산한다.

사용자 최종 지시로 배포는 대기하고 다른 에이전트의 일괄 배포에 인계한다.
운영 staging·빌드·컨테이너·instigator 변경은0이다. [배포 인계](reports/2026-10-24-opinet-deployment-handoff.md)에
최종 provider·코드 SHA·volume·원래 스케줄 상태 미확정·검증 경계를 정리했다.
후속 사전 리뷰에서 pending 확인 뒤의 작성자 경합과 완료 결과 반환 전 취소/오류가
다른 실행의 저장 성공을 덮는 두P1, unhealthy busy 설명 누락P2를 재현했다.
실제 SQLite sidecar의 양쪽 경계와 실제 collector.complete 후 취소/오류를 포함해
수정 전9 FAIL/6 PASS·수정 후15 PASS다. 외부 요청 없는 claim만5필드 비교 뒤 복원하고
새 성공을 fencing한다. busy1초 반복도 재현·보완했다(수정 전1 FAIL/6 PASS).
코드7d254cc의 집중 SQLite141·PostgreSQL141 PASS이며 최종 Docker·CI·두 리뷰는 PR123에서 정산한다.

사용자 장애 제보로 실제 run1645의 브라우저 약3시간 뒤 최신 가격 SQL timeout·전체
롤백과 이후 skipped/SUCCESS를 확인했다. 두 서브에이전트는 전국 순차 조회와 불필요한
읍면동 탐색·호스트 CPU 경쟁·운영 INFO 필터 누락을 조사했다. Provider 영속 체크포인트,
완료 결과 저장 재개, RETURNING 기반 최신 유가 묶음 갱신, 시작 기준 실패 예약과 가린
진행 로그를 구현·검증 중이다. [상세 점검과 미완 검증](reports/2026-10-24-opinet-resume-review.md).
추가로 사용자의30분 목표·랜덤성 유지 요청을 받아 provider의 기본 조작 대기를
초기0.05~0.15초에서 최종 요청의0.15~0.85초 무작위로 조정하고 시군구 정상 자동 POST의 중복 조회를
제거했다. 문서 완료와 지역·탭 검증은 유지하며 image/font/media만 제외한다.
최종 provider166dc6d의 WSL340 PASS·Chromium26 PASS·mypy PASS를 확인했다.
실제 운영 전국30분 수집은 아직 확인하지 않았다.
사전 적대 리뷰에서 fixture/disabled 미수집의 SUCCESS와 fresh/재개 저장 경합의 tick 여유
누락을 추가로 재현·수정했다. 만료 예약의 저장 실패1초 반복도 기본 간격 backoff로 줄였다.
실제 service/Dagster·경합·backoff 집중20 PASS이며 최종 전체 검증을 다시 수행한다.
후속 리뷰에서 정상 체크포인트 소유권 경합이 기존 원천을 실패/stale로 오염시키는P1도
재현했다. Provider는 실제 SQLite BUSY/LOCKED만 typed 오류로 구분하고 앱은 경합 시
기존 성공·오류·예약을 보존한다. 실제 파일 잠금과 PG 회귀를 포함한 집중125 PASS다.
후속으로 Playwright 요청 라우팅이 JS·CSS 캐시를 끄는 것을 로컬 HTTP 서버와 실제
Chromium으로 재현했다. Provider PR27 ce801cd는 CDP의 Image·Font·Media만 차단한다.
초기 GET·동일 페이지 POST2회의 JS·CSS 최초1회 다운로드·가격 fetch·스타일·스크립트와
진행 중 차단의 페이지 종료 경합을 검증했다. Provider346 PASS/4 live SKIP·coverage93.93%·
mypy PASS다. 앱은 이 SHA를 고정하며 WSL127·Docker PG127 PASS, 최종 CI는 진행 중이다.
격리 PG 합성40000행은 실제 수집 서비스 저장13.531초·동일 완료 결과 재개0.026초였고
브라우저 호출은1회다. 운영 성능과 전국30분을 증명하는 수치로 해석하지 않는다.
main50537f6의 npm 보안 갱신을 통합한 프론트엔드 WSL130·Docker130·두 build를 확인했다.
후속 사용자 요청으로 최종 클릭별 지연을150~850ms(평균500ms)로 조정한다.
독립 Popper 리뷰의 CDP 무응답 종료 정체P1을3경로에서 재현하고5초 정리 상한으로 보완했다.
수정 전3 FAIL, 수정 후 무응답·종료·랜덤 지연 집중7 PASS다. 최종 전체·pin·CI는 다시 검증한다.
최종 provider95b6eec는349 PASS/4 live SKIP·coverage93.94%·mypy PASS이며 앱 pin·lock을
갱신했다. 최종 CI와 독립 재리뷰·운영 수용은 진행 중이다.
정리 timeout이 원래 취소·인증 오류를 덮는 후속P1도6경로에서 재현했다. 원래 예외를
보존해 반복 수집기가 취소 후 대기로 돌아가지 않도록 수정했다. 실제 run_forever의
오류callback0·cancelled=true3경로를 포함한 provider f58a879는355 PASS/4 live SKIP·
coverage93.96%·mypy·CI5개 PASS이며 최종 두 리뷰를 다시 확인한다.
f58a879 최종 James/Popper 독립 재리뷰 P0/P1/P2 없음으로 PR27을 머지했다. Popper의
추가9개 probe도 취소·인증·요청 제한 오류 보존과 바깥 종료 도달을 확인했다.
같은 provider의 앱 최종 집중 PostgreSQL128 PASS·uv lock check PASS다.

## 2026-10-24 — 여섯 프로젝트 npm 보안·버전 정합

- 이 저장소의 기존 프론트엔드/공용 테스트 355개와 타입·린트·빌드 PASS. [버전·예외·검증 범위](npm-security-alignment-2026-10-24.md).
- 직접/전이 npm 의존성과 잠금 파일을 갱신하고 여섯 프로젝트의 공통 버전을 맞췄다.
- 호환성 예외·미수정 상류 권고·검증 범위는 [정합 기록](npm-security-alignment-2026-10-24.md)을 따른다.
- 소스·잠금 파일 정합과 WSL 검증을 완료했다. 최종 CI·두 독립 확인·N150 후보 UI 게이트와 머지 상태는 [PR](https://github.com/digitie/kor-travel-transport/pull/124)에서 정산하며 통과 확인 전 머지하지 않는다.

## 2026-10-24 — Next.js 16.4.3 보안 의존성 갱신

- parking-radar의 Next.js 16.3.2와 운영 관리자 앱의 Next.js/eslint-config-next 16.3.5를 모두 `16.4.3`으로 정확히 고정하고 각 잠금 파일을 재생성했다.
- 앱 코드와 API 계약 변경 없이 package.json·package-lock.json의 Next.js 및 해당 전이 의존성을 갱신했다. 관리자 앱의 새 Compiler 규칙은 기존 오류가 있는 두 파일에만 한정해 비활성화하고 기존 Hooks 규칙과 다른 파일의 설정을 유지했다.
- WSL Linux Node 22.22.2에서 parking-radar 기존 테스트 130건·build PASS, 관리자 앱 기존 테스트 225건·lint(오류 0/기존 경고 1)·type-check·build PASS. 다섯 Next.js 앱의 manifest·잠금 파일·env/SWC 버전과 audit Next 항목 0을 전수 대조했다.
- WSL Docker에서 실제 프론트엔드 이미지를 새로 빌드하고 `docker compose -p next1643-forest run --rm --no-deps frontend npm run test -- --run` 130건 PASS. 백엔드 전체 WSL·Docker 재검증은 미완료다. 기본 backend 이미지의 `/scripts/validate-deploy-host.py` 경로 누락으로 수집 오류가 발생했다. 읽기 전용 `/workspace` mount로 수집 경로를 보완해 추가 실행했지만 전체가 끝나지 않았고, 이번 프론트엔드 검증 종료 시 소유한 장기 실행만 중단했다. 최초 오류·중단을 PASS로 세지 않는다. 백엔드 제품 코드는 변경하지 않았으며 전체 CI와 운영 UI는 별도 게이트다.
- 같은 시점 `npm audit` 전체 보고: 총 16→14건, critical 2→1건. `next` 항목은 제거됐지만 다른 패키지 취약점은 남아 있다. 강제 자동 수정이나 요청 외 major 의존성 갱신은 하지 않았다.
- 운영 관리자 앱도 새 Docker builder 이미지에서 최종 Vitest 225건 PASS. 첫 wrapper는 실행 중 파일 갱신으로 불필요한 끝부분 명령 오류가 났으므로, 같은 최종 이미지에서 직접 재실행해 종료 코드 0과 225 PASS를 확인했다.
- 운영 관리자 앱의 `npm audit`은 별도로 총 8→6건, critical 3→2건이며 Next 항목 0이다. parking-radar의 아래 수치와 합산하거나 혼동하지 않는다.
- James/Popper 독립 사전 리뷰는 관리자 앱 누락 P1을 발견했고, manifest·lock과 225 회귀 검증을 추가한 뒤 두 재리뷰에서 해소·새 P0/P1 없음으로 확인했다. 운영 UI와 CI 이후 머지 게이트를 대체하지 않는다.
- 기존 작업 트리는 보존하고 Linux 격리 작업 공간의 `codex/next-16.4.3-security`에서 변경했다. CI·운영 배포·실제 서비스 UI 수용은 아직 별도이며, 이 기록을 운영 반영 완료로 세지 않는다.

## 2026-10-24 — Map service API 문서 독립 정합성 감사

- T2/T3 인계에 기존 service 인증 헤더명과 schema0030~0033 전체 순서를 명시했다. 기존 T1의 coordinate/admin null과 새 고정 snapshot, T4 product/from/to·전체 페이지 limit·409/501 및 제품 완료/Map 소비 후속을 구분한다.
- 문서만 수정하며 API·OpenAPI 생성물·수집·DB·운영을 변경하지 않는다. producer 구현 완료와 실제 source bootstrap·Map 소비/ARM 비용 수용은 별도다. 고정 DTO/예시8개와 OpenAPI query/status 및 문서 전용 경계를 오프라인13개 확인했다(Weather·Forest 합계, HTTP/DB0).

## 2026-10-23 — KAC quota deadline 영구 연장 후속 수정

운영 rollout 전 필수 후속으로 기존 source state에 실제 quota origin/until을 보존한다.
ICN 병행 blocked 관찰은 대기를 연장하지 않고 만료 뒤 정상 재시도한다. schema/문자열파싱
추가 없이 별도 소형 PR로 구현·검증한다. [계약](airport-quota-deadline.md).

## 2026-10-23 — 주차장 current의 canonical 초단위 시각 보존

적대 리뷰의 정상입력 회귀를 반영해 새 current는 SDK 정본 관측시각/수치를 직접 쓴다.
기존 이력의 분단위 parser 결과는 바꾸지 않는다. 정상14자리/공백형 초20 시각의 current와
기존이력을 함께 검증한다.

## 2026-10-23 — Map T2 주차장 완결 current 구현 중

SDK10 public complete receipt와 작은typed current/schema33을 연결한다. source별 빈/급감
재확인·부분성공·pool반환·고정REST를 추가하며 기존이력/요금/API는 유지한다.
[계약·남은게이트](map-parking-current-export.md).

## 2026-10-23 — 역 매핑 정적 타입 검증 보강

- 적대 리뷰에서 지적한 AsyncSession 타입 import 누락을 수정했다. 공개 helper의 타입 힌트 해석과 F821 정적 검사를 함께 확인한다.

## 2026-10-23 — Map T3 철도 위치파일 source guard·고정 참조 구현 중

`codex/map-rail-reference-export`는 PR116 후속이다. 검증XLSX/성공membership와
active persisted FK/registry를 같은RR로내보낸다. admin순수reader추출·원천/매핑역할을구분한다.
[계약·미완gate](map-rail-reference-export.md).

## 2026-10-23 — 항구 SDK 완결성 문서 정정

- 적대 리뷰에 따라 항구 iter_ports의 필수 total 계약을 고정 SDK와 일치시켰다. terminal/ship-type의 total 없는 단일응답 모드와 구분한다. 제품 코드 변경은 없다.

## 2026-10-23 — Map T3 항구 source guard와 공통 참조 snapshot 구현 중

`codex/map-ferry-reference-export`는 PR115 위의 별도후속이다. core 항구와 부차좌표 성공을
분리하고 bounded 공통snapshot/기존인증을 사용한다. 운영OFF·검증진행중이다.
[계약·검증한계](map-ferry-reference-export.md).

## 2026-10-23 — Map T3 bus source proof와 고정 참조 구현 중

provider public page 완결·빈/급감 재확인, source membership와 실패 보존, bus 실제 snapshot route를 추가한다.
[계약과 미완 gate](map-bus-reference-export.md).
## 2026-10-23 — T2 traffic freeze 경쟁 admission 보강 중

선행 적대리뷰의 RR cache miss 경합을 반영해 source generation/TTL epoch의 DB unique
admission을 항목 materialize 전에 둔다. invisible conflict는 새RR로 최대1회 재시도한다.
기존 c74ac14의 실제TCP8300행×3쌍은 freeze450~539ms/30458~59ms였다. WSL fixture이며
Odroid 비용/CPU 저감 증거가 아니다. 수정 후보의 재측정·최종 리뷰/전체 gate는 진행 중이다.

## 2026-10-23 — Map T2 traffic 고정 HTTP snapshot 구현 중

PR112 typed current 위에 immutable DTO snapshot·15분TTL·signed cursor·ETag/gzip·
현재 health 보존 route를 추가한다. schema0031이며 운영 적용 전이다.
[계약/검증 범위](map-traffic-current-export.md). 전체회귀/CI/2리뷰/비용/운영 gate는 진행 중이다.

## 2026-10-23 — Map T1/T4/T5 배포·T2 포인터 머지 정산

- 운영 e01f8e9는 schema29/API·CS/gRPC12306/location·기존instigator복원/공용daemonON·다른8container보존 및 UI16 PASS. API계약7 PASS지만 오래된 OpiNet 주유소참조503으로 fresh-readiness는false다. 정규유가복구job1회 등록은 수집성공이 아니다. [배포·원천미완·후속](reports/2026-10-23-map-exports-deployment.md).
- PR112는 최종9da49c58의2리뷰/정확CI·새PG전체1041/2skip·격리API10/UI9 후 main1a62c748에 머지했다. schema30/defaultOFF이며 이번운영에포함하지않았다. T2/T3 REST/frozen/비용/GC·CPU/RAM 실측은 남았다.

## 2026-10-23 — Map T2 교통 current 선행 구현 중

- 기본OFF의 작은 source/filter current head와 typed 최신 pointer를 같은 source transaction에서 갱신한다. 이력 backfill·raw 복사·T2 REST 활성화는 없다. [설계·검증 범위](reports/2026-10-23-traffic-current-pointer.md).
- 수정 집중 PG10·Docker10 PASS, 새 전용 DB의 schema roundtrip/check PASS. 제품 수정5f76195의 독립 두 리뷰 PASS. 전체 회귀·최종 통합 CI/리뷰·비용·운영은 진행 중이다. 별도 schema0030 후보로 T1/T4/T5 배포(schema29)에 섞지 않는다.

## 2026-10-23 — Map API 머지 상태와 다음 구현(당시 정산, 최신 T2 진척은 위 절)

- T5 PR108, T1 PR109, T4 PR110은 main `e01f8e9c12929d226872ac4b44996a89d603e9f7`에 머지됐다. 최종 각 두 적대 리뷰·CI와 격리 HTTP 검증을 통과했다. 아래 구현 중/CI 대기 절은 당시 기록이다.
- T1 전체 PG1010 PASS/2 SKIP·Docker993 PASS/19 SKIP·격리 HTTP8 PASS, T4 집중 PG21 및 최종503 delta PG/Docker 각1·격리 HTTP9 PASS다. T4 Docker의 Vary exact 비교 실패1은 정당한 Origin을 허용해 해당1 PASS로 정정했다. CI live-e2e SKIPPED를 PASS로 세지 않는다.
- 새 T1/T4/T5 운영 배포·실제 API/UI 수용은 진행 중이며 아직 완료가 아니다. schema29에 새 migration은 없고 daemon ON·NVMe·gRPC12306을 보존한다.
- T2/T3는 여전히 설계만 있다. 다음 작은 제품 PR은 traffic latest pointer·같은 source transaction hook·replay/rollback/fencing 검증이다. 이후 parking 완결 증거·pointer → frozen snapshot/status/cursor → T2 API → T3 참조를 분리한다.
- CPU/RAM 저감 완료나 실제 Opinet 새 상한 완주를 선언하지 않는다. [T2/T3 설계·비용·수용 gate](design/map-current-reference-exports.md).

## 2026-10-23 — Map 가격 이력 API T4 구현 중

- 기존 주유소 이력에 station/기간·최대5000 제한, keyset cursor·revision 충돌409, 공통meta·ETag·gzip을 추가한다. 원천·기존이력/수집/통계는 변경하지 않는다. 휴게소 이력은501이며 표를 만들지 않는다.
- T1 PR109 위의 별도 변경이다. [계약·예시·미완 gate](map-service-price-history.md). 검증 중이며 운영 적용/완료를 선언하지 않는다.

## 2026-10-23 — Map T2/T3 구현 선행 조사

- 현재/참조 export의 pointer·source완결·고정HTTP snapshot·기관/노선/수동좌표·매핑/주소 revision 경계를 조사했다. [구현 순서·회귀·실측 gate](design/map-current-reference-exports.md). 문서만으로 T2/T3 구현·운영 완료를 선언하지 않는다.
- T5 PR108 main567fa6a 머지(검토·CI·WSL996/Docker979·격리실제HTTP7·기존운영UI14 PASS), 아직 새배포 전이다. T1PR109와 T4PR110은 각 최종 통합 검증/CI 진행 중이며 이 문서는 제품 변경을 포함하지 않는다.
## 2026-10-23 — Map service API 우선: T5 빈 응답 보호 구현 중

- 사용자 최신 우선순위로 Weather·Forest service API를 먼저 진행한다. T5는 빈/이전 성공25% 미만 응답을 source별로 한 번 재확인하고, 완결 확인이 안 되면 이전 성공 집합·시각을 유지한다. 명시 총건수와 전체 페이지의 완결 증거가 반복 확인된 정상0건은 허용한다.
- 기존 legacy export의 실패503 의미와 유가#103~#106을 유지한다. schema 변경0, 새 원천/이력 전체 조회0, 정상 응답 추가 HTTP0이다. 최종 테스트·2리뷰·CI·live·배포는 아직 대기다.
- [설계·검증 범위](reports/2026-10-23-map-export-empty-guard.md). T1/admin·T2/현재 상태·T3/참조·T4/이력과 snapshot/ETag/gzip은 후속이다.


## 2026-10-23 — Map service API T1 행정주소 가산 구현 중

- 주유소·휴게소 export에 현재 exact 좌표와 일치하는 Common 파생주소의 `admin` 블록을 붙인다. 한 페이지를 async DB snapshot 안에서 일괄 읽고 외부 주소 API를 호출하지 않는다. 새 field 외 기존 인증/필드/실패 의미는 유지한다.
- 집중SQLite12 PASS. OpenAPI·TS를 함께 갱신한다. 전체PG/CI/2리뷰/live/운영 수용은 아직 대기다. [계약·예시](map-service-admin-address.md). T5 guard PR108과 분리했으며 T3는 이후 같은 helper를 사용한다.

## 2026-10-23 — 유가 통합 개선 운영 수용 완료

- #103~#106 통합 source `af415b3`: 두 독립 제품 리뷰·WSL980/Docker977·최종 CI를 통과해 Odroid NVMe에 배포했다. API/CS release·schema29·gRPC12306·location·frontend 정상, 타 컨테이너8개 보존·schedule12/sensor5 복원을 확인했다.
- 실제 KREX Dagster run SUCCESS: 원본226건·공개 point581개·자기 세대 일치, 서비스10.35초. 공개 HTTPS UI14개와 발행 후 새 세대 표시1개, 합계15개 PASS다.
- 빌더 중지 후 host CPU15.81초 표본99.92%: 전체 CPU/RAM 감소는 미입증이다. 새12,600초 상한의 Opinet 성공도 아직 미검증이며 구 상한7,200초 실패와 구분한다.
- 공용 PG의 원인 미확인 pause는 같은 container unpause만으로 복구했다. 현재 공용 daemon RUNNING을 유지하며 과거 OFF 관측은 당시 기록이다.
- [배포 재시도·실측·수용 근거와 한계](reports/2026-10-23-fuel-concurrency-rollout.md). 다음 우선 작업은 Weather·Forest의 Map service API이며 전체 Track1·2와 CPU/RAM 후속을 일괄 완료 처리하지 않는다.

## 2026-10-23 — 유가 대체 scheduler의 진입·대기 예정 정합 (검증 중)

- PR #104 머지 직전 main에 합류한 #105를 통합 리뷰해, 성공 tick 여유를 실패 예약에도 더하고
  앱 재기동의 수집 진입에서는 되돌리지 않는 두 경계를 재현했다. Dagster 정기 운영 경로에는 영향이 없다.
- `_effective_fuel_due_at`을 진입·대기가 함께 사용한다. in-process에서 확인된 성공 예약만 15분을
  되돌리며 실패/claim/옛 완료 기준 예약은 유지한다. 원천 수집 시각이 재생 시작보다 이를 수도 있다.
- 실제 SQLite의 두 mode·다섯 예약 경계와 기존 주기 회귀 14개 PASS. 전체 CI·독립 2리뷰·배포는 대기다.
- ADR-013의 연속 24시간 네 번째 시작 당김 한계를 15분에서 45분으로 바로잡았다.

## 2026-10-23 — 유가 다음 예정을 수집 시작 기준으로 (소유자 결정, PR #103 후속)

브랜치 `fix/fuel-due-from-start`. 배포하지 않았다.

- PR #103 리뷰 P1: 성공한 유가 수집의 다음 예정이 완료 + 8시간이라 8시간 tick을 늘 건너뛰어 실제 주기가
  16시간이었고, 성공 직후 한 번의 실패로도 24시간 export 유예를 넘었다.
- 다음 예정을 시작(`last_started_at`) + 주기 - 15분(`FUEL_NEXT_DUE_START_SLACK`, tick마다 다른 시작 지연
  흡수)으로 바꿨다. 실패 경로는 그대로다. 8시간 tick 타임라인 테스트로 "성공 → 실패 → 건너뜀 → 24시간 안
  재시도"를 고정했다. ADR-013 한계 문구 갱신.

## 2026-10-23 — 유가 수집 상한 12,600초·단계별 진행 로그, 참조 export 마지막 성공 유예 (소유자 결정)

브랜치 `fix/fuel-timeout-and-export-grace`. 배포하지 않았다(소유자 지시).

- **상한**: odroid(ARM, CPU 포화)의 유가 브라우저 수집은 성공 시 5,946~6,371초였고 최근 4회가
  코드 상한 7,200초 근처(~7,295초)에서 시간 초과로 실패했다. `FUEL_FETCH_TIMEOUT_SECONDS`를 12,600초로
  올렸다. job 전체 상한(`MAX_RUNTIME_SECONDS - 60` = 14,340초)과 Dagster run 상한(14,400초) 안에 저장
  여유 20분 이상이 남는지 `test_fuel_fetch_timeout_fits_inside_job_budget`이 지킨다.
- **진행 로그**: python-opinet-api(PR #23, `8846b28` 재핀)가 지역 탐색의 시도별 진행·완료, 탭
  시작·끝, 탭 안의 시도 단위 진행(`done=i/N`, 누적 주유소, 재시도)과 경과 시간을 INFO로 남긴다. 수집
  서비스는 브라우저 수집·저장 경과 시간을 남긴다. code-server는 logging을 설정하지 않아 INFO가 버려지므로
  유가 op 동안 두 logger를 가린 뒤 Dagster event log로 넘긴다(`_forward_progress_logs`).
- **export 유예**: 옛 계약은 마지막 시도가 실패하면 503이라, 실패 뒤 다음 시도(약 8시간 뒤)까지와 연속
  실패 동안 Map 적재가 약 32시간 끊겼다. 참조 데이터(주유소·휴게소·휴게소 유가)는 이제 마지막 성공이
  stale 기준(24시간·3일·12시간) 안이면 마지막 성공 집합을 200으로 내고 `collection.last_attempt_failed`
  (가산 필드)로 실패를 알린다. `failed`·`stale`은 503 사유로 좁혀 200에서는 계속 false다 — Map의
  `require_current_collection`은 그대로 통과하고 모르는 필드는 읽지 않아 Map 변경이 없다. 돌발 활성
  집합은 그대로 실패 즉시 503. ADR-013 개정.

## 2026-10-21 유가 사전 집계·지도 범위 통계 (PR #101 머지)

## 2026-10-23 — 유가 저장·공개 분리 (검증 중)

원본의 원자적 저장을 유지하고 통계 point를 세대별로 준비한 뒤 짧은 원천 잠금으로 공개한다.
중복/역전/실패·실측과 두 리뷰·live UI·배포는 아직 진행 중이다.
[설계와 수용 기준](architecture/fuel-publication-concurrency.md).


- James/Popper 독립 리뷰에서 P1 포커스1건과 P2 날짜축·지도 통계 지연·동시 발행 이력 누락3건을 반영했다. 실패 재현 후 PG4·UI225·브라우저6 검증이 통과했다. 최종 `2c2474d` 독립 재리뷰에서 추가 P0/P1/P2 없음과 CI 6개 SUCCESS를 확인해 main `8639826`으로 머지했다. [상세 리뷰/재현](reviews/2026-10-21-fuel-statistics.md).

- 전국/시도/시군구와 고속도로 전체/노선/방향별 유종 통계, 최저가 주유소·7일 일별 추이를 추가했다.
- 가격 차이·표준편차·50L 평균 대비 최저가 절감액을 제공한다. 지도는 마커 제한/요약과 무관하게 bbox 전체를 같은 요청에서 집계한다.
- PostgreSQL 합성 12,000곳/60,000가격/235시군구 실측: 지도 무캐시 중앙값 약43ms(기존 창 정렬171ms), 캐시 약1.5ms, 시군구 목록 중앙값 약8ms. 집계 Python 추적 최대 약3.2MiB. 개발 PC 수치이며 Odroid 미측정.
- 최종 WSL/Docker 전체 backend 각각940 PASS·14 조건부 SKIP, admin 각각225 PASS와 production build 통과. PostgreSQL 집중4 PASS, 마이그레이션 downgrade/upgrade/check 통과. 격리 브라우저5 PASS와 실제 로컬 PG/API/BFF/로그인 UI1 PASS(390/1440px).
- Odroid backend/admin 공식 배포·0028·현재 통계 초기화·원본 가격 대조·공개 HTTPS 실제 UI1 PASS를 완료했다. UI는 모바일/PC와 실제 VWorld 확대2회·키보드 이동을 포함한다. 내부 통계 중앙값121~759ms·지도392~816ms이며 공개 HTTPS 약1.2~1.7초의 잔여 지연도 기록했다. [실측·배포·ANALYZE 취소와 원본184원 한계](reports/2026-10-21-fuel-statistics-live.md).
- 동시 회귀 부하가 있는 두 번째 실측: 사전 집계5.8초, 지도 무캐시 중앙값92ms·캐시2ms·시군구12ms, Python 추적 최대3.2MiB. 정상 부하 첫 실측43ms와 환경을 구분한다.
- 설치 이전 이력을 자동 전수 스캔하지 않는다. 최초 최신 통계는 `scripts/rebuild-fuel-statistics.py`로 공급자 호출 없이 초기화하고, 일별 기록은 이후 정상 수집에서 축적한다.

## 2026-10-21 — 회수 sensor tick 예산·정체 경보와 서버 statement_timeout (Map ADR-112 교훈)

브랜치 `feat/recovery-sensor-budget-stall`. 소유자 요청으로 Map ADR-112의 교훈을 odroid tenant에 적용했다.

- **Common 재핀**: 옛 pin `89291f3`은 common main의 조상이 아니었다. main `e746e4b8`(6c275a04의
  `reconciliation_sensor` 예산·`on_stall`·`stall`·`pg_errors` + #43 시계 역행 리셋)로 옮겼다.
  `http_health.py`·`build_bytecode.py` digest는 그대로다.
- **회수 sensor**: `forest_worker_recovery`가 매 tick cursor 0부터 다시 읽고 tick 전체 상한·정체
  경보가 없었다. common `reconciliation_sensor(budget_seconds=45, on_stall=...)`로 바꿨다. keyset 위치는
  code-server 프로세스(`ScanPosition`)에 두고(cursor는 정체 시계 소유), 남은 예산이 한 단계(25초)보다
  적으면 위치를 저장하고 끝낸다. metadata 장애는 조용한 0건 대신 `RecoveryMetadataUnavailable`로
  정체 시계가 센다. 경보는 경보 테이블·채널이 없어 `forest_worker_recovery.stalled` 한 줄을 sensor
  tick 로그와 프로세스 로그에 남긴다.
- **incident 대응**: 2026-09-27 정지는 dequeue된 실행이 `StartRun` timeout으로 실패해 새
  `CollectionRun`이 생기지 않는 모양이었다. 회수만 보는 sensor는 이를 못 본다. 공항·고속도로 5분
  수집의 마지막 시작이 20분보다 오래되면 `CollectionStalled`로 정체 시계에 넣어 마지막 시작 뒤 약
  35분에 경보한다. 단 code-server gRPC가 완전히 멈춘 구간(11:53Z~)에는 sensor 평가도 같은 프로세스라
  경보할 주체가 없다. 그 구간의 회복 경로는 이미 있는 code-server probe의 PID 1 종료(연속 timeout
  300초, 실행 중 run이 있으면 7200초)다. runbook에 이 한계를 적었다.
- **서버 statement_timeout**: runbook은 "statement 60초"라 했지만 수집 엔진은 클라이언트
  `command_timeout`만 있었고 API 엔진은 상한이 없었다. 수집 60초(클라이언트와 같은 값이라 지금
  통과하는 문장을 새로 끊지 않는다), API 120초(최장 실측 읽기 2.8초, 요청 경로 25~30초 deadline),
  회수 sensor 엔진 5초(접속·command 포함)를 `server_settings`로 둔다.
- **리뷰**: 독립 적대 리뷰 1명(읽기 전용) — P0/P1 없음, P2 4건. (1) 테스트가 trigger 상수를 자기
  자신으로 검증 → 실제 op·서비스 경로로 저장 trigger를 대조하는 테스트 추가, 상수 단일화.
  (2) `context.log`만으로는 UI tick 로그에만 남음 → logger `app.dagster.recovery`에도 기록.
  (3) 단계 예약이 접속·COMMIT을 빼 과소 → 5초 상한 + 예약 25초 + 예산 45초. (4) 위치를 DB가 아닌
  프로세스에 둠 → 누락이 없는 근거와 함께 runbook에 명시.
- **2차 리뷰(P3 2건) 반영**: (1) 점검으로 5분 schedule을 STOPPED로 둔 경우 매 tick 경보·traceback이
  나던 문제 — Dagster instance의 schedule 상태가 이 location에서 STOPPED이면 그 trigger는 정체로 세지
  않고 경고 한 줄만 남긴다(회수는 계속). (2) 단계 예약이 첫 접속 초기화·빈 page·dispose를 세지 않던
  문제 — 작업 전체를 `asyncio.timeout(예산-5초)`로 끊고 dispose를 4초에서 포기한다. 상수 산술 테스트를
  느린/멈춘 DB로 실제 예산을 돌리는 테스트로 바꿨다. n150 대상 102 passed, SQLite 모드 31 passed/4 skipped.
- 배포하지 않았다(odroid 배포는 codex 소유).

## 2026-10-20 — Odroid Dagster override 누락 방지와 location 복구

배포 `rel-5916b0a8` 때 공식 Compose 호출에 `/opt/kor-travel-odroid/forest/forest.override.yml`가 포함되지 않아 code-server가 기본 14005로 시작했다. Manager 공용 workspace/registry는 12306을 참조해 Forest location을 불러오지 못했고 schedule·sensor가 정지한 상태였다. 파일은 호스트에 남아 있었지만 오래된 `codex-local` backend/frontend image pin을 담고 있어 그대로 사용하지 않았다.

저장소 정본 `forest.override.yml`을 image pin 없는 포트 전용 overlay로 추가했다. 배포 스크립트는 Git 추적 상태와 archive 내용, 전송 stage의 regular file 여부를 확인한다. 원격은 지정된 override 경로가 NVMe인지 검증한 뒤 root 소유 0644 임시 파일에서 atomic rename하고, Compose에 매번 명시한다. 이미지 build 전에 렌더된 command와 healthcheck가 loopback 12306, `kor-travel-forest`, health RPC를 사용하는지 검사한다. release stage 검증도 overlay 누락을 거부한다. 기본 `docker-compose.shared.yml`의 14005는 기존 n150 기본값으로 보존한다.

최초 복구 시 stale override를 사용한 Compose 호출이 `migrate`를 `latest` 이미지로 다시 만들었고, 해당 이미지가 Alembic revision `0026_forest_map_indexes`를 몰라 exit 255로 실패했다. 이를 확인한 뒤 새 overlay와 검증된 backend image `kor-travel-forest-backend:rel-5916b0a8bde7`을 지정하고 `--no-deps --no-build`로 code-server만 다시 올렸다. DB migration은 실행하지 않았다. `/health`는 원래 release SHA `5916b0a8bde7057dd108680345051131cfe29dc3`로 유지된다. code-server는 12306에서 healthy이며 Manager GraphQL에 `RepositoryLocation`으로 돌아왔고 schedules 12/12와 sensors 5/5가 `RUNNING`이다. 운영 DB schema 변경은 없다.

집중 WSL 테스트 57 PASS, 대상 Ruff 검사와 세 배포 shell의 `bash -n`이 통과했다. 전체 backend·frontend 테스트는 이번 배포 스크립트 변경 범위에 포함하지 않았다. Draft PR/CI, James·Popper 독립 리뷰, 공개 UI 확인, merged source를 이용한 공식 배포는 후속 게이트다. 초기 stale-overlay `migrate` 실패를 성공으로 합산하지 않는다.

## 2026-10-20 — KRIC 지하철 역 코드·이름 매핑 작업

KRIC 자료실 역 코드와 전국 위치 파일을 교차 대조하는 규칙, DB JSONB 카탈로그,
관리자 수동 보정 API·화면을 구현한다. 첫 확인 표본 1,108개 중 정확한 이름 일치 500개와
동일 역 번호·정규화 역명 유일 일치 423개를 자동 연결하고, 나머지 185개는 관리자 검토로
남기는 기준이다. 실제 자료 수집 연동·미연결 화면·낙관적 동시성·중복 대상 제한 검증은
 진행 중이며 PR·CI·독립 리뷰·live UI E2E는 아직 완료하지 않았다.

## 2026-10-19 — 교통/유가 지도 분리 및 viewport 응답 축약

`/map`에서 주유소를 제거하고 `/fuel`을 주유소·유가 전용 지도로 분리했다. 교통 페이지에는 철도역·항구·버스터미널·공항·휴게소·돌발 필터를 제공하며, 종류 하나만 남겨도 요청이 해당 종류로 축소된다. Map Feature 스타일의 지도/목록 탭과 viewport 상태 표시를 적용했다.

지도 이동은 250ms debounce와 zoom별 bbox 양자화를 적용하고 최근 8개 결과를 20초 재사용한다. 저배율 응답은 셀 요약으로 줄이고 상세 요청은 현재 viewport만 가져온다. 좌표 partial index와 돌발 관측 시각 index를 0026으로 추가했다.

검증: backend 전체 891 PASS/10 SKIP(uv.lock 기준 venv), frontend unit 215 PASS, map-combobox Playwright 21 PASS, production build, OpenAPI check, 변경 Python 파일 Ruff F 검사 PASS. API/UI 적대 리뷰에서 발견한 화면 종류 필터 누락과 schema guard 누락을 보완했다. Playwright는 로컬 UI/mock API 기준이다. Draft PR #94를 열었다.

## 2026-10-19 M6 소스 자산 은퇴

현재 배포 정본으로 연결되지 않는 legacy 파일6개와 활성 문서 링크를 제거했다.
보호용 옛 env3개 exact rsync exclude는 보존했다. 운영 변경은 없고 후속 메모리/Opinet
수용은 T-TRN-05로 남아 있다.

## 2026-10-19 PR91 현재 Track2 문서 수용

## 2026-10-19 운영 메모리 한도 후보

5역할 memory==memswap 합계4032MiB 후보를 준비한다. 실제 cap 적용 후 CS native fuel1회 수용이 남았다.
[검증 순서](reviews/2026-10-19-runtime-memory.md)를 따른다. daemon OFF를 유지한다.

PR90 머지 뒤 현재 ARM 이미지·번들·브라우저 및 실소비자/UI 증거를 연결했다.
T-TRN-02/03a/04를 정산하고 ADR014의 현재 운영 결정을 accepted로 기록했다.
최초 load-error 순간 원문은 미회수로 보존하며 현재 정상 location 조회와 구분한다.
양 호스트 active0·daemon OFF·container 불변을 RO로 확인했다. M6 은퇴와
5role memory==memswap/실 Opinet 수용은 후속으로 남긴다. 제품·운영 변경0.

## 2026-10-18 주소 갱신 최종 소스 검증

## 2026-10-19 Track2 문서 정본 정렬 초안

PR90에 의존하는 별도 문서 작업이다. 사용자 승인 Odroid/NVMe 운영과 과거 n150
금지 안내의 충돌을 정렬하고, 이미 완료한 PR86 ARM 관리자 bundle 증거를 회수했다.
제품·서비스·legacy M6 파일은 변경하지 않았다. ADR accepted 및 최종 체크는
PR90 gateway/UI/consumer 수용과 Manager 정본 대조 뒤 별도로 정산한다.

## 2026-10-19 PR90 운영 배포 계약 수용

포트12302/12303·NVMe staging·단일 project와 소비자 제한 export를 정본화했다.
최종2c9553c CI6SUCCESS/live2SKIP, backend 전체899PASS/2SKIP 두 실행과
WSL/Docker 관련38PASS씩을 확인했다. 앞선 전체각890PASS/10SKIP/1정책실패는 보존한다.
gateway만 실제 교체하고 옛 컨테이너를 보존했다. 실제 Map 소비자 GET200/15공항,
배포 후 UI34/34 PASS·daemon OFF·다른 역할 불변을 확인했다.
[검증과 실패 이력](reviews/2026-10-19-track2-runtime-contract.md)을 따른다.
ADR014·legacy6개 은퇴·5role 메모리/Opinet 수용은 후속이다.

## 2026-10-19 Track 2 운영 계약 정렬 진행

최신 main f9e90bc에서 현재 포트12302/12303과 공식 배포 스크립트의14001/14002
불일치를 재현·수정했다. 관련66개 검사 PASS, 기존 ARM 이미지의 로컬 Chromium
렌더 smoke PASS이며 실제 Opinet 전체 수집은 아니다. NVMe staging·project 계약과
메모리 정책의 잔여는 [현재 증거와 계획](reviews/2026-10-19-track2-runtime-contract.md)을 따른다.
전체 수용 완료를 선언하지 않으며 daemon OFF를 유지한다.


## 2026-10-18 유가 저장 메모리 축소 후보

주유소 임시 원본 버퍼를 가격 생성 전에 해제하고 배치를 지연 생성한다.
로컬 합성11885곳/59425가격 저장 RSS 중앙값173920→165556KiB이며 원본·DB digest와
rollback 재시도를 검증했다. 전체 job·DB 서버 메모리 개선은 미입증이다.
WSL/Docker 전체 각각852 PASS/10 SKIP, PostgreSQL 집중11 PASS/1 SKIP를 확인했다.
ARM 합성11885곳/59425가격 초기 저장의 3쌍도 PASS했다. RSS 중앙값171520→163072KiB
(-4.93%), worker cgroup peak164491264→154791936bytes(-5.90%)다.
앱+전용 PG CPU90.986→90.562초(-0.47%), wall153.867→153.285초로 속도 개선은 주장하지 않는다.
제품 a0b789df CI6개 SUCCESS, ARM64 native 이미지의 설치 소스37파일 검증 및
API/CS 운영 배포가 완료됐다. 배포 후 WSL Chromium1243 UI34/34 PASS이며 daemon OFF다.
[배포·UI 증거](audits/2026-10-19-fuel-memory-deployment.json)를 따른다.
[검증 범위와 남은 게이트](reviews/2026-10-18-fuel-store-memory.md)를 따른다.


- PR #88 Popper 사전 검토: 허용된 1~2행 벤치에서 공항 수를 3으로 단정하던 검사식을 실제 고유 공항 수로 정정했다. 제품 저장 코드는 변경하지 않았다.

## 2026-10-18 수집 공항 조회 비용 개선 후보

최신 main f3be717에서 공항 조회를 저장 호출별로 재사용했다. 신규/기존 공항,
중복 관측 메타데이터 정정과 실패 rollback 뒤 재호출을 검증한다.
[실측 및 한계](architecture/performance.md#공항-주차-수집의-반복-조회-감소-2026-10-18)를 참고한다.
집중 Python23 PASS(snapshot savepoint 충돌 후 같은 공항 재사용 포함).
Odroid ARM 격리 실측은 기준·후보 각3회 PASS: helper CPU 중앙값15.2357→7.7411초,
SELECT1000→3/UPDATE1000 유지, RSS는 사실상 동일하다. 운영 job 전체 감소율이 아니다.
[실측 이력과 아직 남은 검증](reviews/2026-10-18-collector-airport-cpu.md)을 따른다.
최초 전체 Python 실행은 종료 요약 없이 중단되어 NOT_COMPLETED 이력으로 보존한다.
root 재실행은846 PASS/10 SKIP/6 warnings,1846.29초,exit0이며 ARM 집중23 PASS(12.37초)다.
제품 e487ca16 CI는6 SUCCESS/live2 SKIPPED다. SKIP를 live 통과로 취급하지 않는다.
API/CS 운영 전환 attempt297a1d36은 PASS, 배포 후 공개 UI34/34 PASS(WSL Chromium1243)다.
WSL Docker 전체2차는 e487 소스605개를 고정해839 PASS/7 FAIL/10 SKIP로 완주했다.
1GiB 임시FS가2GiB 여유 공간 검사를 충족하지 못한7실패는 충분한 공간의 소유
임시FS로 바꾼 관련 모듈52 PASS에서 모두 해소했다. 단일 전체 PASS로 합산하지 않는다.
James/Popper의 독립 소스·최종 검증 리뷰는 미해소 P0/P1/P2 0건이며,
실패군 전체 재검증으로 수용했다. 이 기록을 PR #88에 포함한다.
다음 작업은 전체 수집 경로의 CPU·메모리 실측과 병목 개선이다.
전체 수집 RSS·idle 개선은 아직 증명하지 않았다. daemon OFF다.


## 2026-10-18 주소 갱신 운영 배포·UI 수용 진행

#86 source2c9b416c/네 역할 배포와 migration0025, 실제 VWorld 단일 대상 및 원천 5표 보존을 확인했다.
Dagster 링크 origin 수정·관리자 단독 교체 후 최종 UI34/34와 주소 UI10/10이 통과했다. 시험용 실행은 취소했고 기존 큐 3개는 보존했다.
[운영 결과와 남은 검증](reviews/2026-10-18-address-live-deployment.md)을 따른다. Daemon OFF를 유지한다.


최신 Common pin은 89291f36d731ab906161b96757522e1cd833b4ef다.
[최종 리뷰·검증 범위](reviews/2026-10-18-native-address-final.md)에 두 독립 PASS와
집중23개·Docker23개·실제 native 연동 UI17개 및 지연 재시도1개 통과를 정리했다.
아래 이전 날짜의 a68·보류 판정은 당시 이력이며 최신 상태는 이 항목을 따른다.
최종 CI 6 SUCCESS·조건부 live 2 SKIP를 확인했다. 운영 배포·Track1/2 수용은 후속이다. Daemon OFF를 유지한다.

## 2026-10-18 영속 예약의 잠금 연결 장애 보강

현재 Common pin은 a68d0495acc38906c31b95b1d0db163bd8f96f5b다.
동일 요청 ID와 NOT_STARTED 제출 복구를 유지하며, PostgreSQL 잠금 연결이 끊긴 뒤
늦은 제출이 STARTED를 QUEUED로 되돌리지 않도록 native run 저장도 같은 연결에 묶는다.
이전 23e4775의 동시 제출 문제와 2704830의 잠금 연결 소실 반례는 이력으로 보존한다.
새 pin에서 실제 native 지연 요청·재시도 시험은 앱별 1건 통과했다. 전체 Python·UI
회귀와 두 독립 최종 리뷰는 진행 중이며, 이 기록은 운영 수용 완료가 아니다.
공용 webserver를 먼저 배포하고 소비자 Admin을 갱신한다. Daemon OFF를 유지한다.

## 2026-10-18 — 두 번째 리뷰의 공통 집계 후속

## 2026-10-18 — 주소 갱신 날짜·예약 복구 후속

- 브라우저 UTC/미국 서부 시간대 PC·모바일 4건에서 날짜 표시 오류를 재현하고 Asia/Seoul 표시로 고정했다.
- 앱별 빌드·타입 검사·단위 211건 및 로컬 실제 API/native Dagster 연동 UI 17건 통과. 이 결과는 시간대 수정까지의 결과이며 운영 배포 증거가 아니다.
- 적대 리뷰에서 발견한 응답 유실 후 늦은 예약 중복 문제를 Common 영속 요청 ID mutation으로 연결 중이다. NOT_STARTED 실행은 재조회 완료로 처리하지 않고 제출 복구하며, 새 mutation 미지원 서버에서 기존 무작위 launch로 우회하지 않는다.
- 신규 예약 복구의 실제 SDK·재시작·지연 커밋 검증, 두 독립 리뷰, CI 및 운영 배포는 미완료다. daemon OFF를 유지한다.


r2 A SOURCE PASS와 B REQUEST_CHANGES를 [원문](reviews/2026-10-18-address-refresh-r2.md)으로 보존했다.
원 legacy admission과 P3 문구는 닫혔으나 Common c067의 provider 전체 MAX가 제외 항만의
과거 확인 시각을 노출하는 T86-B-P2-02는 새 OPEN이다. 공통 수정522525a와 lock을 채택하고
legacy-only 파생 결과의 실제 consumer 반례를 추가했다(이전 pin에서1 FAIL).
현재 source/좌표만 집계하고 과거 sidecar·원천은 보존한다. 후속 CI·두 독립 재검토·UI를
진행하며 이전8c의 CI848/2나 fullDocker6a835/13을 새 candidate 결과로 전용하지 않는다.
Track1·2 전체 종료 뒤 수집기 CPU/RSS 개선, Daemon OFF 방침을 유지한다.

## 2026-10-18 주소 갱신 구현·로컬 검증

VWorld 우선·Kakao fallback, 위치별 달력 6개월 자동 갱신과 Admin 수동 실행을 구현했다. 두 앱은 같은 Common Python 엔진을 고정 commit으로 사용한다. [설계·설정 및 검증 범위](reverse-address-refresh.md)를 참조한다. 원천 주소·좌표는 보존한다.

로컬 실브라우저 최종 재검증은 앱별 13개(합계 26개) 통과했고 실제 인증·상태 API·Dagster 큐 예약·중복 차단·모바일/키보드·오류 복구를 포함한다. 제공자는 주입 fixture다. Python 전체 검증은 Common 509개, Weather 658개, Forest 838개 통과·환경 조건 10개 skip이다. Draft PR과 독립 리뷰를 진행하며 운영 migration·실제 제공자 실호출·배포·운영 UI 수용은 미실행이다. Daemon은 중지 상태를 유지한다.

2026-10-18 추가 리뷰: James r1 SOURCE PASS/P3 문구1, Popper r1 REQUEST_CHANGES/P2 legacy 항구 좌표 admission1.
기준 f8e5dd06f8bfe478fdb57785e70b2304958333ad에서 두 원문을 확정한 뒤 기존 지도와 같은 제외 조건을 적용했다.
작성자 SQLite 2 FAIL→PASS, 주소/health 집중21 PASS 및 소유 PostgreSQL17 실제 모델·공통엔진에서
legacy 제외·NULL/수동 좌표 유지·이전 파생 결과 숨김·원천 불변을 확인했다. 수정 후 최종 CI/두 리뷰는 별도다.
[최초 리뷰 원문](reviews/2026-10-18-address-refresh-r1.md)을 보존한다.

사용자 작업 순서: Track1·2 관련 작업을 먼저 모두 완료하고, 그 뒤 Forest·Weather 수집기의 CPU·메모리를
같은 workload에서 실측해 개선한다. 이 주소 기능 검증을 수집기 최적화나 Track1·2 전체 수용으로 대신하지 않는다.
Daemon OFF는 계속 유지한다.

## 2026-10-17 — Forest 남은 작업 감사·문서 정합(제품 변경 없음)


- main d1593ecc/PR84 MERGED와 CI를 공개 GH에서 재확인했다. root의11:58:07 UTC safe 관측77/16·14healthy2noHC·daemon OFF, PR84 UI34/호스트 효과와 D의 Docker95를 source·이미지·수집 수용과 분리했다.
- Track1 Forest는 T045/#76 무영향 문서화 완료이며 token/regeo 신규 구현이 아니다. T-TRN-01/02의 이번 최소 수용과 공식 ARM build·새 bundle·첫 전체 cutover NOT_RUN, T05 canonical 메모리 제한 source 부재를 구분했다. 낡은 RELEASE_SHA만으로 코드 미배포를 단정하거나 metadata만 갱신해 정합성을 위장하지 않는다.
- OPEN81은 현재 Common/strict HC와 충돌하는 옛 branch로 고유 phase 분산만 재정산할 대상이다. OPEN38의0011은 main과 같고 rest-area 기능도 존재하며, OPEN31 research2개는 main에 없어서 최신 사실 검토가 남는다. 과거 CI/live 실패는 보존하고 현재 장애로 확대하지 않는다.
- PR67/74/75의 기존 owner/fence/retry/bulk 저장을 중복 구현하지 않는다. 수집 부하 CPU/RSS·provider/browser·실패 복구 실환경 검증, 지역 영속 분산, API 부하·좌표/전국 완전성은 [감사](audits/2026-10-17-remaining-work.md)의 단계별 잔여다. PG/Rust HC 전환과 공통 dependency는 root 별도 lane이다.
- 변경은 감사/tasks/resume/journal 네 문서뿐이다. 사용자 지시로 [skip ci] 문서 commit을 사용하며 diffcheck·문서 link·근거/checkbox 보존을 확인한다. 독립2리뷰 뒤 root가 머지한다. 제품/config/tests/workflow 변경·전체 suite·이미지 build·live UI 재실행·운영 접속·daemon start는0이다. 이전 실패·본문 이력을 보존했다.

## 2026-10-17 — PR84 source·호스트 효과·기존 UI 최소 수용

- 이번 제품 정본은 af8a9a220afd942d9c4b4f34e517b1dec1a3d2eb다. 독립 A/C source 리뷰 지적을 닫았고 해당 source CI는 6 SUCCESS·live 2 SKIP다. CI live SKIP를 실제 UI PASS로 바꾸어 집계하지 않는다.
- 작성자 D의 sterile WSL 배포 계약 95 PASS에 이어 현재 Git archive를 readonly로 제공한 소유 WSL Docker fixture에서도 95 PASS·0 SKIP(3.98초)를 확인했다. 실제 rsync의 구/신 env6개 보존을 포함한다. 네트워크·운영 socket·DB 없이 실행했으며 전체 backend/frontend suite 재실행이나 제품 image build가 아니다. Docker 초기 fixture 23 FAIL/72 PASS(Python 경로), 다음 16 FAIL/79 PASS(command stub 실행 환경)를 보존한 뒤 source/test 변경 없이 fixture만 보정했다.
- root가 실제 NVMe appdir의 tracked source만 기존 40f 계열에서 af8a로 전진시켰다. rsync --delete stage는 실행하지 않았고 .git·backups·비추적/추가 파일을 보존했다. 중앙 forest.env와 바이트가 같은 .env.prod를 operator 소유 UID1001/0600으로 두고 staged marker를 af8a에 맞췄다. 중앙 설정 자체는 바꾸지 않았다.
- root는 Manager530 제품 5cb 계열만 기존 2e3 RC에 적용한 c7d6 후보를 공식 설치했다. CLI source53d 정합·다른 tree396개 보존·관련105 PASS 및 workspace12 PASS를 확인했고 기존 frontend PID/ticks를 유지했다. 이는 Manager530 PR의 머지 완료 주장이 아니다(아직 미머지이며 별도 UI 문제 진단 중).
- 최초 실제 효과 검사는 전역 ktdctl 진입점이 없어 거절됐다. 공식 installer의 venv CLI를 가리키는 root 소유 진입점을 덮어쓰기 없이 프로비저닝한 뒤 승인 주소 exit0(17.35초), 비로컬 주소 exit2, env 없음 exit2(17.64초)를 확인했다. 원 실패를 보존한다. runbook에 공식 installer와 전역 PATH 진입점의 역할을 구분했다.
- root의 동일 34개 live UI 기준 r3는 2026-10-17 10:32:03–10:32:31 UTC에 34 PASS·0 FAIL이다. r1/r2의 각각 31 PASS·3 FAIL은 namespace EEXIST/track-prefix 문제로 원문을 보존하고 새 namespace만 수정했다. 제품이나 case 기준을 완화하지 않았다. 전후 native SHA 42ffa0752fb9e6f9be7dc89f48e6e5f9da46f05f9d6a85d5f62fb2b42cc3c461이 같으며 전체77/16 running·보호 파일11개·daemon OFF를 유지했다.
- root 공개 증거: forest84-host-gate-closure-root-r1-20261017.safe.json 및 forest84-ui34-root-bound-r3-20261017.safe.json. D의 Docker 증거: forest84-local-docker-contract-d-r3-20261017.safe.json. 실제 운영 검증은 root 수행이며 D는 source/소유 로컬 fixture만 실행했다.
- 실제 runtime 컨테이너 build/recreate는 0이다. 기존 PR83 앱 코드와 이번 제품의 동등 범위를 이용했으며 새 Docker COPY env 이름은 source/집중 Docker 계약으로만 확인했다. 전체 ARM build·새 Next 번들의 env 전달 재현·첫 전체 cutover·Opinet smoke·n150 해체는 NOT_RUN이다. T-TRN-01/02 전체 체크 및 T-TRN-03a/b/04/05, ADR014 accepted는 이번 범위에서 변경하지 않는다.

## 2026-10-17 — FE/admin 점검 body 완료·기한 검증

- PR83 제품2a6e9ba에서 Compose3곳의 Node fetch를 bounded node:http로 교체했다. URL/interval/timeout/retries/start와 backend/runtime 의존성은 보존한다.
- 실제 선언 argv의 로컬 Node37PASS·기존 계약17PASS·Ruff/node syntax PASS. 구 probe200headers/body stall RED와 초기 구 소스 전체RED를 보존한다. DB/SDK/Docker/provider/운영 호출0.
- runtime imageac57과 배포 설정2a6을 구분한다. 다음 gate는 최종 CI·두 독립 리뷰와 root native strict probe/운영/live/CPU다. [계약·검증 한계](runbooks/health-cpu-bytecode.md#feadmin-core-http-점검-2026-10-17).

## 2026-10-17 — PR84 구 env 보존 P2 수정

- A의 T84-A-P2-01을 실제 소유 임시 디렉터리 rsync로 재현했다. 새 env 이름만 보호하면 --delete가 구 .env.server14 및 .legacy/.shared-dagster-cutover를 지웠다. 실제 운영 env 이관·정리는 이 PR 권한이 아니다.
- backend/admin 동기화의 exclude에 구 세 파일을 정확히 추가해 새 .env.prod 계열과 함께 보존한다. 새 runtime env 선택은 계속 .env.prod이며 구 이름 fallback/주소표를 되살리지 않는다.
- 신규 보존 회귀1RED→관련 전체95PASS/Ruff·Bash syntax·diff PASS. 원 e474 source와 최초 실패 로그를 보존했다. 옛 명명 검색0건 주장은 보존용3개 exclude 및 해당 회귀를 명시적으로 제외해 읽는다.
- 운영/SSH/Docker/DB/비밀값 접근0이며 독립 closure/CI/실제 배포는 별도다.


## 2026-10-17 — PR84 T-TRN-01 source 및 command 회귀

- deploy-prod.sh/deploy-prod-remote.sh/deploy-forest-admin-prod.sh로 개명하고 필수 --host를 추가했다. 주소 기본값·주소표 대신 원격 자기 IPv4와 sudo -n ktdctl targets validate --json의 forest host 키→hosts.addr를 대조한다. Manager530 미머지·미설치이면 배포를 거절한다.
- .env.prod.example/ignore/Docker COPY/토큰·stage helper/계약 테스트 이름을 함께 정렬했다. 실제 비밀 env 파일·호스트·DB는 변경하지 않았다. DSN loopback/plane 버전/location absent·PythonError/drain/release lock/project/appdir 보호는 유지했다.
- sterile WSL 명령으로 신규 command stub 및 기존 순수 배포 계약 94PASS, 변경 Python Ruff·세 Bash syntax·diff check PASS. 최초 기존 회귀1FAIL은 n150 고정 출력 기대값을 host별 출력으로 정렬했고 원 실패를 현재 PASS로 소급하지 않는다. 신규 테스트의 초기 스타일 Ruff 실패도 수정 후 재검증했다.
- 기본 conftest/DB·provider·Docker·SSH·실운영 호출0. 전체 backend suite/frontend test/build/Docker2차/live E2E는 NOT_RUN이며 CI와 독립2리뷰도 별도다. T-TRN-01/02·ADR014를 운영 완료로 체크하지 않았다.


## 2026-10-17 — T-TRN-01 배포 host 효과 검증 준비

- 최신 main7398a168에서 별도 codex/track2-deploy-host-20261017 worktree를 만들고 원본 WIP를 보존했다.
- 세 배포 script를 prod 이름으로 정렬하고 필수 --host, 원격 IPv4 및 Manager registry target→hosts.addr 효과 검사, .env.prod 이름을 최소 구현한다. DSN·공용 plane·location drain·프로젝트·app dir·실행 사용자 계약은 보존한다.
- 선행 Manager PR530의 hosts.addr projection은 아직 미머지다. 부재/실패는 exit2로 거절하며 주소표나 임의 fallback으로 우회하지 않는다.
- 운영 SSH/Docker/DB/provider 호출은 하지 않는다. 합성 command stub 회귀·독립 리뷰·CI 뒤 실제 적용과 live 검증은 별도다.


## 2026-10-16 — Forest83 소스 리뷰·로컬 Docker 실패 정산

- runtime d797 불변, A 최초/후속과 C FULL 원문3개를 byte/hash 그대로 보관했다. 최종 SOURCE_PASS OPEN0·P3 문구 CLOSED.
- host754P10S와 d797집중49P1S, Docker 전체745P13S7F를 구분한다. 1GiB fixture에서2GiB 백업 여유 선행검사가 거절된7개는 같은image/caps·tmpfs표시3GiB만 보정한 새fixture에서7P. 원전체FAIL 보존/새전체PASS로 합산0.
- exactd797 CI6SUCCESS/live2SKIPPED. ARM cache/운영 적용·cold HC/live UI/CPU 인과는 아직 NOT_RUN. [통합 정산·한계](reviews/2026-10-16-health-bytecode-closure.md).

## 2026-10-16 — /health 존재 조회 후보

## 2026-10-16 Forest 점검 비용/주기 개선 초안

PR82 위 Common37 핀·최종 stdlib 사전 컴파일·API HTTP CLI·전체 운영/legacy interval3배를 구현했다. CS guard/reaper·business cadence는 보존했다. [점검 운영 문서](runbooks/health-cpu-bytecode.md)에 계약과 미검증 배포 범위를 기록한다. 운영 변경은 없다.


- main15a928b 별도 branch에서 health seeded COUNT만 EXISTS로 바꿨다. DTO/DB오류/readiness/의존성/수집·HC주기 불변.
- ASGI·자기SQLite0/1/1024와DB장애: OLD3RED/1PASS→NEW4PASS. nativePG16 50만행3쌍은 [별도 범위·한계](reviews/2026-10-16-health-presence.md)에 기록했다.
- 초기 benchmark 준비/fixture 오류와 자기PG 정상 정리는 보존했다. 로컬 전체738 PASS·10 SKIP, PostgreSQL CI746 PASS·2 SKIP, 격리Docker 신규4 PASS와 독립 A/C SOURCE_PASS·OPEN0을 확인했다. runtime bde6120은 불변이며 [두 원문·한계](reviews/2026-10-16-health-presence.md)를 통합했다. 운영/provider 호출0, 증거 head CI와 실제 배포·CPU 실측은 별도다.

## 2026-10-16 — 두 Node UI healthcheck의 core HTTP GET

- 가벼운 wget 후보는302/noLocation/Content-Length0 거짓양성을 독립반례로 확인해 폐기했다. 원문/초기artifact는보존하며 양role동일 Nodecore http.get·strict2xx·고정4초요청timer/abort로보강한다. API/CS·gateway·개발bridge probe는변경0.
- exact템플릿 실제2role각1회는 CPU0.535/0.558초·CLI1.91/2.46초로exit0이며CID/PID/fullConfig/HostConfig불변. 계측hook포함 비통제표본이어서 평균·절감률은주장하지않는다. redirect는추적하지않고failclosed/본문읽지않는헤더판정이라는정책을 [검증 기록](reviews/2026-10-16-node-healthcheck.md)에명시한다.
- 자체ARM모형은302양형태/304/404/503/stall/closedport를거절하고200/204/헤더성공을확인했다. 최종계약/Compose/ARM/CI·독립2리뷰는별도로고정하며운영서비스변경0. fb52·b4artifact를최종HEAD로부르지않는다.

## 2026-10-16 — backend Docker 빌드의 uv.lock 소비

- 실제9c ARM tar의 /root/.cache/uv regular11953파일·413266264B(rounded444006400B)를 측정했다. 원 pip --no-cache-dir의 footprint를 보존하도록 uv sync --no-cache를 추가한다. 9c 산출물/실행 증거는 보존하고 새HEAD를 같은 실제 base digest에 결박해 다시 검증한다. 공유 layer를 뺀 실제 target 공간은 별도 검사이며 raw 보수산식을 실제 필요량으로 단정하지 않는다.

- f42b의 고정 소스 Docker 전체는 757 PASS·13 SKIP·1 FAIL이었다. 유일 실패는 MockTransport WAF이며 network 차단이 아니라 base KREX Git commit이 lock과 다른 환경 문제였다. 전체 대조에서 registry25개·Git2개의 불일치가 확인돼 exact-lock PASS로 보고하지 않는다. 이전 overlay의 stale scripts/Compose/OpenAPI47실패와 원문을 별도 보존했다.
- 재구축 때 같은 문제가 반복되지 않도록 backend Dockerfile만 uv0.11.21·새 /opt/venv·uv sync --locked --extra dev로 바꾼다. Python3.12-slim/apt/Chromium/entrypoint/서비스 계약은 유지한다. provider·cadence·retry 제품 코드는 바꾸지 않는다.
- 새 빈 native Python3.13 환경에 실제 locked 설치를 수행해104개 version/VCS와 Common7파일 bytes parity를 확인했다. KREX WAF/cadence/retry28 PASS, pyproject version을 바꾼 부정 입력은 --locked에서 설치 전 거절됐다. 이전 제품086 native759와 최종f42b CI green은 새 이미지 검증으로 합산하지 않는다. ARM/Python3.12 산출물·새HEAD CI·두 독립 delta 리뷰·운영은 아직 후속이다.

## 2026-10-15 — 공항·고속도로 5분 phase 분산과 Common Python pin

- 최신 origin/main `15a928b`에서 별도 브랜치로 작업한다. 공항은 KST `1-59/5`, 고속도로는 `3-59/5`로 예약 시작을 2분 벌리며 각각 하루288회·5분 간격을 유지한다.
- Common Python pin을 `430a9e9`에서 `41b672c`로 올린다. provider 예산·coalescing·executor·resources·실행 태그·시간대와 기존 healthcheck는 보존한다.
- 달력 OLD RED3건/기존 계약10 PASS를 immutable Git archive로 재현했고 후보의 달력/실행 계약13건 및 실제 Forest retry sensor12건이 통과했다. 제품086에서 native 전체759 PASS·10 SKIP(1433.08초), 후속 checkpoint2건/parent-budget 보강을 포함한 focused14 PASS와 lock/OpenAPI 확인을 마쳤다. 최종HEAD의 CI·Docker·frontend·두 독립 리뷰는 별도이며 아직 완료로 표시하지 않는다.
- Common의 proven child-process crash 복구 확장과 소비하지 않는 HTTP/health 모듈의 경계를 [검증 기록](reviews/2026-10-15-forest-cadence-common.md)에 남긴다. CPU/RSS 개선율·운영 freshness는 아직 실측하지 않았다.

## 2026-10-15 — Dagster 긴 실패 상세 줄바꿈 보강

- 독립 리뷰 A-P2-01을 로컬 Chromium375/1440px에서 재현했다. 공백 없는2000자 오류가 패널 오른쪽에서 잘리는 문제를 Common 기존 상세 본문 클래스 적용으로 수정했다.
- 실제 React/Common·production CSS의 동일 모형 OLD RED→NEW GREEN을 확인했고 원문2000자를 보존한다. CSS·vendor·백엔드·요청 예산은 변경하지 않는다.
- 후속 관리자 frontend 전체202 PASS·type-check·lint·production build PASS다.
- 모형 준비의 전역/locator 실패는 제품 실패로 집계하지 않는다. CI·독립 후속 재리뷰·live UI는 아직 미완료이며 소스 수정으로 운영 통과를 주장하지 않는다. [검증 기록](reviews/2026-10-15-forest-dagster-on-demand-detail.md).

## 2026-10-15 — Dagster 실패 상세를 선택할 때만 조회

- 최신 main38eafb1에서 실패3개일 때 초기요청4회인 회귀를 재현하고 overview1회로 줄였다. Weather의 선택·취소·버전 패턴과 Common 기존 상세 props를 적용했다.
- Forest의 overview25초·상세15초/20page/2000자·진행 중1000건과 경고는 유지한다. timeout확대·proxy/인증/Common제품/Python 변경은 없다.
- 관리자 frontend202 PASS·type/lint/build PASS. 실제 React/Common DOM8건이 선택/중복/취소/늦은응답/오류복구를 검사한다. 최초 jsdom환경6실패와 lint실패를 보존한 뒤 테스트 환경·effect구조를 보강했다.
- 2인 적대 리뷰·CI·Docker2차·운영 배포/live UI는 후속이며 현재 NOT_RUN이다. 502의 단독원인이나 실제 CPU 감소율은 확정하지 않는다. [검증 기록](reviews/2026-10-15-forest-dagster-on-demand-detail.md).

## 2026-10-15 공통 Dagster UI 최신화 시작

운영 UI에서 검색 입력 부재를 확인했다. common dev.6 tarball과 lock을 동일하게 적용한다. Geo 튜닝값은 유지한다. 검증·리뷰·운영 배포는 아직 NOT_RUN이며 세부 상태는 reviews/2026-10-15-common-dagster-ui.md에 기록한다. 사용자가 Odroid 이전·운영 배포를 명시적으로 지시했으므로 과거 13번 Docker 금지 문구보다 이번 지시를 우선한다.

# journal.md — 작업 일지

## 2026-10-23 — Map T2/T3 구현·운영 수용 문서 정합화

- 과거 설계의 "미구현" 설명과 현재 task 인덱스를 고정 snapshot/traffic·parking·bus·ferry·rail 구현 상태에 맞췄다. PR114~119의 정확 SHA·두 리뷰·CI/PG·Compose·실제 TCP fixture와 기존 운영 UI 근거를 한 정산 문서로 연결한다.
- 운영 미배포/defaultOFF·실제 source head bootstrap·Map 별도 reader·ARM CPU/RAM/PG WAL 실측을 미완으로 유지한다. CI의 live-e2e SKIPPED는 PASS가 아니다.
- Markdown만 변경하며 제품 파일/환경/운영에는 변경이 없다. 상대 링크·diff 공백 검사와 문서 두 적대 리뷰를 gate로 삼고 사용자 지시에 따라 문서 PR CI는 생략한다.


## 2026-10-14 — Odroid 장애로 운영 E2E 미실행, 사용자 지시에 따른 머지

- 사용자 보고로 운영 Odroid 중단을 확인했다. live E2E·UI E2E는 실행하지 못했으며 PASS로 표시하지 않는다. 사용자가 현재 PR의 E2E 선행 조건을 명시적으로 유예하고 머지 후 남은 작업을 계속하도록 지시했다.
- 이번 예외와 복구 뒤 검증은 [운영 E2E 미실행 기록](reviews/2026-10-14-odroid-e2e-deferred.md)에 남긴다. 운영 배포와 후속 검증은 실제 결과까지 미완료로 남긴다.


## 2026-10-14 — T-TRN-02 공개 Dagster 링크 빌드 전달 구현 중

- 최신 main `859d7a0`에서 별도 브랜치로 작업했다. 이미 frontend가 읽는 `NEXT_PUBLIC_FOREST_DAGSTER_URL`을 Compose build arg와 Docker builder의 ARG/ENV로 전달한다. 생략·빈 값은 기존 공개 기본값으로 돌아가며 수동 Docker build도 같은 기본값이다. 주소 변경은 UI 재빌드가 필요하다.
- 현재 `.env.server14.example`에 공개 주소 설정 규칙을 추가했다. T-TRN-01의 파일 개명과 Manager 호스트 계약, 최소 배포 인수·실제 운영 링크 확인은 별도다. 수집 비활성화나 메모리 한도·공용 plane은 변경하지 않았다.
- 로컬 계약 11 PASS(Compose 미설정·빈 값·override), 구형 Compose/Docker 계약은 4개 입력에서 실패하고 후보는 통과했다. 관리자 UI 타입·183 테스트·빌드 PASS, 기존 frontend 130 테스트·타입·빌드 PASS. Draft PR #78. 전체 native backend 732 PASS·10 SKIP 뒤 최종 계약 11건을 별도 통과했다. 실제 UI Docker 빌드와 클라이언트 번들의 시험 origin 전달도 PASS다. 두 독립 적대 리뷰의 소스 판정은 PASS·OPEN 0이다. backend Docker 전체 suite·운영 배포·live UI는 미수행이며 완료로 표시하지 않는다.


## 2026-10-13 — odroid 호스트 이전 ADR-014·런북 계획 절 (`docs/adr-014-odroid-host-move`)

소유자 지시(설계와 각 프로젝트 문서를 수정해 코딩을 준비, 각각 PR 머지까지). 기준 main `eb40e3b`(#76). **문서만 바꿨다.**

- **배경.** 교차 저장소 Track 2 설계(2026-10-13 최종본 + odroid 실측 반영)가 geo·weather·forest와 그들의 PG를 odroid
  (`192.168.1.13`)로 옮긴다. 저장소 안 정본은 Manager ADR-58(상위)·forest **ADR-014**·geo ADR-070·Map ADR-110·concierge
  ADR-50(전부 proposed). forest 몫은 "포트·project·디렉터리 동일, 호스트만 `.14 → .13`, 배포 스크립트의 `.14` 리터럴
  거부를 `--host <addr>` + 효과 검사로, loopback 값 불변, `kor_travel_forest_dagster`는 env만 남기고 DB 없음, allow-list에
  n150 `/32`, 운영 UI Dagster 링크 env, legacy `parking-radar`·`pr2` 폐기, fresh 재적재(highway 28 GB 포기), n150 수집 먼저
  멈춤"이다.
- **쓴 것.** `docs/adr/014-odroid-host-and-deploy-host-flag.md`(proposed; 결박 B1~B11을 head `eb40e3b` file:line으로, 결정 11개,
  Track 1 무영향 한 줄), `docs/adr/README.md`(014 행, 다음 015), `docs/runbooks/deployment.md`("odroid 배포 계획(ADR-014)" 절 —
  전제·env 표·4a/4b/5 순서·효과 게이트·마커 해제 조건; Historical 절 머리에 해제 시점), `docs/architecture/shared-db-dagster.md`
  (두 DB 문단에 "env 둘·실체 하나" 설명, 호스트·plane 변경 계획 절), `docs/current-state.md`·`README.md`(호스트 계획 한 단락),
  `docs/tasks.md` T-046(T-TRN-01~04, 수정 파일·빨간 입력 명시), 이 journal·`resume.md`.
- **설계와 달리 쓴 것(근거).** ① 설계 §9.1·T-TRN-02의 "`FOREST_DAGSTER_PUBLIC_ORIGIN` 부활" 대신 head가 이미 읽는
  `NEXT_PUBLIC_FOREST_DAGSTER_URL`(`packages/kor-travel-forest-admin/frontend/lib/dagster-scope.ts:118`)을 compose build
  arg로 넘기는 쪽으로 적었다 — 옛 이름은 `.env.server14.example:104-106`이 "더 쓰지 않는다"로 닫았고 새 변수보다 작다; 단 build
  시점 값이라 plane host 변경 = 재build(ADR 결과(부정)). ② 설계가 적은 file:line 중 head와 다른 것은 head 값으로 고쳤다:
  `main.py:575` → `:630-632`(TrustedHost/CORS), `config.py:47` → `:49`, `remote.sh:76-84` → `:71,77-84`, `:143-150` → `:145-150`,
  `definitions.py:352-368` → `:594-610`(schedule 선언), `docker-compose.shared.yml:303-306` → `:305`. ③ 실행 위치: 설계 "n150 또는
  ProxyJump(WSL 직결 불가)"는 fact base §A3(2026-10-13 03:4xZ, WSL 직접 ssh 가능)로 낡아 "n150 또는 WSL"로 적었다. ④ `.env.server14.example`
  주석 변경은 설계 plan에 있었으나 이 PR의 금지 목록이라 하지 않고 T-TRN-02 수정 파일로 옮겼다. ⑤ "13번 Docker 금지" 문구는 소유자
  §14-2 결정 전이라 지우지 않고 교체 시점(T-TRN-03a, 4b 전)만 적었다; `AGENTS.md`·`SKILL.md`·`CLAUDE.md`의 같은 문구도 그때 함께(T-TRN-03a 목록).
  ⑥ task 번호는 저장소 규약 `T-0NN`(T-046)을 쓰고 설계 ID T-TRN-xx를 항목 머리에 병기했다. ⑦ **설계 §8.3 정정**: "실패 시
  `FOREST_COLLECTION_ENABLED=false`로 Opinet만 비활성"은 사실 오류다 — head `backend/app/services/forest_collection.py:292-294`는
  그 플래그로 `DisabledForestProvider`를 돌려 KREX 고속도로 소통·돌발(`collect_highway`)까지 끈다. 유가만 끄는 토글은 이미 있는
  `OPINET_BROWSER_ENABLED`(`config.py:62`, `forest_collection.py:230-243`, `.env.server14.example:128`)이고 ADR 결정 7·B9·런북
  게이트·T-TRN-02/04가 그 이름을 쓴다(새 토글 T 없음). ⑧ 설계 T-TRN-03 하나를 03a(문구 교체, 4b 전, 문서만)·03b(마커 삭제, 게이트
  뒤)로 나눴다 — 문구를 게이트 뒤에 풀면 4b를 수행하는 에이전트가 `AGENTS.md`·`SKILL.md`·`CLAUDE.md`가 금지하는 행위를 해야 한다.
  ⑨ Manager 쪽 절 번호: Manager ADR-58 본문(Track 2 worktree `docs/decisions.md`, origin/main `094d397` 위)에는 §11.x가 없고
  절차는 `docs/prod-deployment.md` §9(§9.2 플립·§9.5 체크리스트·§9.6 해체)에 있다 — 설계 §11.2/§11.5 인용을 그렇게 바꿨고,
  §14-N은 ADR-58 "열린 결정"이 설계 번호를 그대로 쓰므로 "열린 결정 N"으로 적었다. 머지 뒤 1회 대조는 T-TRN-04.
- **1차 리뷰 반영(두 리뷰어, HIGH 2·MED 10·LOW 9 — 전부 반영).** 위 ⑦~⑨ 외: `scripts/deploy-forest-admin-server14.sh:6,9,13,15`의
  `.14`·`.env.server14` 결박을 B1·결정 1·T-TRN-01·런북 4b에 추가(운영 UI 배포 스크립트도 `--host`); 이름 추종 변경(B1′: mktemp
  접두·ignore 예외·compose 주석·Dockerfile COPY·토큰 스크립트·계약 테스트 5개)을 T-TRN-01 수정 파일과 `pytest` 수용에 넣음;
  env 승인 값을 `.env.prod`로 명시; T-TRN-03 수용 grep을 주소 문자열이 아니라 금지 문구·경로 부재 효과로; ADR B7의 deployment.md
  인용을 줄 번호 대신 절 제목으로(이 PR이 그 앞에 절을 끼워 넣는다); Portainer 9443/parking-radar 8000 바로잡고 런북 "포트 메모"에
  과거 기록 각주; `shared-db-dagster.md`의 "Manager bootstrap이 두 DB 준비" 문장을 "forest DB만, `_dagster`는 옛 산물"로 정정;
  방화벽은 미완·미결(계획)으로 표기하고 그 전까지 경계는 ADR-013 토큰+peer-IP뿐임을 명시; Dagster 링크 변수 이탈을 ADR 열린
  결정에 올림; `.env.prod` 키 수 101(head `KEY=` 줄 수); build args 줄 범위 `:29-31`/`:26-31`; `tasks-done.md` T-045의 ADR-014
  예약 문구에 정정 한 줄; Manager 테스트 인용에 sha·줄(`094d397` `:37-38,47`)과 stale 로컬 체크아웃 주의(설계 §14-9).
- **2차 리뷰 반영(두 리뷰어, HIGH 2·MED 6·LOW 9 — 반영 16·해당 없음 1).** ① **HIGH** 효과 검사 ③의 `targets.forest.host == <addr>`는
  Manager Track 2 초안(`docs/docker-management.md` "`targets validate --json` 출력")의 `host` 값이 **hosts 키**(`odroid`)라 주소와
  비교하면 항상 거부된다 — 결정 1을 "`k = targets.forest.host` → `hosts.<k>.addr == <addr>`"로 고치고 `--json`에 `hosts.<키>.addr`를
  싣는 것을 T-MGR-01a에 대한 교차 저장소 계약으로 "후속"·T-046 의존·T-TRN-04 대조 항목에 올렸다(런북 4b·T-TRN-01 수용도 같은 모양).
  ② **HIGH/MED** 런북 전제의 "`.env.prod` root 0600"은 digitie로 도는 배포 기제(`deploy-server14.sh:5`, `remote.sh:43-44,91,121`,
  admin `:23-51,114`, 토큰 `:14,41-48`)와 양립하지 않아 **`digitie:digitie 0600`(n150 동일)**으로 결정 1에 확정 — 설계 §7.5·§11.3
  이탈이라 열린 결정 A로 소유자에게 올리고 SMB 가시성을 결과(부정)에 적었다; 대안 (나)(원격 단계 `sudo -n` 승격)는 기각 사유와
  함께 남겼고, T-TRN-01에 "env 읽기 불가 → exit 2"(`remote.sh:25` `-r`)를 더했다. ③ **MED** T-TRN-03a 수용 regex가 자기 매치·교체
  문구·목록 밖 runbook 4개에 걸려 도달 불가 — 수용을 (파일, 원문) 목록 + `rg -F` 0건으로 바꾸고 runbook 4개(`migration.md:19,151`·
  `troubleshooting.md:5`·`agent-failure-patterns.md:77`·`hostile-review.md:82` 주석만)·`AGENTS.md:187`·`README.md:113`·`tasks.md`
  "운영 제약"을 목록에 넣었다; 교체 문구를 "odroid 작업은 … 절차만 따른다"로 바꿔 "Docker"와 "금지"가 한 줄에 오지 않게 했고,
  보조 regex는 `docs/tasks.md`·`hostile-review.md`를 빼고 **이 worktree에서 돌려 9건**(완료 뒤 0건)을 기록했다 —
  `deployment.md`의 인용 문구 "13번 Docker 금지"도 바꿨다. ④ **MED** T-TRN-01 수용 grep이 마커 `scripts/deploy-odroid.ps1:6`에 걸려
  T-TRN-03b 전엔 초록 불가 — 마커 집합 M(6경로)을 ADR 결정 6·T-046 머리에 한 번 정의하고 T-TRN-01은 M 제외, T-TRN-03b는 M 부재로
  대칭화(worktree에서 M 제외 grep에 odroid 경로 없음 확인). ⑤ **MED** 수용 기반 "bats"는 저장소·CI(`ci.yml:49-70`)에 없다 —
  pytest 계약 테스트(`test_deploy_server14_remote_guard.py`의 PATH 스텁 패턴을 `ssh`/`sudo`로)로 바꾸고 설계 §13 이탈로 ADR "후속"에
  적었다. ⑥ **MED** `shared-db-dagster.md` 계획 절이 기존 문단을 쪼개 "전환 창…" 문장이 고아가 되고 "되돌리기" 문단이 계획 절
  아래로 들어갔다 — 절을 공용 plane 절 끝으로 옮기고 문장을 원 문단에 되돌렸다. ⑦ **LOW** file:line 2건(`deploy-server14.sh:26-29`,
  `definitions.py:277-288`); `current-state.md` §9의 낡은 앱 경로 `parking-radar` → `kor-travel-forest`(`deploy-server14.sh:6`)와
  자산 목록에 `docker-compose.shared.yml`(`remote.sh:121`)·`forest-admin.yml`(admin `:114`); T-TRN-02의 불필요한 테스트 `:124`
  갱신 삭제(head가 이미 env 우선 + 폴백을 단언 — ADR B6·결정 5 정정); 미결 §14-2·§14-7을 컨텍스트·결정 6·9에서 "가정"으로;
  README `:60` 운영 환경 줄과 Historical 절 머리에 ADR-014 포인터; T-TRN-04 수용을 효과 4개(current-state 행·Manager 절 제목
  `rg -F`·`--json` 계약·README 표 accepted)로; tasks.md 인덱스 문장에 T-046. **해당 없음**: "작성자 보고 파일 수 불일치"는 보고
  문구 문제이고 journal(10 파일)이 맞다 — PR 본문은 journal 기준으로 쓴다.
- **3차 리뷰 반영(두 리뷰어, HIGH 1·MED 8·LOW 9 — 반영 17·기각 1).** ① **HIGH** 런북 4b 순서가 원격 스크립트의 "공용 webserver
  workspace에 location이 없으면 exit 2" 가드(`remote.sh:187-189`, `:222-226`)와 충돌해 odroid 첫 배포가 반드시 거부됐다 — 가드는 바꾸지
  않고(대안 (b) "설치된 workspace 파일 검사"는 효과 검사를 파일 검사로 낮춘다) **4a 끝에 odroid `ensure dagster`**(플립 PR workspace
  반영, location은 load error로 실림) → 4b 배포 순서로 바꿨다(ADR 결정 10·B10; 전제 ①② 실측은 T-TRN-01; `prepare-shared-dagster-cutover`
  탈출로는 fresh DB에서 `remote.sh:152-159`로 역시 exit 2라 쓰지 않음; Manager §9.2 ②에 전달·T-TRN-04 대조). ② **MED** n150 backend
  stop 명령·시점이 없고 stop → Map 게이트 → HAProxy 순서가 공개 503을 만든다 — 5단계를 "HAProxy 선전환(odroid `/health`·첫 스냅샷 뒤)
  → n150 `docker compose … stop backend frontend`(`remote.sh:121` 모양) → Map export 게이트(`Exited` 상태) → `pr2`"로 재배열하고
  Manager §9.2 ④와 다른 점·대안(outage 창 수용)을 적었다(결정 8). ③ **MED** `.env.prod` "네 값만" 주장이 호스트별 비밀 2종을 빠뜨렸다 —
  env 표에 `KOR_TRAVEL_DAGSTER_SHARED_APP_PASSWORD`(odroid Manager `.env` 값)·`RUSTFS_*_KEY` 행을 더하고 결정 2에 "자격증명은 호스트별",
  게이트에 code-server healthy(= 비밀번호 효과)·RustFS 버킷 목록 200. ④ **MED** `KOR_TRAVEL_DAGSTER_SHARED_PG_URL`은 `.env` 키가 아니라
  compose 리터럴(`docker-compose.shared.yml:28`) — ADR 결정 2·런북 표·`shared-db-dagster.md` 세 곳 정정. ⑤ **MED** forest compose의
  메모리·swap 한도(실측 반영 #20)가 어느 T에도 없었다 — ADR 결정 11·B11 + **T-TRN-05** 신설(backend 0.8g·cs 1.0g·나머지 합 0.3g,
  다섯 서비스 `memswap_limit == mem_limit`, 계약 테스트 "하나 빼면 빨강"). ⑥ **MED** NTP 전제가 오늘 수동 동기 상태로도 초록인
  항진 검사였다 — Manager §9.5 행 PASS(재부팅 2회 `ConditionTimestamp`)로 위임·결박하고 `docker compose version`을 "Manager compose
  `config` 렌더 성공"으로 교체. ⑦ **MED** DHCP(§14-20) 전제 누락 — ADR 컨텍스트 "주소"·열린 결정 20·결과(부정)·런북 전제·게이트에
  `.13/24` ∧ §9.5 임대 갱신 행. ⑧ **MED** `scripts/odroid-status.ps1`은 마커가 아니라 legacy 상태 프로브(거부 분기 없음) — M을
  "legacy 자산 집합"으로 부르고 fail-closed 마커는 셋(빈 compose·throw·exit 2)으로 분류, B7·결정 6·런북 게이트·`current-state.md` 자산
  행을 같은 집합으로. ⑨ **MED** 해상 "월 3회" → "3일마다 03:00, run당 요청 3건"(`definitions.py:599`). ⑩ **LOW** `README.md:158-160` →
  `:153,155`(head `git show eb40e3b:README.md` 실측; 두 리뷰어가 `153/155`·`159/161`로 갈렸는데 head는 153·155다 — 두 번째 값은
  worktree 추가 줄을 뺀 계산 오류라 **기각**); `--json` 계약에 "`targets.<id>.host`는 default target에서도 resolve된 키"를 명시하고
  죽은 분기 `targets.forest-admin.host` 삭제(registry에 그 target 없음); T-046 인덱스 문장을 T별 착수 조건으로(T-TRN-02/03a/05는
  소유자 확인 뒤 즉시); B8 근거를 저장소 cron 폐지(`backup-restore.md:25-28`) + Manager `run-standalone-backup.sh:12-13`·§9.6으로;
  HAProxy 소재를 OPNsense로; 실재하지 않는 `SSH_OPTS` 전제를 "옵션 없이 부르므로 `~/.ssh/config`"로; 예시 파일 `BACKEND_INTERNAL_URL=
  http://backend:8000`(`:19`)이 `remote.sh:71` `require_exact`와 어긋남을 결정 2·런북 전제·T-TRN-02 수정 파일에; `pr2`·legacy 폐기를
  `current-state.md`·런북에서 "(소유자 §14-2 미결 — ADR-014 가정)"으로. 설계 이탈 셋(4a `ensure dagster` 선행·HAProxy 선전환·
  T-TRN-05)을 ADR "후속"에 소유자 확인용으로 올렸다.
- **ADR-014 예약 충돌.** 전 PR(T-045)이 "ADR-014는 geo 릴리스 대응 후속용 예약"이라 적었으나 소유자가 교차 저장소 번호를 Track 2
  = forest ADR-014로 고정했다(Track 1 forest 몫은 ADR 없이 T-045로 끝났다). 예약 문구는 `resume.md`와 `tasks-done.md`에서
  정정했다(PR 번호·SHA 기입은 규칙대로 별도).
- **바꾸지 않은 것.** 코드·스크립트·compose·`.env.server14.example`·`docs/openapi.json`·CHANGELOG·테스트 없음. forest CI에
  docs lint는 없다(`.github/workflows/ci.yml:49-70`은 `uv sync`·alembic·`export_openapi.py --check`·pytest·vitest·tsc를 돌리지만
  docs를 보는 검사는 `export_openapi.py --check`뿐이고 openapi.json 미변경) — 검증은 `git status --short`로 docs 10개 파일
  (`README.md` 포함)만 바뀌었음을 확인한 것이다. odroid·n150에 접속하지 않았다(사실은 설계 fact base §A2·§A3).

## 2026-10-13 — geo 릴리스 무영향 문서화 (`docs/t045-geo-release-no-impact`)

소유자 지시(설계와 각 프로젝트 문서를 수정해 코딩을 준비). 기준 main `2b7b6bc`(#75). 문서만 바꿨다.

- **배경.** kor-travel-geo가 주소 DB를 새 릴리스로 교체했을 때 소비자(Map·concierge·weather·forest)가
  반응하는 교차 저장소 설계(2026-10-13; 저장소 내 정본은 Map ADR-109·geo ADR-069, 둘 다 proposed·미구현)에서
  forest의 결론은 "변경 없음"이다. 근거를 저장소 안에 남기지 않으면 다음 릴리스 때 다시 조사하게 되므로
  `docs/architecture/data-model.md`에 한 절로 적었다.
- **확인한 방법(head `2b7b6bc`).** `backend/app/**/*.py`·`backend/alembic`·`frontend/src`·compose·pyproject에
  `kor-travel-geo`/`geocod`/`12501` 참조 0건(grep); `backend/tests` 픽스처 문자열 `legacy_geocode` 1파일은 #56
  (`5de3a51`)이 넣은 합성 값이고 `backend/app`·alembic 이력에 `geocod`가 들어간 적이 없다(`git log -S`) — 코드가
  만든 적 있는 `location_source`가 아니다. `backend/uv.lock`은 해시 안의 부분 문자열만 잡힌다. `Settings`에 geo
  필드 없음, `models.py`에 geo 유도 행정코드·PNU·지오코딩 시각·데이터셋 버전 컬럼 없음, export 응답 스키마
  (`schemas.py:748-900`)에 행정코드·PNU 필드 없음(공개 유가 API의 `sido_value/…`는 Opinet 검색 문맥). 좌표 출처의
  file:line은 `data-model.md` 그 절이 정본이고, 좌표 보강·보존·해제 규칙은 `runbooks/port-coordinates.md`에 위임해
  복제하지 않는다(공항은 테이블에 좌표 없이 export 시점에 krairport 번들 `municipality`·좌표를 싣는다).
- **남는 간접 영향(forest 책임 아님).** Map의 forest place asset(주유소·휴게소·공항)이 export 좌표를 reverse
  geocoder로 넘겨 만든 행정코드만 Map ADR-109·geo ADR-069(proposed, 미구현)의 재지오코딩 대상이다(price·notice
  asset은 넘기지 않는다 — 정본은 Map). 하드코딩 시도 표 `_province()`·`PORT_CALL_TARGETS`는 행정구역 개편 때
  사람이 갱신한다(위치는 같은 절).
- **바꾸지 않은 것.** 코드·migration·`docs/openapi.json`·CHANGELOG 없음. ADR 없음 — ADR-014 번호는 geo 릴리스
  대응 후속 PR용으로 예약돼 있어 다른 결정에 쓰지 않으며(예약은 `resume.md` 현재 상태에 걸었다),
  `docs/adr/README.md`의 "다음 번호" 갱신은 그 PR에서 한다. `docs/tasks.md`에 T-045 `[ ]`를 만들지 않고
  `tasks-done.md`로 바로 적은 것은 `tasks-rule.md` 1항과 T-044 선례(`5aa0ad7`, tasks.md 이력에 T-044 없음)를 따른
  것이다. `resume.md` '현재 상태' 상단의 `perf/fuel-store-batched` "PR 미생성·미배포"는 #75 머지(`2b7b6bc`)로
  낡아 그 사실만 1줄 정정했고 배포 여부는 이 PR에서 확인하지 않았다. T-045는 이 PR로 완료(`tasks-done.md`).
  forest CI에 docs lint는 없으므로 검증은 `git diff --stat`의 `docs/` 4개 파일뿐임을 수작업으로 확인하는 것이고,
  설계가 요구한 "ADR-069·ADR-109 번호 확정 뒤 머지"는 머지 직전 눈 확인으로 대신한다(`tasks-done.md` 편차 ③).

## 2026-10-12 — 유가 저장 집합 upsert화, 오피넷 지역 검색 1회 재시도 핀 (`perf/fuel-store-batched`)

소유자 승인(같은 날 유가 조사 후속 두 건). 기준 main `e0545fb`(#74, 배포 대기).

- **운영 크기(읽기 전용 조회, 2026-10-12).** `fuel_stations` 11,885행, `fuel_price_snapshots` 약 126만 행·1,709MB,
  `fuel_latest_prices` 59,425행. 최근 스냅샷 하나가 쓰는 유가 행 53,567~58,845(그중 새 행 54,654 — 가격 없는 유종은
  observed_at이 수집 시각이라 매번 새 행), 저장 단계는 `collected_at` 23:35:10Z → run 종료 23:51:34Z(약 16분).
  `upsert_latest_fuel_prices`의 배치 필터는 `ix_fuel_prices_latest_lookup` index-only scan이다.
- **수정.** `_store_fuel_snapshot`이 주유소·유가를 행마다 select→update/insert 하던 것(스냅샷당 DB 호출 약 14만 번)을
  자연 키로 합친 뒤 `INSERT … ON CONFLICT … DO UPDATE` 묶음(주유소 500행·유가 2,000행, bind 파라미터 2만 개 안팎)으로
  바꿨다. 의미는 같다: 같은 unique 키, 같은 갱신 열(충돌 시 `first_seen_at`·`collection_run_id` 유지), 스냅샷에 없는
  주유소는 손대지 않음(옛 구현도 그랬다), 반환 개수는 이번 호출이 새로 만든 행 수(같은 트랜잭션 안 전후 개수 차),
  같은 키가 두 번 오면 마지막 값·처음 위치. **트랜잭션은 하나로 둔다** — `fuel_latest_prices`와 성공 상태가 원본과 같은
  트랜잭션에서 확정된다는 0022 계약을 읽는 쪽(최신 유가·`fuel_read_model_freshness`)이 전제로 삼는다.
- **동등성 근거.** 옛 구현을 `tests/test_fuel_store_bulk.py`에 원문 그대로 두고(오라클), 같은 커밋 상태에서 두 구현을 각각
  트랜잭션 안에서 돌린 뒤 세 테이블을 자연 키로 비교한다(시퀀스는 롤백되지 않으므로 id·수집 run은 이름으로 바꿔 비교).
  기존 행 갱신·새 행·코드 없는 주유소·중복 키·사라진 주유소·묶음 경계(1·2·17/29행)·무작위 스냅샷 3회. n150에서
  PostgreSQL·SQLite 모두 통과. 의미를 일부러 바꾼 변이 셋(충돌 시 `collection_run_id` 갱신, `first_seen_at` 갱신, 중복 키
  처음 값 우선)은 각각 동등성 테스트 5건을 전부 빨갛게 만든다.
- **측정(n150, 새 postgres:16, 주유소 11,885 x 5유종 = 59,425 유가 행, 이력 3회 약 12.8만 행, load 11~16).**
  | | 전체 | DB 호출 | DB 시간 | 가장 긴 문장 |
  |---|---|---|---|---|
  | 옛 구현 | 159.7s(앞 실행 217.8s) | 142,621 | 89.6s | 16.2s(최신 유가 upsert) |
  | 새 구현 | 69.1s / 92.9s(앞 실행 72.4s·78.8s) | 59 | 67.5~91.4s | 19.3s(최신 유가 upsert), 새 문장 최대 11.4s |
  남은 시간은 쓰기량 자체다(유가 행마다 인덱스 9개). 옛 구현의 같은 쓰기(INSERT 32,797 + UPDATE 26,628)도 DB 시간 43.7s였다.
  운영(이력 126만 행, 공용 PG, 왕복 지연)에서 옛 구현은 14~16분이었고 줄어드는 몫은 대부분 왕복이다. 운영 크기 이력으로
  다시 재지 않았다 — n150 `/`가 92%(여유 40G)·load 15라 수 GB 측정 DB를 띄우지 않았다. 배포 뒤 첫 유가 run의
  `collected_at`→종료 시간으로 확인한다.
- ON CONFLICT는 충돌 행에도 시퀀스 값을 하나씩 쓴다(유가 약 2.7만·주유소 약 1.2만/run). 유가 시퀀스 139만/21.4억이라
  하루 3회여도 수십 년 여유다.
- python-opinet-api 핀을 PR #21 머지 커밋 `4654310`으로 올렸다. '조회' 검색 응답 시간 초과만 검색 화면을 새로 열고
  탭·지역을 다시 고른 뒤 1회 재시도한다(지역 선택·결과 DOM 대기 시간 초과는 재시도 안 함, 성공한 재시도는 경고 로그와
  `OpinetBrowserSnapshot.region_retry_count`). 실패 문구는 `target=non-numeric` 대신 `region=시도/시군구:attempt=N`.
  (작업 중에는 브랜치 머리 `23d0897`에 임시 핀했다.)
  Dagster 실패 설명 테스트의 대역 문구도 새 형식으로 바꿨다.
- 검증: n150 CI-parity(python:3.12 + postgres:16, `uv sync --extra dev --locked` → `alembic upgrade head`·`check` →
  `export_openapi.py --check` → `pytest tests -q`) @ `a92323d`: alembic head·check 무변경, OpenAPI 최신,
  PostgreSQL 738 passed·2 skipped(1:02:52), SQLite 유가 저장+수집 50 passed·2 skipped. 측정 DB 볼륨은 지웠다.

## 2026-10-12 — 유가 실패 원인 규명·저장 재시도, 장소 좌표 job 유예 성공 처리 (`fix/fuel-failure-cause-and-place-deferral`)

소유자 요청(forest Dagster 건강 개선). 운영 41885919(#73) 기준, 읽기 전용으로 조사했다.

- **fuel_collection_job 최근 25회 중 FAILURE 5회 — Dagster에는 전부 같은 고정 문구만 남았다.** 실제 원인
  (`collection_runs.error_message`·`raw_api_responses.parse_error`, run 시간):
  | Dagster run(시작 Z) | 소요 | 원인 | 분류 |
  |---|---|---|---|
  | 10-11 07:00 | 1262s | `Opinet browser action failed: phase=search:station:target=non-numeric; cause=TimeoutError; events=response:GET:other:200` | 상류 일시(검색 응답 60s 미도착) |
  | 10-10 15:00 | 3310s | `TimeoutError`(메시지 없음) | 우리 쪽: 저장 단계 DB 시간 초과(아래) |
  | 10-09 23:00 | 1343s | 10-11 07:00과 같음 | 상류 일시 |
  | 10-07 23:00 | 3029s | `TimeoutError`(메시지 없음) | 우리 쪽: 저장 단계 DB 시간 초과 |
  | 10-05 07:04 | 691s | `phase=search:station:target=non-numeric; cause=TimeoutError; events=none` | 상류 일시 |
  쿼터·상류 형식 변경은 없다(형식 변경이면 매 run 같은 단계에서 실패한다 — 같은 단계가 다음 run에 성공).
  60일: 실제 수집 run 성공 19·실패 13·부분 1.
- **메시지 없는 `TimeoutError` = 수집 엔진의 asyncpg 시간 초과.** 수집 엔진은 `command_timeout=60`·연결 `timeout=10`이고,
  넘으면 SQLAlchemy가 번역하지 않은 내장 `TimeoutError('')`가 올라온다 — 운영 이미지에서 `pg_sleep(3)`에
  `command_timeout=1`로 재현(`builtins.TimeoutError`, `str=''`, innermost `asyncpg/protocol/protocol.pyx bind_execute`).
  Playwright·python-opinet-api의 시간 초과는 모두 메시지가 있다(`Timeout Nms exceeded`, `phase=`). 시간도 맞는다:
  성공 run의 저장 단계는 14~16분짜리 단일 트랜잭션이다(예: 10-11 23:00 run의 스냅샷 `collected_at` 23:35:10Z, 끝 23:51:36Z).
  실패 두 건은 성공 run(2736~2961s)보다 조금 긴 3015/3296s에 끝났다 — 브라우저 수집을 마친 뒤 저장 중 한 문장(또는
  `pool_recycle=1800` 때문에 30분 넘는 브라우저 단계 뒤 반드시 생기는 재연결)이 넘어 스냅샷 전체를 버렸다. 그 시각 n150 load 11~14.
  어느 문장인지는 남지 않았다(서비스가 예외를 잡아 `str(exc) or 종류 이름`만 남기고 traceback을 버림, 공용 PG는 문장 로그 off).
- **수정.** (1) 유가 저장이 일시적 DB 오류(`TimeoutError`·`ConnectionError`·`connection_invalidated`)로 실패하면 공급자를
  다시 부르지 않고 메모리의 스냅샷으로 저장만 한 번 더 한다(결정적 오류는 그대로 실패). (2) 메시지 없는 예외는
  `TimeoutError at <innermost file:line in func> (from app/...:line in func)`로 남긴다 — 다음엔 어느 문장인지 보인다.
  공개 상태 API는 그대로 `collection_failed`. (3) highway/fuel Failure 설명에 status와 가린 원인 한 줄(설정 비밀값 전 형태·
  `serviceKey=` 가림, HTML 태그 제거, 중복 합침, 오류당 300자·전체 2000자)을 싣는다.
- **highway 10-11 21:00Z 1건** = `KrexTimeoutError` 두 소스 모두(15s). 다음 run부터 정상 — 상류 일시. 이제 Dagster 설명에 바로 보인다.
- **장소 좌표 job.** 14일 `dagster_place_locations` 32회 중 12회가 유예만으로 partial_success → job FAILURE였다.
  bus_reference(#73)와 같은 규칙으로: 유예만(호출 예산, VWorld `incomplete`, 카카오 429 뒤 24시간 유예)이면 SUCCESS +
  output metadata + warning, 예외·`provider_failed>0`·유예로 설명되지 않는 `partial_success`는 FAILURE.
- **maritime_reference_collection_job.** 기준정보 `partial_success`는 기항지 조회 실패 *또는* 유예(실패 TTL·429 24시간·일일 80회)
  였다. 이제 이번 실행의 호출 실패(`port_location_failed_calls>0`)만 실패다. 좌표 보강 Failure 문구는 실제 조건과 실패한 부분
  (`failed_parts`)을 적는다.
- 그대로 둠(소유자 판단): python-opinet-api의 지역 검색 1회 재시도·진단에 지역 이름(현재 230개 시군구 값이 전부 한글이라
  `target=non-numeric`만 찍힌다), 유가 저장 단계 일괄화(약 7만 번 왕복), 수집 엔진 `command_timeout` 상향.

## 2026-10-10 — Dagster 갱신 점검: highway KeyError·krex WAF 차단·좌표 보강 유예 (`fix/dagster-highway-runid-krex-block`)

소유자 요청(공용 Dagster 24시간 실측)으로 forest job 실패를 원인까지 따라갔다.

- **highway 183/288 FAILED = 두 겹.** (a) `_collect_forest`·`collect_airport_parking`이 실패·부분 성공 결과에서
  `result["run_id"]`를 읽지만 `ForestCollectionService._summary`·`CollectionService.collect`는
  `collection_run_id`를 돌려준다. 그래서 실패마다 `KeyError: 'run_id'`가 원래 원인을 가렸다. 테스트 대역이 실제와
  다른 `run_id`를 돌려줘 통과하고 있었다 — 이제 대역을 실제 `_summary`로 만든다(수정 전 9건 실패 확인).
  (b) 가려진 원인은 아래 krex 차단이다: `collection_runs` 183건 모두 `400 Bad Request / Request Blocked`.
  나머지 105건은 `skipped`(due 아님)라 성공으로 보였을 뿐이다.
- **krex 차단 진단(n150, 수동 요청 6회).** data.ex.co.kr WAF가 2026-10-08 04:35Z(13:35 KST) 무렵부터
  흔한 HTTP 라이브러리 기본 User-Agent를 막는다. 키 없는 홈페이지 `GET /`도 `curl/*`·`python-httpx/*`는 400
  Request Blocked, 브라우저 UA·`kor-travel-forest (+url)`·`python-krex-api/0.1.0`은 200. 같은 IP·키로
  `restarea.fuel_prices` 1쪽이 정체를 밝힌 UA로 200(226건 중 10). 요청 모양·호출량(차단 전 하루 flow·incident
  각 ~180, fuel 6으로 일정)·IP 전체 차단이 아니다. data.go.kr 경유 `restarea.list_all`은 영향 없음(10-09 성공).
  수정(소유자 결정: 라이브러리에서): python-krex-api `fix/default-user-agent`(`b0b1dcd`)가 직접 만드는 session에
  `User-Agent: python-krex-api/<version>`을 붙인다(PR #17, 머지 커밋 `1a37a01`로 핀). 운영 경로(LiveForestProvider)가 WAF 흉내 대역을 통과하는지 선 위에서 확인한다.
- **bus_reference 4/7 FAILED = 오류 없는 유예.** 실패 4건 모두 VWorld `partial_success`·Kakao `success`, provider
  오류 0. 같은 9개 이름(당진항·평택항·장항·세종/안산/수원/통영/남양/김해 터미널)이 VWorld 검색 결과 100건 상한을
  넘어(`total` 104~20245) `incomplete`로 매일 유예된다(1일 뒤 재시도). `enrich_new_reference_locations`는 이제
  예외로 끝난 수집·`provider_failed>0`·기준정보 `partial_success`만 실패로 올리고, 유예만 있으면 성공 + output
  metadata(`*_deferred`·`*_provider_failed`·`*_status`) + 경고 로그.
- 그대로 둠: KRIC `KricServerError`(24시간 1/30)는 일시 장애.

## 2026-10-09 — PR #72 적대 리뷰 반영(HIGH 0, MED 1, LOW 2 + 선택 1)

- MED: 라이브러리 `Marker`는 누른 마커를 전역 카운터(1001+)로 올리고 `zIndex` prop이 바뀔 때까지 그 값을 다시
  칠한다. 겹친 지점 묶음 원을 누른 뒤 팝업에서 고른 선택 마커(z 4)가 그 묶음 원 아래 깔렸다. `MapMarkerButton`이
  마커 요소의 z-index를 prop 값으로 고정한다(MutationObserver로 클릭·라이브러리 상태 effect 뒤 되돌림).
  선택 4 > 묶음 3 > 일반. 단위 테스트는 수정 전 `['4','1002','1003']`으로 실패했다. 실 타일 브라우저에서 묶음 클릭 →
  팝업에서 선택 뒤 computed z-index 선택 4·묶음 3.
- LOW: 겹친 지점 팝업 `z-index: 2147483000 !important`가 필터 combobox 목록·skip link를 덮을 수 있었다. 지도
  컨테이너(`.forest-map-canvas`)에 `isolation: isolate`를 두고 팝업은 필요한 최소값 5로 고정한다.
- LOW: 관리자 배포는 `--delete` 없이 rsync하므로 #70의 `components/vworld-map.tsx`·`vworld-map.test.tsx`·
  `lib/vworld-style.ts`가 공유 checkout에 남아 `next build`가 걷어낸 `supercluster` import에서 실패할 수 있었다.
  기존 `middleware.ts` 정리를 명시 목록(`retired_files`)으로 넓혔다. 이번 archive에 없고 일반 파일(링크 아님)일 때만
  지운다. 실제 블록을 임시 디렉터리에서 돌리는 테스트를 더했다(옛 스크립트에서 실패 확인).
- 선택: 200이지만 이미지가 아닌 본문(text/html)은 protocol을 통과해 디코드에서 URL 없이 실패한다. 타일 좌표
  (`z/y/x`)로 같은 실패로 센다.
- 검증(n150): vitest 24 files/183 passed, type-check·lint 0, build 성공, backend 배포 guard·계약 39 passed,
  실 타일 하네스 1440: 타일 129건 200(XML 32), 안내·콘솔 오류 0.

## 2026-10-09 — 교통 지도 엔진을 maplibre-vworld-react로 복원 (`feat/admin-map-maplibre-vworld-react`)

소유자 결정: 교통 지도는 `digitie/maplibre-vworld-react` 위에 만든다. #70/#71의 Map 겉모양은 유지한다.

- 의존: #70 이전과 같은 byte의 `vworld-map-web`/`core` 1.0.0 vendor tarball(SHA-256은 `vendor/README.md`)과
  source submodule `third_party/maplibre-vworld-react@fb75475`(2026-10-09 라이브러리 `origin/main` HEAD)를 되살렸다.
  라이브러리는 npm에 발행하지 않는다(README "설치": tarball pin 또는 submodule).
- 엔진: 라이브러리 `VWorldMapView`·`ClusterLayer`·`Marker`·`Popup`. 손으로 쓴 `components/vworld-map.tsx`·
  `lib/vworld-style.ts`를 지웠다. `unsupportedTileFallback`(`vworld://` protocol)이 제공 영역 밖 XML·실패 타일을
  대체 이미지로 메우고, 키 없음·WebGL 없음은 라이브러리 `fallback`(`missing-api-key`/`map-init-error`)이 맡는다.
- 라이브러리로 표현하지 못한 것(`components/map-overlays.tsx`): `aria-pressed`·선택 마커 포인터 통과(마커 요소에 직접),
  요청 id 카메라 재이동(`cameraTarget`은 값 비교라 같은 장소 재클릭에 안 움직인다 → `useMap()`), 나침반 없는
  확대/축소(라이브러리 `navigation`은 나침반 포함), 팝업 Escape(문서 keydown), 겹친 지점 팝업 z-index(라이브러리
  `Marker`가 누른 마커를 z 1000 위로 올려 팝업을 덮는다 → CSS). 출처 표기 강제 compact는 MapLibre 기본(좁은
  화면에서만 접힘)으로 둔다. 키 없을 때 "배경지도 없이 마커만"은 라이브러리에 없어 목록 보기 안내로 바뀐다.
- 타일 오류: 한 번의 그리기(`idle`)에서 요청한 VWorld 타일이 모두 실패했을 때만 안내하고, 하나라도 성공하면 거둔다.
- #70이 브라우저에서 "VWorld 지도 타일을 불러오지 못했습니다"를 띄운 원인: VWorld는 제공 영역 밖 타일을
  `200 application/xml` ExceptionReport("서비스 제공영역이 아닙니다")로 답한다(z5 전부, 먼 바다 z18·19, z7 북쪽 끝
  행·남동 모서리; Referer와 무관, 매번 같다). #70은 MapLibre가 raster를 직접 받아 그 XML을 이미지로 디코드하다
  실패하고, `sourceId` `vworld-*` error 하나에 안내를 띄운 뒤 **다시 거두지 않았다**. 라이브러리 #28이 이미 고친
  경로를 #70이 우회한 회귀다(tasks.md "VWorld 제공 영역 밖 200/XML FileNotFound"). 서버 측 점검은 한국 위 타일만
  봐서 200 PNG였다. MapLibre는 256px raster를 지도 zoom+1로 요청해 처음 화면(zoom 7 → z8)에는 XML이 없고,
  섬·항구 묶음을 펼쳐 바다 위 zoom 17~19로 가거나 북쪽으로 옮기면 생긴다. 같은 하네스로 #70 빌드(88428cd)는 먼 바다
  단계부터 안내가 뜨고 서울 z12로 돌아와도 남았고, 이 브랜치는 같은 XML 43건에도 안내·콘솔 오류가 없었다.
- 검증(n150): vitest 24 files/181 passed, type-check·lint 0, 실제 키 build 성공(키는 client chunk 1개), backend
  `test_forest_admin_contract.py` 7 passed. 실제 VWorld 타일 headless Chromium(1440·1920, forest API mock):
  타일 129/183건 전부 HTTP 200(PNG 97/140, 제공 영역 밖 XML 32/43), 실패 요청 0, 콘솔 경고·오류 0, 마커·선택
  `aria-pressed`·가격 라벨·겹친 지점 팝업·Escape 포커스 반환 확인. 지도 mock e2e 77 passed, 실패 11건
  (shadcn 로그인 필드·Dagster 패널)은 #70 빌드에서도 같은 11건이 실패하는 로컬 환경 문제다.

## 2026-10-08 — 마커 `roadblock` 글리프 재vendoring + 안 쓰던 submodule 제거 (`chore/marker-roadblock-and-drop-vworld-submodule`)

- 고속도로 돌발(`highway_incident`)의 maki `roadblock`이 Map 마커 패키지에 글리프가 없어 "R" 배지로 떨어졌다. Map PR
  #1311(머지 `bcbd14c2`)이 `roadblock`(🚧)·`warning`(⚠)을 더했고, 그 `src/*.ts`를
  `lib/vendor/map-marker-react/`에 다시 복사했다(내용 변화는 `maki.ts`·`maki.test.ts`뿐, LICENSE 유지). README의 원본
  commit은 그 머지 commit이다. `place-marker-style.test.ts`는 이제 모든 장소 종류가 글리프를
  갖는지 본다.
- `third_party/maplibre-vworld-react` submodule(`fb754755`)을 지웠다: gitlink `git rm`, 비게 된 `.gitmodules` 삭제.
  #70 이후 코드·Dockerfile·`.dockerignore`·package.json 어디서도 쓰지 않았고, CI의 `actions/checkout@v4`는
  `submodules:`를 켜지 않아 영향이 없다. 공용 `.git/modules/third_party`는 다른 체크아웃 소유라 건드리지 않았다.

## 2026-10-08 — `feat/mapview-map-look` 적대 리뷰 반영(HIGH 0, MED 2, LOW 5)

- MED-1: 카메라 요청에 정체(`CameraTarget.id`)를 둔다. 장소 key + 요청 번호라 손으로 지도를 옮긴 뒤 같은 묶음·장소를
  다시 눌러도 이동한다. 같은 id의 재렌더는 화면을 되돌리지 않는다.
- MED-2: `new maplibregl.Map`이 던지면(WebGL 없음) 지도 자리에 목록 보기 안내를 보이고 필터·목록·상세는 그대로 쓴다.
- LOW: 선택 마커는 묶음 위(z 4)에 그리되 MapLibre 바깥 요소에서 포인터를 통과시켜 같은 좌표 묶음도 눌린다.
  `aria-pressed` 복원, `pointer: coarse`에서 44px 누름 영역. 겹친 지점 팝업은 Escape로 닫히고 포커스가 묶음 원으로
  돌아온다. 닫은 뒤 장소 재조회가 목록을 비웠다 채우며 묶음 원 DOM을 다시 만들어 포커스가 body로 떨어지는 것을
  로컬 e2e 반복 실행이 잡아, 묶음 key를 zoom이 든 `cluster_id` 대신 위치·개수로 바꾸고 2초 동안 같은
  `data-interaction-id`로 포커스를 다시 잡는다(사용자가 다른 곳으로 옮겼으면 건드리지 않음). 콘솔 경고는 메시지 안의 키도 가린다.
  vendored 마커에 MIT `LICENSE`·저작권 줄을 두고 Map 루트 GPL-3.0과 패키지 MIT 선언 차이를 README에 적었다.
  `docs/tasks.md`의 `vworld-tile-error` mapId 항목은 대상 코드가 없어져 닫았다.
- 검증: jsdom 컴포넌트 테스트 6건(카메라·초기화 실패는 수정 전 실패 확인), vitest 24 files/177 passed,
  type-check·lint 0건, build 성공, 로컬 Chrome 지도 e2e 16건 × 5회 80 passed, backend 계약 7 passed.

## 2026-10-08 — 교통 지도를 Map 지도와 같은 마커·배경지도·컨트롤로 교체 (`feat/mapview-map-look`)

소유자 요청: forest mapview를 map과 같은 마커와 look and feel로, VWorld 키를 실제로 쓰게.
지도는 forest-admin(`packages/kor-travel-forest-admin/frontend`, compose
`docker-compose.forest-admin.yml`의 `forest-admin-web`)의 `/map`과 철도·항공·고속도로·참조 목록에
박힌 `ForestMap`이다. 기본 `docker-compose.yml`의 `frontend`에는 지도가 없다.

- `vworld-map-web`/`core` tarball을 걷고 kor-travel-map `399d6b6a`의 admin 지도 방식을 그대로 옮겼다:
  in-repo VWorld style builder 사본(`lib/vworld-style.ts`), `VWorldMapView` 셸 포팅(`components/vworld-map.tsx`),
  Map 공용 마커 패키지 소스 vendoring(`lib/vendor/map-marker-react/`, MIT, 수정 없음, npm 게시 없음).
- 키 사용: 이전에는 `unsupportedTileFallback` 때문에 타일이 `vworld://` custom protocol(main-thread fetch)로
  돌았고 키가 없으면 지도 대신 문구만 보였다. 이제 Map처럼 WMTS raster URL에 키를 넣어 MapLibre가 직접 받는다.
  키가 비면 배경색만 그리고 마커는 그대로 보인다(로컬 개발). 운영 build는 compose `:?`가 빈 키를 거부한다.
- 마커 매핑은 Map provider 상수와 같다(주유소 fuel/P-08, 휴게소 fast-food/P-06, 돌발 roadblock/P-13, 공항 airport/P-10).
  철도·항구·버스는 Map category catalog의 rail/ferry/bus maki와 겹치지 않는 팔레트(P-01/P-15/P-03).
  주유소 가격은 Map 가격 라벨 형식(`휘 1,650`). 묶음은 brand 원, 확대 한계 묶음은 Map 겹친 지점 Popup.
- 같은 좌표 묶음이 선택 마커(z 2) 아래 깔려 펼칠 수 없던 회귀를 로컬 e2e가 잡아 묶음 원을 z 3에 둔다.
- 검증(Windows 로컬): type-check·lint 0건, vitest 23 files/171 passed, `next build` 성공(더미 키가 번들의
  WMTS URL 경로에 들어감을 확인), 설치된 Chrome으로 지도 관련 e2e 16건 PASS(로컬 next start + 경로 mock).
  backend `test_forest_admin_contract.py` 7 passed(WSL). n150 e2e·배포는 하지 않았다.

## 2026-10-04 — T-044 migration 잠금 설정과 관찰 시간의 계약 분리

수정 테스트 `0a4588a`의 두 PostgreSQL CI는 661 passed·1 skipped/836.26초와 801.95초였다.
두 독립 후속 원문도 PASS/J-MIG-P2-01 및 B-M-P2-01 CLOSED다. 원문을
`docs/reviews/evidence/2026-10-04-forest-migration-postfix-{james,popper}.md`에 그대로 보존한다.
제품 runtime은 계속 `027a9ca`와 같고 cleanup 보강에는 신규 finding이 없다.

그 뒤 격리 Docker 전체는 354 passed·1 skipped 뒤 관찰 시간 10.415초가 임의의10초 상한을
넘어 1 FAIL/942.03초로 끝났다. 실제 native lock-timeout 오류는 정상 발생했고 schema head도
finally에서 복원됐다. CLI 종료와 observer 지연을 포함하는 시각 차이는 서버 lock timeout
상한 검증으로 쓸 수 없어 이 비교의 상한을 제거했다. 3초 설정 자체는 실제0018 downgrade
성공/실패 양쪽을 직접 실행하는 단위 검사2개로 보호한다. index 잠금 실패 뒤 MV가 유지되는
순서도 검증한다. native 검사는 실제 대상 relation 대기·정확한 lock-timeout 오류·CLI60초
상한과 잠금 해제 후 downgrade/head 복원을 유지한다. timeout 수치를 늘리지 않았다.
WSL6 passed·1 PostgreSQL skip. 새 후보 CI·독립 재검토·Docker 전체 결과는 PR #67이 정본이다.

## 2026-10-04 — T-044 migration subprocess 정리 상한과 Docker 테스트 환경 수정

테스트 후보 `1c5bd96`의 두 CI는 각각 661 passed·1 skipped였다. 독립 James/Popper가
기존 kill→무상한 wait의 stdout PIPE backpressure를 각각 P2로 재현했다. 원문은
`docs/reviews/evidence/2026-10-04-forest-migration-{james,popper}.md`에 보존했다.
부모도 같은 격리 child에서 kill 이후 대기 정체를 재현하고, 출력 회수 `communicate()`에
10초 cleanup 상한을 적용했다. 같은 공격에서 child -9·PIPE 미정체·buffer0·helper 완료를 확인했다.
원래 timeout은 정상 cleanup 뒤 그대로 전달한다. runtime·migration·공통 pin·UI는 `027a9ca`와 같다.
수정 후보의 최종 CI·독립 재검토는 PR #67 정본에 보존한다.

격리 Docker 전체의 614 passed·1 skipped 뒤 legacy scheduler 테스트 1 FAIL은 통과로 세지 않는다.
원 작업자의 테스트 Compose에 `SCHEDULER_MODE=dagster`가 전역 지정돼 in-process scheduler를
기다리는 테스트와 충돌했다. source 변경 없이 같은 테스트에서 env 지정 시 1 FAIL/10.49초,
지정 제거 시 1 PASS/0.42초를 재현했다. 테스트 환경 변수를 제거하고 전체 회귀를 다시 수행한다.
운영 설정은 바꾸지 않았다. 다른 앱·운영 DB·provider·daemon에는 접근하지 않았다.

## 2026-10-04 — T-044 서버 migration 테스트의 시간 판정·실패 격리 보강

n150 Docker 전체 회귀에서 기존 migration 잠금 테스트를 단독 재현했다. DB는 정상적으로
lock timeout으로 중단했지만 CLI 초기화를 포함한 19.01초가 기존 15초 가정을 넘었다.
실제 잡·migration timeout을 늘리지 않고 테스트가 `pg_locks.waitstart`에서 대상 DB·
`fuel_price_snapshots` 잠금 대기를 관측하도록 바꿨다. CLI는 별도의 60초 상한과 취소 시
child 종료를 유지한다. Assertion 실패 때도 schema head를 복원해 후속 테스트를 격리한다.

WSL 정적 4 passed·1 PostgreSQL 전용 skip, 격리 PostgreSQL 단독 경계 PASS(14.19초).
대상 relation 필터를 추가한 뒤 성공 downgrade 직후 의도적 assertion 실패를 주입해
head0024·owner column2 복원을 직접 확인했다. 이 의도적 1 FAIL은 제품 통과 수에 합산하지 않는다.
런타임 코드·migration·공통 pin·UI는 승인 후보 `027a9ca`와 같고 테스트만 보강했다.
최종 전체 회귀·CI와 두 독립 추가 검증 결과는 PR #67에 보존한다.

## 2026-10-04 — T-044 최종 코드 리뷰·live 검증 완료

runtime `027a9ca1ef943d792278cc8a09964bb6e4ea5c44`에서 James/Popper가 각각 PASS했다.
원본 P1 두 건과 P2 두 건은 모두 CLOSED이며 새 actionable finding은 없다. rollback 이후
알 수 없는 ORM 상태도 fence 추적을 유지하고, 회수 owner는 새 session·다음 provider에서
다시 게시하지 못한다. native metadata 장애를 worker 사망으로 오판하지 않는다.
최근 30건 밖 QUEUED·STARTING·CANCELING도 별도 조회해 표시한다.

WSL 전체 653 passed·9 skipped, 두 PostgreSQL CI 각 661 passed·1 skipped,
격리 PostgreSQL 복구 35 passed, 관리자 149/type/build 및 Docker 149/type-check,
공개 130/type/build·Docker, migration roundtrip, 최신 production bundle live UI가 통과했다.
서버 전체 디스크 I/O 지연과 RAM DB bootstrap 누락은 통과에 합산하지 않는다.
전용 RAM PostgreSQL 전체 재실행·최종 문서 CI를 끝낸 뒤 PR #67을 merge한다.
Common PR #25는 `589a01e`로 merge됐고 고정 Python `430a9e9`가 main에 포함된다.

두 원문 해시와 실제 검증/NOT_RUN은 [최종 판정](reviews/2026-10-04-forest-dagster-common-closure.md)에
보존한다. 운영 shared 설정·worker kill/retry child·RSS는 미실행이다. 원본 untracked 테스트
폴더와 common T-301 작업은 보존한다. 공통 가이드는 common `docs/runbooks/dagster-adoption.md`다.

## 2026-10-04 — T-044 Dagster 복구·공통 UI 채택 후보

최신 main `e00e634`를 받아 weather `8ed94e7`·common `090f984`와 대조했다.
독립 baseline James/Popper 원본은 `docs/reviews/evidence`에 보존했다. worker 소유권·
부분 commit fencing·terminal 회수, 중복 schedule 합침, 제한된 인프라 retry를 적용했다.
공항 partial/failed를 Dagster 실패로 알리고 기존 KRIC·버스·유가·장소 보호를 유지한다.
배편 JSON/장소/KRIC 후보 적재를 줄이고 공통 로그인·메뉴·Dagster UI dev.2를 사용한다.
Dagster/회수 27 tests, 관리자 142 tests/type/build, 공개 frontend 130 tests/type/build PASS.
첫 후보 7817233의 전체 PostgreSQL CI(655 passed·1 skipped), WSL(647 passed·9 skipped),
격리 PostgreSQL 복구 29건·common 56건·live UI PASS 뒤 James/Popper를 독립 실행했다.
Popper의 rollback fence 추적 유실·lease loss 후 다음 provider 게시 P1 두 건을 실제로 재현하고
보강했다. James/Popper의 오래된 pending 실행 누락·Python pin 문서 P2도 수정했다.
옛 코드에서 공격 회귀 5 FAIL, 수정 코드에서 경계 35건·관리자 149건/type/build PASS.
수정 후보의 전체 회귀·CI·재리뷰와 최종 live UI를 진행한다. 자세한 원문·disposition은
`docs/reviews/2026-10-04-forest-dagster-common.md`에 보존한다.


## 2026-10-04 — 적대 리뷰 LOW 후속 3건(브랜치 `fix/admin-auth-and-collector-lows`)

배포·PR은 하지 않았다. 세 수정 모두 테스트를 옛 코드에서 먼저 빨갛게 확인했다.

- `/v1/forest/admin/*`(관리자 BFF 좌표 보정)를 `/v1/admin/*`와 같은 토큰 미들웨어 뒤로 옮겼다. 핸들러 안에서만
  토큰을 봐서 무인증 POST가 본문 검증 422로 스키마를 드러내고 DB 세션을 먼저 열었다. 공개 웹 프록시도
  `v1/forest/admin/*`을 중계하지 않는다(전에는 GET을 넘겼고 백엔드가 404로 막았다).
- 공개 `/v1/admin/collector-status`(와 이를 품는 `/v1/dashboard/bootstrap`)가 `collection_runs.error_message`
  원문(URL·키·SQL)을 그대로 냈다. 이제 `upstream_rate_limited`/`collection_failed` 코드만 낸다
  (`/v1/forest/collector-status`의 기존 규약). 원문은 DB와 run당 1회 warning 로그(서비스 키 가림)에만 남는다.
- 죽은 수집 경로: 공개 대시보드 `지금 수집` 버튼 → `api.runCollector()` → `POST /v1/admin/collect`는 #61 이후 공개
  프록시가 항상 거부하고 브라우저엔 토큰이 없어 성공할 수 없었다(단위 테스트는 fetch mock으로만 통과). 버튼·
  `runCollector`·그것만 쓰던 메시지 상태를 지웠다. 수동 수집은 운영자가 호스트에서 토큰과 함께 호출한다.

## 2026-10-02 — 공용 Dagster 제어 평면 합류(브랜치 `feat/shared-dagster-plane`, Manager ADR-54)

소유자 승인 작업. Manager의 공용 Dagster plane(weather·pinvi·geo·map이 2026-09-30~10-01 합류)에 forest를 더한다.
짝 Manager 브랜치는 `feat/forest-shared-dagster`(prep 커밋 — 형제 프로젝트 지원, forest `own` — 과 flip 커밋).
배포·전환은 하지 않았다(소유자가 리뷰 뒤 실행).

- compose: code-server만 남는다 — `dagster code-server start -h 127.0.0.1 -p 14005 -m app.dagster.definitions
  --location-name kor-travel-forest`(옛 workspace의 location 이름 그대로 → selector id·`dagster/code_location`
  유지), 공용 instance URL(`KOR_TRAVEL_DAGSTER_SHARED_APP_PASSWORD`), `$DAGSTER_HOME/dagster.yaml`은 설치된 Manager
  release의 공용 정의를 읽기 전용으로. 옛 webserver·daemon·gateway·`dagster-migrate`는 `legacy-dagster` profile.
- n150 읽기 전용 실측(2026-10-02): 옛 instance의 RUNNING은 schedule 10개·sensor 0 — 코드의 `default_status`가 모두
  RUNNING이라 같다(D4). code-server는 root라 `/opt/dagster/state`를 만들 수 있다. dagster 1.13.24(공용 호스트와 같다).
  `dagster code-server start`는 `--location-name`·`--inject-env-vars-from-instance`를 받는다. `.env.server14`의
  `BACKEND_RUNTIME_IMAGE`는 낡은 digest라 Manager 전환이 그대로 쓰면 옛 이미지로 뜬다 → `DEPLOY_MODE=
  prepare-shared-dagster-cutover`가 실제 tag를 담은 전환 env 파일을 만든다.
- job에 `dagster/max_runtime=14400`(옛 instance의 4시간, 공용 전역은 6시간). 상한(location 3, run_group 넷 각 1)은
  Manager 공용 `dagster.yaml`이 갖는다.
- 운영 UI: `/api/dagster/graphql`이 브라우저 query를 넘기지 않고 이름 붙은 `ForestDagsterOverview`를 location
  범위로 바꿔 공용 webserver(11002)에 보낸다(weather `dagster-scope`와 같은 형태). 옛 12302 gateway 삭제, 링크는
  공용 host.
- 배포 스크립트: 공용 daemon을 멈추지 않고 location 범위의 run·worker 0을 기다려 교체, 합류 전(공용 plane이
  location을 모름·옛 daemon이 돎)에는 거부. 옛 세 서비스 긴급 교체 스크립트 삭제.
- 적대 리뷰(2026-10-03) 반영: (H1) Dagster 계열을 공용 plane 호스트와 같은 `==1.13.24`(dagster-postgres 0.29.24)로
  고정하고 `uv.lock`을 맞췄다 — n150 실측으로 운영 이미지는 이미 1.13.25였다(공용 webserver 상한 위반). 배포 스크립트가
  빌드 직후 이미지의 dagster를 공용 webserver `{ version }`과 대조한다(Manager 전환도 펜스 전에 같은 대조). (M2) prepare는
  운영 DB가 이 release의 Alembic head일 때만 진행한다. (M3) 운영 UI 배포 preflight는 `FOREST_DAGSTER_INTERNAL_URL`이
  비었거나 `http://127.0.0.1:11002`일 때만 진행한다 — n150 `.env.server14`에는 이 키가 없다(떠 있는 UI 컨테이너는 옛 compose
  기본값 14004). 각 가드는 옛 코드에 먼저 빨간 것을 확인했다(14 failed). 전환 env 파일은 운영 UI 배포 직후 지운다.
- 전환 절차: `docs/architecture/shared-db-dagster.md` "공용 Dagster 제어 평면". 되돌리기는 지원하지 않는다
  (소유자 결정 — 보장 없는 수동 best-effort). 전환 직후 운영 UI를 바로 배포하고, 관찰 기간 뒤 전환 env 파일
  (운영 비밀 사본)을 지운다. `origin/main`(#60, ADR-011 — receipt 게이트·개명 스크립트 삭제) 위로 rebase했다.
- 검증(n150 격리 컨테이너): 관련 백엔드 9파일 138 passed(공용 plane 계약·배포 가드·운영 UI 계약·healthcheck·
  rename·definitions 등), 운영 UI vitest 136 passed·type-check·build 통과. 전체 백엔드 스위트는 n150 부하
  (load 10~60, PostgreSQL TRUNCATE 46초)로 끝내지 못했다 — CI가 정본이다. 실제 렌더(`docker compose config`,
  예시 env)를 Manager 창 스크립트의 derive에 넣어 선언과 일치함을 확인했다.

## 2026-10-02 — Map 이관용 내부 export·휴게소 수집(ADR-013, `feat/map-service-exports`)

- 소유자 결정: kor-travel-map이 forest로 얻을 수 있는 것은 forest API로 바꾸고, 필요하면 forest API를 고친다.
- 새 수집: 휴게소 기준정보(data.go.kr `tn_pubr_public_rest_area_api`, 매일 03:40)와 휴게소 주유소 현재 유가(EX
  `curStateStation`, 4시간마다). 기본 비활성 `REST_AREA_COLLECTION_ENABLED`. 휴게소 자연키는 Map과 같은
  `name::route_name::direction`(strip→lower). `0023`이 `rest_area_fuel_prices`와 돌발 `(source, collected_at)` index를 더한다.
- 새 표면 `GET /v1/service/exports/{fuel-stations,rest-areas,rest-area-fuel-prices,highway-incidents/active,airports}`:
  토큰(`FOREST_SERVICE_EXPORT_TOKEN`, 32자+, 상수 시간 비교)과 loopback Host가 모두 맞아야 하고 아니면 404.
  공개 웹 프록시·관리자 API gateway의 allowlist에는 없다(테스트로 고정).
- 돌발 활성 집합은 마지막 성공 수집이 재관측한 사건 전체다. 이를 위해 돌발 수집이 상태 `last_success_at`을 행의
  `collected_at`과 같은 값으로 남긴다. 실패·30분 정체면 503.
- 공항은 krairport 번들의 운영 공항 15곳(KPO 포함)을 ICAO·소재지·좌표와 함께 낸다(주차 수집 대상 14곳과 무관).
- `docs/openapi.json`을 재생성했고(오래 낡아 있었다) CI가 `export_openapi.py --check`로 지킨다.

## 2026-10-02 — 최신 유가 MV를 증분 테이블로 교체(`fix/fuel-latest-prices-incremental`)

- n150 읽기 전용 조사: `fuel_prices_stale=true`가 굳어 있었다. `forest_collection_states`의
  `fuel_latest_prices` 행 `last_error`가 `REFRESH MATERIALIZED VIEW CONCURRENTLY ... statement
  timeout`이었고 code-server 로그에는 원본 대조 SQL의 같은 timeout이 번갈아 찍혔다. 원본은
  73만 행·987MB, 대조 SQL 단독 실측 61.2초(제한 60초), 실제 MV와 원본 최신 행 차이는 0행.
  둘 다 이력 전체를 읽는 구조라 수집할수록 느려져 언젠가는 반드시 넘는 문턱이었다.
- 수정: `0022`가 MV를 일반 테이블(PK `fuel_station_id, product_code`, `snapshot_id` FK)로 바꾸고
  한 번 backfill한다. 유가 수집이 원본과 같은 트랜잭션에서 그 배치만 upsert하며 `(collected_at, id)`가
  작은 늦은 배치는 덮지 못한다. 세대(`0019`)·체크포인트(`0020`)·대조·고속도로 job 재시도와
  `/v1/forest/providers`의 별도 읽기 모델 행을 지웠다. stale은 오피넷 수집 실패·24시간 정체만 뜻한다.
- 테스트: MV 상태 기계 테스트 10여 건을 지우고 upsert 순서·제자리 정정·전체 재계산, 수집 상태 기반
  stale, 고속도로 job이 유가 이력을 건드리지 않음을 새로 고정했다. SQLite·PostgreSQL 같은 경로다.

## 2026-10-02 — 보안 hotfix: 공개 백업 API 노출 (ADR-012, `hotfix/public-backup-exposure`)

- 사고(~12:40Z 확인): `/v1/admin/backups*`에 인증이 없었고 두 공개 경로로 열려 있었다.
  `https://pr-api.digitie.mywire.org/v1/admin/backups`(edge → n150 uvicorn `0.0.0.0:14001`)에서 목록·dump
  다운로드(Range 206)·생성 POST가 됐고, 복원은 scheduler가 켜져 있어 409로만 막혔다. 공개 웹 프록시
  `pr.digitie.mywire.org/api/backend/v1/admin/backups*`도 allowlist가 GET/POST·restore·파일 다운로드를
  명시적으로 허용했다. ADR-003의 "네트워크 경계" 전제가 실제로는 없었다.
- 임시 조치(n150, 소유자): iptables로 14001 비-loopback DROP, loopback `/v1/admin/backups` 문자열 REJECT.
- 수정: 백엔드는 `collector-status`를 뺀 모든 `/v1/admin/*`에 `x-forest-admin-token`(상수 시간 비교,
  불일치 404)을 요구한다 — 라우트 의존성 + 업로드 본문 전에 닫는 미들웨어. 공개 웹은 프록시 allowlist에서
  백업 경로를 지우고 관리 경로·점/빈/구분자 세그먼트를 거부하며 세그먼트를 다시 인코딩해 전달한다. `/backup`
  화면·백업 패널·API 함수·`BACKUP_PROXY_*`를 제거했다. 관리자 앱은 원래 백업 기능이 없고 gateway가
  `/admin/backups`를 숨기므로 그대로 둔다.
- `collector-status`는 공개 대시보드가 쓰므로 공개 유지. 현재 응답에 비밀은 없었으나(`error_message` 6건 모두
  비어 있음) 수집 실패 시 provider 예외 `str(exc)`가 그대로 저장·노출되는 구조라 후속 점검 대상이다.
- 14001 `0.0.0.0` 바인딩: 공개 웹(`BACKEND_INTERNAL_URL=http://127.0.0.1:14001`, host network)·관리자 gateway·
  스크립트는 모두 loopback을 쓴다. 외부에서 14001에 닿는 것은 `pr-api` edge뿐이고 형제 저장소(Manager, concierge
  등)에서 `pr-api` 소비처는 찾지 못했다. 권고: `pr-api`의 외부 소비자가 없으면 uvicorn을 `127.0.0.1`로 묶고
  `pr-api`를 내리거나, 유지한다면 edge에서 `/health`·읽기 전용 `GET /v1/*`만 허용하고 `/v1/admin/*`·`/docs`를
  막는다. 바인딩은 이번 hotfix에서 바꾸지 않았다(edge 위치 확인 필요).
- 배포 후 iptables를 풀기 전에 두 공개 경로가 404인지 확인한다.

## 2026-10-02 — 옛 서비스 이름 정리(ADR-011, `chore/retire-airport-parking-radar-names`)

- 소유자 결정: 서비스 정체성으로 남은 `kor-travel-airport`·`parking-radar`만 `kor-travel-forest`로
  바꾸고, 실제 공항을 뜻하는 이름(`airports`, `airport_code`, `/v1/airports`, `krairport` 등)과 사용자
  노출 브랜드(웹 타이틀·브라우저 저장 키·`pr.`/`pr-api.` hostname)는 그대로 둔다.
- 지운 것: 한 번짜리 `rename-deploy-identity-server14.sh`·`cutover-shared-db-server14.sh`와 그 테스트,
  `deploy-server14-remote.sh`의 임시 개명 guard(ADR-010 §6 후속)와 guard 테스트.
- 바꾼 것: `app_name`/OpenAPI 제목, `PARKING_RADAR_TEST_*` → `KOR_TRAVEL_FOREST_TEST_*`, CI 테스트
  DB(`kor_travel_forest_test`), 로컬 기본 DSN, 백업 dump 접두어, 쉬는 Compose 스택 DB·volume 이름.
- n150 읽기 전용 조사: forest DB에 서비스 이름을 담은 schema·role·table 없음, `parking-radar_*`
  volume 없음. 배포 직후 백업 파일 이름 변경은 runbook "백엔드 내부 식별자 개명 배포 (ADR-011)".

## 2026-10-02 — PR #59 최종 운영 검증

- 후보 `7949477`은 WSL 백엔드 491건 통과/23건 제외, 프론트 94건·빌드,
  GitHub 백엔드/프론트/관리자 CI를 통과했다. n150 격리 Docker는 백엔드
  491건 통과/23건 제외와 프론트 96건 통과를 확인했다.
- James/Popper의 서로 독립적인 최종 읽기 전용 재리뷰에서 P0/P1이 남지 않았다.
  앞서 발견한 잠금 파일, 압축 허용 인코딩, 갱신 중 원본 변경 지적은 모두
  `7949477`에 반영했다.
- n150 메인 서비스를 같은 SHA로 배포했다. 운영 내부 30일 전체 이력의
  압축 본문은 약 2.69MB, 0.14초였고 공개 HTTPS 5회 전체 본문은
  1.13~1.57초였다. 브라우저 본문·JSON 파싱 E2E는 2.0초였다. 전체 메인
  live E2E는 재실행에서 19/19건 통과했다.
- 첫 live E2E에서는 별도 통합 통계 `days=1`이 반복 504여서 1건 실패했다.
  `days=2` 미적중 공개 요청도 10.05초 후 프록시 `backend_timeout` 504가
  재현됐다. 당시 수집/DB 부하가 원인일 가능성이 있으나 확정하지 않았다.
  같은 운영 경로의 `days=3` 내부 미적중은 0.69초, `days=4` 공개 미적중은
  0.75초였고, 재실행의 통합 교통 E2E는 통과했다. 캐시 미적중 통계의
  최악 지연은 해결된 것으로 주장하지 않고 후속 성능 항목으로 추적한다.
- n150 관리자 전용 서비스도 `7949477`로 배포했다. 운영 HTTPS 관리자 UI
  459개 시나리오 중 457개가 통과했고, 외부 Kakao 재적재와 운영 좌표 쓰기
  2개는 데이터 변경을 피하도록 설계된 조건부 시나리오라 의도적으로 제외됐다.
- 추가 검증에서 단일 브라우저의 30일 전체 이력 10회 반복은 10/10건 3초
  이내였고, 일반 공개 HTTPS 연속 10회는 1.20~1.99초였다. 다만 관리자
  live E2E 직후 공개 HTTPS 5회 중 2회는 5.31초·3.35초로 초과했다.
  같은 전체 이력을 Playwright 8 worker로 동시에 10회 요청하는 부하 시험은
  2건만 3초 이내였다. 이는 현재 2개 전송 슬롯과 건당 약 2.7MB 압축
  본문이 동시 대용량 요청을 직렬화하는 한계로, 단일 사용자 목표 달성을
  동시 8건 보장으로 해석하지 않는다. 순간 부하 지연은 후속 성능 항목으로
  남기고 운영 부하 시점의 3초 초과를 숨기지 않는다.

## 2026-10-01 — 전체 이력 공개 경로 3초 미달과 사전 압축 보강

- PR #59 `11387dd`는 WSL 백엔드 489건(23건 제외)·프론트 93건/빌드,
  GitHub PostgreSQL 백엔드 512건, n150 격리 Docker 백엔드 489건·프론트
  93건을 통과하고 n150에 배포했다. 내부 API 전체 본문은 약 0.71초였으나
  공개 웹 프록시 30일 전체 5.4MB 전송은 3.03~3.96초로 3초 목표에 미달했다.
- 동일 약 75MB JSON 표본의 Brotli 품질 6 결과는 약 2.7MB였다. 기본 30일
  전체 응답의 Brotli/gzip 압축 바이트를 캐시 갱신 시 미리 만들고, 조회 시작 행·
  필터·인코딩이 같은 반복 요청에는 최대 8개 준비 결과를 재사용하도록 수정했다.
  공개 프록시는 클라이언트의 Brotli 허용 여부를 상류로 전달하고 압축 본문을
  해제하지 않고 전달한다. API JSON 계약과 캐시 최대 30초 확인 규칙은 유지한다.
- 이 보강 후보의 전체 테스트·독립 적대적 재리뷰·CI·n150 재배포·공개 본문 완료
  3초 실측·live E2E는 진행 중이다. 목표 통과 전에는 머지하지 않는다.
- James/Popper 독립 재리뷰에서 `uv.lock` 누락(CI 차단), `br, gzip;q=0`을
  `br, gzip`으로 변형하는 프록시 계약 위반, 압축 준비 중 원본 변경 후 오래된
  결과를 새로 확인했다고 게시할 위험을 확인했다. 잠금 파일을 갱신하고,
  클라이언트가 허용한 인코딩만 상류에 전달하며, 게시 직전 원본 지문을
  다시 확인해 바뀌었으면 준비 결과를 버리도록 수정했다. 브라우저에서
  완전한 30일 본문 수신을 3초로 검증하는 live E2E도 추가했다.

## 2026-10-01 — 전체 이력 최대 30초 읽기 캐시 승인·구현

- 사용자가 기존 전체 반환·정렬 계약을 유지하면서 최대 30초 지난 사전 생성
  결과를 승인했다. PostgreSQL API 기동 후 백그라운드에서 30일 전체 이력을 준비하고,
  요청 시 기존 `days`/공항/주차장 필터를 적용해 JSON 조각을 이어 붙인다.
  `gzip` 허용 클라이언트에는 압축해 전송한다.
- 5초 간격으로 원본 최대 ID와 PostgreSQL insert/update/delete 카운터를
  확인한다. 변경 시 백그라운드에서 다시 만들며, 확인이 30초 넘게 지연되면
  오래된 응답 대신 직접 조회로 돌아간다. 캐시 hit/miss 및 마지막 확인 시각은
  응답 헤더로 구분한다.
- `d4e819e`의 WSL 백엔드 485건(23건 제외)·프론트 87건/빌드,
  GitHub PostgreSQL 508건·프론트/관리 UI CI, n150 후보 프론트 Docker 87건은 통과했다.
  n150 후보 백엔드 Docker는 테스트 컨테이너에 릴리스 SHA를 주입해
  `test_health`의 `unknown` 기대와 충돌한 환경 오류를 분리했다. 수정 전 후보의
  나머지 Docker 실행은 리뷰 지적을 반영하기 위해 중지했다.
- James/Popper 독립 적대적 리뷰에서 공개 프록시의 16MiB JSON 한도와
  압축 해제 뒤 `Content-Length` 오염(P1), 캐시 응답 동시 메모리 상한(P1),
  기동 중 전체 캐시 빌드 대기로 인한 readiness 지연(P1)을 확인했다.
  전체 이력 프록시는 gzip 원본 스트림으로 전달하고 일반 JSON 프록시의
  길이 헤더는 제거했다. 캐시 적중·실패 시 직접 조회 모두 전송 종료까지
  동시 2건으로 제한하고,
  첫 캐시 빌드는 기동 후 백그라운드로 옮겼다.
- `132ac25` 재리뷰에서 공개 프록시의 전체 본문 10초 타이머(P1)와
  캐시 적중 스트림의 송신 실패·취소 작업·대기 중 스냅샷 갱신·느린 수신자
  backpressure(P1)를 추가로 재현했다. 공개 전체 이력은 긴 전송 자체를
  자르지 않고 120초 이상 비활성인 상류 연결만 종료한다. API는 슬롯을
  획득한 뒤 현재 캐시를 재확인하고, 직렬화·압축을 완료한 뒤 64KiB씩
  전송한다. 송신 실패에도 슬롯을 돌려주며, 취소된 CPU 작업은 실제 종료까지
  슬롯을 보유한다. 공개 무제한 이력의 전체 JSON 파싱 live E2E도 추가했다.
- `9891f60` 독립 재리뷰에서는 느린 다운로드 2건이 API 전송 슬롯을 점유할 때
  세 번째 공개 요청이 일반 JSON용 10초 헤더 제한으로 504가 될 수 있음(P1)을
  발견했다. 전체 이력 경로의 헤더 대기를 최소 120초로 연장하고, 일반 제한보다
  늦게 헤더가 도착해도 전체 JSON을 받는 회귀 테스트를 추가했다.
- 같은 재리뷰에서 공항 필터의 사전 DB 조회가 전송 슬롯 대기 중 연결 풀을
  점유하는 경합(P1)과 긴 헤더 대기 요청의 무제한 소켓 증가(P1)를 확인했다.
  PostgreSQL 무제한 이력은 공항 필터를 fallback SQL 서브쿼리에 넣어 캐시
  적중/슬롯 대기 시 연결을 얻지 않으며, 공개 프록시의 헤더 대기 요청을
  프로세스당 8건으로 제한해 초과 요청에 명시적 503을 반환한다.
- 두 리뷰어의 후속 독립 확인에서, 헤더 대기 중 클라이언트가 취소되어도
  8건 상한 슬롯이 120초 동안 남는 경합(P1)을 지적했다. 공개 프록시는
  요청 취소 신호에 상류 연결을 닫고 헤더 대기 카운터를 즉시 반환하며,
  8건 동시 취소 직후 다음 요청이 성공하는 회귀 테스트를 추가했다.
- P2로 남긴 사항: `max(id)`/PostgreSQL 통계 변경 감지는 낮은 ID의 늦은 커밋과
  통계 반영 지연에서 엄밀한 30초 데이터 신선도를 증명하지 못한다. 매 25초
  전체 52만 행 재조회는 공유 DB 부하를 높이므로 현 단계에서는 5초 변경 확인과
  30초 미확인 시 직접 조회를 유지하고 운영에서 실제 지연을 관찰한다. 페이지
  커서의 `max(id)`도 미커밋 낮은 ID가 뒤늦게 커밋하는 경우 완전한 트랜잭션
  스냅샷이 아니다. 두 경우 모두 운영 측정/후속 설계 대상으로 남긴다.
- 새 후보의 전체 Docker/CI·재리뷰·n150 HTTP/E2E가 남았다.
  **3초 달성으로 보고하지 않는다.**

## 2026-10-01 — 전체 이력 3초 목표와 읽기 전용 계측

- 사용자는 `/v1/parking/history`의 `limit` 없는 전체·오래된 순서 계약을
  유지하고 본문 수신 완료를 3초 이내로 요청했다. 다른 저장 API와 명시적
  커서 페이지의 1초 목표는 그대로다.
- 커서에 첫 페이지의 최대 원본 ID를 서명해, 나중에 삽입된 과거 관측이
  후속 페이지와 우선순위 선택에 끼어들지 않게 보강했다. PostgreSQL 무제한
  경로는 단일 `DISTINCT ON`으로 옮기고 SQL 형태 및 회귀 테스트를 추가했다.
  라이브 E2E는 동시 백필에 흔들리는 별도 참조 페이지 대신 같은 커서 재조회
  동일성과 중복 없는 세 페이지를 검증한다.
- n150 기존 데이터의 읽기 전용 반복 계측: 30일 무제한 약 52만 건·75MB,
  DB 읽기 2.0~2.8초, 앱 직렬화 2.7초로 합계 약 4.7~5.5초였다.
  DB 내 JSON 집계는 약 45초라 채택하지 않는다. gzip 수준 1은
  약 5.4MB·0.25초였다. **3초 목표 미달이며 아직 배포·머지하지 않았다.**
- WSL 전체 백엔드 테스트는 처음 `/tmp` 잔여 1.6GB 때문에 백업 테스트에서
  멈췄고, Windows 드라이브 임시 디렉터리는 POSIX `0600` 테스트에 부적합했다.
  여유 공간이 있는 WSL ext4 임시 경로에서 재실행해 480건 통과·22건 제외로
  완료했다. 프론트엔드 타입 검사·Vitest 87건·Next.js 빌드도 통과했다.
  중간 후보의 Docker 백엔드 전체 실행은 43%에서 중단했고 전용 테스트
  컨테이너 제거를 확인했다. 3초 목표용 최종 변경 뒤 처음부터 재실행한다.

## 2026-10-01 — PR #59 적대적 리뷰 보강과 90일 시계열 단일 스캔

- `13a0ca0` 후속 James/Popper 독립 리뷰에서 버킷 양끝 경계·구형 이력
  전체 반환·worker 잔존 확인을 P1로 재발견했다. 정확한 경계 관측을 두
  버킷 후보에 넣고 PostgreSQL 경계 테스트를 강화했다. 구형 이력 호출은
  1,000건 초과도 200·전체·시간순을 유지하고, 명시적 `limit`만 빠른
  페이지로 사용한다. 커서 HMAC과 worker 프로세스 확인을 더했으며 부분
  교체 실패 시 후보 daemon도 무조건 중지한다. E2E는 3×2 페이지와 한 번의
  6건 응답을 대조하고, 경합 중인 고속도로 실행도 완료까지 추적한다.
- 최신 변경본의 WSL 표적 49건·프론트엔드 타입 검사는 통과했다. 전체
  WSL/Docker·새 CI·두 독립 재리뷰·n150 실측은 아직 진행 전이다.
- `47546f9` 재리뷰에서 커서의 프로세스별 임시 서명 키·라이브 E2E의 수집
  경합·daemon 중지 실패 확인 누락을 발견했다. 커서 키를 비공개 DB DSN에서
  용도 분리해 안정적으로 파생하고, E2E는 첫 키를 기준으로 1,000건 참고
  페이지와 대조한다. daemon 중지 여부를 다시 확인하며 역방향 고아 worker
  감사도 추가했다. 운영 읽기 전용 SQL 비교는 90일·10분 12,960행 모두
  일치했다. 진단 스크립트의 `p.*` 과다 투영을 앱과 같은 좁은 칼럼으로
  고친 뒤 가열된 DB 계획은 약 0.29초였고, 첫 실행은 약 3.23초였다.

- `c815e59`의 PR/push CI 백엔드·프론트엔드·관리 UI가 모두 통과했다.
  James/Popper 독립 적대적 리뷰는 이력 API의 묵시적 1,000건 잘림·순서 변경,
  날짜 범위 기본 간격 변경, 상대 시계열의 수집 공백 은폐, Dagster 활성 작업 중
  배포·고아 실행 정리 가능성, 부분 배포 실패 시 구 daemon 혼용을 지적했다.
- 구형 이력 호출의 전체 반환·시간순 계약을 복원하고, 명시적 `limit`에만
  최신순 커서 페이지를 적용한다. 커서에는 고정 조회 시작 시각·필터를 넣고
  서명으로 조작을 거부한다. 날짜 범위 기본 10분을
  복원하고 마지막 관측점 앞의 빈 버킷을 유지한다.
- 재리뷰에서 정확히 버킷 경계의 관측이 다음 버킷에도 남아야 하는 기존
  양끝 포함 의미를 발견해 단일 스캔 SQL의 후보 버킷을 보강했다. 부분 배포
  실패 때는 후보 daemon도 중지하고 worker 존재를 별도 검사한다.
- n150 운영 데이터의 90일 시계열 10/17/60분 간격은 기존 SQL과 새 단일 스캔
  SQL의 모든 행이 일치했다(10분 12,960행). 새 SQL의 DB 실행은 약
  0.12~0.42초였으나 새 버전의 HTTP 응답 1초 목표는 배포 후 검증해야 한다.
- 배포는 daemon 부재 시에도 Dagster 활성 실행을 확인하며 부분 교체 실패에
  구 daemon만 복구하지 않도록 막았다. 고아 실행 정리는 적용 직전 Dagster
  GraphQL 확인에 실패하거나 활성 실행이 있으면 중단한다. WSL 프론트엔드
  87건·빌드, 배포/정리 표적 27건, 이력/시계열 표적 18건은 통과했다.
  백엔드 전체·Docker·후속 독립 리뷰·n150 재배포/E2E는 진행 전이다.

## 2026-10-01 — PR #59 운영 계측과 대용량 이력 분할

- 후보 `7bc074e`의 Docker 백엔드 전체 459건(22건 제외), WSL/Docker
  프론트엔드 87건·빌드, 직전 런타임 후보의 WSL 백엔드 458건(22건 제외), CI의
  백엔드·프론트엔드·관리 UI와 James/Popper 독립 재리뷰가 통과했다.
  n150 배포 뒤 `/health.release_sha`에서 동일 SHA를 확인했다.
- n150의 저장 API 22개 경로를 각 3회 본문 수신까지 측정했다. 30일 전체
  `/v1/parking/history`는 약 52MB·최대 10.698초, GMP 7일 이력은
  최대 2.371초였다. 일부 작은 응답도 호스트 I/O 부하 중 최대 1초를
  넘었다. 따라서 엄격한 1초 목표는 아직 미달이다.
- Dagster/앱 실행 대조에서 9월 21~29일에 남은 고아 `running` 10건을
  발견했다. 대상 ID·4시간 이상 경과·Dagster 활성/worker 부재를 확인하고
  원본 데이터 삭제 없이 `failed`로 종료 기록했다. 재대조는 Dagster 0건·
  앱 실행 0건으로 통과했다. 첫 운영 웹 E2E는 정리 전 상태로 15/16,
  정리 후 재실행은 16/16 통과했다.
- 30일 전체 관측 키 1,001건의 `EXPLAIN ANALYZE`는 약 0.9~5ms,
  이 키에 최신 유효 관측값을 연결한 페이지 조회는 약 7ms였다.
  사용하지 않는 52MB 원시 목록 반환을 최신순 1,000건 커서 페이지로
  바꾸고 공항/주차장 식별 필드를 추가했다. 동일 관측 시각의 여러
  주차장이 페이지 경계에서 빠지지 않는 테스트와 OpenAPI를 갱신했다.
  새 후보의 전체 테스트·운영 재배포·1초 재계측은 진행 중이다.

## 2026-10-01 — 두 번째 독립 적대적 재리뷰의 잔여 결함 보강

- 최종 WSL 전체 458건 통과·22건 제외, 프론트엔드 WSL/Docker 87건 통과,
  CI 백엔드·프론트·관리 UI 통과 뒤 Docker 백엔드 전체에서 453건 통과·
  22건 제외·6건 실패를 발견했다. 새 감사 스크립트 테스트가 컨테이너의
  `/app/scripts` 대신 `/scripts`를 읽던 테스트 경로 문제다. 두 레이아웃을
  모두 찾도록 수정하고 WSL/Docker 표적 각 6건 통과를 확인했다. 최종
  Docker 전체 재실행·운영 배포·실측은 아직 미완료다.
- `d54a90e` 후속 독립 리뷰에서 유가 worker 종료 뒤 앱 DB에 남는 고아
  `running` 실행과, 활성 건수/목록의 조회 시점 경합을 추가 지적했다.
  n150 사후 검증은 Dagster의 활성 job·시작 시각과 앱 `running` 행을
  일대일 대조한다. 활성 목록의 총수는 같은 SQL 문장의 window count로
  계산한다. 드문드문 남은 단독 관측점에는 별도 점 마커를 그린다.
- 후속 James 검토에서 취소 중인 Dagster 실행이 살아 있는 worker 없이도
  앱 실행과 매칭되던 문제를 발견했다. `STARTED` 실행만 앱 실행과 매칭하고,
  `CANCELING`·worker 종료를 주입한 회귀 테스트를 추가했다. 단독 점은
  지도 배경과 구분되는 채움·테두리 색을 지정했다.
- James/Popper 재리뷰는 상대기간 마지막 점의 오래된 주차장 재합산,
  차트가 중간 공백을 선으로 연결하는 표시, 10건 밖의 고아 run 누락,
  정상적인 최대 2시간 유가 수집의 E2E 오판을 P1로 지적했다.
  별도로 배포 실패 뒤 이전 daemon 이미지 복구 불가와 concurrent index
  삭제를 포함한 downgrade의 비원자성도 P1이었다.
- 상대기간 마지막 점은 한 버킷 간격 이내 관측만 합산하고, 차트는 연속된
  관측 구간마다 별도 선·영역을 그린다. 수집 현황은 최근 10건과 별개로
  모든 `running` run 수 및 최대 100건의 목록을 제공해 10건 밖의 실행도
  검사한다. E2E는 고속도로 진행 run의 실제 완료를 기다리고 정상 유가
  run에는 2시간 상한과 여유를 적용한다. Dagster 상태와 실제 worker를
  대조하는 n150 읽기 전용 사후 검증을 추가했다.
- `0021` downgrade는 테이블 설정만 원자적으로 되돌리고 covering index는
  남긴다. 재적용 시 부분 인덱스까지 구분해 정의를 검증한다. 이 보강의
  표적 테스트는 통과했지만 전체 CI·WSL Docker·운영 실측은 아직 미완료다.

## 2026-10-01 — PR #59 독립 적대적 재리뷰 보강

- `9af86b3`의 두 CI 실행에서 백엔드·프론트엔드·관리 UI가 모두 통과했다.
  WSL 백엔드 447건 통과·21건 건너뜀, 프론트 85건·빌드를 확인했다.
  독립 James/Popper 리뷰는 운영 1초 재측정 부재, 배포 직후 수집기 건강
  확인 누락, 0021 downgrade의 부분 실패, 주차 시계열 관측 공백 이월,
  live E2E가 짧은 고아 수집 실행을 통과시킬 가능성을 P1로 지적했다.
- daemon `healthy`를 배포 성공 조건으로 추가하고, downgrade에서 잠금이
  필요한 테이블 설정 복구를 index 삭제보다 먼저 수행하도록 바꿨다.
  동일 이름의 예상치 못한 index도 생성 완료로 오인하지 않게 열 구성을
  검사한다. 주차 시계열은 버킷 이전 한 간격 안의 관측만 표시한다.
  공개 수집 현황의 최근 실행 목록을 이용해 live E2E가 관측한 running run의
  실제 성공 종료를 기다리도록 했다. 30일 무필터 이력도 운영 성능 검사에
  포함했다. 표적 36건·Playwright 목록 로딩은 통과했으며, 수정본 전체
  CI·운영 측정은 아직 완료되지 않았다.

## 2026-10-01 — 주차 30일 이력 계획 분석·배포 드레인 보호

- n150 `parking_snapshots`의 실제 약 77만 행과 추정 3.6만 행이 크게 달랐고
  `last_analyze`가 없었다. `ANALYZE` 뒤 공항·관측시각 인덱스를 선택했지만,
  GMP 30일 약 6만 행 heap 접근이 많아 부하 중 SQL 계획이 약 10초였다.
  `0021`에 공항·관측시각 covering index와 테이블별 auto-analyze 임계비
  0.02를 추가했다. index-only 여부와 운영 1초 목표는 배포 후 재측정 전이다.
- 기존 배포에서 수집 실행 중 code-server 교체로 고아 Dagster run이 생긴
  경로를 막기 위해 빌드 후 daemon을 정지하고 실행 0건을 확인한 뒤에만
  Compose를 교체하도록 했다. 조회 실패·30분 초과 시 전환을 중단하고
  daemon을 재기동한다. 정적 순서·복구 테스트와 `bash -n`은 통과했다.
  전체 WSL·Docker·CI·적대적 리뷰·운영 E2E는 아직 진행 전/진행 중이다.

## 2026-10-01 — n150 운영 E2E·배포 중 수집 실행 복구

- 최종 후보 `0a9a1dd`의 CI 백엔드·프론트엔드·관리 UI가 모두 통과했고,
  독립 적대적 재리뷰 2명 모두 새로운 P0/P1을 찾지 못했다. n150 메인 API·
  Dagster·웹과 별도 관리 API·UI를 같은 후보로 배포해 `/health.release_sha`와
  Alembic `0020`을 확인했다. WSL SQLite 440건(21건 제외), WSL Docker
  440건(21건 제외), PostgreSQL 표적 4건, 관리 UI 단위 125건·빌드는 통과했다.
- 운영 HTTPS 브라우저 E2E 첫 실행은 관리자 455건 통과·2건 실패·2건 선택
  제외였다. 차트 대기 5초는 혼잡 시 불안정했고, 접힌 제공기관 상세의 문구를
  펼치지 않고 가시성 검사하는 테스트 오류가 있었다. 대기 시간을 15초로
  늘리고 상세를 펼친 뒤 검사해 재실행 457건 통과·2건 선택 제외·실패 0건이다.
  메인 웹 E2E는 고속도로 수집 상태 문제를 복구하고 진행 중인 최근 실행도
  15분 이내라면 정상으로 판정하도록 고쳐 16건 모두 통과했다.
- 메인 배포 중 16:30 UTC에 시작한 고속도로 Dagster 실행
  `5571dd47-e51f-46fa-9582-bed58ff6fcf7`의 code-server가 16:33 UTC에
  교체되면서 실제 worker는 사라졌지만 실행과 `collection_runs.id=20793`은
  계속 running이었다. PID 10991/10995 부재와 컨테이너 시작 시각을 확인한
  뒤 해당 Dagster 실행만 실패 보고하고 해당 수집 행만 조건부 failed로
  변경했다. 예약된 실행이 재개되어 고속도로 소통·돌발 성공 시각이 갱신됐다.
  배포 스크립트의 빌드·실행 전환 사이에 작업을 드레인하는 보호는 별도 구현이
  필요하다. 이번 수동 조치가 일반적인 자동 복구를 뜻하지는 않는다.
- n150 저장 API 21경로×3회 엄격 계측은 1초 목표를 통과하지 못했다.
  추가 5회 온도 측정도 7일 주차 이력 최대 1.870초, 30일 이력 최대
  11.269초, 유가 목록 최대 5.180초, 유가 지도 5,000곳 중앙값 1.330초·
  최대 4.525초였다. 공유 호스트의 동시 작업·대용량 응답을 분리해 분석하고
  재측정하기 전에는 PR #59를 머지하지 않는다.

## 2026-10-01 — 유가 읽기 모델 적대적 재리뷰 보강

- 최종 재리뷰 James(Hooke)/Popper(Kuhn)는 원본–MV 대조 SQL 자체가 실패하면
  오류·재시도가 남지 않는 P1과, 첫 작업 전 상태 행이 없으면 `/fuel` 화면이
  지도보다 늦게 경고하는 P2를 독립적으로 찾았다. 대조 시작 시 세대·최종 성공
  시각을 잡고 완료 전 예외를 명시적인 실패로 남기며, 수집 현황 API에도 공통
  `fuel_prices_stale`을 제공해 상태 행이 없어도 경고하도록 수정했다. SQL 실패
  주입과 상태 행 누락 PostgreSQL 테스트, 관리 UI E2E를 추가했다. PostgreSQL
  표적 4건과 관리 UI 단위 125건·빌드는 통과했다. 최신 전체 CI·운영 검증 전이다.
- `d93147e` CI는 PostgreSQL 백엔드 458건, 프론트엔드·관리 UI를 통과했다.
  WSL SQLite 440건(17건 제외), WSL Docker 440건(18건 제외), 관리 UI 단위
  125건·Next.js 빌드도 통과했다. 독립 재리뷰 James(프론트)와 Popper(DB/운영)는
  낮은 ID의 늦은 커밋을 재대조하다 실패하면 오류가 누락되는 P1을 찾았다.
  갱신 시도에 원본-MV 차이와 직전 성공 시각을 보관해, 다른 성공이 끼지 않은
  실패만 오류·5분 재시도로 기록하도록 고쳤다. 해당 PostgreSQL 표적 5건은
  통과했다. `/fuel` 현황에도 읽기 모델 지연 경고를 추가하고, 지도는 지연이
  없는 경우에도 마지막 가격 반영 시각을 표시한다. 두 화면의 E2E를 추가했다.
- 두 리뷰어가 지적한 낮은 ID 커밋 직후부터 다음 5분 작업까지의
  `fuel_prices_stale=false` 가능성은 정기 수집의 일관성 경계로 문서화한다.
  운영 배포 전 구버전 미종료 수집은 최근 30분 0건으로 확인했다. 공개 응답의
  `false`는 절대 최신성 보증이 아니며 마지막 MV 성공 시각을 제공한다.
  API 요청에 전량 대조를 추가하면 1초 응답 목표를 위반하므로, 운영 원본 약
  57만 행의 전량 대조 실측 1.848초를 근거로 5분 백그라운드 작업을 유지한다.
  이력 증가 시 60초 문장 제한에 접근하는지는 계속 감시한다. 최종 CI·운영
  배포·HTTPS E2E 전이므로 PR #59는 아직 Draft다.

## 2026-09-30 — 적대적 재리뷰와 버스정류장 좌표 파일 검토

- 후속 최종 재리뷰 James/Popper는 최대 ID가 커밋 순서가 아닌 점, 최초 상태
  행 생성 충돌, 체크포인트 기반 갱신 실패의 상태 누락, 공개 유가 응답의
  신선도 표식 부재, 제공기관 상태와 지도의 불일치를 지적했다. 최초 생성은
  PostgreSQL `ON CONFLICT DO NOTHING` 후 재조회로 바꾸고, 체크포인트 실패도
  세대·행 잠금 조건 아래 오류와 재시도를 기록한다. 5분 고속도로 작업은
  최대 ID가 같아도 원본 최신 행과 MV의 값·시각을 대조해 역전 커밋/제자리
  수정을 복구한다. 지도·공개 유가·제공기관 상태는 공통 신선도 판단을
  사용한다. 전용 PostgreSQL 역전 커밋·제자리 수정·최초 생성 경합·실패
  상태·빈 데이터 경고 테스트 5건은 통과했다. 최종 CI·운영 배포/계측 전이며 목표 달성으로
  판정하지 않는다.
- 재리뷰 James/Popper가 구버전 Dagster 유가 작업의 늦은 원본 커밋,
  날짜 범위 조회의 저장 OpenAPI 기본값 불일치, MV 실패 시 지도 유종 필터의
  구가격 오인 가능성을 P1으로 지적했다. `0020` 체크포인트로 구버전 커밋을
  다음 작업에서 감지하고, 지도 응답에 `fuel_prices_stale`·마지막 갱신 시각을
  추가해 지도 경고를 표시한다. 저장 OpenAPI를 재생성하고 런타임 스키마와
  일치하는 계약 테스트를 추가했다. 수집 현황의 MV 오류 문구도 전용 안내로
  고쳤다. 전용 PostgreSQL 재현 3건·`alembic check`와 관리자 단위 125건은
  통과했고, 최종 전체 CI·운영 계측 전에는 완료로 판정하지 않는다.
- 최종 성능 후보 `820df07`의 CI 백엔드·프론트엔드·관리 UI가 모두 통과했다.
  WSL PostgreSQL 449건, SQLite 438건(11건 제외), WSL Docker 백엔드
  438건(11건 제외)도 통과했다. 이 수치는 아래 후속 수정 전의 후보다.
- 독립 읽기 전용 적대적 리뷰 James/Popper에서 각각 배포 전환 직후
  `fuel_latest_prices` 상태 행 부재, 실패 기록과 새 유가 배치의 세대 경합을
  P1으로 지적했다. 첫 PostgreSQL 작업에서 누락된 상태 행을 만들고 즉시
  갱신하도록 수정했다. 실패 경로는 상태 행을 잠그고 시도 세대가 같을 때만
  5분 후로 미룬다. 두 경로의 전용 PostgreSQL 회귀 테스트를 추가해
  관련 4건이 통과했다. 비활성 수집의 과거 오류·재시도 표시(P2)도
  숨기고 SQLite 계약 테스트 1건을 통과시켰다. HTTPS 관리자 경로의
  본문 수신·동시 로딩 측정(P2)은 n150 재배포 후 수행한다.
- [국토교통부 전국 버스정류장 위치 파일](https://www.data.go.kr/data/15067528/fileData.do)을
  읽기 전용으로 조사했다. 2025-10-31 시점의 연간 파일이며 제공 페이지에는
  206,022행으로 표기되지만 실제 내려받은 CSV에는 227,065개 `NODE_ID`가
  있었다. 위경도 12개는 국내 좌표 범위 밖이거나 누락됐다. 운영 터미널
  803곳과 `NODE_ID` 직접 일치는 0건이다. 좌표 없는 649곳 중 이름
  일치 후보 203곳, DB 도시명까지 일치하는 후보 41곳, 그중 단일 좌표
  후보 7곳이다. 이는 터미널 좌표 자동 확정 수가 아니며 시설명·주소·
  승차 위치 확인이 필요하다. 파일을 정류장 자체의 독립 좌표 원천으로
  사용하는 것은 가능하다. 이번 성능 PR에서 대량 좌표를 변경하지 않는다.

## 2026-09-30 — 운영 2차 지연 분석과 대용량 응답 축소

- n150에 `afea369`을 배포했고 `/health` SHA, Alembic `0019`, 유가 최신 가격
  MV 59,265행을 확인했다. 변경 직전 DB 덤프는
  `/home/digitie/backups/forest/forest-pre-pr59-0019-20260930.dump`에
  925MB·권한 0600으로 보관한다. SHA-256은
  `347a745732110f8c820a3ddb1b952eeb38b8677f15ff718bbbd5f0`이며
  DB 컨테이너의 `pg_restore -l`이 통과했다. 실제 복원 시험은 아니다.
- 운영 전체 조회 표본에서 30일 주차 이력 6.1MB 최대 1.242초,
  유가 지도 5,000곳 6.8MB 최대 2.000초, 90일 기본 API 시계열
  최대 1.800초로 1초 목표를 넘었다. 유가 지도 반복 10회 중앙값은
  1.262초였다. 주유소 선택 SQL은 약 18ms, 최신 가격 25,000행 조인은
  약 27ms이므로 추가 인덱스보다 ORM 객체 생성·응답 크기를 줄이기로 했다.
- 후속 코드 `63fe491`에서 지도 주유소·가격을 표시 필드만 투영하고,
  PostgreSQL 30일 이력은 필드 투영 후 Core JSON 인코더로 바로 반환한다.
  전용 로컬 표본의 지도 5,000곳 10회 중앙값 0.527초·최대 0.652초,
  30일 이력 10회 중앙값 0.405초·최대 0.495초였다.
- 90일 범위 API의 기존 10분 기본 간격은 12,960점으로 과했다. 화면은
  이미 90일을 60분으로 명시하고 있었다. 명시 간격은 그대로 보존하면서
  날짜 범위 기본값을 화면과 같은 3일 이하 10분, 4~14일 30분,
  15~90일 60분으로 변경했다. 운영의 명시적 90일·60분 조회는 5회
  최대 0.512초, 로컬 새 기본값은 5회 최대 0.141초였다. API 계약·
  경계 테스트를 함께 갱신했다. 운영 최종 후보 재측정 전이라 목표 달성으로
  판정하지 않는다.

## 2026-09-30 — 저장 데이터 조회 1초 목표 착수

- 운영 직접 API 기준 유가 목록 1,000곳 3.84~4.67초, 유가 지도 5,000곳
  1.78~4.09초, GMP 통합 분석 1.57~2.28초를 재현했다. 운영 DB는 고속도로
  원본 약 1,241만 행·유가 이력 약 57만 행이다. 유가 최신 가격 SQL 실행 계획은
  약 83ms이므로 원본 JSONB ORM 적재와 주유소별 가격 재순회가 큰 비용이었다.
- `0018_fuel_latest_prices`의 동시 갱신 MV와 이력 정렬 인덱스를 추가하고,
  유가 목록·지도·유종 필터가 이를 읽도록 했다. 이후 적대적 리뷰를 반영해
  원본 수집 커밋과 MV 갱신을 분리했다. 주차 공휴일 패턴은 선택된 한국 날짜만 읽는다.
- 전용 로컬 PostgreSQL의 빈 DB 및 12,000곳·12만 가격 이력 기존 데이터 DB에
  migration을 적용하고, `alembic check`, 실제 수집/MV 갱신, 갱신 실패 시 원본 보존·재시도,
  NULL 최신 가격 필터를 확인했다. 이 표본의 유가 목록 1,000곳은 약 0.10초,
  지도 5,000곳은 약 0.70초였다. 운영 성능은 배포 후 별도로 판정한다.
- 독립 적대적 리뷰 2건에서 Alembic MV 반영·PostgreSQL 테스트·운영 성능
  게이트 공백을 지적받아 마이그레이션 비교 제외, PG 직접 수집/실패 테스트,
  반복 성능 측정 스크립트를 추가했다. 최종 재리뷰와 운영 검증은 진행 중이다.
- 첫 CI PostgreSQL 전체 테스트는 기존 `0015` 잠금 복구 테스트가 `0018`까지
  downgrade하는 과정에서 잠긴 원본 인덱스보다 MV를 먼저 제거해 실패했다.
  `0018` downgrade를 인덱스 우선·3초 잠금 상한으로 바꾸고, 실패 후 MV 보존 및
  잠금 해제 뒤 head 복구를 전용 PostgreSQL 테스트에서 재현·통과시켰다.
- n150 배포 전 앱 DB custom-format 백업을
  `/home/digitie/backups/forest/forest-pre-pr59-20260930.dump`에 생성했다.
  962,792,759바이트·권한 0600이고 SHA-256 및 `pg_restore -l`이 통과했다.
  이는 실제 복원 시험을 대체하지 않는다.
- 추가 API 전수 표본에서 GMP 주차 이력 30일 조회 2.90초(60,585행)를
  확인해 응답 네 필드만 읽고 동일한 live 우선순위로 SQL에서 중복 제거하도록
  바꿨다. 30일 경로를 반복 성능 검사 목록에 추가했다. WSL SQLite의
  중복·우선순위 계약 테스트는 통과했고 운영 지연 판정은 배포 뒤 수행한다.
- n150 1차 배포 `70ac9b8` 후 직접 API 반복 측정에서 30일 이력 최대 1.602초,
  유가 지도 5,000곳 최대 1.258초, 통합 분석 최대 1.479초로 목표 미달을
  확인했다. 첫 리뷰가 짚은 실제 이력 화면의 90일 시계열은 3.3~3.6초였다.
  후속 패치에서 Pydantic JSON 이중 직렬화를 제거하고 시계열을 DB LATERAL
  최신 관측 집계로 변경했다. 로컬 약 20만 행 표본 90일 응답 0.31~0.32초,
  12,000 주유소·60,000 가격 표본 지도 5,000곳 0.73~0.81초를 측정했다.
  운영 재배포 후 실측, UI E2E, CI 재검증은 아직 남았다.
- DB 시계열의 모든 차트 점을 기존 Python 계산과 비교하는 한국시간 자정·중복
  관측 테스트, 마지막 bucket 뒤 관측만 있는 날의 빈 bucket 유지 테스트를 추가했다.
  원본 커밋과 MV 갱신 사이의 경합은 처음에는 advisory lock으로 막았으나 원본
  커밋까지 잠금 대기시키는 문제가 있어 `0019` 세대값의 조건부 예약 해제로 바꿨다.
  MV 실패 뒤 고속도로 수집 경로에서 오피넷 재호출 없이 재시도하는
  PostgreSQL 테스트도 통과했다.
- 최종 독립 재리뷰에서 MV 원본 커밋·갱신 경합과 고속도로 run 오판 P1을
  각각 지적했다. advisory lock이 갱신 중 새 원본의 pending 표지를 잃지 않도록
  보장하는 동시 실행 테스트가 통과했다. 대기 중 MV 재시도가 실패해도 정상
  고속도로 run은 성공으로 유지되고 MV 상태·로그에만 오류가 남는 테스트도
  통과했다. 두 리뷰어의 수정 재확인은 진행 중이다.
- `0019` 열 추가·제거에 3초 잠금 상한을 적용했다. 전용 로컬 PostgreSQL에서
  `forest_collection_states` 잠금을 40초 유지한 채 downgrade하자 약 3초 후
  `LockNotAvailableError`로 종료되고 Alembic 버전은 `0019`로 유지됐다.
  읽기 모델 실패 상태 기록도 잠길 때는 overdue(10분 초과)만으로 관리자 경고를
  띄우도록 보강했다.
- 두 독립 적대적 재리뷰어가 `0019` 세대값의 조건부 예약 해제, MV 잠금 실패의
  고속도로 실행 분리, 관리자 실패·지연 경고, 마이그레이션 잠금 상한을 각각
  재검토해 남은 P1이 없다고 판정했다. 이 판정은 정적 리뷰이며 CI·운영 성능·
  live E2E를 대체하지 않는다.

## 2026-09-30 — 운영 좌표 보강 실행과 미확보 시설 CSV

- n150에서 버스·항구 공식 기준정보 Dagster 작업을 각각 수동으로 한 번 실행했다.
  두 run은 성공했고 뒤따른 VWorld/Kakao 보강 4회도 성공했다. 기존 영수증의
  재호출 보호(정상 30일·불완전 응답 1일)로 신규 제공기관 호출·신규 좌표 저장은
  각각 0건이다.
  현 운영 DB의 좌표는 항구 142/749, 버스 터미널 154/803으로 실행 전과 같다.
- [좌표 미확보 CSV](reports/unlocated-port-terminals-2026-09-30.csv)에 항구 607,
  버스 터미널 649곳을 공식 코드·이름·제공자별 결과와 함께 저장했다. 항구의
  자동 검색 제외 310, 검색 결과 없음 139, 후보 검증 불가 141, 페이지 불완전 17건과
  버스 터미널의 제외 83, 결과 없음 158, 후보 검증 불가 389, 페이지 불완전 19건이다.
  CSV는 운영 PostgreSQL의 단회 추출본이며 제공자 오류 0건을 임의로 좌표 확보로 바꾸지 않는다.
  별도의 실제 시설 교차 확인 없이 섬 중심점·항로 안내 점을 대입하지 않는다.
- 두 독립 적대적 리뷰(James: 운영자 활용·CSV, Popper: DB·출처)에서 P0/P1은
  없었다. P2로 지적된 결과 없음/후보 검증 불가 분리, 특수 `통합단말` 경고,
  지역 공란·UTF-8 가져오기·캐시 1일/30일 차이·추출 근거를 CSV와 좌표
  운영 문서에 반영했다.

## 2026-09-30 — PR #56 최종 CI·머지

- 최종 후보 `78aa77d`의 중복 백엔드 CI가 각각 439건 통과했고 프론트엔드·
  관리자 CI도 모두 통과했다. 두 독립 적대적 리뷰에서 남은 P0/P1이 없음을
  확인한 뒤 [PR #56](https://github.com/digitie/kor-travel-transport/pull/56)을
  `5de3a51e4249f9a6890ed42bf632fe2aa468f69a`로 머지했다.
- 운영 기능 코드 `5c65169`의 HTTPS E2E는 453건 통과·선택적 Kakao 실호출
  1건 제외였고, 최종 후보의 나머지는 배포 스크립트·테스트·문서다. n150에는
  최종 후보를 stage-only로 올려 표식·잠금·이전 SHA 거부를 확인했으며 실행
  컨테이너는 불필요하게 재시작하지 않았다. 따라서 현재 API health의 실행 SHA는
  `5c65169`, stage 완료 표식은 `78aa77d`다.

## 2026-09-30 — PR #56 n150 배포와 좌표 보정 운영 검증

- 공식 항구·버스 터미널 적재 직후 VWorld→Kakao 보강을 연결하고 기존 공식 행에만
  좌표를 수동 입력하는 관리자 UI/BFF/backend 계약을 배포했다. n150의 forest와
  관리자 릴리스 파일·API `/health.release_sha`는 모두 `5c651697af94960ed5df5761c4ed2484546a943b`다.
  API·프론트엔드·Dagster·관리자 세 서비스가 healthy이며 공개 HTTPS 로그인은 200이다.
- WSL·Docker 백엔드 전체 회귀는 각 426개 통과·6개 제외, 일반 프론트엔드 85개,
  관리자 단위 125개·빌드와 CI 백엔드·프론트엔드·관리 UI 중복 실행이 통과했다.
  두 독립 적대적 리뷰에서 P1 해소를 확인했다. 운영 HTTPS에서 좌표 보정 모바일·
  데스크톱과 비파괴 BFF 쓰기 경로 6건, 지도·shadcn 집중 29건이 통과했다.
- 운영 앱 DB의 새 백업은 600초 제한으로 실패했으며 백업 도구가 남긴 고아 `pg_dump`가
  이미 삭제된 임시 파일에 계속 쓰고 있었다. 해당 프로세스만 정확히 확인해 종료하고,
  2026-09-29 앱 DB 백업의 SHA-256 무결성을 확인했다. Dagster DB는 새 백업을 생성했다.
  첫 배포 동기화는 높은 디스크 부하로 SSH가 종료돼 운영 컨테이너는 그대로였으나
  `.release-sha`가 지워졌다. 실행 이미지와 API SHA를 대조해 이전 값을 복구하고,
  중단 시 현재·관리자 릴리스 식별자를 `rsync --delete`에서 보존하도록 고쳐 재배포했다.
  최종 리뷰에서 이전 릴리스 표식만으로는 중단된 부분 동기화를 감지할 수 없다는
  P1을 발견해, backend·관리자 동기화 시작 시 stage 완료 표식을 무효화하고
  backend 전체 복사 뒤에만 새 표식을 원자적으로 발행하는 원격 검증을 추가했다.
  재리뷰에서 Dagster Compose 단독 교체도 같은 checkout을 변경함을 확인해 해당
  경로의 설치 전 무효화도 보강했다.
  독립 리뷰에서 동시 backend·관리자 배포 경합도 확인해 세 소스 변경 경로와 수동
  원격 배포에 같은 `flock`을 적용했다. 최종 독립 재리뷰 2인은 P0/P1 없음으로
  확인했고, 최신 WSL·Docker 배포 보호 테스트는 각 18건 통과했다.
  첫 최종 CI 백엔드는 테스트용 임시 `APP_DIR`에 운영 절대 잠금 경로가 없어
  Dagster 긴급 재배포 스크립트 테스트 13건이 실패했다. 잠금 파일을 `APP_DIR`의
  부모에서 계산해 운영에서는 기존 공통 경로를 유지하도록 고쳤고, 해당 스크립트와
  배포 보호 테스트 합계 31건이 WSL·Docker에서 각각 통과했다.
  추가 재리뷰에서 상대경로·심볼릭 링크 `APP_DIR`이 같은 checkout에 다른 잠금을
  만들 수 있음을 지적해 `realpath` 정규화와 두 회귀 테스트를 추가했다. 최신 관련
  33건은 WSL·Docker에서 각각 통과했다.
  최종 커밋의 CI 백엔드 한 실행은 439건 통과했지만 다른 실행과 그 재시도는
  통계 동시 대기 테스트의 `calls == 1` 시간 경쟁으로만 실패했다. 요청별 시작 시각이
  다른 상황에서 순차 재진입은 허용하고 동시 집계 최대 1·모든 504·슬롯·잠금 반환을
  검증하도록 테스트 계약을 정교화했다. 관련 WSL·Docker 각 38건 통과·1건 제외.
  중단된 6.2MB 임시 stage만 확인 후 정리했다. 이번 변경에는 DB migration이 없다.
- 운영 전체 UI E2E는 4개 워커에서 n150 부하 40대·로그인 지연·HTTP/2 stream 거절로
  중단했다. 1개 워커 집중 재실행 29건과 전체 HTTPS 재실행 453건이 통과했다
  (선택적 Kakao 실호출 1건 제외, 실패 0건). 추가된 관리자 좌표 폼 때문에 기존
  지도 테스트의 중복 문구 선택을 구체화하고 로그인 전환 완료 대기를 보강했다.
  운영의 비파괴 검사는 존재하지 않는 공식 코드에 대한 404 확인이므로 실제 좌표 저장·
  DB 왕복을 검증한 것으로 해석하지 않는다.

## 2026-09-30 — 항구·버스 터미널 좌표 보정 후보

- `codex/port-terminal-manual-location`에서 기준정보 수집 후 기존 VWorld·Kakao 수집기를
  순차 실행하도록 연결했다. 기존 receipt·일/월 쿼터·독립 정기 job은 유지한다.
  KOMSA 일부 유예가 있어도 양쪽 보강은 실행하고, 결과는 Dagster 부분 실패로 남긴다.
- 관리자 지도 상세에 공식 항구·버스터미널 기존 행만 수정하는 좌표 폼을 추가했다.
  BFF 세션·origin·전용 쓰기 토큰, backend 공식 ID/이름/지역/이전 좌표 대조, 수동 좌표
  우선순위 및 공식 이름·지역 변경 시 해제를 적용했다. 전체 편집 이력은 아닌 마지막
  근거·시간·이전 좌표를 JSON에 남긴다.
- James/Popper 독립 적대적 리뷰의 모바일 도달성, 오래된 폼 덮어쓰기, 운영 쓰기 경로
  검증, 명칭 변경, 배포 버전 불일치 지적을 수정했다. 재리뷰와 전체 검증은 진행 중이다.
- n150 비추적 운영 `.env.server14`에 별도 쓰기 토큰을 생성하고 0600 설정 백업을
  남겼다. 값은 출력하지 않았다. 기존 배포 SHA는 아직 `643b97e`이며 새 코드 배포·
  live E2E·PR 머지는 미완료다.

## 2026-09-30 — PR #54 최종 병합 확인

- 최종 HEAD `41e5b9a`의 GitHub CI 백엔드·프론트엔드·관리 UI가 중복 실행 두 건씩
  모두 통과했다. Actions의 `live-e2e` job은 수동 운영 E2E와 별개로 skipped였으며,
  운영 HTTPS Playwright 447개와 실제 Kakao 좌표의 지도 페이지 목록 모드·상세
  검증 1개는 별도 실행해 통과했다. 실제 마커 표시·클릭은 검증 범위 밖이다.
- Draft를 해제한 뒤 [PR #54](https://github.com/digitie/kor-travel-transport/pull/54)의
  `MERGED`와 squash merge commit `ac6605ad60bec1067f238f095716f2bcea576a3b`를
  확인했다. 이 기록은 완료 상태 반영만이며 추가 수집·배포를 한 것은 아니다.
- 문서 전용 후속 PR #55의 James/Popper 독립 리뷰에서 이전 `다음 한 작업`의
  현재 상태 충돌(P1), 목록 모드 E2E를 마커 검증으로 오인할 표현(P2), 항구의
  일반 위치 안내를 Kakao 출처 안내로 과장한 표현(P2), 운영 설정 백업의 키 보관
  누락(P2)을 확인했다. 현재 인수인계·백로그·검증 범위를 바로잡고 0600 설정
  백업도 키 회전·폐기 점검 대상으로 명시했다.

## 2026-09-30 — PR #54 n150 실수집·운영 UI 검증

- 코드 후보 `643b97e`의 백엔드·프론트엔드·관리 UI CI, WSL과 최신 Docker 이미지의
  백엔드 전체 테스트(각 419 통과·6 제외), 프론트엔드 테스트(각 85 통과), 관리 UI
  테스트 123개와 빌드, James/Popper 독립 적대적 재리뷰를 통과했다.
- 앱 DB와 Dagster DB의 사전 백업을 확인하고 n150의 forest 전용 Compose만 배포했다.
  API `/health`는 배포 SHA `643b97e3224d2de24f4c9a747d183c5c4b213baa`를 반환하고,
  Alembic은 `0017_bus_terminal_locations`다. HTTPS API·관리 UI는 200,
  Dagster health는 204, daemon은 healthy다. 관리자 자격증명은 변경하지 않았다.
- 비추적 운영 `.env.server14`의 VWorld·Kakao 키 및 수집 스위치를 확인했다. 파일 권한은
  0600이며 키 값을 로그·DB·문서에 남기지 않았다. Kakao 자체 한도는 설정 기본값인
  최근 24시간 5,000회·31일 50,000회, 순차 호출 간 최소 0.2초다. 제공기관 월간
  3,000,000회 쿼터와 별도로 교통 서비스가 훨씬 낮은 예산을 적용한다.
- VWorld 첫 운영 배치 1,149회 중 1,141건 완전·8건 불완전이었다. 항구 33곳,
  고속 터미널 45곳, 시외 터미널 107곳을 저장했다. 불완전 결과를 숨기지 않아
  CollectionRun은 `partial_success`, Dagster run은 실패로 표시되지만 성공분은 보존한다.
  같은 배치를 즉시 반복 호출하지 않았다.
- Kakao는 남은 대상에 964회 호출해 완전 928건·불완전 36건을 기록했다. 429·401·403은
  없고 Dagster run은 성공이다. 항구 99곳, 고속 터미널 1곳, 시외 터미널 1곳의
  검증 좌표를 추가했다. 최종 항구 142/749, 버스 터미널 154/803곳이 좌표를 갖는다.
  미확인 항구 607곳·터미널 649곳은 임의의 중심점으로 채우지 않는다.
- 운영 HTTPS 관리자 UI 전체 Playwright E2E 447개가 통과했다. 별도 실제 데이터 E2E는
  Kakao 출처 항구·터미널을 저장 API에서 찾아 지도 페이지 목록 모드·우측 상세의
  코드를 확인했다(1개 통과). 항구에는 제공기관을 특정하지 않는 항만 시설 검색
  안내, 터미널에는 Kakao 출처 안내가 표시된다. 마커 표시·클릭은 검증하지 않았다.
  이 E2E는 실제 운영 적재가 있는 경우
  `E2E_VERIFY_KAKAO_PLACE=true`로 별도 실행한다. PR 최종 CI와 병합은 후속 게이트다.

## 2026-09-29 — 항구·버스 터미널 좌표 후속 작업 착수

- n150 저장본에서 항구 749개 중 공식 좌표 10개, TAGO 터미널 고속 453개·시외 350개
  중 지도 좌표 0개를 확인했다. 코드·이름 연결 부족과 지도 좌표 부족을 분리했다.
- VWorld의 정확한 시설 이름·분류·시도 일치만 저장하는 일일 저속 보강, 버스 터미널
  좌표 migration, 지도/목록 API·관리자 표시를 feature branch에서 구현했다.
  현재 미배포·미머지이며 실좌표 증가량은 아직 확인하지 않았다.
- 사용자 요청에 따라 로컬 VWorld 키를 n150 비추적 `.env.server14`에 백업 후 복사했다.
  값은 로그에 출력하지 않았고 대상은 0600이다. `PLACE_LOCATION_COLLECTION_ENABLED`는
  아직 `false`라 키 복사만으로 실제 수집이 시작되지는 않는다.
- 사용자 제공 하루 1만 회·100 TPS 정보를 반영해 내부 상한을 100 TPS·최근 24시간 10,000회로
  조정했다. 단일 순차 호출이라 실제 TPS는 네트워크 응답 시간보다 높을 수 없다.
  중복 Dagster 실행이 합산 호출량을 높이지 않도록 PostgreSQL 실행 전체 잠금을 추가했다.
- 운영 기준정보 1,149건을 VWorld에 DB 저장 없이 전수 검색했다. 엄격 매칭 185건(항구
  33·고속 45·시외 107), 무결과 764건, 모호·불일치 192건, 불완전 페이지 8건이었다.
  기존 좌표 10건에 185건이 모두 적재되면 195/1,552곳이다. 아직 미배포·미적재다.
- 카카오 키워드 검색도 같은 후보 1,149건에 실제 호출했다. 전체 페이지 1,216회
  조회에서는 156건, 운영 수집기와 같은 첫 페이지 1,149회 조회·엄격 매칭에서는
  146건(항구 123·고속 14·시외 9)을 확인했다. VWorld와 중복은 미확인이라
  숫자를 더하지 않는다. 카카오 호출은 공식 일 10만·전체 월 300만보다 낮은
  자체 최근 24시간 5천·31일 5만 한도로 설정했다. 로컬 키는 Git 제외 파일에만
  저장했고, 이후 n150 비추적 환경파일에도 복사했다. 실제 수집은 아직 하지 않았다.
- James/Popper 독립 리뷰에서 live E2E 기대값, 목록 안내·식별 코드·좌표 출처,
  이름 변경 receipt 캐시, 예산 소진 상태, 불완전 페이지, 긴 PostgreSQL transaction을
  지적했다. 해당 항목을 수정하고 회귀 테스트를 추가했다. 기존 CI는 통과했으나 리뷰
  수정분의 전체 CI·운영 검증은 아직 전이다.
- Popper 재리뷰에서 원본 이름이 바뀌어도 검색어가 같으면 receipt가 재사용되는
  P1과 진단 스크립트가 VWorld 공용 키 장부를 우회하는 P1을 발견했다. 캐시 키에
  원본 이름을 추가하고 진단 스크립트를 삭제했다. James 재리뷰 P2인 초기 목록
  128건 제한은 조회 지연을 피하기 위해 유지하고 이름·코드 검색 안내를 제공한다.
- Popper의 receipt 복합 인덱스 제안(P2)은 이번 릴리스에서 보류한다. 현재 운영에
  `vworld_place` receipt가 없고 첫 배치 최대 후보가 1,149개이며 `source` 인덱스가
  이미 있다. 대형 `raw_api_responses` 전체에 신규 인덱스를 배포 중 만드는 위험보다,
  실적재 뒤 `EXPLAIN ANALYZE`로 조회 지연을 측정하고 필요 시 부분 인덱스를
  별도 migration으로 넣는 편이 안전하다.
- 카카오 좌표를 KOMSA/TAGO 기준정보 갱신 후에도 유지하고, 출처 원본을 보존한다.
  원본 이름·터미널 행정구역 변경 시 VWorld/카카오의 기존 receipt를 무효화한다.
  카카오 429 응답은 장소별 재시도가 아닌 키 전체 24시간 유예로 처리한다.
  401·403은 현재 배치를 중지하고 키 복구 직후 수동 재검증할 수 있게 한다.
  추가 페이지가 필요한 결과는 불완전으로 별도 집계한다. 독립 James/Popper가
  찾은 회귀를 수정하고 새 단위/API 테스트를 추가했으며 재리뷰와 전체 게이트를 진행 중이다.
- Popper 재리뷰 P2에 따라 429 냉각을 비밀키 지문별로 제한했다. 키 교체 후에는
  새 키로 재시도할 수 있고, 미확인 대상이 없으면 과거 429와 무관하게 정상 완료한다.
- 카카오 키는 Git 제외 로컬 파일에서 n150 비추적 `.env.server14`로 복사했다.
  대상은 0600이며 교체 전 설정은 n150 별도 백업 디렉터리에 보관했다. 수집
  스위치는 아직 켜지 않았으므로 이 단계에서는 외부 호출이 발생하지 않는다.
- 배포 전 Dagster 메타데이터 DB의 custom-format 백업
  `forest_dagster-pr54-20260929T141510Z.dump`(4,916,816바이트,
  SHA-256 `bed944d7a32b27c7c7f8a3cde96b6d331edf61d97ef8dfa87d7a7be220b4f95e`)을
  n150 `/home/digitie/backups/forest_dagster/`에 0600으로 저장했다. PostgreSQL 17
  `pg_restore --list`에서 `TABLE DATA`를 확인했지만 실제 복원 시험은 하지 않았다.
  검증 후 code-server 컨테이너 안의 임시 복사본은 제거했다.
- 앱 DB도 n150의 `/home/digitie/apps/kor-travel-forest/backups/`에
  `forest-pr54-20260929T141208Z.dump`(896,216,698바이트,
  SHA-256 `ea0dbf7fb5dd0a97c9b6d4dfdeb774cbcb630602a313443dea4cbae05f29798c`)로
  백업했다. `PGDMP` 시그니처와 PostgreSQL 17 `pg_restore --list`의
  `TABLE DATA` 포함 260줄을 확인했고 파일은 0600이다. 두 DB의 백업은
  서로 다른 시점의 독립 스냅샷이며 실제 복원 시험은 하지 않았다.
- James/Popper의 독립 재리뷰에서 P1 차단 사유와 추가 P2를 모두 해소했다.
  최신 코드 커밋 `3813374`의 GitHub 백엔드·프론트엔드·관리 UI CI는 통과했다.
  WSL의 메모리 `/tmp` 부족과 이전 Docker 이미지 혼용으로 실패한 로컬 실행은
  Linux 임시 경로 및 최신 이미지로 다시 검증 중이다. 배포·실수집·live E2E는 아직 전이다.


## 2026-09-29 — PR #52 CI·머지 및 n150 운영 배포

- KAC SDK #9 `63d4db0`, KRIC SDK #10 `5536131`, transport #52 `cb2ba27`의
  해당 HEAD CI가 통과한 뒤 차례대로 머지했다. forest merge SHA `683752b`를
  n150 API·Dagster code-server·웹·전용 관리자 UI·두 게이트웨이에 배포했다.
- 배포 전 Manager forest DB 백업 `forest-1790669814.dump`(875,972,499바이트,
  TOC 241, Alembic `0015`, SHA-256 검증 정보)과 forest_dagster 백업
  `forest_dagster-1790669835.dump`를 확보했다. 두 백업은 daemon 실행 중 서로 다른
  시점의 독립 백업이며 원자적 일관성이나 실제 `pg_restore` 복원 성공은 검증하지 않았다.
  정확한 경로·해시·복원 주의사항은 [운영 증적](runbooks/pr52-journey-fixes.md)에 기록했다.
  Dagster in-flight 0건에서 daemon을
  멈추고 배포 후 healthy 재개를 확인했다. 공유 PostgreSQL·parking-radar 컨테이너를
  직접 중지하거나 변경하지 않았다.
- 공개 `/health.release_sha`는 `683752b`; Alembic `0016`.
  API·code-server·webserver·daemon·frontend·관리 UI·게이트웨이는 healthy다.
  HTTPS API health와 관리자 `/login`은 200, Dagster `/health`는 204였다. 관리자
  인증 후 UI·proxy와 브라우저 live E2E는 검증하지 않았다. backend/code-server 이미지 ID
  `sha256:ac0ddb8cb1e56390c0eca31ea1ce750b29d80a0ea41ce0e34b6db82bf6542c67`,
  관리자 web 이미지 ID `sha256:a6882d7ed4d392bb7482881d6e7ff4f9c165d61a5371a5ed64bd56fc4061c6dc`를
  각각 운영 태그와 대조했다.
- KRIC 신규 provider로 저장 raw 6행을 재파싱해 자기부상 좌표만 갱신했다. DB의
  6/6 좌표와 지도 API 6/6 마커를 확인했고 외부 KRIC API는 호출하지 않았다. 변경 전
  6행은 모두 NULL, 변경 후 값과 조건부 복구 절차는 [운영 증적](runbooks/pr52-journey-fixes.md)에 기록했다.
  항구 749개·동명 9쌍의 코드 구분과 백야도 저장 시간표의 코드별 이름/누락 구분,
  청주 공항편 새 GW 경로 105건도 운영에서 확인했다.
- 배편 10일 snapshot 3,452개·오늘 출발 항구 346/749개는 아직 새 수집 로직의
  정기 run 이전 수치다. 다음 자연 run의 호출·실패·보류·오늘 적재 범위를 확인한다.
  브라우저 live E2E는 실행 정책
  거부를 우회하지 않아 미실시이며, 머지는 사용자 요청에 따라 CI 통과 후 진행했다.

## 2026-09-29 — n150 저장 상태 읽기 전용 확인

- `/health` `91262cc`·스키마 `0015`, 디스크 115 GiB 가용. 운영 컨테이너 교체 없음.
- 철도 1,108역/좌표 1,090역. 자기부상 6역 모두 좌표 NULL; 저장 raw 6행의 기관·노선·
  역 번호·이름·원시 좌표가 provider PR #10의 명시적 보정과 일치한다. PostgreSQL 공간
  설계 참고의 경위도 순서·WGS84 범위도 대조했다. 임의 CRS 변환이나 provider 재호출 없음.
- 배편 항구 749개, 10일 저장 snapshot 3,452개, 오늘 출발 항구 346개.
  16:45 KST 정기 run은 제공기관280회/실패0/보류4,038을 성공으로 기록했다.
  수집 완료와 전체 항구 적재를 구분하고 신규 날짜 우선 로직 배포 후 자연 수집을 본다.
- PR #52 최신 문서 CI는 진행 중이며 UI 기동 정책 거부, 신규 운영 배포/live E2E,
  자기부상 6행 실제 복구, 머지는 여전히 남아 있다.

## 2026-09-29 — 이미지 PostgreSQL 검증 및 실행 거부 재확인

- `c4eef6c` 전체 WSL387개/6개 제외(1009초), Docker387개/6개 제외(1127초) 통과.
- `b80faf9` 실제 백엔드 이미지에서 PostgreSQL36개와 Alembic upgrade/check 통과.
  이미지 `b76b1109edf9c4f74828e4a95b5c20ae676351c27f0f9af824b2b56eaa3b10f2`,
  SDK63d4db0/KRIC5536131 설치 commit 및 원본 SHA 검증 완료. 운영 배포 아님.
- rollback 이미지 `906b631c23b70a1baa296ab0e160bce11c3ea8b81e292339ef32f66ff84a51f4`
  는 기존91262cc 기능+0016 schema guard만 변경했다. 전용 PostgreSQL에서 시작/health,
  버스 시험 데이터 보존 통과. 최초 검증의 키 없는 실제 client 설정 오류는 모의 client로
  수정하고 scheduler/seed를 꺼 재실행했다. 실제키/외부API/운영DB 변경 없음.
- James/Popper가 코드셰어 P1 해소 재확인. 리뷰 중 발생한 구 의존성 pin 경합도
  b80faf9의 pyproject/lock63d4db0 일치로 해소 확인. SDK 최신 CI8개 모두 성공.
- 14:08 KST 실제 정책 거부 원문을 확인했다. 이를 모든 Docker/UI 실행의 영구 차단으로
  단정한 설명은 정정했다. 이후 사용자 진행 요청으로 같은 도구/복합 실행 경로에서 최신
  UI 후보를 한 번 재시도했으나 다시 `blocked by policy`로 실행 전 거부됐다.
  정확한 거부 규칙은 미제공이며 다른 도구/스크립트/호스트로 우회하지 않았다.
  실행 환경에서 허용 여부 해결이 필요하고 n150 배포/live/머지를 보류한다.

## 2026-09-29 — 공동운항 중복 집계 재리뷰 수정

- James/Popper가 독립적으로 새 GW 경로의 코드셰어 마커 통합 누락(P1)을 재현했다.
  provider의 `master_flight_id` 정규화와 소비자의 대표편명·방향·예정시각 기반 그룹으로
  수정했다. 같은 시각의 별개 운항은 합치지 않고 대표 운항편의 시각을 우선한다.
- SDK 필드 누락/소비자 중복을 각각 실패로 확인한 뒤 수정했다. SDK 전체 179개와
  하위 14개·커버리지 92.10%, forest 공항/주차 26개 통과. 새 필드 snapshot 누락은
  명시적 선택 필드 계약에 맞춰 갱신했다. 추가 외부 API 호출은 하지 않았다.
- 신규 UI 이미지 `c4eef6c` 빌드는 단위 120개·타입·린트·Next 빌드까지 성공했다.
  실제 이미지 기동/UI 검증과 n150 신규 배포는 여전히 미완료다. 머지 보류를 유지한다.

## 2026-09-29 — 적대적 리뷰 후속 및 공항 GW 실제 연결

- 버스 제공기관 파싱 오류의 422 오분류를 저장본/정제된 502 경로로 통합했다(새6개 red 재현).
- 돌발 이력의 상태 시각과 재관측 시각을 분리해 장기 공사의 지도 누락을 수정했다.
- 철도 검색 항구 문구를 수정하고 테스트를 추가했다. shadcn 기존 UI 구성을 유지했다.
- KAC 신규 신청 후 정상 200/00, 실제 청주 105편을 새 SDK/소비자로 조회했다.
  provider 파싱 수정은 형제 PR #9에 두고 소비자는 typed 모델만 API DTO에 옮긴다.
- 관련 WSL62개·공항/주차25개, UI120개·타입·린트·빌드 통과. 전체 최종 후보 게이트와
  재리뷰·n150 live·머지는 아직 진행 전이다. UI 이미지 실행 정책 거부 우회 없음.

## 2026-09-29 PR #52 운영 오류 후속 수정 중

- 신규 보고 때문에 PR #52를 Draft로 되돌리고 머지를 보류했다.
- 항구 동명 코드 구분, 배편 오늘 우선 보충, 버스 DB 저장 조회, 고급유 최신 양수 필터,
  지도 휴게소/돌발, 항공편 오류 표시를 로컬 수정했다. KRIC 자기부상은 provider PR #10으로 분리했다.
- 관리자 WSL/Docker 단위 118개·타입·린트·빌드, 로컬 HTTPS 61개, 백엔드 관련 19개와 PostgreSQL 4개 통과.
  전체 신규 게이트·독립 재리뷰·운영 배포는 아직 완료되지 않았다.
- Popper 사전 리뷰의 버스 provider 검증 오류 fallback과 배편 잔여 수 집계를 재현/수정했다.
  추가 6개 실패 재현 뒤 관련 WSL 28개 통과. 전체 실행은 `/tmp` 여유 공간 안전 기준 실패로
  중단했고, 다른 프로젝트 정리 없이 전용 임시 경로에서 다시 검증한다.
- KAC 새 공식 서비스의 단일 승인 진단은 403으로 정상 사용 미확인이다.
- [상세 계약·실패 이력·migration 되돌림 전제](runbooks/pr52-journey-fixes.md).

## 2026-09-29 PR #52 제한 배포·운영 검증 완료

- 12:42 KST n150 API/code-server `91262cc`와 관리자 UI `1558a01`를 교체했다.
  원래 daemon을 재개하고 healthy·재시작 0, 보호 대상 서비스 불변을 확인했다.
  운영 인증·포트·공유 DB·수집 주기는 변경하지 않았고 강제 재수집도 하지 않았다.
- WSL/Docker 전체 백엔드 각각 368개 통과·6개 PostgreSQL 전용 제외, 최종 코드의
  PR/push CI PostgreSQL 374개·Alembic·양쪽 프론트 통과. 최초 실패도 보존했다.
- James/Popper 독립 리뷰 지적을 재현·수정·재확인했다. 최종 미해소 P0/P1 없음.
  관리 UI 운영 HTTPS 436개(4.6분), parking-radar 16개(19.6초), 공개 API 다중
  필터 계약이 모두 통과했다. UI 검증에는 저장 API와 모의 응답 경계 시험이 섞여 있다.
- James의 실제 지도 시각 점검은 타일·데이터·상세·combobox 정상, 가로 넘침 없음을
  확인했다. 선택 마커 이름 겹침 P2는 main도 이미 같은지 미확정이며 후속 task로
  남겼다. 렌더러/클러스터 변경을 이번 필터 PR에 추가하지 않는다.
- [후보 이미지·복구 디렉터리·전체 증적](runbooks/pr52-validation.md).
  문서 전용 최종 커밋의 CI 뒤 머지한다. 실제 머지 상태는 PR #52를 따른다.

## 2026-09-29 지도 다중 필터와 검색 상세 상태 보완

- PR #52 정식 James/Popper 리뷰 후 낮은 화면 옵션 잘림·긴 출처명·CSV 최대 길이를
  실패로 재현해 보완했다. 배포 helper의 rollback 실패 후 daemon 재개 P1도 모의
  실패를 재현해 검증된 복구 후에만 재개하도록 수정했다. 최초 CI의 통계 테스트
  간헐 실패와 로컬 빈 디렉터리로 인한 guard 테스트 경로 오류를 구분해 보존했다.
  상세 증적은 [PR #52 검증](runbooks/pr52-validation.md)이며 운영 배포는 아직 없다.
- `codex/map-search-combobox`에서 기존 shadcn/Base UI 토큰을 사용하는 다중 combobox를
  추가했다. 출처/유종 검색·칩 해제·키보드 선택을 제공하고 우측의 중복 장소 선택을
  제거했다. 상세를 닫으면 장소 검색으로 포커스를 돌린다. 모바일 터치 높이는 44px다.
- 장소 API에 CSV `sources`(최대 10개)·`product_codes`(최대 5개)를 추가했다.
  같은 종류의 값은 OR, 출처와 유종은 AND로 DB에서 필터링한다. 단일 조건과 해당
  다중 조건을 동시에 주거나 빈 값/과다 선택이면 422다. 기존 단일 조건을 보존하며
  상세 가격 배열은 선택하지 않은 유종까지 유지한다. DB 스키마/수집 주기는 불변이다.
- 예비 James 리뷰의 짧은 화면 popup 잘림 후보를 목록의 가용 높이 제한으로 보완하고,
  출처 10개 제한과 서로 다른 유종 전용 장소의 OR 회귀를 추가했다. Popper의 검색
  debounce 중 이전 장소 상세 잔존은 Playwright로 실패를 재현한 뒤 확정 검색어 변경
  시 선택을 해제하도록 수정했다. Escape가 선택을 전부 해제하던 Base UI 기본 동작도
  재현해 취소했다. 이는 CI 이후 정식 두 리뷰 게이트를 대체하지 않는다.
- 중간 WSL 빌드·린트·타입, 관리자 단위 WSL/Docker 각각 111개 통과. API WSL
  59개 통과. 전용 PostgreSQL 관련 59개 중 공항 기대 총계 오류 1개를 수정해 재실행
  통과했다. 기존 실패 증적을 보존하며 최신 UI/Docker 백엔드 검증은 진행 중이다.
  Playwright 임시 캐시가 lint 대상 경로에 생성된 환경 문제는 캐시를 별도 임시
  디렉터리로 옮겨 해결했고 검사 제외 규칙을 완화하지 않았다. 운영 변경은 아직 없다.
- Draft PR #52(`112d9de`)를 생성했다. 로컬 HTTPS UI+운영 저장 DB 읽기/모의 응답
  혼합 검사 395개를 통과했다. 첫 실행의 4개 실패는 가상시계 기준 오류 1개와 로컬
  upstream 설정 누락 3개였고 최초 증적을 보존했다. 운영에 후보를 배포한 live 결과는
  아니다. 후속 James 지적의 칩 삭제 28px를 실제 터치 회귀로 재현해 44px로 보완했다.
  기존 parking-radar는 WSL/Docker 각각 85개·WSL 빌드 통과, 변경하지 않았다.

## 2026-09-29 유가 간격 의미 확정

- 사용자가 1번을 선택했다. 주간 30~120분·야간 60~180분은 같은 시군구의 수집
  완료 후 재수집까지의 대기이며 다른 시군구는 그 사이 분산 수집한다. 지역 이동
  사이 전역 대기 해석은 채택하지 않는다. 최하위 주소 주간 2~90초·야간 10~120초와
  각 단계 순서 무작위화는 유지한다.
- 계획·백로그·인수인계의 답변 대기 상태를 해제했다. 기존 작업 완료 후 별도 PR에서
  구현하는 순서는 유지하며, 이번 확정으로 운영 수집이나 스키마를 변경하지 않았다.

## 2026-09-29 머지 확인과 유가 지역 분산 수집 준비

- GitHub 읽기 전용 조회로 Transport #51 `50a1f71`·provider #20 `7e0f770`의 머지를
  확인했다. 최신 main과 이전 작업 트리의 파일 차이가 없고 로컬 변경도 없음을 확인한
  뒤 `codex/fuel-regional-scheduling`을 만들었다. 완료된 #51 게이트는 완료 문서로 옮겼다.
- provider의 기본 `sigungu` 검색, 전국 지역 선탐색, 주유소/LPG 순차 검색,
  전국 수집 후 단일 반환을 확인했다. 기존 전국 주기를 숫자만 바꾸는 것은 지역별
  진행 상태·재시작 요구를 충족하지 않는다. 간격의 두 해석을 사용자에게 질문했다.
- PostgreSQL 설계 지침을 참고해 시각의 UTC 저장, 지역 식별자의 고유성, 짧은 예약
  트랜잭션, 체크포인트 원자성 등 구현 전 검토 항목을 준비 문서에 기록했다.
  스키마·코드·운영 설정은 변경하지 않았다. 새 테스트·적대 리뷰·live 검증도 아직 없다.

## 2026-09-29 PR #51 적대 리뷰 보완

- 유가 복구 후보 `fcd4d1f` / provider `5fa0046`은 전체 WSL/Docker 각각 356개 통과·
  6개 환경별 제외, GitHub PostgreSQL 362개 통과다. provider는 WSL/Docker 각각
  259개 통과·live 4개 제외·커버리지 93.45%, 두 독립 적대 리뷰의 P0/P1은 없다.
  비숫자 지역·응답 이후 DOM 진단 P2는 이번 응답 대기 진단 범위 밖임을 문서화하고
  후속 task에 남겼다. 요청 수·재시도·8시간 보호는 변경하지 않았다.
- n150 backend/code-server `fcd4d1f`를 배포하고 healthy·재시작 0, 원래 daemon
  재개·보호 서비스 불변을 확인했다. 허용 시각 이후 단일 유가 run
  `83c635f8-1bf4-4216-a5aa-113efe51245f`을 실행했다. Dagster SUCCESS·DB `19750`
  success로 07:48 KST 종료했고, 주유소 원본 11,767개·DB 전체 11,846개를 확인했다.
  마지막 성공·최신 가격 저장은 07:32:56 KST, 오류 해제·다음 허용 15:32:56 KST다.
  8시간 보호를 유지하고 추가 유가 호출은 하지 않았다. 과거 timeout 원인은 미확정이다.
- 종료 직후 parking-radar live는 14개 통과·2개 실패(첫 주차 목록 20초 지연,
  마지막 고속도로 run의 running 상태가 120초 유지)였다. n150 I/O 압력을 관측했으나
  원인을 확정하지 않았다. 07:59 KST 주차 목록 단건은 약 0.08초로 회복했지만
  고속도로 run은 당시 진행 중이었다. 이후 `19774`의 07:59:56 KST 정상 종료와
  주차 약 0.01초 응답을 확인한 뒤 같은 live 전체를 재실행해 **16개 모두 통과**
  (24.4초)했다. 기존 실패·trace를 보존하고 테스트·timeout·최신성 기준을 바꾸지 않았다.
  유가 복구·운영 관리자 421개·주차 16개 게이트는 완료됐다. Provider PR #20은 자체
  최종 CI·두 리뷰·실수집 검증 후 08:05 KST `7e0f770`으로 머지했다. 검증한 `5fa0046`을
  main 이력에 남기기 위해 merge commit을 사용했다. Transport PR #51은 최종 문서
  CI를 확인한 뒤 머지한다. 최종 상태는 각 PR이 정본이다.
- 신규 배포의 운영 HTTPS E2E는 최초 417개 통과·4개 DNS 실패였다. 실패는 모두
  `/login` 탐색의 `ERR_NAME_NOT_RESOLVED`이며 검증 본문 이전이다. DNS 응답·HTTPS 200
  복구 확인 후 4개 대상 통과, 전체 **421개 통과**(8.5분, 재시도·제외 없음)했다.
  DNS 우회/TLS 무시는 사용하지 않았고 원 실패 trace도 별도 보존했다.
- 사용자의 머지 후 후속 요구를 tasks에 기록했다. 주간 06~20시(KST)는 시군구
  30~120분·최하위 주소 2~90초, 야간은 시군구 60~180분·최하위 주소 10~120초의
  무작위 간격과 순서를 적용할 예정이다. 중간 요청의 야간 3배 규칙은 최종 수정으로
  폐기됐으며, 현재 수집에는 적용하지 않았다.

- 사용자 승인으로 유가 복구를 진행한다. DB 실패·부분 성공이 Dagster SUCCESS로
  표시되는 네 경우를 재현하고 commit/close 이후 `Failure(allow_retries=False)`로
  전파하도록 수정했다. 성공·건너뜀 포함 회귀 8개, 관련 WSL/Docker 각각 55개 통과·
  PostgreSQL 전용 2개 제외다. 기존 8시간 유예를 변경하지 않는다.
- 공개 검색 HTML 1회 조회에서 HTTP 200의 `The service is not available.` 오류를
  확인했다. 과거 response timeout 원인으로 단정하지 않는다. provider에서 오류 화면
  조기 감지와 비밀값 없는 요청 단계 진단을 보강하고 독립 두 리뷰로 검증 중이다.

- 최종 API/code-server `840f585` / UI `55148d2` 조합은 n150 healthy·재시작 0,
  운영 HTTPS 관리자 E2E 421개가 통과했다(4.1분). 실제 DB의 읽기 전용 quota 확인은
  예약 19건을 유지하고 HTTP 없이 유예됐다. James 운영 지도/모바일 확인도 차단 없음.
- 추가 parking-radar live 전체는 15개 통과·1개 실패: 오피넷 마지막 성공이 약 48시간
  전이라 17시간 최신성 게이트를 넘었다. 주차 UI 자체는 통과했다. 이 실패를 숨기지
  않고 PR #51 머지를 보류하며, 유가 복구까지 범위를 넓힐지 사용자 방향을 요청했다.
  [상세 증적](runbooks/pr51-validation.md).
- Popper 읽기 전용 진단: 기존 Playwright timeout 반복 뒤 8시간 유예로 9/29 00시
  수집이 건너뛰어졌다. 다음 정기는 08시 KST다. 수집 실패를 Dagster SUCCESS로
  표시하는 기존 문제도 확인했다. timeout 근본 원인은 저장 로그만으로 구별하지
  못했으며 신규 수집·재시작·설정 변경 없이 사용자 범위 확인을 기다린다.

- n150 API/code-server `dc6ba5f`와 관리자 UI `55148d2`를 제한 배포했다. 원래 daemon은
  재개 후 healthy이며 기존 parking-radar frontend·공유 DB·gateway는 재시작하지 않았다.
- 기항지 job 한 번에서 항구 749·터미널 27·선박 종류 7·RustFS 원본 1건을 저장했다.
  공식 좌표 10개를 연결하고 잘못된 항로 점을 제거했다. 정상 응답 14회 후 한도 오류
  5회로 `partial_success`/Dagster 실패를 그대로 표시한다. 이를 성공으로 바꾸거나 재호출하지 않는다.
- 한도 오류 뒤 다른 항구도 24시간 유예하도록 보강했다. 성공 캐시 유지·24시간 경과·
  후속 실행의 부분 성공·Dagster 유예 메타데이터 회귀를 포함해 WSL/Docker 각각 47개
  통과·PG 전용 2개 제외, 전용 PostgreSQL 30개 통과다. 보강본 운영 교체는 다음 단계다.

- Popper가 정상 재조회 무결과에도 이전 좌표가 남는 문제를 재현했다. 정상 재검증 여부를
  별도로 전달해 빈 결과·중복·지역 불일치·부적합 좌표와 그 캐시에서는 연결을 해제한다.
  일시 실패·호출 예산 유예에는 기존 검증 좌표를 유지한다. 다섯 경우의 신규/캐시 회귀를 추가했다.
- 전용 PostgreSQL에서 동시 예약·80회 예산·재검증·Dagster 28개가 통과했다.
- 전체 WSL 백엔드 340개 통과·4개 제외. 관리자 HTTPS E2E는 418개 통과·묶음 마커
  1개 간헐 실패여서 조사 중이다. 실제 배포용 UI 이미지의 관련 32개는 통과했다.
- 운영 배포는 아직 하지 않았다. 배포 복구의 신호/출력 단절 대응과 이미지 지문 확인도 보완한다.
- James는 타일이 500ms 뒤 실패하면 SVG 대체 타일 디코딩 오류로 지도 `load`가 막히는
  원인을 분리했다. 동일 지연의 PNG 성공 응답은 정상이다. 주 에이전트도 기존 빌드에서
  지연 실패만 45초 timeout을 재현했다. 라이브러리의 `imageUrl` 옵션으로 내부 PNG를
  제공하고 즉시 실패·지연 실패·지연 성공의 세 회귀로 확장했다. 외부 재시도는 추가하지 않는다.
- 별도의 최초 묶음 누락은 지도 라이브러리가 최초 load 이후 `map.loaded()`의 일시적
  false를 만나 지난 load 이벤트를 기다리는 문제였다. upstream PR #29에서 기존
  `useMapLoaded()` 이력으로 수정했다. 원본 E2E 2개 실패→수정 후 전체 웹 5개 통과,
  타입·빌드·린트와 James/Popper 독립 검토를 거쳐 `fb75475`로 머지했다. consumer
  submodule·tarball·SRI를 고정하고 카메라 조작 전 최초 묶음 회귀를 추가했다.

## 2026-09-28 로컬 VWorld 지도 키 연결

- 사용자 요청에 따라 `kor-travel-map/.env`의 `NEXT_PUBLIC_VWORLD_API_KEY`를 관리자 UI의
  Git 제외 `.env.local`에 추가하고 WSL 검증 환경에 복사했다. 실제 키는 기록하지 않는다.
- Next.js 운영 빌드 성공, 실제 VWorld 타일 12개 HTTP 200 및 배경 지도 렌더링을 확인했다.
  예제 환경 파일에는 빈 변수와 빌드 시 적용 안내만 추가했다.
- 탭/상세 E2E 32개 중 31개 통과. 기존 동일 좌표 묶음 테스트는 선택 영역과 포커스 확인은
  통과했지만 `김포공항` 정확 이름 버튼 탐색에서 실패했다. 전체 통과나 운영 반영으로 보고하지 않는다.
- 후속 재현: viewport 재조회가 선택 목록을 닫았다. 검색 조건 변경·명시적 선택/닫기 때만
  닫도록 수정하고, 확대 후 재조회까지 기다리는 회귀를 추가했다. 32개 모두 통과했다.
- 백엔드 새 Dagster 테스트의 설정 격리 누락을 수정했다. WSL 검증에서는 `/tmp`의
  여유 200MB와 비어 있는 `backend/scripts` 때문에 별도 실패가 있었다. 전용 ext4 임시
  디렉터리 및 루트 scripts 탐색으로 바로잡아 관련 30개가 통과했다. 운영 파일은 건드리지 않았다.
- provider PR #9는 CI·두 적대 리뷰·최소 live 호출 후 `2690f35`로 머지했다.

## 2026-09-28 운영 식별자 개명 cutover 실행(airport → forest)

- R=`b75fca1c`(#49, 브랜치 `015b737`과 트리 동일). 창 전 세 번째 적대 검토와 n150 dry check로 GO-with-fixes를 받았고,
  마지막 수정(`BUILD_PATTERN`이 자기 문자열과 맞는 문제, `[d]ocker-buildx`)은 n150에서 33 passed, 옛 패턴으로 되돌리면
  전체 흐름 테스트가 빨갛다.
- 단계와 시각(UTC): `prepare` 09:39(env 72줄, rollback 태그 넷 — gateway는 실행 중 이미지가 store에 없어
  `kor-travel-airport-dagster-gateway:latest`로 대신), `restore-point` 09:39~09:46(app 759M·TABLE DATA 24개,
  dagster 4.0M·22개), stage 09:4x, `prebuild` 09:47~10:14(27분 — 대부분 디스크 대기 속 층 export·unpack,
  Dagster 1.13.24 gate OK), `window` 12:24:19~12:25:43(재빌드는 cache hit, 실제 중단 약 1분, run 대기 0),
  `admin` 12:25:50, Manager #432 설치 12:32, `finish` 12:33.
- 창 전 옛 스택은 main 빌드가 아니라 PR 브랜치 이미지였다(backend `local/forest-pr44:delta` `3b77ac7d`,
  code-server `local/forest-pr44:paced` `9067afc6`). 이번 release가 R 빌드로 바꿨다.
- 공개 확인: `pr-api`·`pr` backend·`forest` login·`forest-api` 200, `forest-dagster` 204.
- 남은 것: 72시간 관찰 뒤 정리(rollback 태그·retired 컨테이너·옛 디렉터리), 그 전까지 n150 prune 금지.

## 2026-09-28 기항지 좌표와 교통 탭 스크롤 수정 진행

- 기존 지도 항구 8곳은 항만가이드라인의 임의 항로 점이었다. TAGO 터미널 주소에도
  타 지역 값이 있어 주소 기반 자동 연결은 하지 않는다.
- 승인된 KOMSA API는 provider PR #9로 추가하고 주요 항구 19개부터 정확 이름·시도를
  대조한다. 전체 749곳 위치 완료는 아니다. DB 호출 예약·캐시·예산을 적용한다.
- shadcn 스킬을 적용해 오래된 orientation 선택자와 넘치는 장식 pseudo-element를
  수정했다. WSL admin 109개·린트·타입·빌드·실제 탭 레이아웃 E2E 5개가 통과했다.
- n150 새 Compose 식별자와 옛 디렉터리 은퇴는 읽기 전용 확인했다. 이번 변경은 아직 배포하지 않았다.

## 2026-09-28 운영 식별자 개명(airport → forest) 저장소 준비

- 브랜치 `chore/rename-deploy-identity-forest`(main `556052c`에서 시작해 PR #44 머지 `835c0ec` 위로
  rebase. 충돌은 journal·resume의 맨 위 항목뿐이었다. 그 뒤 #46 머지 `50215b3` 위로 다시 rebase했다 —
  충돌은 문서뿐이었고, 문서 밖 diff는 rebase 전과 바이트 단위로 같다. #47 머지 `bdc9c02`, 이어서 #48
  머지 `a6edbd5` 위로 다시 rebase했다. 충돌은 또 journal·resume뿐이었고 문서 밖 diff는 hunk 줄 번호만
  다르다).
  ADR-010을 추가했다. 배포 식별자만 옮기고 공항 주차 도메인(`airports`, `/v1/airports`,
  `airport_collection_job`, `AIRPORT_CODES_CSV`, trigger `dagster_airport` …)은 그대로 둔다.
- compose: `name: kor-travel-forest`(db·live도), network `kor-travel-forest-net`, 백엔드 이미지
  fallback `kor-travel-forest-backend:latest`. 키 단위 비교로 바뀐 키가 이것뿐인지 확인했다. 운영
  렌더링(`-f docker-compose.yml -f docker-compose.shared.yml`)은 network가 없다(compose 5.1.4 로컬
  확인). 운영에서는 손으로 network를 만들 필요가 없다.
- `deploy-server14-remote.sh`: 새 디렉터리·project만 허용, `DAGSTER_POSTGRES_URL`의
  `postgresql+psycopg2://` 허용(지금 운영 env 형식이라 전체 배포가 막혀 있었다), env `source` 뒤
  `BACKEND_RUNTIME_IMAGE=kor-travel-forest-backend:rel-<sha12>` export, 임시 guard(label
  `com.docker.compose.project=kor-travel-airport` 컨테이너가 떠 있으면 거부). guard는 디렉터리 검사
  전이라 CI가 진짜 스크립트를 실행해 본다.
- `scripts/n150-backup-cron.sh`를 지웠다. 주기 백업은 Manager로 옮긴다(소유자 결정). 옛 cron은
  `backups/`가 root 소유라 `>>`가 실패해 2026-09-05 뒤로 dump를 만들지 못했다.
- `scripts/rename-deploy-identity-server14.sh`: 적대 검토(H1·H2·M1~M8·L1~L5)를 반영한 단계형 cutover.
  직접 `pg_dump -Fc`+`pg_restore --list` 복원 지점, fence 직전 env 재복사·비교, 이미지 태그를 env에
  두지 않음, 관리 스택 빌드 없는 재생성과 `:pre-rename` 태그, 옛 daemon 삭제와 나머지 `restart=no`
  이름 변경, `mv -T`와 빈 디렉터리 검사로 겹치지 않는 되돌리기, 파일 내용과 DB revision으로 보는
  migration gate, dagster 버전 gate, 빌드 중 거부, project label로 센 daemon 하나, 전용 rollback
  태그로 재생성. 창 검증 전 실패는 새 스택을 daemon부터 멈추고 옛 스택을 되살린다.
- 문서: deployment.md에 cutover 절(타이밍은 definitions.py의 실제 schedule 기준), 백업 이관,
  `F:/dev/kor-travel-airport/…` 절대 링크 74개(+ 같은 형식의 forest 링크 2개)를 상대 경로로.
- 검증(n150 throwaway `--network none`, 고정 이미지 `148a471b`, bash 5.2.37): compose·스크립트를 읽는
  테스트 10개 파일(새 두 파일 포함) 79개가 통과했고(관리 UI·OpenAPI 계약 3개는 `packages/`·
  `docs/openapi.json`을 함께 옮겨 다시 돌렸다. `835c0ec` 위로 rebase한 뒤 같은 10개 파일 82개가
  통과했다), Docker 이미지 배치(`/app/scripts`·`/app/tests`)에서
  새 두 파일과 redeploy 테스트 39개가 통과했다. 새 테스트를 main 스크립트에 돌리면 18개가 빨갛다.
  스크립트 변이 24개 중 23개가 빨갛다(env 재복사·drain·fence·은퇴·restart=no·daemon 수·schedule
  비교·migration gate·dagster 버전·빌드 확인·비밀번호 argv·`pg_restore --list`·관리 스택 `--build`·
  되돌리기 순서·빈 디렉터리 검사, guard 제거·이름 필터·docker 실패 무시, DSN scheme, export 위치).
  첫 판 테스트에서 살아남은 "되돌리기에서 daemon을 먼저 띄움"은 assertion을 고쳐 빨갛게 했다. 남은
  초록 하나는 `mv -T`를 `mv`로 바꾼 변이다. 바로 앞의 빈 디렉터리 검사·삭제가 같은 겹침을 막으므로
  `-T`는 그 사이 경합에 대한 이중 장치다. 전체 backend suite는 PR CI가 돈다(앱 코드는 바뀌지 않았다).
- 2차 적대 검토(`2da0579`, MED 1·LOW 7, HIGH 없음) 반영.
  - MED: "Dagster는 어디서나 1.13.23"이라는 계획의 전제가 틀렸다. `uv.lock`·CI는 1.13.23이지만
    Dockerfile은 `pip install -e ".[dev]"`(`dagster>=1.9,<2`)라 빌드 시점 PyPI 최신을 받고, 운영
    code-server는 1.13.24다. 창은 태그가 있는지만 봤고 배포의 `up --build`가 캐시가 빈 뒤 다른 이미지를
    만들 수 있었다. 이제 `window`가 옛 스택을 멈추기 전에 env를 다시 복사하고(frontend build arg가
    env에서 온다) 다시 빌드·Dagster gate하며 통과한 이미지의 층 지문(`RootFS.Layers`)을
    `release-images`에 적는다. 새 스택 검증은 여섯 컨테이너의 이미지 층이 그것과 같은지 본다. 검토는
    이미지 ID 비교를 제안했지만 WSL Docker 29.1.3(containerd snapshotter, compose 5.1.4)에서
    `FROM scratch` 두 단계 이미지를 재보니 모두 cache hit인 재빌드·build arg만 바뀐 재빌드도 ID가 매번
    달랐고 층은 같았다(내용을 바꾸면 층도 바뀌었다). ID로 비교했으면 실제 창은 매번 되살리기로 끝났다.
    가짜 docker도 빌드마다 새 ID를 내게 고쳤다. 버전이 다를 때의 절차(운영 버전 고정 PR → 새 R)를
    runbook에 적고 ADR-010 전제를 고쳤다. `( … ) || die` 안에서 errexit가 꺼져 렌더링 검사 실패가
    묻히던 것도 명령마다 `|| exit 1`로 고쳤다.
  - LOW: 창의 자동 되살리기가 `docker start`로 뜨지 않은 서비스를 rollback 태그로 재생성한다(daemon
    마지막). `rollback`이 새 daemon을 먼저 멈추고 run을 기다리며(`--no-drain`로 끌 수 있다. 끝나지 않으면
    새 daemon을 다시 띄우고 아무것도 옮기지 않는다) 되돌릴 cutover가 없으면 거부한다.
    `deploy-server14-remote.sh`가 `RELEASE_SHA`도 source 뒤에 candidate로 export한다. 창 전에 새
    `backups/`가 옛 것과 다르면 옛 스택을 멈추기 전에 멈추고 hardlink 합치기 명령을 출력한다. `admin`은
    재생성이 중간에 실패해도 `:pre-rename`을 기준으로 다시 실행된다. `daemon_count`는 `docker ps`
    실패를 0으로 세지 않는다(`finish`의 컨테이너 목록도). 창의 SIGHUP·SIGPIPE 테스트를 더했다.
    정리 단계까지 prune 금지와 선택적 `docker save`, `rel-*` 보존 규칙(지금·바로 전만)을 runbook·ADR에
    적었다. `rel-*` 자동 삭제는 다른 세션의 되돌리기 태그를 지울 수 있어 문서 단계로 두었다.
  - 검증(n150 throwaway `--network none`, 고정 이미지 `148a471b`, bash 5.2.37): cutover·guard·redeploy
    테스트 52개가 통과했다(cutover 26개 중 13개가 새것). 이번 수정의 변이 18개가 모두 빨갛다(창 재빌드,
    Dagster gate, 층 확인과 그것을 ID 비교로 바꾼 변이, 재빌드 전 env 사본, fence 직전 env 재복사,
    렌더링 errexit, 되살리기 재생성, rollback 대기·새 daemon 재시작·거부 조건·daemon 순서,
    `RELEASE_SHA` export, backups 사전 검사, admin 재실행, daemon 수 실패, 두 daemon, 신호 exit).
    n150 Docker 29.6.1도 containerd snapshotter인 것은 `docker info`로만 확인했다(빌드는 하지 않았다).
- 3차 검토(`fdf6bee`·`a1e8e5f`·`d2b7832`, 이번 rebase 뒤 `16c3b01`·`237d37f`·`882a07b`. MED 5·LOW 5) 반영.
  - MED: #47이 `bdc9c02`로 머지돼 journal·resume가 충돌했다. `bdc9c02`, 그 사이 머지된 #48
    `a6edbd5` 위로 rebase했다(위). R은 이 rebase 뒤의 머지 커밋이다.
  - MED: 빌드 확인이 `docker compose … up -d --build`를 놓쳤다(n150 문자열 시험으로 확인). n150에
    배포하는 저장소들의 표준 명령이고 `docker-buildx` 플러그인 프로세스는 빌드하는 동안에만 보인다.
    패턴에 `--build`와 `docker image build`를 더했다. `--no-build`는 여전히 잡지 않는다(n150 `grep -E`로
    확인, 지금 n150에서 맞는 프로세스는 없다).
  - MED: freeze. 관리 UI는 #46의 `cda9a4d83c3d`가 아니라 #47 head를 손으로 올린 `4580a5ca3c61`
    (`local/forest-weather-ui:runtime`, 07:24Z)로 돈다. runbook 전제에 R 머지부터 `finish`까지의 n150
    freeze(forest·관리 UI 배포, Map·Manager 빌드·rebind, prune)와 손 확인용 `pgrep` 줄을 적었다.
    ADR-010 결정 13. #47 뒤로 잡혀 있던 parking-radar DB 이전은 #48이 이미 공용 DB임을 확인해 없어졌다.
  - MED: 공용 메모. 본문은 이미 새 이름과 prune 금지가 있었다. 교통 스택 항목, freeze,
    `docker compose -p kor-travel-airport up` 금지(옛 스택을 다시 만들어 host 포트를 두고 싸운다),
    ADR-010 포인터를 더했고 색인 줄도 고쳤다.
  - MED: prewarm(소유자 요구: 모든 DB). n150 읽기 전용 확인: `kor-travel-shared-postgres`(16.9, DB 10개,
    약 71 GB)는 `shared_preload_libraries=pg_stat_statements`, `shared_buffers=128MB`이고 `pg_prewarm.*`
    설정·autoprewarm worker가 없다. forest 두 DB에는 `plpgsql`만 있다. autoprewarm은 instance 단위라
    Manager가 한 번 켜면 모든 DB에 걸리지만 되살리는 양은 `shared_buffers`가 한도다. instance 재시작이라
    이 창에 넣지 않고 Manager 변경으로 따로 한다(runbook 전제, ADR-010 후속, T-043). 이 PR은 Manager
    compose를 바꾸지 않는다.
  - LOW: 대상 경로·URL(`OLD_DIR`·`NEW_DIR`·`WORK_DIR`·`MANAGER_LINK`·API·web·Dagster·관리 URL)을 셸 env에서
    받지 않는다. 테스트만 `RENAME_TEST_ROOT`로 옮긴다. `sudo -n find` 목록은 변수로 먼저 받아 실패를
    STOP으로 만든다(두 실패가 "같다"로 통과했다). 창 전 확인은 NEW가 없어도 OLD 목록을 읽는다. 타이밍 표를
    실측으로 고쳤다: 유가 성공 run 0~52분(09-21~28, 한 번은 4시간 상한 실패), 배편은 #44 뒤 약 10분(그 전
    140분), Manager forest 백업 16:50Z(매일)·17:15Z(3일마다, 09-28 해당), `kor_travel_forest`
    14 GB·custom dump 785 MB·467초. 층 확인을 `--no-build` 배포로 앞당기는 일은 ADR-010 후속으로 적었다.
    옛 backend·code-server는 main 빌드가 아니라 `local/forest-pr44:delta`(`3b77ac7d`)·`:paced`
    (`9067afc6`)다. 창이 R로 바꾼다.
  - 검증(n150 throwaway `--network none`, 고정 이미지 `148a471b`, bash 5.2.37, Python 3.12.13, 부하 약 20):
    compose·스크립트를 읽는 테스트 9개 파일 96개가 통과했다(24분 40초). cutover 테스트는 33개(새것 7개:
    빌드 명령줄 매개변수 3개 추가, backups 목록 실패 3개, stray export 1개)다. 가짜 pgrep은 이제 진짜처럼
    ERE를 가짜 프로세스 목록(`--no-build` 재생성, cutover 자신 포함)에 건다. Docker 이미지 배치
    (`/app/scripts`·`/app/tests`를 읽기 전용 mount)에서 새 테스트와 전체 흐름 9개가 통과했다. 새 테스트를 고치기 전
    스크립트(`882a07b`)에 돌리면 6개가 빨갛다(`up -d --build`, `docker image build`, 목록 실패 셋, stray
    export). 변이 8개가 모두 빨갛다(옛 패턴, `--no-build`까지 잡는 넓은 패턴, 목록 실패 무시, 창 전 OLD 목록
    생략, 사본 확인의 실패 무시, `NEW_DIR`·`API_URL`·`WORK_DIR`을 다시 env에서 받기).

## 2026-09-28 PR #47 머지·parking-radar 공용 DB 확인

- PR #47 최종 CI 전부 통과 후 `bdc9c02`로 머지했다. runtime은 검증한 `1db261e` 그대로다.
- 이어서 요청된 parking-radar DB 이전을 점검했으나, 실제로는 이미 공용 PostgreSQL
  `:11000/kor_travel_forest`에 연결돼 있었다. 기존 frontend가 `:14001` backend를
  호출하고 backend·code-server가 공용 application DB, Dagster가 공용 metadata DB를 쓴다.
- 공용 DB의 실제 주차 관측 735,925건과 최신 16:45:03 KST, 앱 role 소유·비특권 설정을
  확인했다. 기존 parking-radar live E2E 5개가 6.7초에 통과했다.
- Manager 최신 `68cc1a9`과도 일치한다. 운영 대상 확인 결과에 따라 이미 이전된 DB에
  중복 복원을 하지 않았다. DSN 변경/DB 생성·삭제/컨테이너 재시작은 0건이다.
  [점검 기록](runbooks/parking-shared-postgres-status.md)에 실제 연결과 범위를 남겼다.
- PR #48 문서 후보 `c397229`의 CI 통과 후 James(Mencius)/Popper(Tesla)가 독립 리뷰했다.
  James의 P2 두 건은 테스트 소스로 재현 확인해 문구를 좁혔다. 공항 선택은 쿠키 존재만,
  반응형 폭은 선택창 표시 시점만 검사하며 선택 복원·로딩 완료 후 배치를 보장하지 않는다.
  Popper는 운영 DSN과 기록 시각 상한까지의 735,925건을 재조회해 신규 지적이 없었다.
  UI runtime `1db261e`와 API `ff45aeac`는 불변이며 문서만 수정했다. 최종 CI·머지 상태는
  [PR #48](https://github.com/digitie/kor-travel-transport/pull/48)을 정본으로 확인한다.

## 2026-09-28 PR #47 Weather 실제 외형 일치화·n150 검증

- Weather 로컬 정본 `c25642099`의 색상·글꼴 fallback·17rem 레일·카드형 헤더·여백을
  Forest admin에 반영한다. 기존 청록색 보존을 중단하고 사용자 지정 참조에 맞춘다.
- Hallmark는 참조 대조/반응형 검증에, shadcn은 기존 Base UI 컴포넌트의 역할·크기
  통일에 적용했다. 저장 데이터 조회·provider 호출·스케줄·POST 로그아웃은 유지한다.
- WSL/Docker admin 단위 각각 109개·린트·타입·빌드, WSL UI E2E 117개 통과.
  기존 frontend는 WSL/Docker 각각 85개, WSL backend는 279개 통과·PostgreSQL 전용
  4개 제외다. 현재 후보 `ce9b807`의 GitHub backend/frontend/admin CI도 통과했다.
- 최초 Docker backend 실행은 이전 PR 이미지의 오래된 Compose 계약 때문에 256개 통과·
  1개 실패했다. 최신 소스와 Compose를 모두 복사한 검증 전용 이미지를 다시 만들고
  의존성/Compose SHA-256 일치 및 `pip check`를 확인했다. 전체 재검증은 283개 통과,
  Alembic 0014↔0015 왕복과 check 무변경으로 끝났다.
  오류 상태 E2E 일부는 mock이며 실제 수집 성공으로 해석하지 않는다.
- James(Singer)는 모바일 Dagster 링크 버튼 확장 누락과 요약 카드 밀도 차이를 P2로
  재현했다. 원 작업자도 실패 테스트로 확인한 뒤 `1db261e`에서 data-slot 선택자와
  카드 높이 160px·간격 16px·라벨 12px를 수정하고 회귀 조건을 추가했다.
  Popper(Wegener)는 인증·데이터 조회·운영 경계의 신규 지적이 없었다. James는 수정 후
  320~1440px 10개 너비를 직접 재검증해 신규 지적 없이 해소를 확인했다.
- 최종 후보 `1db261e93c961471e552be1b312e6e59377264d8`의 WSL UI 117개가 2.3분에
  통과했다. 로컬 재빌드 중 지도 테스트 키 누락으로 마커 3개 검사가 실패한 실행은 증적에서
  제외하고, 빌드 시 테스트 키를 복구한 뒤 전체를 재실행했다. 운영 이미지는 기존 공개 키를
  별도로 주입하므로 이 로컬 설정 누락의 영향이 없다. 운영 의존성 audit은 0건이다.
- 16:24 KST 공식 Dockerfile 이미지 `4580a5ca3c61`을 n150 Forest UI에만 배포했다.
  보호 8개 컨테이너의 ID·이미지는 불변이며 API release `ff45aeac`·DB ready를 확인했다.
  실제 지도 타일·군산 저장 배편·청주공항 저장 주차·Dagster의 375/1440px 화면 5개를
  확인했고 페이지 예외는 없었다. provider 출도착/실시간 시간표 호출은 하지 않았다.
- 16:30:59 KST 시작한 최종 운영 HTTPS E2E 414개가 136.39초에 통과했다.
  실패/skip/flaky 0이며 공개·인증 저장 API/CSRF/로그아웃/모바일 화면을 검증했다.
  최초 413개 통과·터치 치수 1개 실패는 동적 CSS 적용 전 치수 측정으로, 44px 기준을
  유지하며 assertion이 최종 치수를 기다리도록 고쳤다. 터치 반복 6개·WSL 패리티 12개도
  통과했다. 중간 재실행의 공개 API DNS `ENOTFOUND`는 내부 health·외부 DNS/HTTPS
  복구 확인 후 전체를 다시 검증했다. 이 실패 실행들을 성공 결과로 합산하지 않는다.
- n150 UI 소스를 동기화했으며 이전 소스/릴리스 백업은
  `/home/digitie/backups/forest-admin-ui/pr47-1db261e93c961471e552be1b312e6e59377264d8`다.
  runtime은 `1db261e`로 고정하고 테스트·증적 문서만 후속 커밋한다. 최종 CI 후
  [PR #47](https://github.com/digitie/kor-travel-transport/pull/47)을 머지한다.
- 추가 요청인 parking-radar 공용 PostgreSQL 이전은 이 UI PR 머지 뒤 별도 PR로
  수행한다. 백업·복구 리허설과 데이터 동등성 검증 전 원본 DB를 삭제하지 않는다.

## 2026-09-28 PR #46 shadcn·Weather UI n150 검증 완료

- runtime 후보 `8ff8e7c541d05f46c5736a6f97edd762f2d7da9a`, 공식 admin Dockerfile
  이미지 `sha256:cda9a4d83c3d47c3080b0408b4ae31cba8aeb303c7ca8d0cf8039796320120e1`를
  14:35 KST UI 서비스에만 반영했다. UI `efadbf197aca`는 healthy/재시작 0/host network다.
  API·code-server·daemon·webserver·legacy frontend·3개 gateway의 ID/이미지는 불변이다.
- WSL/Docker admin 단위 각각 96개와 린트/타입/빌드, WSL UI E2E 105개를 통과했다.
  기존 parking-radar 85개, Docker backend 283개와 migration 왕복/check도 통과했다.
- 14:35:33 KST 시작한 운영 HTTPS E2E 402개가 121.24초에 모두 통과했다.
  실패/skip/flaky 0이다. release SHA·공개/인증 저장 API·세션/CSRF·반응형 화면을 확인했다.
  UI 오류 회귀 일부는 mock이므로 실제 provider 수집 성공이나 전국 자료 완성을 뜻하지 않는다.
- 실제 타일·청주공항 저장 주차·군산 저장 배편·Dagster를 1440/375px에서 별도로 확인했다.
  화면 예외는 없었고 출도착/provider 배편 실시간 호출은 실행하지 않았다. 군산 위치는 제공
  원본의 항만 안내 지점으로 실제 승선 터미널 위치가 아님을 상세에 명시한다.
- James(Lorentz)·Popper(Kierkegaard) 독립 재리뷰는 P0/P1 없음으로 끝났다. 잔존 P2인
  내장 지도에서 검색을 바꿀 때 이미 열린 겹침 선택 목록 유지 현상은 후속으로 남긴다.
  실제 장소 목록이며 닫기/재선택이 가능하고 전용 지도에서는 조회 조건 변경 시 제거된다.
  이번 운영 후보의 추가 변경을 피하고 별도 검색·목록 수명 회귀와 함께 보완한다.
- n150 admin 소스를 백업 후 동기화했다. 이전 소스/릴리스 기록은
  `/home/digitie/backups/forest-admin-ui/pr46-8ff8e7c541d05f46c5736a6f97edd762f2d7da9a`에 있다.
  최종 증적 문서 CI를 통과한 뒤 PR #46을 머지한다. 최종 머지 상태는 PR을 정본으로 삼는다.

## 2026-09-28 PR #46 적대적 리뷰 회귀 수정

- 독립 James(Lorentz)/Popper(Kierkegaard)가 동일 좌표 클러스터의 확대 한계, 항공편
  비정상 HTTP 200을 정상 0편으로 오인하는 문제, 최근 30건 밖 장기 실행 누락을 지적했다.
  P2인 선택 필터 색 구분·긴 선택 이름의 모바일 해제·패널 재선택 시 429 보호도 반영했다.
- VWorld Base 최대 확대 19를 맞추고 더 확대할 수 없는 묶음은 장소 선택 목록을 연다.
  API의 success/sample을 구분하고 sample은 예시임을 표시한다. 호출 대기는 패널 수명보다
  긴 브라우저 탭 수명에 보존한다. Dagster STARTED 전체 조회를 최근 실행과 합쳐 중복 제거한다.
- 구 후보에서 실패 회귀를 확인한 뒤 고쳤다. 타일을 차단한 클러스터 테스트의 초기 load
  미발생은 카메라 이동으로 viewport를 초기화하도록 테스트를 수정했다. 운영 Dagster의 새
  읽기 쿼리는 정상 Runs 응답이다. WSL 단위 96개·린트·타입·빌드 통과, 수정 후 UI 회귀
  검증을 진행한다. 운영 provider 수집 호출이나 스케줄 변경은 하지 않았다.
- n150의 API/worker 이미지가 서로 다른 현재 상태를 보존한다. 전체 배포 스크립트 대신
  공식 admin Dockerfile 이미지와 UI 서비스만 --no-deps/--no-build로 교체하고 8개 보호
  컨테이너 ID·이미지 불변을 검증한다. 이 기록 시점에는 배포/머지 미완료다.

## 2026-09-28 Forest admin shadcn/ui 적용

- 사용자 추가 요청을 반영해 이전의 shadcn 미설치 계획을 변경했다. 공식 Base UI
  base-nova 컴포넌트와 Tailwind v4를 도입하고 기존 Weather 배치·청록 토큰을 유지한다.
- 로그인, 지도 검색/필터, 다중 장소 선택, 지도/목록 전환, 항구·공항 상세,
  Dagster 카드/표/상태, 통합 교통 현황 탭을 실제 컴포넌트로 전환한다.
  출처 API 호출 시점·KRIC/배편 주기·로그인 초기값은 변경하지 않는다.
- 공항 코드 누락 시 주차 무한 로딩을 명시적 미연결 상태로 수정했다.
  신규 키보드·모바일·컴포넌트 계약 테스트를 추가했다. 초기 WSL 94개 통과,
  운영 의존성 audit 0건. E2E·독립 리뷰·운영 배포·머지는 아직 진행 중이다.
- 기존 백엔드 WSL 결과 272 통과/7 실패/4 제외 중 실패는 임시 공간 부족이었다.
  다른 프로젝트 파일을 삭제하지 않고 TMPDIR를 디스크 경로로 지정해 백업 테스트
  9개 재실행을 통과했다. Docker 백엔드 283개와 migration 왕복 검증은 통과했다.

## 2026-09-28 Weather형 지도 상세·Dagster 화면 후속 착수

- PR #44 머지를 확인하고 `codex/weather-inspector-markers`를 최신 main에서 분기했다.
  이전 `codex/map-marker-density`의 고립된 변경과 로컬 상태를 대조했으며 오래된 브랜치를
  통째로 병합하지 않는다. 기존 parking-radar와 provider 수집 설정은 변경하지 않는다.
- Weather 로컬 `components/weather-map.tsx`의 inspector 제목/갱신/내용 분리와
  `app/admin/dagster/page.tsx`의 카드·실행 표·펼치는 스케줄 표를 기준으로 삼았다.
  기존 디자인 문서와 Hallmark의 상태·반응형 기준을 적용하며 shadcn을 새로 설치하지 않는다.
- 항구 클릭은 DB 전용 시간표 1항구×1일만 조회한다. 공항은 저장 주차 자동 조회와
  명시 출도착 버튼을 분리하며 429 재호출 보호·선택 전환 시 취소를 적용한다.
- 유가 마커는 아이콘·짧은 유종·가격, 도시철도는 역명+노선 한 줄로 축약한다.
  다음 열차는 상세에서 확인하며 마커의 불필요한 주기 조회는 제거한다.
- 아직 운영 반영/완료가 아니다. WSL 초기 단위 90개·린트·빌드 통과 후 신규 UI E2E를 진행한다.

## 2026-09-28 PR #44 배편 선실행·main 통합 검증

- 사용자 요청으로 12:45 정기 배편 회차를 앞당기고 오피넷 실수집 확인은 머지 후 후속으로
  분리했다. 배편 스케줄만 일시 STOPPED로 두어 해당 회차의 중복을 막았다. 전체 daemon과
  기존 수집은 중단하지 않았다. 12:46 이후 원래 스케줄을 복원한다.
- 첫 실행 `86c90fda-da14-4e2f-9845-104254319919`는 공용 DB 복구 뒤 남은 끊어진 연결로
  enqueue 이벤트 저장에서 실패했다. EngineEvent/RunFailureEvent만 있고 수집 DB run도
  생성되지 않은 것을 확인한 뒤 단회 재요청했다. `b5038bf4-698d-43d3-9ac4-2e8a4a54afde` /
  DB run 19304가 12:38:54 KST에 시작해 실제 저장 증가 28→103개를 확인했다.
- main의 PR #45 `556052c`를 merge commit `c606505`로 통합했다. 충돌은 journal/resume
  두 문서뿐이며 양쪽 기록을 보존했다. 기존 `be85eac` 대비 backend/app·provider 의존성은
  변하지 않았다. PR #45 healthcheck/init와 배포 스크립트는 보존하며 새 운영 재배포는 하지 않았다.
- 별도 읽기 전용 Claude 서브에이전트 James/Popper가 서로 결과를 공유하지 않고 통합 트리를
  재리뷰했다. P0/P1은 없었다. James P2인 과거 운영 이미지 문구와 세 서비스 이미지 보존으로
  오해할 문구를 고쳤다. Popper P2인 로컬 예제의 조회 7일/운영 9일 차이는 main에도 있던 것으로
  백로그에 남겼다. 이 리뷰어들은 테스트를 실행하지 않았으며 테스트 증거는 주 작업자가 확인했다.
- 통합 후보의 WSL 1차 50개(21.87초), 새 로컬 이미지의 Docker 2차 50개(27.71초)가 통과했다.
  Dagster healthcheck·배포 복구·배편 수집·admin 계약을 포함한다. 기존 배치 runtime의 전체
  Docker 257개와 새 후보의 전체 CI 결과는 별도로 구분한다.
- DB 복구 후 운영 HTTPS E2E 365개가 90.25초에 통과했다(12:42 시작, 실패/skip/flaky 0).
  일부 UI 상태 검사는 mock이고 provider 실수집 성공으로 대체하지 않는다. API ff45aea,
  worker be85eac, 관리 UI 3b6d220의 실제 배포 상태를 유지했다.
- 12:46 KST 배편 스케줄을 원래 `45 */4 * * *` RUNNING으로 복원했다. 12:45 회차는
  중복 실행하지 않았으며 다른 7개 스케줄은 RUNNING을 유지했다.
- 12:48:45 KST Dagster SUCCESS와 DB run 19304 success를 확인했다. 591.20초 동안
  provider_calls=280, failed_provider_calls=0, 새 저장 280개다. 이전 30초 배치의
  약 8,458.65초와 비교해 이번 실행은 약 14.3배 빨랐다. 서로 다른 응답/호스트 조건의 실측이며
  앞으로의 고정 소요 시간을 보장하지 않는다. 저장 시각 차이 중앙값 2.146초, 최소 2.039초,
  최대 2.674초다. 기존 재사용 1,697개와 합쳐 1,977/7,490 스냅샷이며 5,513개는 후속 배치 몫이다.
- 최종 문서/운영 증거를 기록하고 CI 이후 PR #44를 머지한다. 오피넷 실제 성공과 공용 DB
  장애 원인은 사용자와 합의한 후속으로 남긴다. 보호 제한을 해제하거나 성공으로 가장하지 않는다.
- 사용자 추가 요청은 다음 PR 백로그로 기록했다: Weather의 Dagster UI 세부 구조·형태,
  지도 우측 상세 패널과 장소별 출도착 정보, 항구/공항/버스정거장 컴팩트 마커를 함께 반영한다.

## 2026-09-28 12:29~12:33 KST 공용 DB 복구 모드 확인

- 항구 수집 성공 후 전체 상태 조회에서 `/health` 40초 timeout을 관측했다.
  별도 8초 제한 재확인 두 건은 HTTP 500이었다. 마지막 정상 응답은 12:27 KST다.
- API 로그의 `asyncpg.exceptions.CannotConnectNowError`, 공용 PostgreSQL 로그의
  `database system is in recovery mode`·`redo starts at`를 비밀값 없이 분류해 확인했다.
  backend와 API gateway는 unhealthy로 바뀌었다. 공용 DB Docker healthy 표시는 실제
  접속 복구를 증명하지 않는다. API·DB 컨테이너 재시작 횟수 0/OOMKilled=false는 확인했지만
  DB 내부 프로세스 장애 원인은 아직 확인하지 못했다.
- 같은 구간 I/O pressure full avg10 약 31%·load average 약 11.15를 관측했다.
  부하와 복구의 인과관계를 단정하지 않는다. 다른 작업/공유 DB를 중단하거나 변경하지 않았다.
- PR은 Draft 유지한다. 공용 DB 복구와 API 정상화 후 항구 저장 영속성·남은 정기 수집을
  다시 확인해야 한다. 이번 실패를 앞선 E2E 365개 통과로 덮지 않는다.
- 후속 로그에서 12:28:57 내부 서버 프로세스 종료, 12:29:12 재초기화, 12:30:56 redo 시작,
  12:31:02 redo 완료를 확인했다. 별도 조치 없이 12:33 KST `/health`가 HTTP 200/0.495초로
  복구됐고 API·gateway도 healthy였다. DB 재조회에서 run 19269 success와 749/27/7행
  갱신·RustFS 저장 성공 summary가 보존된 것을 재확인했다. 초기 원인과 장기 안정은 미확인이다.

## 2026-09-28 12:27 KST 항구 기준정보 복구 확인

- 최신 문서 커밋 `f5e9bca`의 CI backend/frontend/admin을 확인했다.
- 기존 Dagster는 전체 최대 3개·reference 그룹 1개다. 검증 helper가 모든 활성 작업을
  막아 별도 고속도로 작업에도 대기하던 조건을 reference·유가 충돌 차단으로 좁혔다.
  운영 스케줄·동시 실행 설정·기존 작업은 변경하지 않았다.
- 단회 실행 요청의 25초 응답 timeout 뒤 재전송하지 않고 고유 tag로
  `e0faedee-deb2-40e3-9080-4db5d92bd074`를 찾았다. Dagster SUCCESS를 확인했다.
- 읽기 전용 DB 검증에서 run 19269가 12:27:13.538~12:27:21.222 KST success이며
  항구 749·터미널 27·선박 종류 7행 전부가 해당 실행 시각으로 갱신됐다.
  성공 summary의 `port_guideline_object_stored=1`로 원본 파일 RustFS 저장을 확인했다.
  대표 위치 항구명 12개는 전체 749항구 위치 보강 완료를 뜻하지 않는다.
- 배편 강제 수집·오피넷/KRIC 보호 우회·재배포는 하지 않았다. 배편 12:45와 오피넷
  16:00 정기 수집의 실제 저장 성공 및 소스별 freshness가 남아 PR #44는 Draft로 유지한다.

## 2026-09-28 12시 PR #44 수집 검증 중간 확인

- `e04356a` CI backend/frontend/admin 통과와 n150 8개 컨테이너 healthy·8개 job을 확인했다.
  기존 배포를 재실행하지 않았으며 PR은 Draft로 유지한다.
- 항구 기준정보 DB run 19085는 failed이며 항구 749·터미널 27·선박 종류 7행이 남아 있다.
  읽기 전용 transaction·8초 statement timeout으로 확인한 최근 갱신은 09-25 03:01 KST이며,
  실패한 실행 이후 갱신된 행은 0개다. 기존 데이터 존재를 복구 성공으로 취급하지 않는다.
- 단회 Dagster 검증의 최초 요청은 GraphQL 입력 스키마 오류로 거부됐고 run이 생성되지
  않았음을 확인했다. 실제 스키마에는 executionMetadata.runId가 없어 고유 tag 조회 방식으로
  바꿨다. 이후 정기 고속도로 작업이 실행 중이어서 사전 검사가 시작을 막았다.
  항구 provider 재호출은 아직 실행하지 않았으며 다음 확인에서 계속한다.
- 배편 12:45 정기 실행을 기다리고 강제 실행하지 않았다. 오피넷 보호 해제 13:10:46과
  실제 다음 cron 실행 16:00 KST를 구분해 인수인계에 명시했다. KRIC 인증 보호도 유지한다.

## 2026-09-28 배편 배치 간격 분리

- 사용자 승인에 따라 배치 간격을 2초로 분리했다. 기존 30초는 공식 의무가 아니라 공개
  조회 보호 설정이 배치에 재사용된 값이었다. 실시간 조회의 30초 보호는 유지한다.
- 실행당 280회·4시간 주기·순차 요청·quota 즉시 중단은 유지하며 간격만으로 총 호출량을
  늘리지 않는다. 승인 키의 실제 quota는 확인되지 않았으므로 2초를 공식 허용값으로 주장하지 않는다.
- 2초·7초 간격의 실패/예산/중단 테스트와 실행시간 검증을 갱신하고 Compose·예제 설정을
  정렬했다. 운영 예제의 낡은 400회 예산도 280회로 수정했다.
- Popper 재리뷰에서 간격 단축 후 실행시간 제한만으로 741회 설정까지 허용되는 P1을
  재현했다. 호출 수 설정 자체를 최대 280으로 제한하고 281/400/741/1000 거부와
  별도의 장시간 간격 예산 검증을 추가했다. 기본값뿐 아니라 설정 상한도 유지한다.
- 기존 배편 run 19180은 08:45~11:06 KST에 스냅샷 280개를 저장하고 success로 종료했다.
  중단하지 않았으며 새 설정은 다음 worker 교체 이후에만 적용된다. 자동 배포 확인은
  새 후보 검증·스크립트 갱신 중 일시 중지했다. 전체 테스트와 재리뷰가 끝나기 전 배포하지 않는다.
- 최종 코드 `be85eac`는 WSL 전체 253개/선택 PG 4개 skip, 최종 상한 수정 WSL 24개,
  Docker 핵심 24개·전체 257개와 migration 왕복/check, CI를 통과했다.
  경량 이미지의 이전 Compose 계약 파일 때문에 최초 Docker 핵심 검사 1개가 실패했고
  그 이미지의 전체 검사는 취소했다. 최신 Compose/예제를 함께 COPY한 새 이미지로 재검증했다.
- James/Popper 재승인, Gauss의 배포 복구 mock 9개 이후 11:27~11:29 KST에 worker만
  교체했다. 새 이미지 `9067afc613eb`의 backend 전체 checksum은 후보와 일치한다.
  실제 배치 2초·최대 280회·공개 조회 30초·오피넷 60초를 확인했다. API/UI는 보존했다.
- daemon 재개 시 `dagster-code-server is missing dependency dagster-migrate`가 발생했다.
  worker 교체와 보호 컨테이너 검증은 완료됐지만 배포 성공으로 간주하지 않고 기존 daemon의
  ID·이미지·생성 시각과 정지 상태를 확인했다. 기존 ID 직접 start와 제한 시간 내 health
  검사로 복구했다. 이후 전체 컨테이너 healthy 및 8개 job을 확인했고 복구 helper도 보완했다.
- 새 간격의 실제 수집 성공은 다음 정기 실행에서 검증한다. 이번 변경 검증을 위해 배편을
  강제 재실행하지 않았다. 기존 성공 280건과 새 설정 반영을 구분한다.
- worker 교체 후 운영 HTTPS E2E 365개를 모두 통과했다(약 1.9분, 실패·skip·flaky 0).
  API `ff45aea`/기존 UI와 worker `be85eac`를 구분해 기록한다. 일부 UI 상태 검사는 mock이며
  이 검증을 다음 배편·오피넷의 실제 provider 수집 성공으로 해석하지 않는다.

## 2026-09-28 10:53~10:55 KST 배편 실제 진행 진단

- 사용자가 장기 실행을 지적해 STARTED 상태 외에 PostgreSQL 저장 증가를 읽기 전용으로
  확인했다. run 19180 이후 저장 건수가 253→256→257개로 늘었고 전부 배치 시작 때 지정한
  동일 시각에 속한다. 기존 09시 확인 82개와도 차이가 있다. 현재 수집이 멈춘 것은 아니다.
- 실제 구 worker의 설정·소스를 검사했다. 10일분 대상, 호출 상한 280회, 최소 간격 30초,
  요청 timeout 15초이며 성공마다 commit한다. 280회 간격만 약 2시간 20분이 필요하다.
  배치 시작 시각을 collected_at에 반복 저장하는 구 코드 때문에 최신 저장 시각만으로
  정체를 판단할 수 없다. PR #44 후보에는 건별 완료 시각 저장 수정이 이미 포함돼 있다.
- 257개 스냅샷은 257편의 배가 아니다. 항구·운항일 응답이며 빈 결과도 포함한다.
  종료 예상은 호출 예산·관측 속도에 따른 추정으로만 안내하며 운영 중단/재시도는 하지 않았다.

## 2026-09-28 09:58 KST PR #44 자동 확인

- 배편과 고속도로 Dagster 실행이 모두 STARTED여서 worker 교체를 보류했다.
  API/worker healthy, 배포 이미지와 컨테이너 ID는 앞선 확인과 같다.
  운영 변경·외부 provider 추가 호출은 하지 않았으며 15분 후 다시 확인한다.
- 10:14 KST에도 배편은 STARTED다. 고속도로는 활성 목록에서 빠졌지만 성공 여부를
  추정하지 않는다. API/worker healthy와 동일 이미지·컨테이너를 확인했고 변경 없이 대기한다.
- 10:30 KST에는 같은 배편과 새 고속도로 run `f5838a3d-2083-4033-9bdb-ac729e6e72b4`가
  STARTED다. API/worker healthy이며 운영 변경 없이 다음 자동 확인으로 넘겼다.
- 10:46 KST에는 같은 배편만 STARTED다. API/worker healthy, 이미지와 컨테이너 ID 유지,
  디스크 가용 약 80GB를 확인했다. 수집 중단·교체·중복 호출 없이 다음 확인을 기다린다.

## 2026-09-28 PR #44 API 선배포와 실행 중 배편 보존

- n150 경량 이미지 빌드를 재개해 `3b77ac7d588e`를 만들었다. runtime `ff45aea`의
  backend 전체 소스 체크섬·KRIC `2cbe443`·오피넷 `8708f10` pin 일치를 확인했다.
- 배편 정기 run `6ec8cc3c-eefc-42f6-b567-6a189b5afa8c`가 실행 중이어서 API만 선배포했다.
  추가 운영 리뷰 Gauss가 rollback 실패 시 설정 복원 누락을 지적했고, 실제 trap 모의 실행
  3건으로 수정 검증했다. DB 복구 실패 시 구 스키마를 강제하는 이전 API를 무조건 다시
  시작하지 않고 불완전 복구를 명확히 보고한다.
- `0015` concurrent index와 API를 적용했다. 수집기·daemon·webserver·gateway·UI의 ID,
  이미지, RestartCount, StartedAt이 그대로였다. 배편 DB run 19180의 완료 스냅샷이
  배포 전 75에서 이후 82로 늘었다. 배편 실행을 강제 종료하거나 호출 간격을 줄이지 않았다.
- 유가 7일 쿼리는 가격 있는 141,776행만 새 index-only scan으로 읽고 heap fetch 0,
  실행 235.191ms였다. 초기 무재시도 공개 통계 2/7/10일은 8.067/10.179/1.792초로 성공했다.
  로그인부터 통계 표시까지 4.593초였고 320/375/414/768/1440px 실제 그래프·수치를 확인했다.
  SQL 개선을 전체 API 지연 해결로 확대 해석하지 않는다.
- 운영 HTTPS UI E2E 365개 통과(127.8초, 실패/건너뜀/flaky 0). API `ff45aea`와 기존 UI
  `3b6d220`을 각각 확인했다. 일부 UI 상태 테스트는 mock이며 별도 실데이터 검사를 병행했다.
  기존 API 행렬 helper의 502/503/504 재요청 허용과 무재시도 통계 검사 3건을 구분한다.
- code-server는 `148a471`로 유지 중이며 신규 수집 구현의 실제 운영 검증은 아직 아니다.
  활성 배편 종료 뒤 worker를 교체·검증하고 PR #44를 머지한 다음에만 지도 후속 PR을 시작한다.
- worker 교체 스크립트의 추가 독립 리뷰 Gauss가 daemon 정지 명령 실패 시 재개 누락과
  재개 후 health 확인 누락 P1 두 건을 재현했다. 정지 시도 전에 복구 책임을 기록하고
  재개 후 동일 컨테이너 ID·Running·healthy를 제한 시간 내 확인하도록 수정했다.
  재리뷰 모의 실행 8건 통과, 추가 P0/P1 없음. 정상 종료·성공 문구는 daemon 검증 이후이며
  구 worker 복구 실패 시 daemon은 정지 유지하고 수동 복구 필요를 명시한다.
  운영 worker 배포는 아직 실행하지 않았다.

## 2026-09-28 조회 지연·수집 오류 후속

- PR #43 merge `8a34f77`에서 새 작업을 시작했다. 유가 7일 집계에서 141,776개 유효 행과
  176,419개 NULL 가격 필터, heap fetch 244,958개를 확인했다. `postgres`/테이블 설계 스킬에
  따라 정비와 실제 접근 조건에 맞는 부분 index를 선택했다. 원본 데이터를 삭제하지 않는다.
- 첫 일반 VACUUM은 180초 제한으로 중단했다. index cleanup을 제외한 visibility/analyze가
  10.3초에 끝났고 heap fetch는 36,917개로 줄었다. host I/O와 cache 영향 때문에 단일 조회
  시간만으로 전체 속도 개선 비율을 주장하지 않는다.
- provider PR #6의 기존 count 생략 허용이 불완전한 항구 목록을 성공 처리하는 P1을 두
  독립 리뷰어가 재현했다. 검증된 터미널·선박종류만 예외 허용하도록 보완하고 최신 main을
  보존했다. WSL 117개/90.81%·타입·CI·두 재리뷰 후 `2cbe443`으로 머지했다.
- forest는 집계 제한 시간·lock 참조 관리·실제 PG 취소 검사, 유가 통계 index 교체,
  오피넷 최신 pin/명시 60초 설정, 배편 실패 예산·연속 오류 차단을 추가했다. 검증 진행 중이다.
- PR #44 독립 James(Halley)/Popper(Arendt)는 실제 Dagster 실행으로 일부 실패가 성공으로
  표시되는 P1을 재현했다. DB 성공분 커밋 뒤 `Failure(allow_retries=False)`로 전달하고
  성공/건너뜀/일부 실패 실행을 테스트한다. Popper의 DDL 상한 P1은 실제 연결의 직접
  `SET`으로 보완하고 잠금 충돌·재실행·downgrade PostgreSQL 검사를 추가했다.
- James P2의 프록시보다 긴 허용 설정은 최대 25초로 제한했다. 최초 504에 기존 자료가
  있다고 안내하는 기존 UI 문구/재조회는 다음 UI PR에 별도 기록했다. 이번 배포는 API와
  실행부만 교체해 기존 UI를 유지하는 범위이며, 해당 UX 문제를 해결 완료로 처리하지 않는다.
  Popper P2의 오프라인 SQL 출력은 invalid index 실검증 때문에 온라인 전용임을 문서화하고
  이해 가능한 오류로 중단하도록 했다. 최종 재리뷰·운영 검증 전에는 머지하지 않는다.
- 최종 코드 `ff45aea`: CI backend 253/frontend 85/admin 84 통과. WSL 전체 244/PG 선택
  3 skip, 수정분 추가 16/PG 2 skip; Docker PG 전체 247, 최종 이미지 수정분 67 통과.
  UI WSL 테스트·빌드 및 Docker 84/85도 통과했다. James/Popper 모두 재승인했으며
  두 리뷰어는 별도 retry 정책을 주입해도 부분 실패 실행 1회·재시도 0회임을 확인했다.
- 08:09~08:18 KST n150 이미지 적재 중 높은 I/O pressure와 swap 활동을 확인했다.
  load average 최대 19.54, I/O full avg10 최대 61.73%였다. 이번 적재 클라이언트만
  PID/명령을 대조해 중단했고, 이미 있는 의존성 이미지에 1.3MB 소스만 추가하는 경량
  빌드도 120초 상한으로 중단됐다. 공유 부하의 모든 원인을 이 작업으로 단정하지 않는다.
  WSL 경량 이미지 `cd87a115`는 소스 전체 해시 대조·PG 67개를 통과했으나 운영에는 없다.
  기존 API `1dd1868`은 정상이며 daemon 중지·서비스 교체·0015 migration은 실행하지 않았다.
  따라서 이번 후보의 n150 live E2E와 PR 머지는 보류한다. 다른 앱을 임의로 정지하지 않는다.
## 2026-09-28 Dagster healthcheck exec 계약과 code-server 8시간 정지 조사

- `docker-compose.shared.yml`의 Dagster 세 서비스에 Manager #426·Map #1284와 같은
  healthcheck 계약을 적용했다. code-server probe는 dagster CLI 대신 `python -I`로
  `grpc_health`의 `DagsterApi` 판정을 8초 deadline과 함께 부른다(interval 30s, timeout 10s,
  retries 5, start_period 180s, start_interval 5s). webserver probe는 같은 GraphQL 판정을
  `python -I`로 바꿨다. daemon `liveness-check`는 interval 120s, timeout 60s, retries 2,
  start_interval 15s로 바꿨다(tolerance는 300s). 세 서비스 모두 `init: true`다.
  compose 파일은 이 파일만 Dagster 서비스를 정의한다.
- `backend/tests/test_dagster_healthcheck_contract.py`는 이름이 아니라 command에서 Dagster
  서비스를 찾는다. exec 형식(셸 감싸기·`disable` 금지), `python -I`, `init: true`를 확인한다.
  code-server probe는 `Check`의 deadline이 docker timeout보다 짧은 숫자 상수인지 AST로 보고,
  실제 gRPC health 서버 앞에서 실행해 `DagsterApi`가 SERVING일 때만 exit 0인지 확인한다.
  daemon은 timeout과 tolerance를 확인한다. `origin/main` compose에 돌리면 빨갛다.
- 적대 리뷰 반영: 첫 판 테스트는 문자열 조각만 봐서 `timeout=None`, `NOT_SERVING` 반전,
  docker timeout보다 긴 deadline, `CMD sh -c`, `/usr/bin/env python`, `disable: true`가 모두
  초록이었다. daemon의 "120s×2 ≤ 300s" 불변식은 docker가 probe가 끝난 뒤에야 interval을
  센다는 점을 빠뜨려 아무것도 묶지 않았다. 실제 최악은 30 + 300 + 60 + 2 × (120 + 60) =
  750s이고, 기다리는 소비자가 없어 테스트에서 뺐다. runbook의 최소 반영 경로는 `.env.server14`의
  `BACKEND_RUNTIME_IMAGE`를 그대로 읽어, 21:13Z draft PR #43 배포가 바꾼 `ab25bf7b`로 세
  서비스를 옮길 뻔했다. 이미지 고정·config hash gate·daemon 선정지를 넣었다. 첫 판 journal
  편집은 아래 2026-09-27 KRIC 항목의 제목을 지웠다가 되살렸다.
- 재리뷰 반영: runbook의 수동 블록에는 구멍이 넷 있었다. 첫째, step 4의 탈출 명령
  `compose start dagster-daemon`은 n150에서 실패한다. compose가 daemon의 의존
  `migrate`·`dagster-migrate`를 따지는데, 한 번만 도는 그 컨테이너가 project에 없어 "missing
  dependency"로 거부한다. daemon이 멈춘 동안에는 `run_monitoring`도 돌지 않아 끼인 run이 스스로
  끝나지 않는데, 대기 루프에 상한도 없었다. 둘째, gate는 STOP을 출력만 했고 붙여 넣은 블록은 계속
  진행했다. gate는 대기(최대 17분) 전에 한 번만 돌아 그 사이 PR #43 세션의 `.env.server14` 편집을
  잡지 못했다. 셋째, 되돌리기는 같은 셸의 export에 기대어 새 셸에서는 draft 이미지로 옮겨 갔다.
  넷째, gate는 code-server만 봤다. 이 절차를 `scripts/redeploy-dagster-services-server14.sh`로
  옮겼다. `set -euo pipefail`에 렌더링 비교(세 서비스의 healthcheck·init 밖 차이 거부), 세 컨테이너
  gate(각자의 이미지 문자열과 DSN을 넣어 계산, DSN은 scheme 차이만 허용), 고정 이미지 태그, 상한
  있는 대기, 교체 직전 재확인, EXIT trap의 `docker start`를 넣었다. 되돌리기는 같은 스크립트에 옛
  파일을 준다. `test_redeploy_dagster_services_script.py`가 가짜 docker·curl 앞에서 순서와 멈춤을
  확인한다.
- n150 읽기 전용 확인(2026-09-27 22:34Z): 옛 파일과 이 브랜치 파일의 렌더링 차이는 세 서비스의
  healthcheck·init 경로 11개뿐이었다. 자기 이미지 문자열과 DSN을 넣으면 세 컨테이너 모두 label
  hash와 같았다(code-server `7aab39fc`, webserver `bb742e8a`, daemon `e32bf6e3`). webserver·daemon의
  drift는 `kor-travel-airport-backend:latest` 문자열과 DSN scheme(`postgresql://`)뿐이다. 그들이
  실행 중인 `c8b47811`은 host에서 지워졌고 `:latest`는 지금 `3769528a`다. 고정 이미지의
  dagster-postgres 0.29.24에는 `psycopg2.connect(` 호출이 없고 모든 storage가 SQLAlchemy
  `create_engine`으로 연다.
- 리뷰 중 스크립트 첫 판의 결함을 하나 더 찾았다. 백업 이름이 초 단위라, 같은 초에 되돌리기가
  돌면 넘겨받은 백업을 덮어써 새 파일을 다시 넣었다. 백업 이름을 `mktemp`로 만들고, 넘겨받은
  파일은 시작할 때 사본을 떠 검사·설치 모두 그 사본으로 한다.
- 검증(n150 throwaway `--network none`, 고정 이미지의 dev 환경, 브랜치 트리의 conftest): 새 테스트
  7개와 기존 계약 13개가 모두 통과했고, Docker 이미지 배치(`/app/scripts`·`/app/tests`)에서도 새
  테스트 7개가 통과했다. `origin/main`에서는 스크립트가 없어 7개 모두 실패한다. 스크립트 변형
  10개는 모두 빨갛다. 첫 gate를 출력만 하게 한 것, 대기 뒤 gate를 뺀 것, 렌더링 비교를 무시한
  것, EXIT trap을 뺀 것, 탈출을 `compose start`로 되돌린 것이 여기에 든다. 고정 이미지를 export하지
  않은 것, DSN 비교를 뺀 것, 태그를 뺀 것, daemon을 멈추지 않은 것, 검사하지 않은 원본 파일을 넣은
  것도 빨갛다. 이번에는 `uv sync --locked`를 쓰지 않았다. `python-krex-api` git 의존성 fetch가
  6분 넘게 멈춰 그 컨테이너를 내렸다.
- 델타 리뷰(ee5fcb0..73f1131) 반영: 첫째(HIGH), EXIT trap이 SSH 끊김·출력 pipe 닫힘에서 daemon을
  되살리지 못했다. `restore_daemon`은 `set -e` 아래에서 돌았고 첫 명령이 `echo >&2`였다. 터미널이
  사라지면 그 echo가 EIO로 실패해 trap이 `docker start` 전에 끝났다. pipe가 닫히면 그 echo가 다시
  SIGPIPE를 받았다. 리뷰는 SIGPIPE를 trap하지 않아 bash가 EXIT trap 없이 죽는다고 봤다. 실측은
  달랐다. 비대화형 bash는 EXIT trap이 있으면 SIGPIPE에도 그 trap을 돌린다(WSL·n150 bash 5.3,
  컨테이너 5.2.37). 다만 trap 안의 `$?`가 0이라 `exit "$status"`가 끊긴 실행을 exit 0으로 끝낸다.
  trap은 이제 errexit를 풀고 INT·TERM·HUP·PIPE를 무시한다. 출력보다 `docker start`를 먼저 하고,
  출력 실패는 버린다. `trap 'exit 141' PIPE`로 끊긴 이유를 exit code로 남긴다. `docker stop` 도중에
  끊기면 daemon은 이미 SIGTERM을 받았으므로 stop을 마저 끝낸 뒤 start한다. 둘째(MED), 대기 뒤
  재확인은 다른 세션이 자기 이미지로 Dagster 서비스를 다시 만든 경우를 통과시켰다. gate가 각
  컨테이너의 자기 이미지로 계산하기 때문이다. 그러면 스크립트는 exit 0으로 끝나면서 세 서비스를
  옛 고정 이미지로 되돌렸다. 시작할 때 세 컨테이너 ID를 적어 두고, 교체 직전에 ID가 같은지와
  daemon이 아직 멈춰 있는지 본다. code-server 이미지를 따로 비교하지는 않는다. 컨테이너의 이미지는
  바뀌지 않으므로 ID 비교에 들어 있다. 셋째(LOW), GraphQL을 한 번도 묻지 않고 daemon을 멈췄다.
  URL이 틀리면 1800초 동안 daemon을 멈춘 채 헛돌았으므로 멈추기 전에 한 번 묻는다. runbook의 수동
  `up`에는 project·`--env-file`·두 `-f`를 쓴 전체 명령을 적었다. 다른 배포 세션 표기는 PR #44로
  고쳤다(n150에 `local/forest-pr44:backend`가 있고 #44는 열려 있다). `c8b47811`이 태그만 풀려
  남아 있다는 지적은 받지 않았다. `docker image inspect sha256:c8b47811…`은 "No such image"이고
  dangling 목록에도 없다(containerd snapshotter). 원래 문구를 유지하고 근거를 붙였다.
- 델타 검증(n150 throwaway `--network none`, 고정 이미지 `148a471b`, bash 5.2.37): 스크립트 테스트
  13개와 계약 13개가 통과했다. Docker 이미지 배치에서도 13개가 통과했다. HEAD(73f1131) 스크립트에
  새 테스트를 돌리면 7개가 빨갛다. GraphQL 선확인, 다른 작업 세 경우, pty hangup, pipe 닫힘,
  순서 확인이 여기에 든다. hangup·pipe·다른 작업 테스트를 5회 반복해도 모두 통과했다. 스크립트
  변형 17개 가운데 16개가 빨갛다. 이번 변형은 옛 trap(echo 먼저·errexit), PIPE·HUP trap 제거,
  ID 재확인 제거, daemon 재확인 제거, GraphQL 선확인 제거다. 첫 판 테스트에서는 PIPE trap 제거와
  ID 재확인 제거가 초록이었다. 세 서비스를 다시 만든 경우는 compose up이 daemon도 띄워 daemon
  재확인에 먼저 걸렸다. 그래서 code-server만 다시 만드는 경우를 더했고, exit code가 128+신호
  번호인지도 본다. 남은 초록 하나는 trap 안의 신호 무시(두 번째 Ctrl-C 방어)를 뺀 변형이다.
  `docker stop` 도중 끊김 경로도 시험하지 못했다. 가짜 docker의 stop이 즉시 끝나기 때문이다.
- n150 실측: 새 probe는 살아 있는 14005에서 exit 0(0.7~1.2초), 닫힌 포트에서 exit 1이다.
  기존 CLI probe는 1.8초가 걸렸다(부하 23).
- 조사 결과 unhealthy의 원인은 probe가 아니라 code-server gRPC 서버 정지였다. 08:32Z
  공용 PostgreSQL이 recovery mode에 들어간 뒤 배편 run `f130efff`가 event log DB 재시도에
  실패하고 출력을 멈췄다. 이 run은 11:45:39Z `run_monitoring` 4시간 상한에 걸렸다.
  종료 요청(`CancelExecution`)이 60초 안에 돌아오지 않았고, 11:46:42Z부터 dequeue된
  run 7개가 모두 `StartRun` 60초 시간 초과로 실패했다. 새 run 프로세스는 생기지 않았다.
  dagster 1.13.24는 `CancelExecution`·`StartRun`·orphan 정리를 한 `_execution_lock`으로
  묶는다. 막힌 호출 8개가 gRPC 기본 worker 8개(`min(32, cpu+4)`, n150 4코어)를 채웠다.
  11:53Z부터는 health·ListRepositories·GetServerId도 응답하지 않았고 location을 못 읽은
  daemon은 19:52Z까지 스케줄을 평가하지 못했다. 공항·고속도로 5분 수집이 약 8시간 멈췄다.
  lock을 잡은 채 멈춘 정확한 frame은 확보하지 못했다. 19:49Z/19:51Z에 다른 작업자가 daemon을
  멈추고 code-server를 재시작해 stack을 뜨기 전에 사라졌다. docker는 unhealthy로 재시작하지
  않으므로 healthcheck만으로는 회복되지 않는다.
- daemon ~100% CPU는 재현하지 못했다. daemon은 19:49:25Z에 SIGTERM으로 멈춘 뒤 재기동됐고,
  이후 샘플은 3~59%였다. cAdvisor는 root cgroup만 노출해 과거 컨테이너별 CPU 기록이 없다.
  정지 기간의 daemon 로그는 분당 location 재로딩 실패 1건뿐이라 hot loop 흔적도 없다.
  재기동 직후 부하 22~35에서 `liveness-check`가 10초 timeout을 4회 연속 넘었다.
  이번 60초 timeout과 120초 주기는 이 경우를 다룬다.

## 2026-09-28 지도 다음 예정 마커·날짜 경계 및 수집 복구

- 새 브랜치 `codex/forest-followups`는 PR #42 merge `b855ec1`에서 시작했다.
  `postgres` 지침을 적용해 기존 테이블·유일 키를 유지하고 최대 300역의 DB 전용 요약
  조회를 추가했다. 역마다 API를 호출하거나 전체 시간표를 지도 응답에 싣지 않는다.
- 역 마커는 예정 시각·행선지와 미수집/미연결/노후/오류를 구분한다. 60초 주기 갱신과
  출발 시각·70초 응답 나이·한국 날짜 검사를 적용한다. 고속버스 빈 날짜와 자정 직후
  명시 조회 경계도 보완했다. 현재 WSL/Docker·적대 리뷰·운영 E2E 검증 중이다.
- 04:47 KST 운영 점검에서 code-server health 709회 연속 timeout, daemon의 repository
  gRPC 60초 timeout을 확인했다. 마지막 실행은 전날 20:45 KST였고 실행 중 Dagster
  작업과 worker subprocess는 0개였다. 원인을 `dagster dev` heartbeat나 메모리 부족으로
  단정하지 않는다. 당시 메모리 가용 약 8.9GB, 디스크 여유 88GB였다.
- 활성 작업 0개 재확인 → daemon 중지 → 같은 이미지·code-server 컨테이너 재시작 →
  gRPC/8개 job 확인 → daemon 재개 순서로 복구했다. 기존 parking frontend, API,
  webserver·공용 DB는 재시작하지 않았다. KRIC 보호 종료는 9월 29일 15:04:58 KST로 유지했다.
- 오피넷은 대기 중인 기존 Dagster 실행으로 04:54 KST 수집을 재개했다. 강제 중복 실행은
  하지 않았다. 배편 04:57 배치는 `KricNetworkError`로 실패했으며 외부 오류와 서비스
  복구를 구분한다. 과거 중단된 CollectionRun의 `running` 잔재도 실제 활성 작업과 다르다.
- TAGO 일반철도 공식 페이지(15098552)는 활용신청·접근 권한 확인 대상으로 유지한다.
  HTTP 403의 원인은 승인 여부 확인 전 단정하지 않으며 인증 재시도하지 않았다.
- PR #43 후보 `43c3447`은 WSL 백엔드 231개(선택 PostgreSQL 2개 건너뜀), Docker
  PostgreSQL 233개·Alembic 검증, 관리 UI 84개·빌드, GitHub CI를 통과했다.
  James(Leibniz)는 목록에서 지도 복귀 시 최대 5초 지난 열차가 다시 보이는 P1을 찾았다.
  이전 이미지에서 새 응답을 보류한 회귀 실패를 재현하고 표시 시점의 현재 시각으로
  판정하도록 수정했다. 수정 후 지도·여행 화면 E2E 47개가 통과했다.
- Popper(Sartre)는 P0/P1 없이 승인했으며, P2에 따라 300개 서로 다른 역×344편의
  실제 저장·행선지 매핑·조회 4회 상한 테스트를 추가했다. WSL 및 Docker PostgreSQL에서
  각각 통과했다. 배포 실패 시 이전 UI·gateway 준비 상태도 제한 시간 내 재검증한다.
  두 리뷰어 모두 재리뷰에서 승인했다. James P2의 전체 viewport/숨김 탭/클러스터
  전환 조합 검증은 `docs/tasks.md`에 남겼다.
- 최종 런타임 후보 `1dd1868`의 CI도 통과했다. 동일 관리 UI 이미지 `9ccc986`의 첫
  E2E는 병렬 빌드 중 지도 준비 미완료로 2개 실패했다. WebGL 준비 상태와 마커 내용의
  검증을 분리한 뒤 47개가 모두 통과했다. 기존 parking frontend도 변경 없이 WSL/Docker
  각각 85개·빌드를 통과했다. 운영 HTTPS 검증은 별도 완료 후 기록한다.
- 재개된 오피넷 19082는 05:10 KST `Page.wait_for_function` 30초 timeout으로 실패했다.
  항구 기준정보 19085는 `totalCount` 누락, 배편 19084는 네트워크 오류다. 마지막 성공과
  다음 제한 시각을 보존하며 오류를 성공으로 바꾸거나 즉시 재수집하지 않았다.
- 후속 읽기 조사에서 Opinet provider의 병합 PR #19(`8708f10`)는 기본 화면 대기를
  60초로 바꿨지만 forest는 `39e7acc`와 명시 30초 설정을 사용함을 확인했다.
  단순 버전 갱신으로 이번 실패가 해결된다고 보지 않는다. 기존 로컬 provider의
  `.gitignore`/`.claude` 변경은 보존했고 이 PR에서 provider 코드는 변경하지 않았다.
- 사전 빌드 이미지 전송 중 SSH 단절이 발생했다. 호스트 load 약 23, I/O wait 28~44%,
  가용 메모리 약 7GB, 디스크 여유 86GB와 무선랜 PCIe 교정 오류를 관측했다. 이 수치로
  단절 원인을 확정하지 않는다. 수신한 임시 파일을 보존하고 2MiB/s 제한·이어받기·전체
  SHA-256 검증을 적용한다. 다른 프로젝트의 프로세스나 컨테이너는 중지하지 않았다.
- n150 이미지 적재 명령의 대기 시간도 초과했으나 소스·이미지 전체 해시는 일치했다.
  원격 이미지 ID와 네트워크 없는 임시 컨테이너의 Next 16.3.5/API import를 직접 검증하고
  적재 작업 종료를 확인한 뒤에만 배포했다. 후보 `1dd1868`의 backend·관리 UI·API gateway
  전환과 release/health 검증을 통과했다. backend 이미지는
  `sha256:ab25bf7baf6325ba92006cd54d38fca234b8ce681bb916d27f9ecbb544818918`, UI는
  `sha256:9ccc986ebd1a0252cba852574b997e9f32f7808bd34173b850c4cfb98e88bdc5`다.
  backend 실행 코드는 `43c3447` 이후 동일하며 추가 대량 테스트는 같은 이미지에 읽기 전용으로
  주입해 검증했다. 코드서버·daemon·webserver·Dagster gateway·기존 parking frontend의
  컨테이너 ID를 보존했고 모두 healthy, 등록 job 8개를 확인했다.
- 첫 HTTPS 전체 E2E는 253개 통과·19개 실패·92개 미실행으로 머지를 보류했다.
  통계 전체 2일/7일 요청이 45초를 넘기며 동시 cache miss 2개를 점유했고 후속 통계가
  내부 429를 반환했다. 테스트 재시도나 제한 완화로 숨기지 않고 원인 확인을 먼저 진행했다.
  후속 읽기 전용 진단에서는 활성 DB 요청/잠금 대기 0개, 관련 인덱스 정상이다.
  12초 제한 실행 계획의 7일 사전 집계 76ms, 경계 원본 4.26초, 유고 50ms, 유가 4.09초를
  관측했다. 유가는 244,958회 heap fetch가 발생했다. 호스트 I/O wait 62~66%도 관측했으나
  이것만으로 최초 timeout의 단일 원인을 확정하지 않는다.
  진단 경계 쿼리는 시작점부터 정확히 5분이며 실제 API의 다음 5분 정각 경계와 다르므로
  개별 쿼리 시간의 합을 실제 HTTP 응답 시간으로 해석하지 않는다.
  재검증 중 활성 유가 집계에서 `LWLock/WALWrite` 대기를 관측했다. 단일 표본이며
  최초 실패 원인을 입증하지는 않는다. timeout/429와 장기 지연은 별도 후속 과제로 유지한다.
- 동일 `1dd1868` 배포본의 두 번째 전체 E2E는 364개 전부 통과했다(4.8분, 실패·건너뜀·
  테스트 재시도 0). 새 브라우저의 7일 통계 200, 고속도로 138그룹·유가 5유종과
  실제 canvas·접근성 수치도 확인했다. 제공기관 상태 20회 p95 60ms, 주유소 180개
  조회 20회 p95 228ms, 각각 동시 3요청 최대 76/521ms였다. 300역 요약은
  514/86/82ms에 응답했다. 현재 실제 상태 `unlinked`를 예정 열차로 위장하지 않았다.
- 추가 모바일 캡처에서 데스크톱→모바일 전환 시 통계 카드가 기존 canvas 너비를
  최소 크기로 유지해 잘리는 오류를 발견했다. 루트 `scrollWidth` 검증만으로는
  `overflow-x: clip` 아래의 잘림을 찾지 못했다. 이전 운영 UI 이미지에서 카드·canvas
  실제 경계 검증 실패를 재현하고 `.panel`의 `min-width: 0`을 추가했다. 375/320/768/1440px
  전환 회귀 테스트와 수정 이미지의 전체 검증 전까지 머지를 보류한다.
- UI 수정 후보는 `3b6d220`, 이미지
  `sha256:d187870a551cd7d0f59eee3d34c23570e9c82729cdec85ea10b79a732ece51b1`이다.
  WSL·Docker의 84개 단위 테스트·lint·type·build와 동일 이미지의 관련 E2E 48개를 통과했다.
  James/Popper 재리뷰도 승인했고, 두 리뷰어가 지적한 테스트의 빈 요소 통과 가능성과
  부모 카드 내부 경계 검증 P2를 반영해 동일 이미지에서 48개를 다시 통과했다(34.5초).
  이 테스트의 데이터는 mock이고 ECharts는 실제 렌더링한다. 별도 실제 통계 화면 검증과
  구분한다. 새 UI 이미지의 운영 승격·365개 전체 검증 결과는 별도 기록한다.
- 새 UI의 이미지 전송·SHA-256 검증·등록 확인 후 관리 웹만 승격했다. 컨테이너는
  `de814d7137ff`, backend·parking frontend·code-server·daemon·webserver 및 두 프로젝트의
  Dagster gateway·API gateway의 ID와 이미지는 그대로다. 로그인 health를 통과했고
  환경 파일·인증 초기값·DB 스키마는 변경하지 않았다. 컨테이너 재생성과 첫 페이지
  준비에 수분이 소요돼 UI 일시 중단이 발생했다. 운영 이미지 적재·cold start I/O 개선
  과제를 완료 처리하지 않는다. 같은 배포를 중복 실행하거나 다른 프로젝트를 중지하지 않았다.
- 최종 UI 후보 `3b6d220`의 운영 HTTPS E2E는 365개 모두 통과했다(342.8초,
  실패·건너뜀·flaky 0, 테스트 재시도 설정 0). 별도 새 브라우저에서도 실제 7일 통계
  138그룹·5유종의 그래프와 접근성 수치, 1440/375px 화면, 불광 6호선의
  `시간표 연결 전` 마커를 확인했다. JS page error는 없었다.
  최종 반복 20회 p95는 provider 상태 48ms/주유소 180곳 493ms이며 동시 3요청은
  최대 74/943ms였다. 300역 DB 요약은 414/45/49ms다. 첫 cold 조회 지연을 이 수치로 숨기지 않는다.
- 06:59 KST 최종 확인에서 API·관리 UI·기존 parking frontend·수집기·gateway 모두
  healthy, DB ready, 등록 job 8개다. KRIC 코드·시간표 적재 0건/보호 대기,
  오피넷 실패·다음 보호 시각 13:10 KST, 배편 저장 1,548/7,490 범위를 그대로 보고했다.
  최종 증적은 문서·테스트만 추가하며 런타임은 재배포하지 않는다. 최종 CI 뒤에만 머지한다.

## 2026-09-27 KRIC 실제 응답 파싱과 저장 시간표 연동

- `python-kric-api` PR #7에서 실제 `body` 배열, 행수 검증, 잘못된 header 거부를 수정했다.
  James/Popper 독립 리뷰 지적을 반영했고 WSL 93개 통과/선택 live 2개 건너뜀,
  coverage 90.66%, mypy 및 CI를 확인해 `7af9f237`로 머지했다.
- forest에 코드·시간표·운행일 저장, 실패도 포함하는 48시간 guard, 제한 배치와
  DB 전용 조회/UI를 추가했다. PostgreSQL 지침에 따라 자연 유일 키와 시간대 포함
  수집 시각을 두고, 별도 연결 advisory lock을 commit 사이에도 유지하도록 했다.
- 이름만 같은 역을 잘못 결합하지 않도록 운영기관·노선·역명 모두 유일 일치할 때만
  연결한다. 정확히 연결된 500역 외의 데이터는 미연결로 표시한다.
- 초기 forest 변경의 테스트·적대 리뷰·운영 배포 경과는 아래에 기록한다.
- James는 자동 갱신의 펼침/포커스 손실과 잘못된 초 표시를, Popper는 불완전한 공휴일
  변환 결과가 평일로 저장되는 문제를 지적했다. 각각 실패를 재현하고 이전 결과 DOM 보존,
  초 검증, 월별 완전성 검사와 기존 달력 보존 회귀를 추가했다. 정수 ID 범위, 대기 후
  배치 마감 재확인, 전체 시간표 JSON 없는 후보 조회, OpenAPI 재생성, 적재 범위 지표도 보완했다.
- 후보 `9b17bb6`은 WSL backend 209개/2개 건너뜀, Docker PostgreSQL 211개,
  관리 UI 55개·타입·빌드, 신규 UI E2E 15개와 CI를 통과했다. James 재리뷰는 승인했지만
  Popper가 고정 KASI 버전의 총건수 보정 우회를 찾아 배포를 보류했다. 해당 후보를
  최종 배포 승인본으로 취급하지 않는다. `python-kasi-api` PR #7로 provider 원본 보존을
  고치고, 실제 provider 변환 경로를 거치는 달력 보존 테스트를 추가했다.
- KASI PR #7은 독립 James/Popper 승인과 Python 3.10~3.14 CI 후 `4259e574`로 머지했다.
  forest는 제거된 `AsyncKasiClient` 대신 async 전용 `KasiClient`를 소비한다.
- 배포 스크립트는 검증된 이미지 ID를 Compose에 강제 전달하고 실제 backend 이미지도
  대조한다. 진단 후 48시간 보호 대기를 수집 성공과 구분해 provider 상태에 표시한다.
- 일반철도 provider는 `python-datagokr-api` PR #20에서 네 오퍼레이션을 구현하고
  빈 item·무자료 모순·페이지 누락·요금·날짜 반례를 보완했다. WSL 156개/14개 subtest,
  ruff/mypy, Python 3.10~3.12 CI와 James/Popper 최종 승인을 거쳐 `9ed221e3`로 머지했다.
  현재 키의 단일 진단은 HTTP 403이다. 승인·실제 운행 조회 성공 또는 forest 일반철도
  통합 완료를 의미하지 않으며 추가 인증 호출은 하지 않았다.
- backend `66038ad`는 WSL 216개/2개 PostgreSQL 선택 테스트 건너뜀, Docker PostgreSQL
  218개를 통과했다. 첫 WSL 실행은 `/tmp` tmpfs 공간 부족으로 백업 7개가 실패했고,
  여유 공간이 있는 `/home/digitie`의 독립 `--basetemp`로 전체 재실행해 통과했다.
  운영 디스크 보호 코드를 완화하거나 실패를 제외한 것이 아니다.
- 관리 UI `b22affb`는 WSL/Docker 56개·타입·빌드, 로컬 시간표 E2E 16개와 CI를 통과했다.
  KRIC 보호 종료를 실행 예약으로 오해하지 않도록 문구와 중지 스케줄 회귀를 추가했다.
  James/Popper 모두 최종 코드를 승인했다. 이 시점의 운영 배포·live E2E는 아직 진행 중이다.
- 테스트 컨테이너를 보존해 218개 통과·exit 0과 OCI index 이미지 ID `9b7c7ad`를 확인하고,
  같은 이미지를 n150에 전달했다. 원격에서도 ID와 KASI merge SHA를 확인했다.
  13.5GB 운영 DB의 첫 백업은 600초 제한에 실패했고 스키마·설정·컨테이너 변경 없이
  종료됐다. 미완성 파일을 별도 확장자로 보존하고 낮은 압축/3,600초 제한으로 재시도했다.
  백업 재시도·검증 후 이름 확정·worker 복구 실패 시 daemon 중지 유지도 Popper가 승인했다.
- 운영 백업 `pre-kric-20260927T055443Z.dump`는 1,011,308,463바이트이며
  `pg_restore --list` 검증과 SHA-256
  `a4fff617ae43a43914c5df97480f2459b161a8ee2e3d76ecd8e3c860722957dd`를 확인했다.
  `0014_kric_timetables` 적용 후 backend와 code-server 모두 검증 이미지 `9b7c7ad`로
  교체했다. 기존 parking frontend `2657e2d9a95d`와 Dagster webserver는 유지했다.
- 배편 실행 `3edec6be-ed0d-4ca6-a2e3-d9e28c816895`의 정상 종료와 활성 실행 0개를
  확인한 뒤 worker를 교체했다. 새 KRIC job을 포함한 8개 job 등록을 확인했다.
  실제 Dagster job 실행 `23dba9c7-cdb8-46dd-803e-ed9b3d73f562`는 외부 요청 없이
  48시간 보호로 건너뛰었다. 보호 종료는 9월 29일 15:04:58 KST이며 실행 예약은 아니다.
  코드·시간표·달력 테이블은 아직 비어 있다. 철도 조회는 이를 미연결/달력 미수집으로
  명시하며 실제 다음 열차가 적재됐다고 주장하지 않는다.
- 관리 UI 이미지 구성 중 n150 I/O wait 48~60%와 Dagster health 시간 초과,
  고속도로 실행 `1da9db28-033d-489a-a517-cc149d25a523`의 gRPC 시작 시간 초과가
  발생했다. daemon/code-server health는 설정 완화나 다른 프로젝트 중지 없이 회복했다.
  다음 고속도로 실행 `4ea1ff7a-90b4-4202-bb5c-eca0411f379c`와 공항 실행
  `b3bc4655-0ae0-4b15-b63a-6f9a5871ca94`는 정상 완료했으며 8개 스케줄이 활성 상태다.
- 관리 UI `b22affb` 배포 후 실제 HTTPS E2E 347개가 1.3분에 전부 통과했다.
  인증·공개 경계·실제 저장 조회와 mock 오류/빈 상태 회귀를 함께 포함하는 수치이며,
  347개 모두 외부 provider를 호출한 시험이라는 의미는 아니다. 실제 화면에서는
  유가 마커 95개, 소청도 18편, 김포 주차 5행, 제공기관 16영역을 확인했다.
  배편 화면의 실시간 fallback 호출은 0회다. KRIC 보호 대기와 불광역 미연결 안내를
  1440/375px에서 따로 검증했다.
- 배포 후 HTTPS 관리 proxy의 DB 조회 5회 표본은 provider 상태 38~56ms,
  주유소 180곳 133~214ms, 소청도 저장 시간표 16~18ms, 전체 항구 112~133ms였다.
  철도 저장 시간표 조회 3회는 20~33ms였다. 부하 시험이나 p95로 일반화하지 않는다.
  배편 저장은 9월 27일~10월 6일 7,490개 중 1,625개(빈 정상 응답 포함)이며
  전국 초기 수집은 여전히 진행 중이다.
- 별도 실제 UI 검사에서 첫 역 용유 선택 시 `Invalid LngLat latitude value`가 발생했다.
  초기 347개 통과만으로 머지하지 않았다. 운영 역 1,108개 중 17개가 범위 밖 좌표였고,
  KRIC 공개 파일 파서·공통 장소 API·UI에서 각각 유효한 좌표 쌍만 쓰도록 수정했다.
  원문과 장소 검색은 보존하고 좌표 축 교환은 추정하지 않는다. 기존 API 테스트의
  뒤바뀐 항구 fixture도 정상 위경도로 고치고 별도 오류 회귀로 분리했다.
  UI 회귀는 타일 요청을 차단하되 실제 지도 canvas 초기화 후 잘못된 좌표를 선택한다.
- KRIC 좌표 보정 PR #8은 공개 파일 live 1,108행·WSL 100개/선택 live 2개 건너뜀,
  타입 검사·Python 3.11~3.13 CI·James/Popper 승인 후 `edf6ba49`로 머지했다.
  forest 최종 코드 `37c7ca5`는 WSL 229개/2개 건너뜀, 동일 이미지 Docker PostgreSQL
  231개·Alembic check, 관리 UI 65개와 빌드·타입, 철도 E2E 18개를 통과했다.
  별도 API/좌표 계약 55개도 통과했다. 지도 확대 컨트롤의 load 이후 생성까지 기다려
  오류 회귀가 지도 초기화 전에 통과하지 않게 보완했고 두 리뷰어의 P2도 해소했다.
- n150의 최종 backend 이미지 `148a471`은 보존한 테스트 컨테이너의 exit 0·image ID와
  원격 ID·설치 provider SHA를 대조했다. 좌표 보정은 새 마이그레이션/데이터 수정 없이
  응답 경계에만 적용하며 기존 KRIC 보호 종료 시각을 유지한다. 배포 실패 시 환경·이전
  backend 이미지와 release를 복구하고 bounded health 확인 뒤 원래 실패를 반환하도록
  Popper의 운영 P1을 수정했다. 임시 원격 키 전달 사본은 삭제했고 로컬·운영 키는 유지했다.
- 16시 정기 오피넷 수집의 `CollectionRun 18934`는 `Page.goto`/DOMContentLoaded
  30초 시간 초과로 실패했다. Dagster run `9bf8a4dc-cdf2-47c8-9a1f-2e5c3f05a76c`의
  `SUCCESS`를 provider 수집 성공으로 해석하지 않는다. 마지막 성공은 9월 27일
  00:36 KST다. 제한을 우회한 재수집은 하지 않았다. 같은 공개 시작 페이지의 단일 HTTP
  확인은 WSL 200/0.09초, n150 200/6.72초였으며 이 결과만으로 원인을 확정하지 않는다.
  이미지 빌드 종료 후 동일 운영 backend 컨테이너에서 Playwright의 공개 시작 페이지
  DOMContentLoaded는 HTTP 200/2.37초로 통과했다. 검색·유가 수집은 하지 않았으므로
  실패한 수집이 복구 완료됐다는 뜻은 아니며 다음 정기 배치 결과를 확인해야 한다.
- 최종 런타임 `37c7ca5`의 backend·code-server·관리 UI 배포 후 HTTPS E2E 349개가
  243.3초에 전부 통과했다(실패·flaky·건너뜀 0개). 인증·공개 경계·실제 저장 API와
  mock 상태 회귀를 함께 포함한다. 349회의 외부 provider 실호출을 뜻하지 않는다.
  실제 용유 선택을 세 번 반복해 조회 40/51/33ms와 페이지 오류 없음을 확인하고,
  1440/375px 화면을 확인했다. 저장 장소 1,108개는 검색 가능하며 지도에는 유효한
  좌표 1,090개만 제공한다. 잘못된 원문 좌표 17개와 기존 좌표 미등록 1개도 삭제하지 않는다.
  새 worker의 KRIC 실행 `e8e3ad99-dd73-42e3-a011-f08cdb24d5fb`는 보호 대기로
  종료했고 코드·달력·시간표 0건과 보호 종료 시각은 그대로다. 고속도로
  `cdf84a93-3ec4-4b3a-9787-b208e5a6cb47`와 공항
  `21d9d58a-b4eb-4eb8-b56e-5122a25ba09a`는 정상 종료했다.
  마지막 변경은 문서와 이미 18개/349개로 검증한 지도 load 대기 테스트뿐이며
  런타임 소스는 배포 후보와 동일하다. 최종 CI·머지 증적은 PR #42에 연결한다.

## 2026-09-27 여행 검색 개편·n150 검증

- 지도 종류/출처/유종 필터, VWorld React 가격 마커, 상세 정보와 배편 5항구 비교를 추가했다.
- 반복 429 원인은 미수집 시간표의 provider 호출 간격이었다. 새 검색은 DB 전용으로 분리했다.
- 고속/시외버스·공항·고속도로·수집 상태 메뉴를 추가했다. 기존 parking-radar는 변경하지 않았다.
- WSL 관리 UI 50개 테스트·린트·타입·빌드와 신규 API 계약 3개 통과. 나머지 게이트는 진행 중이다.
- 다음 열차/버스 좌표는 미연결 상태로 표시하며 완료로 주장하지 않는다.
- James/Popper 중간 적대 리뷰에서 선택 해제 로딩·딥링크 복원·자정 경계·익일 도착·
  서버 제한 뒤 필터·키보드 포커스·소스와 공동 job 상태 혼합을 확인해 보완했다.
- 운영 읽기 측정: 실행 이력 18,394행, 유가 464,471행. 핵심 최신 조회의
  EXPLAIN ANALYZE 실행시간은 각각 7.048ms, 지도 180주유소 유가 40.229ms였다.
  P2 인덱스/상태 캐시는 지금 스키마 변경 대신 관측 대상으로 남기고 가격 ORM 원문 조회를 줄였다.
- 최종 계약 리뷰에서 출처 필드가 다른 응답 모델에 들어간 문제, 공항 코드/영문명 검색 결과를
  클라이언트가 제거한 문제, 버스 자정 날짜 불일치를 재현하고 수정했다. 후보 `3a6a1c3`의
  James/Popper는 P0/P1 없이 승인했다. PostgreSQL CI 180개, Docker backend 전체
  178개/1개 건너뜀과 최종 계약 추가 3개, 관리 UI 52개, 기존 frontend 85개가 통과했다.
- n150 backend는 `3a6a1c3`으로 배포했다. 의존성·migration 파일 동일성을 확인한 뒤
  기존 `pr40-0d7d292` 런타임 위에 추적된 backend 소스만 갱신했다. 환경 파일은
  `.env.server14.before-pr41-3a6a1c3`로 백업했고 backend만 재생성했다. 기존
  parking-radar frontend와 Dagster code-server/webserver/daemon 컨테이너 ID가 유지됐다.
- 운영 `3a6a1c3` HTTPS E2E 331개가 통과했지만 별도 실제 화면 검증에서 긴 주유소명이
  select의 최소 폭을 키워 가격을 잘라내는 문제를 발견했다. 내부 scrollWidth 회귀 테스트로
  실패를 재현하고 `79f9181`에서 최소 폭/CSS만 보완했다. 1440/375px 로컬 브라우저,
  WSL/Docker 관리 UI 52개·타입·빌드와 두 리뷰어의 델타 승인을 확인했다.
- 실제 유가 마커, 소청도 오늘 운항 18편, 제공기관 16영역/최근 실행 30건을 확인했다.
  배편 화면에서 기존 provider fallback API 호출은 0회였다. HTTPS 관리 proxy 5회씩의
  저장 조회는 provider 상태 42~82ms, 유가 180곳 277~490ms, 소청도 시간표 28~96ms,
  항구 전체 목록 388~781ms였다. 작은 표본이며 p95·부하 시험으로 해석하지 않는다.
- 비차단 P2는 후속으로 남긴다: 버스 자정 직후 최대 30초 날짜 갱신 지연과 날짜를 비우면
  오늘로 복원되는 동작, 대량 이력/동시 요청의 endpoint 지연 측정이다. 날짜 갱신 이후와
  일반 익일 표시는 검증했고, 운영 API 보호 간격을 낮추지 않는다.
- 최종 관리 UI `79f9181` 재배포 후 HTTPS E2E 331개가 다시 모두 통과했다(2.1분).
  실제 유가 마커 95개가 있는 확대 지도에서 가격·유종과 내부 넘침 해소를 확인했고,
  소청도 18편·김포공항 주차 5곳·고속도로 화면을 확인했다. backend는 변경 없는
  `3a6a1c3`을 유지한다. 이후 증적 커밋은 문서·디자인 기록·CSS 주석뿐이며 스타일 규칙과
  실행 코드는 변경하지 않았다. 최종 CI와 머지 여부는 PR #41에서 확인한다.

## 2026-09-26

- 추가 실데이터 검증에서 소청도의 10일 API를 날짜별 두 번씩 읽어 동일한 저장 응답을
  확인했고, 인천의 오늘 운항 50건과 마지막 보관일의 빈 응답을 1440px/390px 화면에서
  조회했다. 가로 넘침 없이 날짜 선택과 실제 응답 표시를 확인했다. 기존 배편 탭은 지도용
  장소 API를 사용해 좌표가 연결된 8개 항구만 표시한다. DB 수집 대상 749개와 화면의
  8개를 혼동하지 않도록, 좌표 없는 항구까지 검색하는 목록 계약을 별도 후속 항목으로 남겼다.
- 관리 UI 실행 후보 `6613515`를 n150에 배포한 뒤 HTTPS live E2E 279개가 모두 통과했다
  (1.4분). 로그인·로그아웃, 늦은 캐시 저장 재현, 공개/관리 API 행렬, 모바일·지도·날짜
  선택 및 쓰기/CSRF 경계를 검증했다. James/Popper는 이 수정에 P0/P1/P2 없음으로
  재리뷰했다. 이 커밋 이후 변경은 검증 기록 문서뿐이며 backend/code-server는 검증된
  `0d7d292`, 관리 UI는 `6613515`를 유지한다.
- 재검증 중 지도 장소 선택은 주유소 응답이 끝나기 전 기본 5초 assertion timeout에
  걸린 실행이 한 번 있었다(274개 통과·1개 실패·4개 미실행). 주유소 bbox API 재측정은
  HTTP 200/0.93초, 동일 코드의 지도 단독 검증 및 전체 279개 재실행은 통과했다.
  테스트 시간 제한이나 검증 조건은 완화하지 않았다. 호스트 I/O 부하가 높을 때의 지도
  대기시간은 기존 성능 후속 항목에서 계속 관찰한다.
- n150 첫 278개 live E2E는 로그아웃 캐시 회귀 1건을 발견했다(277개 통과). 로그아웃
  form 제출 시 캐시를 지워도 이전 문서의 늦은 통계 응답이 다시 저장했다. 로그인 문서가
  열린 뒤에도 캐시를 제거하도록 보완하고, submit 뒤 비동기 캐시 저장을 주입하는
  Playwright 재현 테스트를 추가했다. 문서 리뷰의 P2에 따라 구현 완료와 전국 수집·최종
  CI·live E2E·머지의 대기 상태를 완료 아카이브와 인수인계에 직접 구분했다.
- n150 디스크 정리 후 여유 공간은 최종 배포 중 측정에서 109GiB였다. 중지된 컨테이너와
  미사용 이미지·빌드 캐시를 정리했으며 볼륨은 삭제하지 않았다. 기존 parking-radar
  프론트엔드는 재배포하지 않았다. 실행 코드 후보 `0d7d292`의 backend와 Dagster
  code-server를 배포하고 PostgreSQL migration `0013` 및 배편 수집 스케줄 활성화를 확인했다.
  James/Popper 독립 최종 리뷰는 각각 P0/P1/P2 없음이었다.
- 최신 소스를 mount하고 현재 provider 의존성을 설치한 WSL Docker의 backend 전체 검증은
  175개 통과·1개 건너뜀, 관리 UI는 21개 통과했다. 이전 backend 이미지에는 `datagokr`가
  없었으므로 기존 이미지의 테스트 결과를 최신 코드 검증으로 재사용하지 않았다.
  프론트엔드 컨테이너 검증은 별도 Linux 의존성 볼륨에서 설치해 musl/glibc 차이를 제거했다.
- 운영 초기 배편 run `16d839e6-e0e4-4d61-ad35-7d2a5c739614`에서 소청도의 10일 스냅샷과
  운항 149건을 확인했다. 공개 HTTPS API로 각 날짜를 두 번씩 읽어 응답과 수집시각의
  동일성을 검증했다. 첫 연결 이후 두 번 읽는 시간은 25~70ms였고, 기간 밖 날짜는
  `422`였다. 749개 항구 전체가 채워졌다고 해석해서는 안 되며 초기 수집은 제한된
  호출 예산으로 다음 실행에서도 이어진다. UI·전체 live E2E 및 머지 증거는 PR #40에 기록한다.
- 여객선 시간표 정책을 실시간 전용에서 PostgreSQL 저장 우선으로 변경했다. 새
  `ferry_timetable_snapshots`는 항구·운항일·source별 공개 API 응답을 저장하며, 오늘 포함
  10일만 유지한다. `ferry_timetable_collection_job`은 최초 누락 범위를 채운 뒤 당일과 새
  미래 운항일만 갱신한다. 항구 API는 DB 스냅샷을 key 없이도 반환하고, 누락된 한 건만
  provider에서 읽어 저장한다. 수집·API 재시작 회귀와 기간 정리, Dagster schedule 계약을
  SQLite 단위 테스트로 고정했다.
- 적대적 리뷰에서 확인한 최장 응답시간 경계를 반영해, 시간표 job 기본 호출 예산을 280건으로
  낮추고 provider 보호 간격과 API timeout을 포함한 3시간 30분 상한 검증을 설정에 추가했다.
  자정을 넘겨 열린 배편 탭도 과거 운항일을 요청하지 않도록 요청 직전에 KST 오늘로 보정한다.

## 2026-09-25

- TAGO 고속·시외버스 수집 및 실시간 시간표 API를 추가했다. 터미널 기준정보만 3일 주기로
  저장하고, 시간표는 저장하지 않는다. 각 등급 필터를 독립 cache key로 구분하며 TAGO의
  일일 호출 제한 응답(`22`)은 전체 실시간 시간표 요청을 설정된 backoff 동안 `429`로 보호한다.
- James/Popper 적대 리뷰의 P1을 반영했다. 공개·관리 gateway에는 정확한 버스 GET 경로만
  allowlist로 열고, 버스·여객선 시간표 cache는 만료 제거와 LRU 500건 상한을 둔다. backend에도
  `DATA_GO_KR_SERVICE_KEY`를 전달해 공개 실시간 조회가 provider를 호출할 수 있게 했으며, Dagster code-server에
  `BUS_REFERENCE_COLLECTION_ENABLED`를 전달해 운영의 3일 수집을 실제 활성화할 수 있게 했고,
  OpenAPI 정본·gateway 계약·runtime Alembic head·로그아웃 cache 제거를 회귀 테스트로 고정했다.
  버스 기준정보 수집은 매일 due를 평가하고 마지막 성공 뒤 실제 72시간을 보장하며, 실패 run에는
  인증정보를 포함하지 않는 오류 유형만 보존한다.

## 2026-09-23

- n150의 `opinet_browser` 실패를 원본 실행 이력·저장 상태로 확인했다. 2026-09-22
  `forest_dagster_fuel` 실행이 `Timeout 30000ms exceeded while waiting for event
  "response"`로 13분 뒤 실패했고, 마지막 정상 유가 적재는 2026-09-21 23:35:45 UTC였다.
  forest가 구 provider pin과 30초 기본값을 명시 전달해 이미 병합된
  `python-opinet-api#19`의 60초 대기를 덮어쓰던 것이 원인이다. provider를
  `d7bf57e`로 올리고 forest 기본/예제 설정도 60초로 맞췄다. 이는 단일 응답의
  대기 상한만 바꾸며 자동 재시도, 8시간 실행 간격, 24시간 최대 3회 제한은 바꾸지 않는다.
  James 적대 리뷰가 base/shared Compose의 기존 `${OPINET_BROWSER_TIMEOUT_MS:-30000}`
  fallback도 환경변수로 주입돼 코드 기본을 다시 덮는 P1을 확인했다. 두 Compose fallback과
  n150 예제를 60초로 정렬하고 static contract test로 고정했다.
  지도 API key 없는 fallback에서 저장 장소 목록이 실제로 채워지지 않는 기존 P2는
  timeout 수정에 섞지 않고 T-042 후속으로 기록했다.
- Popper 적대 리뷰는 기존 `deploy-server14-remote.sh`의 무서비스 지정 `up -d --build`가
  parking-radar frontend까지 재생성할 수 있는 P1을 확인했다. forest 수집 수정 배포는
  `deploy-forest-runtime-server14.sh`에서 stage-only 후 backend·Dagster code-server/
  webserver/daemon 네 서비스만 `--no-deps`로 재생성하고 health release SHA를 확인하도록
  분리했다. forest-admin UI는 기존 전용 배포 경로를 계속 사용한다. Popper 재리뷰가
  `0011` Alembic migration이 포함된 후보에서 one-shot migration/head 확인이 빠진 P1을
  추가로 확인해, 같은 candidate image로 `migrate`를 실행하고 `alembic current`가 head인지
  확인한 뒤에만 runtime을 재생성하도록 fail-close를 추가했다.

- 공항 지도 장소에는 공항 코드·도시뿐 아니라 저장된 최신 주차장 수, 가용면, 전체면과 관측시각을
  포함했다. 최신 snapshot만 집계하므로 과거 시계열을 중복 합산하지 않으며 지도 읽기 중 외부 API를
  호출하지 않는다.

- n150에서 KRIC 철도 기준정보 수집을 즉시 실행해 1,108건(좌표 1,107건)을 적재했다.
  항구 기준정보는 TAGO의 정상 응답이 `totalCount` 없이 전량을 반환하는 실제 계약을 만나
  중단됐고, `python-kric-api`의 non-paginated 기준정보 처리 보완(`73ae99f`)을 pin 했다.
- 공항 주차 수집으로 저장된 공항만 지도 `place`로 노출하도록 했다. 좌표는
  `python-krairport-api`의 번들 WGS84 기준정보를 사용하며 지도 요청 중 외부 API를 호출하지
  않는다. 공항 marker는 주유소·철도역·항구·휴게소와 구분되는 SVG 아이콘을 사용한다.

- 운영 PostgreSQL을 직접 읽어 저장량을 확인했다. 주유소는 11,829건 중 좌표 보유
  11,823건, 유가 스냅샷은 258,247건이었으며 마지막 성공은 2026-09-21 23:35:45 UTC다.
  `opinet_browser`의 다음 실행은 Playwright response 30초 timeout으로 실패했다. 철도역과
  항구는 각각 0건이고, 기존 기준정보 수집 flag가 기본 비활성이라 실행 이력이 없었다.
  휴게소는 저장 table·수집 job이 없었다.
- `codex/map-marker-density`에서 `python-krex-api`의 async 전국 휴게소 기준정보를
  `rest_area_references`에 72시간 guard와 함께 저장하는 Dagster job을 추가했다. 지도
  place API는 `rest_area`를 포함하고, 지도 기본 예산을 종류별 400/750/1,000곳으로 늘린
  뒤 60초 viewport cache와 중복 viewport 요청 차단을 적용했다. 주유소 marker에는 유종과
  가격을, 주유소·철도역·항구·휴게소에는 서로 다른 SVG 아이콘을 표시한다. backend 계약·수집·
  Dagster 테스트 7건은 WSL에서 통과했다.

## 2026-09-22

- `codex/forest-experience`에서 관리 UI의 고속도로·유가를 하나의 저장 통계 화면으로
  통합했다. 유종·노선·source 코드는 사람이 읽는 한국어 용어로 표시하고, 비교값은 Apache
  ECharts 그래프로 바꿨다. 열차·도시철도와 배편은 별도 화면으로 분리했으며 배편 시간표는
  목록·검색·탭 진입 때 provider를 호출하지 않고, 항구의 명시적 `오늘 운항 보기` 요청에서만
  실시간 조회한다. 이 호출 금지는 관리 UI Playwright 계약으로 고정했다.
- 관리 지도는 직접 MapLibre 인스턴스·레이어를 구성하는 방식에서
  `digitie/maplibre-vworld-react@cfdc64f`의 `VWorldMapView`, `ClusterLayer`, `Marker`,
  `Popup` 선언형 컴포넌트를 소비하는 방식으로 바꿨다. upstream submodule revision과
  Docker에서 재현 가능한 local tarball을 함께 고정했다. VWorld 키는 공개 browser key로서
  Docker build argument로만 주입한다. Next.js 16.3.5/React 19.3.0 migration은 `proxy.ts` 전환까지 포함하며, WSL
  lint·unit test·production build와 clean Docker build를 통과했다.
- 독립 적대 리뷰 James/Popper가 P0는 없고 P1 다섯 건을 지적했다. 지연 통계 화면의 E2E
  문구를 실제 loading 상태와 맞췄고, 철도 검색은 API가 보장하는 최대 5,000건 전체로
  넓혔다. 항구 시간표는 최신 request id만 상태를 반영해 빠른 항구 전환의 늦은 응답이
  상세를 덮지 못하게 했으며, 429에는 `Retry-After` 안내를 표시한다. ECharts 수치를
  스크린리더용 목록으로도 제공하고, 배편 E2E는 명시 클릭·늦은 응답·429까지 검증한다.
- 지도 marker/cluster의 P1은 provider 구현 책임으로 분리했다. `maplibre-vworld-react`
  PR #27은 클릭 marker에 focus·Enter·Space 동작을, 기본 cluster에 접근 가능한 이름을
  추가한다. forest vendor tarball과 submodule은 해당 `cfdc64f` revision에서 다시
  생성하고 lockfile integrity를 새 artifact 값으로 갱신했다.
- Popper 재리뷰가 지적한 지도 기본 `limit=1000` 공평 분배를 제거했다. 지도는 종류별로
  API가 보장하는 최대 5,000건을 명시 요청하므로 주유소·역·항구 어느 한 종류가 다른
  종류의 표시 수를 줄이지 않는다. 실제 live E2E는 세 종류 저장 장소 요청, MapLibre
  canvas, `api.vworld.kr`의 성공 타일 응답과 시간표 자동 호출 금지를 함께 확인한다.
  목록 화면은 최초 60개만 DOM에 그린 뒤 `더 보기`로 확장해 대량 철도·항구 기준정보의
  첫 렌더링 비용을 제한했다. vendor tarball의 원본 revision·SHA-256·재생성 절차는
  `frontend/vendor/README.md`에 남겼다.
- 모바일 UI 회귀는 320·375·414·768px viewport에서 교통·유가, 열차·도시철도, 배편,
  지도 네 핵심 화면의 heading과 가로 스크롤 부재를 live Playwright로 검증한다.
- 최종 James/Popper 적대 리뷰의 P1을 반영했다. 지도 장소 API는 client 전체 목록 대신
  현재 bbox를 받고 `total`·`truncated`를 명시한다. 그 뒤 James가 재현한 전국 초기 뷰의
  최대 15,000개 client 렌더링 가능성도 해소했다. 지도는 zoom 7 미만에서 종류별 100개,
  zoom 8~9에서 200개, zoom 10 이상에서 300개만 요청하므로, 주유소·역·항구를 합쳐도
  브라우저에는 최대 900개만 전달한다. 잘린 경우에는 현재 예산과 확대 방법을 표시한다.
  VWorld 타일 오류는 선택한 장소 상세가 열려도 항상 안내한다. 지도 E2E는 초기 종류별
  `limit=100`, bbox 파라미터, 장소 목록 선택, 성공 타일과 시간표 자동 호출 금지를 확인한다.
  항구 실시간 시간표의 서로 다른 cache miss는 기본 30초 전역 보호 간격을 적용하고,
  관리 proxy가 upstream `Retry-After`를 보존한다. API 회귀 39건, 관리 경계 5건,
  frontend 단위 19건·lint·type-check·production build와 clean Docker build를 통과했다.
- Popper의 P2 두 건은 후속 task로 남긴다. 현재 지도는 종류별 bbox 요청만 사용하므로
  `kind` 없는 legacy 목록의 잘림 순서가 지도 결과를 왜곡하지 않으며, 해당 compatibility
  경로를 바꾸는 것은 별도 API 계약 변경으로 다룬다. 좌표는 아직 numeric column이고 운영
  데이터량에서 현재 지도 예산은 최대 900개여서 즉시 PostGIS migration을 넣지 않는다.
  대신 수집량 증가 전 fuel/rail 좌표 bbox 복합 index와 `EXPLAIN (ANALYZE, BUFFERS)`
  측정을 별도 성능 task에서 결정한다.
- 재수정 뒤 James/Popper 재리뷰는 P0/P1 없음으로 끝났다. P2로 남은 zoom 8·10의
  200/300개 예산은 현재 live E2E가 고정 초기 zoom 7의 100개 계약만 검증하므로, map event
  test seam을 추가하는 후속 UX 테스트에서 경계별로 고정한다. VWorld 타일이 실패 뒤 회복할
  때 오류 문구가 다음 map reload 전까지 남을 수 있는 점도 같은 후속으로 남긴다. 두 항목은
  데이터 요청 상한·오류의 가시성·배포 안전성을 훼손하지 않으며, 현재 P1 재현 경로는
  초기 범위 예산과 선택 상태 오류 표시 E2E로 보호된다.
- n150 Docker build는 source archive에는 없는 과거 `middleware.ts`가 remote checkout에
  남아 Next.js 16의 `proxy.ts`와 충돌하는 것을 발견해, image build 단계에서 안전하게
  중단했다. 아직 Compose 재기동 전이라 기존 서비스는 바뀌지 않았다. deployment script는
  archive가 해당 파일을 포함하지 않을 때에만 정확한 legacy path를 제거하도록 보완한다.
  넓은 `rsync --delete`는 운영 checkout의 알려지지 않은 파일을 지울 위험 때문에 쓰지 않는다.
- 이 배포 보완의 James/Popper 최종 리뷰는 P0/P1 없음으로 끝났다. P2는 두 가지다.
  `rsync` 뒤 image build가 다시 실패하면 실행 중 컨테이너는 유지되지만 checkout은 새 archive
  일부가 남는 점, 그리고 승인된 checkout 문자열이 symlink가 아닌지까지 확인하지 않는 점이다.
  현재 retry가 전체 archive를 다시 반영하고 remote checkout은 운영 계정이 소유하는 일반
  디렉터리라 즉시 위험은 없지만, 다음 배포 구조 개선에서 versioned release directory의
  atomic switch와 canonical path 검증을 검토한다. legacy middleware 제거 조건 테스트도 같은
  배포 runbook test task로 남긴다.
- 첫 HTTPS live E2E는 273개 중 267개를 통과했고 두 실패를 재현했다. 수집 상태 검증은
  외부 browser hydration/HTTP 왕복을 무시한 1초 단언이라, 실제로 7일 통계 요청이 시작한
  뒤에도 수집 소스 상태가 5초 안에 보이는 계약으로 바꿨다. VWorld 성공 타일 검증은
  Windows CRLF `.env`에서 전달된 browser key 끝의 carriage return 때문에 custom protocol이
  malformed URL을 fallback으로 바꾼 것이 원인이었다. 값은 노출하지 않고 n150 환경 파일의
  line ending만 정규화했고, 승인된 `forest.digitie.mywire.org` Referer로 실제 WMTS tile
  HTTP 200을 확인했다.
- VWorld web provider는 MapLibre custom protocol에서 fallback tile을 반환해 원래의 map
  `onError`가 호출되지 않을 수 있다. forest 지도는 provider가 발행하는
  `vworld-tile-error` browser event도 수신해 같은 오류 안내를 표시하도록 보완했다. live
  E2E는 canvas·bbox 요청 뒤 fallback 오류 안내가 보이지 않는 것을 확인하며, HTTP 응답은
  provider custom protocol의 외부 fetch가 Playwright response event에 노출되지 않는 환경도
  있어 승인된 Referer의 별도 WMTS HTTP 200 probe로 검증한다.
- 이 보완의 James/Popper 재리뷰은 P0/P1 없음으로 끝났다. P2는 현재 단일 지도 화면에서
  전역 `vworld-tile-error` event의 `detail.mapId`를 필터링하지 않는 점, fallback 뒤 정상
  타일 회복 안내, 이 두 경우의 event-level 자동 검증이다. provider가 현재 하나의 map
  instance만 만들고 listener cleanup은 확인됐으므로 즉시 기능/보안 위험은 없지만, 다중 지도
  도입 전 map identity를 forest props로 노출해 필터링하고 provider recovery event 계약을
  추가한다.

- n150 공개 HTTPS 268건 E2E에서 전체 3일 고속도로 통계가 cold read 때 504가 되는 것을
  재현했다. 기존 covering index는 사용됐지만 3일 원본 약 500만 행을 읽어야 했고, 저자원
  `VACUUM (ANALYZE, PARALLEL 0)` 뒤에도 cold I/O가 약 21초였다. 원본 관측은 보존하면서
  5분 사전 집계 테이블을 추가했다. 통계 API는 완전히 지난 bucket은 사전 집계에서 읽고,
  시작 경계 최대 5분만 원본에서 다시 집계해 기간 경계를 정확히 유지한다. PostgreSQL
  migration은 기존 데이터를 backfill하며, 이후 고속도로 수집은 최근 두 시간을 재구축해
  KREX의 동일 관측시각 정정도 정확히 반영한다. 최근 두 시간보다 오래된 정정은 해당
  5분 bucket만 별도로 재구축한다. SQLite 단위 테스트는 집계가 없을 때
  기존 원본 집계 fallback을 사용한다.
- n150 HTTPS live E2E 266건을 실행해 264건 통과, 두 회귀를 발견했다. 공개 API gateway는
  bind mount allowlist 파일 내용이 바뀌어도 기존 컨테이너를 재생성하지 않아
  `features/places`가 404로 남을 수 있었다. 전용 admin 배포는 세 서비스만
  `--force-recreate`하도록 보완했다. cold 통계 집계의 public 30초 gateway timeout도
  재현되어 같은 기간·노선의 저장 통계 응답을 기본 60초 재사용하도록 추가했다. 운영 DB는
  변경하지 않았고, cache 회귀는 첫 응답 뒤 원본 snapshot을 지워도 TTL 안에서는 같은
  응답을 돌려주는 단위 테스트로 고정했다.
- 독립 적대 리뷰 James/Popper가 공통으로 지적한 cache miss 동시 집계와 전체 cache clear
  P1을 반영했다. 통계 cache는 키별 async single-flight로 같은 집계를 한 번만 실행하고,
  `OrderedDict` LRU 128개 상한에서 가장 오래된 한 항목만 축출한다. 동시 8회 요청이 한 번만
  계산되는지와 129개 키에서 LRU 상한이 지켜지는지 테스트한다. James가 지적한 정적
  OpenAPI 누락도 `scripts/export_openapi.py`로 재생성했고, 새 공개 장소·항구 시간표 경로의
  POST 차단은 live E2E 행렬에 추가했다.
- Popper 재리뷰의 P1은 임의의 서로 다른 `route_no`가 키별 single-flight를 우회해 90일
  유가 집계를 동시에 실행할 수 있다는 점이었다. cache miss 전역 semaphore를 기본 두 개로
  제한하고, 서로 다른 네 키의 병렬 miss에서 handler 동시 실행이 두 개를 넘지 않는 회귀
  테스트를 추가했다.
- James의 P2인 `source + port_id` 항구 식별 경계는 현재 단일 `datagokr_maritime` 기준정보
  source만 수집하는 계약에서는 충돌하지 않는다. 다중 source 항만 ingest를 도입할 때
  `source`를 URL 또는 query 계약에 포함하는 별도 호환성 변경으로 처리한다. 지도 E2E의
  선택 후 상세 상호작용도 저장된 장소 fixture를 보장하는 후속 UI 시나리오에서 확장한다.
- 최종 적대적 리뷰의 P1을 반영했다. 지도는 DOM marker pool 대신 MapLibre GeoJSON
  circle/symbol layer와 source cluster로 렌더링해 고확대에서도 marker DOM을 대량 생성하지
  않는다. 항구 선택은 이전 `AbortController`를 취소하고 요청 일련번호를 확인하므로 늦게
  도착한 이전 항구의 시간표가 현재 상세 화면을 덮어쓰지 않는다. 성공 cache는 전역 provider
  429 backoff보다 먼저 반환하며, public forest gateway에는 저장 장소와 제한된 항구
  시간표 GET endpoint를 추가했다.
- 지도 GPU layer 전환 뒤 키보드·스크린리더 선택 경로가 사라진다는 후속 P1을 보완했다.
  상세 패널에 종류·이름·노선명을 읽는 native `select` 목록을 두어 지도 포인터 없이도
  장소를 선택·중심 이동할 수 있게 했고, leaf point 반지름도 11px로 키웠다. 지도 E2E는
  이 접근 가능한 목록과 시간표 자동 호출 금지를 함께 확인한다.
- Docker backend test fixture는 이제 `DATABASE_URL`을 전혀 상속하지 않는다. PostgreSQL
  통합 검증은 `TEST_DATABASE_URL`과 `PARKING_RADAR_TEST_DATABASE=1`을 모두 줘야만
  허용하고, 기본 Docker runbook은 테스트별 임시 SQLite를 강제한다. 운영 DB truncate 위험을
  제거했다. 항만가이드라인 수집·시간표 TTL/날짜 범위 설정은 base/shared Compose와 Dagster
  execution 환경으로 모두 전달하도록 보완했다.
- KRIC 공개 XLSX rail job은 매일 03:00 KST에 due만 평가하고, `dagster_rail`의 마지막 성공이
  48시간 이내면 provider 호출 없이 skip하도록 보완했다. 월말 31일→1일에 달력식 `*/2` cron이
  24시간 만에 다시 실행되는 문제를 제거했다. 테스트 SQLite가 aware UTC offset을 보존하지 않는
  차이는 수집 service에서 UTC 정규화해 PostgreSQL과 같은 판단을 하도록 처리했다. SQLite는
  운영 DB가 아니라 빠른 단위 테스트 호환성에만 남아 있다.
- 항구 실시간 시간표는 실제 앱 settings를 사용하도록 고치고, 성공 cache·async single-flight뿐
  아니라 provider 429의 전역 음성 cache도 추가했다. 호출 제한은 `Retry-After`를 포함한 429로
  반환하고 설정된 upstream backoff 동안 외부 호출을 하지 않는다. 성공 반복 호출과 429 반복
  호출을 각각 검증하는 회귀 테스트를 추가했다.
- Docker backend regression image가 repository 루트를 가정한 shared DB cutover 계약 테스트를
  실행하지 못하던 경로 문제를 보완했다. 이미지의 `/app/scripts`·`/app/nginx`와 무비밀
  `.env.server14.example` contract copy를 명시적으로 사용하며, 실제 `.env`와 인증키는
  `.dockerignore`에서 계속 제외한다.
- Docker `run --no-deps`가 호스트의 오래된 PostgreSQL DSN을 상속하지 않도록 테스트별 임시
  SQLite 강제 플래그를 추가했고, forest admin Compose·gateway·frontend contract 파일도
  검증 이미지에 무비밀 사본으로 포함했다. WSL/Docker 전체 backend regression은 각각
  `153 passed, 1 skipped`로 확인했다.
- KRIC가 전달한 인증 OpenAPI 사용 조건을 반영했다. 인증키는 비추적 환경 파일만 허용하고,
  공식 역사 코드 XLSX(2026-07-11)를 최소 호출 파라미터의 기준으로 보관한다. rail Dagster
  job은 공개 XLSX만 한 번 읽고 마지막 성공 뒤 실제 48시간을 보장한다. 인증 OpenAPI는 전국
  역·열차 순회 batch에 넣지 않으며, 각 operation의 추가 live 재시도는 제공기관의 1일 1회
  권고에 따라 다음 허용 시점 이후에만 수행한다.
- weather admin의 MapLibre/VWorld 구조를 forest admin에 적용해 `/map` 지도 화면을 추가했다.
  저장된 주유소는 브랜드·최신 유가, KRIC 역은 노선명, 항구는 해양수산부 항만가이드라인 위치
  원본의 출처·점 수와 함께 marker로 제공한다. 항만가이드라인은 중심점 자료가 아니므로 첫
  원시 순서 지점을 표시하고 그 사실을 상세 화면에 명시한다.
- 무인증 해양수산부 `15121268` CSV를 RustFS에 보관하는 `python-kric-api` provider 변경을
  고정했다. 항구 시간표는 `GET /v1/forest/ports/{port_id}/timetable`가 요청 한 건만
  실시간 조회하며 DB와 raw response에 저장하지 않는다.

- post-merge n150 HTTPS UI E2E를 수백 개 행렬로 확장했다. 이 과정에서 관리 UI의
  server-side proxy가 공개 gateway보다 짧은 10초 timeout으로 정상 저장 통계를 `502`로
  변환하는 경로를 재현했고, timeout을 gateway와 같은 30초로 맞췄다. 행렬에서 발견한
  route-filter 통계의 gateway `504`는 `(route_no, observed_at, direction)` covering
  index migration `0008`으로 wide JSON heap 재읽기를 줄이도록 보완했다.
- forest 관리 대시보드가 수집 상태·돌발·7일 통계를 `Promise.all`로 묶어 통계 DB 집계가
  끝날 때까지 전체 화면을 비우던 것을 수정했다. 빠른 저장 상태를 먼저 표시하고 통계 패널만
  독립 갱신하며, 같은 브라우저 세션은 60초 동안 마지막 저장 화면을 즉시 표시한다. 캐시의
  TTL은 세 network 응답이 모두 성공한 경우에만 연장하고, 갱신 실패 시 이전 저장값임을
  화면에 표시한다.
- `0008`을 n150 shared PostgreSQL에 적용하고 backend·분리된 Dagster·frontend를 재기동했다.
  안정화 후 HTTPS live E2E 260개가 2분 18초에 모두 통과했다. 공개/인증 저장 API,
  네 관리 UI 경로, logout origin, public write·비허용 path, 실제 공격 Origin Dagster CSRF
  경계를 같은 실행으로 확인했다.
- 적대적 보안 리뷰 P2를 반영해 Dagster GraphQL CSRF 경계는 Origin이 없는 요청이 아니라
  실제 공격 origin(`https://evil.example`)을 보낸 요청으로 검증한다. concurrent index DDL이
  중단돼 invalid index가 남을 수 있는 복구 절차도 성능 문서에 기록했다.
- n150에서 candidate `92cb128`을 배포해 backend health SHA 일치와 7일 forest
  statistics 응답 `2.50초`를 확인했다. HTTPS live E2E가 발견한 로그아웃의 내부 HTTP
  절대 redirect를 상대 `/login` redirect로 보완하고, Dagster cross-origin POST의
  실제 CSRF 차단 계약(`403`)을 E2E 기대값에 반영했다.
- n150 live E2E에서 7일 forest 통계가 넓은 원본 시계열을 순차 읽어 공개 gateway
  timeout을 넘는 것을 확인했다. 읽기 경로에 맞춘 covering index 세 개와 `count(*)`
  집계를 추가해, JSON 원본 행을 재읽지 않고 저장된 교통·유가 통계를 제공하도록 보완했다.
- `parking-radar`를 변경하지 않는 별도 `kor-travel-forest-admin` Compose project와
  `packages/kor-travel-forest-admin/frontend`를 추가했다. weather admin의 로그인,
  HttpOnly 서명 세션, server-side API proxy, Dagster GraphQL proxy 구조를 forest
  경계로 옮겼다.
- UI가 provider/DB/RustFS 비밀을 받지 않고, 저장된 forest read API 다섯 개만
  허용하도록 했다. 로그인 rate limit, local redirect, API allowlist, upstream URL,
  세션 검증, route-level 인증 회귀 테스트와 Compose 보안 계약 테스트를 추가했다.
- 사용자 지정 공개 listener는 API `12301`, Dagster `12302`, UI `12305`로 정리했다.
  Manager ADR-48의 cAdvisor `12103`·Prometheus `12102`·Grafana `12104` 재배치를
  실제 n150에 적용한 뒤 forest stack을 배포하고 live E2E를 실행한다.

## 2026-09-21

- KREX가 동일한 `updated_at` 관측을 재전달했을 때 기존 고속도로 소통 행을 건너뛰어
  `collected_at`이 과거에 고정되는 문제를 보완했다. 같은 자연키 행은 중복 생성하지 않되,
  이번 수집 run·원본 값·수집 시각을 갱신한다. 공개 API와 live E2E는 실제 원본 확인 시각을
  정확히 노출하며, 관측 시각 자체의 신선도 검증은 계속 유지한다.

- OPINET live E2E freshness 상한을 13시간에서 17시간으로 조정했다. 기본 8시간 throttle 뒤
  배포 중 취소된 실행이 다음 8시간 예약을 정당하게 보존하는 경우를 반영한 것이며, 16시간
  최대 정상 공백에만 관측 여유를 더한다. provider 호출 quota는 그대로다.
- 적대적 리뷰 James/Popper의 cutover P0를 보완했다. reviewed artifact를 먼저 n150에
  `DEPLOY_STAGE_ONLY=true`로 staging하고 SHA manifest와 함께 보존한 뒤, cutover는 n150의
  staged `deploy-server14-remote.sh`를 직접 호출한다. 따라서 n150에 `.git`이 없어도
  legacy writer quiesce 뒤 target deploy가 가능하다. `rsync --delete`는
  `.env.server14.legacy`를 명시 보존하고, rollback 재기동 실패를 더 이상 `|| true`로 숨기지
  않는다.
- 적대적 리뷰의 gateway P1/P2를 반영했다. Dagster gateway는 `127.0.0.1:14003`에만
  bind하고 dead `DAGSTER_GATEWAY_PORT` 운영 설정을 없앴다. 외부 공개는 Manager TLS proxy가
  loopback upstream을 쓸 때만 허용한다.
- Popper가 확인한 공항 수집 PostgreSQL advisory lock 누수 가능성을 고쳤다. 수집 세션의
  `commit()`과 분리된 전용 connection이 lock을 소유하고 같은 connection에서 unlock하도록
  바꿔 pool 재사용으로 unlock 대상이 달라지는 경로를 제거했다. 전용 connection 회귀 테스트도
  추가했다.
- James 재리뷰의 추가 P1을 반영했다. cutover는 `.env.server14`을 writer quiescence 전에
  명시 load해 runbook 명령 그대로 shared DB DSN 검증을 수행한다. 또한 기존 backend container를
  target 기동 직전에 별도 이름으로 보존하고, 실패 시 후보 compose/image를 재사용하지 않고
  그 원본 container를 재시작한 뒤 `127.0.0.1:14001/health`를 확인한다.
- 최종 재리뷰에서 Compose가 같은 project/service label을 가진 이름 변경 container를 recreate할 수
  있다는 P0를 확인했다. rollback은 이제 이름 변경 container를 쓰지 않고 기존 backend를
  immutable image로 `docker commit`하고, private env·backup mount를 보존한 standalone
  `docker run` container로만 복원한다. 후보 Compose가 rollback artifact를 관리·제거할 수 없으며,
  실패 시 health 확인은 그대로 fail-closed다.
- 같은 rollback 원칙을 frontend에도 적용했다. candidate backend만 실패했을 때 후보 frontend가
  남아 API와 정적 web release가 어긋나는 일을 막기 위해, 이전 frontend도 독립 image·env artifact로
  보존하고 API(`14001`)와 web(`14002`) health가 모두 복구돼야 rollback을 성공으로 기록한다.
- rollback artifact는 legacy runtime의 network mode도 검사한다. 새 운영의 host-network는 그대로
  유지하되, 과거 bridge runtime이면 기존 network와 host publish를 복원해 PostgreSQL/backend DNS와
  외부 `14001`/`14002` 계약이 바뀌지 않도록 했다. 허용하지 않은 network mode는 writer 정지 전에
  fail-close한다.
- legacy bridge rollback에서는 stopped candidate backend endpoint가 `backend` DNS를 계속 차지하지
  않도록 제거하고, standalone backend에 같은 alias를 부여한다. frontend root만으로는 proxy 경로를
  증명하지 못하므로 rollback 완료 검증은 `14002/api/backend/health`까지 성공해야 한다.
- Compose의 명시적 `--env-file`이 셸에서 export한 `RELEASE_SHA`를 덮어 배포 health가
  `unknown`으로 표시되는 문제를 수정했다. 배포마다 기존 운영 env를 값 변경 없이 복사한
  임시 runtime env에 후보 SHA만 주입하고, 배포 종료 시 즉시 삭제한다.
- live E2E는 분리된 Dagster의 trigger 명명(`dagster_airport`,
  `forest_dagster_*`)을 정본으로 삼고, Playwright 수집이 취소된 뒤 quota 보호를
  위해 남긴 다음 실행 예약은 마지막 저장 성공의 최신성이 보장되는 한 실패로 보지 않도록
  계약을 조정했다.
- 고속도로 목록 API는 최신순 정렬을 약속하지 않으므로 live E2E는 첫 행이 아니라 응답 내
  하나 이상의 관측·저장 시각이 최신인지를 검증한다.
- KREX 실응답은 수집 시점보다 관측 시각이 지연될 수 있어, live E2E는 저장 시각 15분 이내와
  관측 시각 2시간 이내를 분리해 확인한다. 이 상한을 넘는 upstream 지연은 수집 실패와
  구분해 운영 알림 대상이다.
- 배포 중단 전 `STARTED`로 남은 Dagster run 하나가 동시 실행 한도를 점유해 이후 schedule
  run이 `QUEUED`로 쌓인 것을 확인했다. 해당 stale run만 Dagster 즉시 취소 정책으로
  `CANCELED` 처리했고, daemon이 대기 run을 다시 launch하는 것을 확인했다.
- 공용 DB 연결은 임시 bridge relay를 쓰지 않고 Manager의 Weather 정본과 같은
  host-network 구조로 바로잡았다. runtime은 `127.0.0.1:11000` PostgreSQL과
  `127.0.0.1:12101` RustFS를 직접 사용하며, FastAPI/Web은 각각 `14001`/`14002`를
  직접 수신한다. 인증 없는 Dagster code-server(`14005`)와 webserver(`14004`)는
  loopback으로만 열고 gateway(`14003`)만 Basic Auth 경계로 남겼다.
- 동일한 Playwright backend 이미지를 migrate/code-server/webserver/daemon이 재사용하도록
  Compose를 정리했다. 배포 중 `dagster-webserver` 실행 파일 누락을 발견해 명시 의존성과
  lockfile을 보완했다. 후보 `9a93743`은 n150에서 application/Dagster migration,
  backend, code-server, webserver, daemon, gateway, frontend 모두 healthy로 기동했고,
  `/health`의 release SHA도 일치했다. gateway 무인증 요청은 401로 확인했다.
- n150 실서버 사전점검으로 shared DB는 loopback `127.0.0.1:11000`, legacy PostgreSQL은
  `127.0.0.1:14000`에서만 접근 가능하고 host에는 PostgreSQL CLI가 없음을 확인했다.
  cutover는 runtime의 `host.docker.internal` DSN 계약을 유지하되, host-network의 일회성
  `postgres:16-alpine` client로 dump/restore·검증을 수행하도록 보완했다. legacy DB에는
  명시적인 `LEGACY_HOST_DATABASE_URL`을 요구한다. focused contract 5개와 shell syntax는
  통과했다. Windows Python 환경은 신규 Dagster/KRIC 의존성을 아직 설치하지 않아 전체
  backend collection에는 사용할 수 없으며 Docker 재빌드를 진행 중이다.
- `kor-travel-docker-manager#381`을 머지하고 n150에 신뢰된 offline wheelhouse 릴리스로
  재설치했다. forest application/Dagster 전용 DB·role bootstrap과
  `kor-travel-forest-raw` RustFS bucket 초기화가 성공했다. Compose의 기존 비밀값
  interpolation 경고는 별도 후속 문제로 남기되, 새 forest 비밀번호 두 개에는 `$`가
  없음을 값 비노출 검사로 확인했다.
- 운영 수집을 `dagster dev`에서 분리했다. shared overlay는 migration one-shot,
  code-server, webserver, daemon, gateway를 각각 독립 컨테이너로 두고 FastAPI의
  in-process scheduler는 `SCHEDULER_MODE=dagster`일 때 시작하지 않는다.
- KRIC 역사 기준정보와 여객항구·터미널·선박종류 기준정보를 3일 주기 Dagster job으로
  추가했다. 항구 운항시간표는 저장하지 않으며 항구 상세 요청 시 provider에서 실시간으로
  조회하는 후속 API로 유지한다.
- 병합된 `python-kric-api` RustFS provider commit `cd01fbc`를 고정했다. rail job은 검증한
  XLSX를 공용 RustFS에 저장하고 DB에는 bucket·object key·SHA-256 참조만 남긴다.
  host-network Manager RustFS의 평문 경로는 explicit `RUSTFS_ALLOW_INSECURE_HTTP=true`일 때만
  사용한다.
- 깨끗한 WSL 임시 환경에서 backend 135개 통과/1개 live skip(427.67초), Docker backend 87개
  통과(182.65초), 집중 Dagster·rail/maritime 6개 통과를 확인했다. SQLite Alembic은 기존
  PostgreSQL `JSONB` migration 때문에 최초 migration부터 지원되지 않아 PostgreSQL 전용 계약을
  재확인했다. Compose shared overlay는 `host.docker.internal` gateway와 분리 Dagster 서비스로
  정상 해석됐다.
- 적대적 리뷰 P0/P1을 보완했다. 공용 DB 전환은 legacy writer 정지 뒤 final logical dump를
  복원하고 모든 public table count·최신 주차 관측 watermark를 비교하는 fail-closed one-shot으로
  문서화했다. Dagster metadata migration은 `dagster-migrate` one-shot으로 분리했고 장기 실행
  서비스의 Alembic을 금지했다. code-server만 provider/application/RustFS secret을 받고,
  webserver·daemon은 metadata DB만 받는다.
- Dagster schedule은 기본 실행 상태로, parking/highway/fuel/reference는 각각 한 run으로
  제한했다. 주차 수집은 PostgreSQL session advisory lease와 snapshot savepoint conflict 처리로
  Dagster/HTTP process 간 중복 provider 호출을 막는다. 취소된 rail/maritime run도 실패 상태를
  남긴다. `python-kric-api#4`의 bounded async pagination이 `cd01fbc`로 병합됐으며, 여객선
  기준정보 job은 이 pin과 Manager RustFS/DB bootstrap이 준비된 뒤에만 enable한다. 운항 시간표는
  여전히 저장하지 않는다.
- 최종 새 환경 검증에서 `python-kric-api@cd01fbc`를 실제 설치해 WSL backend `138 passed,
  1 skipped`(431.91초)를 확인했다. 새 backend image를 재생성한 뒤 기존 local Docker 검증 DB에
  `0006_rail_maritime_reference`를 적용하고 Docker backend `139 passed`(451.29초)를 확인했다.
  이 local 검증 DB 외의 컨테이너·운영 DB는 변경하지 않았다.

## 2026-09-20

- 확장 조사 문서도 James/Popper 두 독립 적대적 리뷰를 받았다. KRIC 경로 그룹/순서,
  혼잡도 범위(서울교통공사 평일·분기), 지도좌표 CRS 미확인, 해양자료 ID 대응 미검증,
  부분 수집 실패 시 완전 수집본 유지의 P2 다섯 건을 모두 반영했다. 두 리뷰어 모두
  잔여 지적 없음으로 문서를 승인했다. 이는 라이브러리 구현/live 검증 완료와는 별개다.
- 최종 문서 후보 `1c1be22`의 WSL E2E16/16(17.8초), 두 GitHub CI 전부 green 및
  James/Popper 코드·운영/문서 승인을 확인한 뒤 OPINET#18, KREX#16, 통합#30을 머지했다.
  통합 merge SHA `7d1ad37`은 후보와 파일 내용이 동일하며 n150에 승격 배포했다.
  이 재배포 중 run13623이 취소돼 공개 소통 상태 오류와 19분 안전 예약이 남았다.
  Popper가 DB 실제 오류 `collection cancelled`, run 종료15:12:18Z/새컨테이너 시작
  15:12:20Z를 독립 확인했다. 예약15:30:36Z를 초기화하지 않고 자연 회복을 확인한다.
  승격 직후 WSL E2E15개 통과/1개 실패의 원인은 이 소통 상태 오류다.
- PR머지 후 KRIC 후속에 착수했다. `F:/dev/python-kric-api`가 없어 기존 GitHub 저장소를
  clone했으며 초기README/LICENSE만 확인했다. 공식 파일/API 목록과 핵심 역사/노선/
  시간표/편의정보 명세를 읽고 신청 보고서와 교통정보 확장 조사 초안을 별도 작성했다.
  API 신청/키 발급은 사용자 몫으로 남겼으며 라이브러리 구현 완료로 표기하지 않았다.
- 최종 런타임 `f7987b2d8858e83b2a602ac70cdcd5b5a4902d6b`를 n150에 배포했다.
  WSL PostgreSQL 백엔드 130개(606.24초), Docker 별도 PostgreSQL 130개(542.54초),
  Alembic upgrade/check, 프론트 WSL/Docker 각각 85개와 타입/build가 통과했다.
  빈 Docker 검증 DB에 migration 없이 시작한 첫 실행은 중단하고 명시적 migration 후
  전체 재실행했다. 검증용 로컬 PostgreSQL만 중지했고 데이터는 보존했다.
- 공개 health SHA 일치와 실제 설치된 OPINET `39e7acc`/KREX `adda287`을 확인했다.
  설치된 OPINET의 초기 화면 탐색·브라우저 종료 smoke가 통과했다(지역 조회 0회).
  새 읽기 전용 DB 세션에서 run 13556 성공과 유가 59,035건, 다음 예정
  9월 20일 07:05:20 KST 보존을 확인했다. 전국 수집을 추가 실행하지 않았다.
- 배포 중 서버 I/O 대기는 60~66%였고 프론트 이미지 레이어 내보내기에 733.9초가
  소요됐다. 생성된 새 backend만 먼저 시작해 교체 공백을 줄였으며 DB와 타 프로젝트는
  조작하지 않았다. 배포 직후 WSL live E2E는 15개 통과/1개 실패였다. 첫 주차 표시가
  backend timeout으로 실패한 추적 자료를 보존했고 조건을 완화하지 않았다.
  이후 동일 SHA의 GitHub push/PR CI 두 실행(`35448899603`, `35448900946`)에서
  backend/frontend/live-e2e가 모두 통과했다. 두 독립 리뷰어의 최종 운영 확인 후
  provider PR #16/#18과 통합 PR #30을 머지한다. 이 기록 시점에는 아직 미머지다.

## 2026-09-19

- 최종 Popper 리뷰에서 검색지역별 동일 UID가 전역 저장 시 유효 가격·출처를 잃는 P1을
  재현했다. OPINET `39e7acc`에서 지역 간 전역 UID 병합, 빈 가격 보호, 가격·시각의 동일
  입력 쌍 선택과 출처 합집합을 구현했다. 최초 검색 문맥을 대표 지역으로 유지하며 실제
  소재지로 해석하지 않는다. provider 회귀 9개 중 기존 조건 5개 실패를 확인한 뒤,
  WSL 전체 247개 통과/4개 live skip, 커버리지 93.34%, mypy/compileall 통과.
  실제 provider 정규화→DB 저장 통합 회귀도 기존 설치본의 정순·역순 실패를 재현했고
  수정 provider로 두 경우 모두 통과했다. 새 pin/lock·API 지역 설명을 반영해 전체
  WSL PostgreSQL 및 Docker 검증 중이다. 기존 run 13556의 과거 덮어쓰기 유무나 손실량은
  전체 입력이 없어 확정하지 못하며 복구됐다고 주장하지 않는다. 추가 전국 호출은 없다.
- 승인된 전국 모드 OPINET run 13556은 23:12:02 KST에 `success`로 완료됐다. 새 읽기 전용
  DB 세션에서 기준정보 11,807곳, 가격 이력 59,035건(양수 29,426건), source 오류 해제를
  확인했다. provider 수집 시각은 23:05:20 KST, 다음 예정은 9월 20일 07:05:20 KST다.
  원본 요약의 지역 항목은 7,905개, 주유소 항목은 13,730개다. DB 시도 그룹은 공급자
  원문 기준 16개이며 `전남광주통합특별시`가 포함된다. 이는 화면의 원문 관측이며 행정
  개편의 법적 검증이나 전국 모든 시설의 완전성 보증으로 해석하지 않는다.
- 강화된 `308b278` E2E를 운영 `15d46a9` SHA에 고정해 실행한 결과 16개 모두 통과했다
  (12.4초). 통합 교통정보 proxy 1.0초, 이전 주차 초기 표시 실패 항목 2.8초로 통과했다.
  James도 공개 API/proxy를 독립 조회해 기능·데이터 운영 게이트를 승인했다. 최종 후보
  SHA 정렬 배포와 CI 재검증은 별도로 진행한다. 원본 항목 수와 DB identity 중복 제거
  건수 차이도 운영 리뷰에서 확인한다.
- 복구 Python/Chromium이 종료됐고 DB 성공이 확정된 뒤에도 로컬 WSL/SSH 연결이
  종료되지 않아 명령·부모 PID가 일치하는 해당 로컬 연결만 정리했다. 이 연결의 exit 1은
  운영 수집 실패가 아니다. 수집 재실행이나 DB 상태 변경은 하지 않았다.
- 사용자의 `진행`을 예외 전국 OPINET 1회 재시도 승인으로 확인하고 22:23:21 KST에
  `forest_fuel_manual_recovery` run 13556을 시작했다. fuel advisory lock과 행 잠금 아래
  이전 예정/시작 시각, 실패 상태, 빈 유가 DB, 중복 실행 없음을 확인한 뒤 상태를
  0600·배타적 생성·파일/디렉터리 fsync receipt로 백업했다. 같은 transaction에서
  예정 시각만 앞당겨 기존 service가 새 8시간 예약을 확정하도록 했다. 기존 실패 기록은
  삭제하지 않았으며 중복 재시도·진행 중 배포/재시작을 하지 않는다.
- James 후속 P1인 E2E 관측 시각 검증 누락을 재현했다. 기존 저장 시각만 검사하는
  조건으로 회귀 5개 중 3개 실패를 확인한 뒤, 관측/저장 시각 모두 유효하고 15분 이내,
  미래 60초 이내를 요구하도록 보완했다. WSL 프론트 85개·타입 검사/build와 Docker
  85개 통과. James/Popper 모두 코드 P0/P1 없음으로 승인했으며 운영 게이트는 대기한다.
  최신 한 행 E2E를 전국 모든 VDS의 최신성 보장으로 해석하지 않는다. 통계 proxy 504가
  한 차례 재관측돼 응답 지연 여유 점검을 P2 후속으로 남긴다.
- 22:23~22:25 KST 공개 조회에서 KREX 관측이 22:20 KST로 갱신됐다. 앞선 19:52 정체는
  해당 시점 해소됐으나 지속 최신성을 보장하는 근거로 확대 해석하지 않는다.
- 최종 n150 배포 `15d46a9`(런타임 `50c9cd4`)를 완료했다. 공개 health의 SHA/DB 정상,
  웹 200과 provider pin을 확인했다. 이 SHA를 고정한 WSL 공개 live E2E는 15개 통과/
  1개 실패했다. 실패는 `opinet_browser.last_error=collection_failed`로 소스 준비 확인에서
  발생했으며 후속 교통·유가 조회/통계 검증은 실행되지 않았다. 전국 유가 0건과 기존
  예약을 유지하며 PR #30 및 provider PR #16/#18은 머지하지 않았다.
  20:31 KST 재확인에도 공개 소통 최신 관측은 19:52 KST였다. 실제 E2E 실패 원인과
  별도 공급자 최신성 문제를 구분한다. 검증용 로컬 PostgreSQL 컨테이너만 중지했으며
  데이터는 보존했다. 후속 증적 문서는 런타임 변경 없이 기록한다.
- KREX 최신성 추가 점검: 운영 raw 응답 수신 시각 20:16:48 KST에도 최신 공급자 관측은
  19:52였다. 20:22:54 KST에 로컬에서 새 `KrexClient`로 단 한 번 조회해도 8,370행/19:52로
  동일했다. 현재 HTTP·수집 성공과 관측 최신성은 별개다. 실제 live E2E 전까지 이를
  정상 실시간 갱신으로 간주하지 않으며, 전국 OPINET 미수집과 함께 운영 미완료 사유로
  기록한다. 키를 출력하거나 수집 예약을 초기화하지 않았다.
- 최종 런타임 `50c9cd4`: WSL 백엔드 전체 128개 통과(607.96초), WSL 프론트 80개와
  타입 검사/build 통과, Docker 프론트 80개·백엔드 128개(500.30초) 통과.
  James는 코드 APPROVE, Popper도 코드 P0/P1 없음으로 판정했으나 전국 OPINET 운영
  수집·E2E 미완료를 이유로 최종 verdict는 REQUEST CHANGES로 유지했다. 코드 결함
  해소와 머지 게이트 통과를 구분한다. commit 반환 직전 취소의 결과 불확실성과 내부
  DB 오류 문자열 보관은 비차단 후속 위험으로 기록한다.
- n150 `aa2486b`의 자연 주기 run 13461은 소통 8,370행·돌발 80행을 실제 DB에 저장했다.
  다음 주기에도 수집이 이어져 공개 통계에서 138그룹/관측 16,740건을 확인했다. 서버 I/O
  부하 중 최초 통계 요청은 15초 timeout이었고 재조회는 819ms로 성공했다. 유가 저장은
  0건이며 기존 예정 시각 `2026-09-20 02:26:49 KST`는 초기화하지 않았다.
- `aa2486b` n150 배포를 완료하고 공개 `/health`의 SHA 일치를 확인했다. 서버 I/O
  대기로 이미지 export/unpack과 컨테이너 교체가 지연되어 일시 503이 발생했다. 생성된
  대상 backend만 먼저 기동해 API를 복구했고, 이어 기존 배포 절차가 frontend 기동까지
  완료했다. 다른 프로젝트 컨테이너와 DB lifecycle은 변경하지 않았다.
- `af26362` 런타임의 WSL 백엔드 전체는 125개 통과했다. Popper의 후속 P1인 DB 저장
  격리 부족은 실제 PostgreSQL NOT NULL 오류로 두 실패를 재현한 뒤 소스별 commit으로
  보완했다. source별 raw/state/snapshot은 함께 확정하고 후속 소스 실패/취소가 앞선
  성공을 롤백하거나 오류로 덮지 않는다. 집중 4개 통과, 전체 재검증 중이다.
- James는 `02545fe`의 코드 리뷰를 P0/P1 없음으로 승인했다. 실제 전국 유가 저장과
  enabled live E2E는 여전히 별도 미완료 게이트다. 일반 500 traceback은 Starlette가
  custom handler 뒤 예외를 다시 전파해 ASGI 서버 로그가 남으므로 중복 로그를 추가하지
  않았다. 정상 돌발 0건/중복 생략은 소스 완료 시각 검증으로 확인한다.
- 통합 최종 James/Popper 리뷰의 P1을 후속 보완한다. 회귀 테스트에서 incident 실패 시
  성공한 traffic 폐기, quota 대기 중 skip의 `last_run` 은폐, 가격 없는 station-only 유가
  성공을 각각 재현했다(3개 실패 확인 후 수정하여 3개 통과). 소스별 due·timeout·성공/오류를
  분리하고 실제 backoff 전체를 기다린다. `last_run`은 skipped 실행을 제외한다.
- JSON 프록시 body timeout을 worker가 재현하고 16 MiB 제한 버퍼링으로 504/502를 반환하게
  했다. 비JSON 백업은 스트리밍 계약을 유지한다. 프론트 전체 WSL 80개, 타입 검사/build
  통과. live E2E는 running을 성공으로 인정하지 않고 완료 시각과 최근 유가 저장 시각을
  검사한다. 최종 운영 적재/E2E 및 통합 재리뷰는 아직 완료하지 않았다.
- 일반 예외와 forest DB 오류의 RFC7807 500·비밀/SQL 비노출 회귀를 worker가
  수정 전 실패로 확인하고 보완했다. WSL API 테스트 35개 및 PostgreSQL을 포함한
  forest 테스트 23개가 통과했고, 양방향 소스 timeout 테스트를 더해 전체 검증 중이다.
- James 재리뷰에서 aggregate 실행의 성공이 다른 소스의 진행 중 실행을 가릴 수 있음을
  지적했다. E2E는 모든 소스의 `last_success_at >= last_started_at`을 요구한다. 시작 예약과
  결과 저장은 별도 commit이므로 이 조건은 마지막 시작이 실제 저장 성공으로 끝났는지
  구분한다. 소스 상태를 확인한 뒤 조회·통계 API를 다시 읽도록 순서도 변경했다.
- 기존 Next.js·sharp 의존성에서 `npm audit --omit=dev` critical/high 경고를 발견해
  별도 보안 후속으로 기록했다. 이 교통정보 PR에 임의의 의존성 갱신은 섞지 않았다.
- 후속 실검증: 사용자가 지정한 로컬 `python-krex-api` 환경 파일에서 키를 확인하고
  비밀값을 출력하지 않은 채 n150 환경을 보호 백업 후 활성화했다. 기존 통합 실행은
  KREX 폐기 URL 및 OPINET 자동 탐색 응답 본문 오류로 실패했다. 실패 기록을 유지하며
  형제 provider에서 회귀 테스트와 수정 PR을 진행한다.
- OPINET 수정본 WSL 테스트 `238 passed, 4 skipped`, 커버리지 93.15%, mypy/compileall
  통과. n150 제한 live 조회에서 서울 강남구 주유소·충전소 32곳/가격 85건을 파싱했다.
  이는 전국 수집 또는 PostgreSQL 적재 성공 증적이 아니다. PR은 `python-opinet-api#18`.
- OPINET 후속 `1601ef3`은 동일 경로·쿼리 및 timeout 검증을 추가했다. 별도 초기 탐색만
  실행한 n150 검증에서 `OPINET_NAVIGATION_AND_CLEANUP_OK`를 확인했다. 두 reviewer가
  지적한 예외 signature 문자열 매칭의 P2는 Playwright를 선택 의존성으로 유지하면서
  확인된 Chromium 오류만 처리하기 위한 판단으로 기록한다. 일반 네트워크 오류는 전파한다.
- KREX 수정 `adda287`/PR #16은 실제 8,370행·69개 노선을 파싱하고, `flow_all()`로
  전체 조회 한 번과 `vds_id` 보존을 지원한다. WSL `224 passed, 8 skipped`,
  mypy/ruff/compileall 통과. 기존 `flow()`의 로컬 페이지는 각 호출마다 전체 응답을 읽으므로
  전국 수집에는 사용하지 않도록 문서화하고 통합 코드는 `flow_all()`로 변경했다.
- 독립 적대적 리뷰: Popper(Volta), James(Tesla)가 OPINET `1601ef3`와 KREX `adda287`
  각각 P0/P1 없음으로 승인했다. KREX `reference.common_codes()`의 `FlowDirection` 누락은
  직접 enum import와 `codes.md`로 사용 가능한 P2 후속 항목이다. provider 승인과 통합
  PR의 실제 DB·E2E 승인은 별개이며, PR #30 최종 게이트는 아직 완료하지 않았다.
- 통합 검증: WSL 실제 PostgreSQL 전체 테스트는 중간 수정본 `113 passed`, 최신
  provider pin·예약/취소·VDS 저장·OpenAPI 집중 테스트는 `20 passed`다. 프론트는
  Windows 마운트 위 worker 시작 timeout을 겪어 동일 소스를 WSL `/tmp`에 복사했고
  전체 `67 passed`, TypeScript 검사 통과. Docker 프론트 `67 passed`, 백엔드 전체
  `116 passed`, 최종 OpenAPI·두 scheduler 종료 순서 추가 검증 `2 passed`다.
  PostgreSQL `alembic check`는 변경 없음으로 통과했다.
- 실제 KREX 단일 전체 조회를 별도의 검증용 PostgreSQL DB에 저장해 VDS 8,370행과
  돌발 92행을 확인했다. API 조회 1,000행과 노선·방향별 통계 138개 그룹/관측 8,370건도
  확인했다. 이는 격리 DB 증적이며 n150 운영 적재 검증과 구분한다. GitHub Projects 조회는
  `totalCount=0`으로 이전 이름의 남은 프로젝트가 없었다.
- 고속도로/유가를 별도 task·DB 트랜잭션·advisory lock으로 분리하고, DB 예정 시각 기준
  대기로 5분 tick이 미세한 시각 차이 때문에 10분으로 늘어나는 문제를 보완한다.
  공개 E2E는 모든 소스의 최근 성공·오류 없음·비어 있지 않은 실제 저장 데이터와 통계를
  요구하도록 변경 중이다. 이전 disabled 허용 검증은 최종 승인으로 사용하지 않는다.
- 사용자 요청으로 저장소의 목적을 국내 여행용 통합 교통정보 라이브러리/API로 명시했다.
  provider 데이터를 주기적으로 PostgreSQL에 저장하고, 저장 자료를 외부 OpenAPI와 내부
  통계로 즉시 제공하는 방향을 공통 문서와 현재 구현에 반영했다.
- T-040 구현에서 `python-krex-api`의 고속도로 소통·돌발, 최신 `python-opinet-api`
  Playwright 지역별 collector의 주유소·유가·편의정보를 연결했다. Alembic `0004`/`0005`와
  소스별 수집 상태, 중복 방지, 조회/통계 API, 테스트 fixture를 추가했다.
- 오피넷 collector는 공식 Open API 대체가 아닌 공개 화면 기반 실험 기능이므로 pin된
  provider의 기본 8시간 throttle(허용 범위 8~12시간)을 존중하고, 원본/오류와 화면 변경
  위험을 문서화했다.
- 유가 OpenAPI는 보관 기간의 모든 가격 이력을 메모리에 올리지 않고 DB window query로
  주유소·유종별 최신 1건만 반환하도록 보강했으며, 과거 가격이 최신값으로 덮이지 않는
  회귀 테스트를 추가했다. WSL2 백엔드 전체 `105 passed`, 프론트 단일 worker에서
  기존 52개와 누락 worker 재실행 9개를 합쳐 `61 passed`,
  TypeScript 검사와 production build도 통과했다.
- 적대적 재리뷰에서 발견된 P1을 보완했다. forest DB flush 실패 실행을
  `CollectionRun`에 durable하게 남기고 `collector-status.last_run`으로 안정적인 오류
  코드만 공개했으며, RFC7807 422 응답과 커밋된 OpenAPI 문서를 일치시켰다. forest
  live E2E는 수집 활성화 시 최근 scheduler 적재를, 자격증명이 없는 server14에서는
  명시적인 disabled 상태를 검증하도록 강화했다. 추가 회귀를 포함해 백엔드 `107 passed`,
  프론트 단일 thread `55 passed`와 worker 재실행 `6 passed`, TypeScript/build가
  통과했다(WSL worker 시작 timeout은 단일 파일 재실행으로 확인).

## 2026-09-07

- `T-039`: 사용자가 "전체적으로 UI를 컴팩트하게 — 공항/주차장 선택 + 새로고침을
  모바일에서도 한 줄로, 분석 페이지의 좌측 칼럼 사이즈 효율화" 요청. 코드 조사만으로는
  "분석 페이지 좌측 칼럼"이 정확히 어떤 문제인지 모호했다 — 브라우저 확장이
  연결되지 않아(`mcp__claude-in-chrome__*`) Playwright를 라이브 사이트
  (`https://pr.digitie.mywire.org`)에 직접 붙여 스크린샷을 찍어 확인하는 방식으로
  대체했다: 임계치 탭의 2열 그리드에서 왼쪽 패널(요일별, 데이터 2행)이 오른쪽 패널
  (날짜별, 스크롤 가능한 긴 목록)과 같은 높이로 늘어나 아래쪽에 큰 빈 공간이
  남는 게 실제 문제였다(`align-items: stretch` 기본값) — `align-items: start`로
  해결.
  - 헤더 컨트롤(공항/주차장 select + 새로고침)을 모바일에서도 한 줄로 압축했다.
  - 이 과정에서 실제 운영 버그를 하나 발견했다: `.lot-card-grid lg:hidden`이
    모든 폭(데스크톱 포함)에서 전혀 작동하지 않고 있었다 — `.lot-card-grid`가
    `@import "tailwindcss"` 뒤에 이어붙인 순수 커스텀 클래스라서(unlayered CSS)
    Tailwind `@layer utilities` 안의 `lg:hidden`을 CSS Cascade Layers 스펙에
    따라 무조건 이긴다. 1280px에서도 모바일 카드 목록이 데스크톱 테이블
    아래 그대로 렌더링되고 있었다는 걸 라이브 사이트의 컴퓨티드 스타일로
    확인한 뒤 `.lot-card-grid` 자체에 미디어 쿼리를 추가해 고쳤다.
  - hostile review(James/Popper)가 실제 데이터로 재현한 P1 2건을 반영했다:
    (1) 세부 주차장명이 최대 13자(`T1 장기 P1/P2/P3/P4 주차타워` 등)이고
    구분자가 뒤쪽에 있어, 두 select를 반씩 나눈 최초 구현은 320px에서
    서로 다른 주차장("국내선 제1주차장"/"국내선 제2주차장")이 똑같이
    잘려 보이는 실제 혼동 가능성을 만들었다 — grid 비율을 0.8fr/1.2fr로
    재배분해 고쳤다. (2) 헤더 새로고침 버튼이 `current-status-view.tsx`의
    다른 용도로 만들어진 `.action-stack` 클래스를 재사용하는 바람에
    381-1023px 구간에서 의도치 않은 2열 그리드 규칙을 상속받아 select 폭을
    추가로 빼앗고 있었다 — 래퍼를 없애고 버튼을 그리드 자식으로 직접 둬서
    분리했다.
  - **배운 것**: (1) "레이아웃이 비효율적"이라는 모호한 사용자 피드백은 코드만
    읽어서는 특정하기 어려울 수 있다 — 이번처럼 실제 화면(또는 라이브 사이트에
    직접 붙인 헤드리스 브라우저)을 보는 것이 코드 추측보다 훨씬 빠르고
    정확하다. (2) 모바일 컴팩트화처럼 "실제 데이터로 검증"이 필수인 UI
    변경에서, 테스트/시연에 쓴 표본 데이터(청주공항의 짧은 이름들)가 우연히
    가장 쉬운 경우였을 뿐, 실제 운영 데이터(인천공항의 13자 주차장명)는 훨씬
    가혹한 케이스였다 — hostile review가 아니었으면 놓쳤을 것이다. 좁은 화면에
    여러 텍스트 필드를 압축할 때는 항상 실제 데이터의 최댓값(길이·구분자
    위치)을 확인할 것. (3) 새 UI 요소가 기존의 공유 CSS 클래스(`.action-stack`)를
    재사용할 때는 그 클래스가 이미 다른 컨텍스트에서 갖고 있는 반응형 규칙까지
    같이 상속된다는 걸 놓치기 쉽다 — 공유 클래스에 새 용도를 얹기 전에 그
    클래스의 기존 모든 사용처와 각 사용처의 breakpoint 규칙을 확인할 것.
  - PR [#28](https://github.com/digitie/kor-travel-airport/pull/28) squash-merge
    (`e39f05b`). CI backend/frontend PASS, live-e2e는 두 번의 push 모두 다른
    이유로 FAIL했지만 둘 다 예상된 것이었다(1차: release-SHA 불일치 선례,
    2차: 이 PR이 새로 추가한 회귀 테스트가 아직 배포 전인 구버전 사이트에서
    스스로 고치려는 버그를 정확히 잡아낸 것) — 머지를 막지 않았다. n150 배포 후
    `release_sha=e39f05b52e56d363eccf4a146c6271a4ad800cad` 일치 확인, live E2E
    `15/15 PASS`(새 회귀 테스트 포함).

- `T-037`: `T-033`~`T-036`으로 완성된 전체 결과물(shadcn 기반 도입, 컴포넌트 치환,
  라우트 기반 앱 셸, 과거 자료 조회 date picker)에 read-only Hallmark audit을
  실행했다. 0 critical / 3 major / 6 minor, 최종 판정 "close, fix the minors".
  3 major: 숫자 데이터 테이블에 `tabular-nums` 미적용, 차트 레이어·상태 pill 색상이
  토큰이 아닌 raw hex/rgba로 인라인된 것(gate 48 위반), 로딩 상태에 `aria-live`가
  전혀 없는 것. 6 minor: 퇴역한 `.mobile-disclosure`/`.responsive-desktop` 패턴의
  죽은 CSS, `.control-band`의 단일 컬럼 붕괴 구간이 Tailwind `lg:` 전환점(1024px)과
  980px에서 어긋나는 것, `/backup` 전용 라우트에서도 패널이 기본 접힘 상태라 클릭이
  하나 더 필요한 것, dark-mode 차트/톤 팔레트가 토큰화 안 된 것, stock shadcn
  프리미티브 3곳의 `transition-all`, `globals.css` 전반의 desktop-first 미디어
  쿼리 구조.
- `T-038`: 위 3 major 전부와 6 minor 중 4개(죽은 CSS 삭제, 브레이크포인트 수정,
  aria-live 추가, `/backup` 기본 오픈)를 반영했다. 나머지 2 minor(desktop-first
  미디어 쿼리, shadcn 프리미티브 `transition-all`)는 각각 "기존 아키텍처 전체를
  건드리는 별도 과제" / "업스트림 동기화와 어긋남"이라는 근거로 accepted-not-fixed로
  남겼다.
  - hostile review(James=frontend/UI, Popper=backend/ops/docs, 서브에이전트 2개
    독립 실행) 1라운드에서 자체 도입 버그와 진짜 보안 회귀를 모두 잡았다:
    - **James P1(자체 도입 버그)**: `.control-band` 브레이크포인트 수정에
      `@media (max-width: 64rem)`을 썼는데, 이는 Tailwind `lg:`의
      `min-width: 64rem`과 숫자가 완전히 같다 — `max-width`/`min-width`는 둘 다
      경계값 포함이라 정확히 1024px(아이패드 가로 모드 등 실제로 흔한 폭)에서 두
      미디어 쿼리가 동시에 참이 돼, 고치려던 바로 그 "헤더는 1컬럼인데 nav/table은
      아직 데스크톱" 버그를 폭만 좁혀 재현했다. `max-width: 63.9375rem`(1023px)로
      정정.
    - **James P1(카고컬트 anti-pattern)**: 추가한 `aria-live="polite"`가(그리고
      이 패턴을 그대로 베낀 `history-view.tsx`의 기존 인스턴스도) 이미 최종
      내용이 채워진 채로 마운트되는 엘리먼트에 붙어 있었다 — 스크린 리더가 이런
      live region을 안정적으로 announce한다는 보장이 없다(내용이 바뀌는 상시
      마운트 엘리먼트여야 한다). `current-status-view.tsx`/`fees-view.tsx`/
      `history-view.tsx` 세 곳 모두 상시 마운트 sr-only announcer + 보이는
      알림에는 `aria-hidden`을 붙이는 구조로 재설계했다.
    - **Popper P1(보안 회귀, 실제 반영)**: `/backup` 전용 라우트에서 패널을 기본
      오픈으로 바꾼 것은, 인증 없는 파괴적 백업/복원 관리 UI(ADR-003 전제:
      내부망)에서 "클릭 1번"이라는 유일한 상호작용 게이트를 제거하는 조치였다.
      `T-035`가 `/backup`을 nav 링크로 노출했을 때 동일한 노출 증가 범주에 대해
      같은 PR 안에서 ADR-003 addendum을 추가한 전례가 있는데, 이번 PR은 그 근거
      추가 없이 순수 UX 개선으로만 서술했다. Hallmark가 지적한 것은 "클릭 1번
      더 필요함"이라는 minor 취향 문제였을 뿐이라, 그 정도 이득을 위해 방어
      계층을 하나 없애는 트레이드오프는 맞지 않다고 판단해 **완전히 되돌렸다**
      (`BackupPanel`/`BackupView`/e2e spec/테스트 전부 `main`과 byte-identical
      확인). 이 minor는 다시 accepted-not-fixed로 남는다.
    - James P2 후속: 같은 rgba 계열인데 누락됐던 항공편 departure/arrival
      테두리 색 4곳을 마저 토큰화(`--color-chart-flight-departure-border`/
      `-arrival-border`), aria-live 재설계를 검증하는 회귀 테스트 추가.
    - Popper P2(문서 인용 오류): PR 본문이 "docs/journal.md에 근거 기록됨"이라고
      현재형으로 썼지만 실제로는 이 커밋에 journal.md 변경이 없었다(이 저장소
      관례상 journal 항목은 이 완료 문서 PR에서 별도로 남긴다) — PR 설명을
      "후속 문서 PR에서 기록 예정"으로 정정.
  - 새로 accepted-not-fixed로 남긴 항목(다음 Hallmark 라운드 후보): dark-mode
    차트/톤 팔레트 미토큰화(라이트모드만 이번에 반영), 980–1024px 브레이크포인트
    경계에 대한 전용 회귀 테스트 없음(jsdom이 미디어 쿼리를 평가하지 않아
    Playwright/실브라우저 뷰포트 테스트가 필요한데, 근본 원인(폭 중복) 수정으로
    두 구간이 구조적으로 배타적이 됐다고 보고 이번엔 전용 테스트 없이 넘어갔다).
  - PR [#26](https://github.com/digitie/kor-travel-airport/pull/26) squash-merge
    (`603884f`). CI backend/frontend PASS, live-e2e는 기존 선례(PR
    #18/#20/#22/#24)와 동일한 이유로 FAIL(머지 전 배포된 prod엔 아직 신규 코드가
    없음) — 머지를 막지 않았다. n150 배포 후 `release_sha=603884f9…` 일치 확인,
    live E2E `15/15 PASS`(이번엔 기존 `collector-status` 플레이크도 관측 안 됨).

## 2026-08-23

- GitHub remote가 `origin`(`airport-parking-radar`)과 `parking-radar` 2개로 갈라져 있던
  것을 발견했다. `git diff --name-only`로 두 `main` tip의 파일 내용이 완전히 동일함을
  확인한 뒤(한쪽이 다른 쪽을 squash merge한 결과), `origin`을 `parking-radar.git`로,
  구 remote를 `airport-parking-radar`로 재명명했다. 재발 방지 절차는
  `docs/runbooks/cross-repo-audit-checklist.md`에 남겼다.
- `parking-radar` main(`gh api .../branches/main/protection`)에 branch protection이
  전혀 설정되어 있지 않음을 확인했다(`404 Branch not protected`). 실제 설정값은
  `docs/runbooks/branch-protection.md`에 남겼고, 아직 GitHub 설정 자체는 적용하지 않았다 —
  다음에 레포 admin 권한으로 직접 적용해야 한다.
- `kor-travel-map`(`F:/dev/kor-travel-map`)의 문서 구조를 조사해 이 저장소에 없던
  구조/내용을 선별 이식했다(`T-028`, 상세는 `docs/tasks-done.md` 참고). 멀티패키지 모노레포
  전용 패턴(에이전트별 worktree/sandbox 브랜치, codegraph 게이트, sprint 문서군)은 단일
  서비스 구조에 맞지 않아 가져오지 않았다.
- PR [#2](https://github.com/digitie/parking-radar/pull/2)(문서 전용)를 hostile
  review(James/Popper 서브에이전트, P1 3건·P2 2건 수정) 후 squash merge했다.
- `T-030`: 주차 현황·주차요금 수집을 `python-krairport-api`로 전환했다. 실제 소스를 대조한
  결과 KAC/IIAC 주차현황과 KAC 주차요금은 krairport의 raw-item escape hatch로 그대로
  대체됐고(엔드포인트 완전 일치 확인), IIAC 주차요금도 같은 범용 경로로 커버돼 krairport
  자체 수정은 필요 없었다. Docker 빌드가 `[tool.uv.sources]`를 인식하지 못해(plain pip
  사용) PEP 508 direct git reference로 바꾸고 `Dockerfile`에 `git`을 추가했다. WSL
  1차 `72 passed`, Docker 2차 `69 passed`(`test_cutover_guards.py` 제외, 무관한
  사전 존재 버그 — `T-031`로 등록). KAC 비행편(ODCloud)은 krairport 미지원이라
  `T-029`로 남겨뒀다.

## 2026-08-22

- 최종 runtime은 배포한 Git full SHA와 14번 `/health.release_sha`가 일치하는 상태다. 기능 코드
  candidate `aefaf8c5bc2efc4604135529f85c51b2c8236839`와 docs-only release에서도
  `https://pr-api.digitie.mywire.org`, `https://pr.digitie.mywire.org/api/backend/health`가
  `database=ready`를 반환했고, API/web 포트는 각각 `14000`/`14001`이다.
- 14번 PostgreSQL에서 보호 백업을 만든 뒤 `migration_http`와 live source가 같은 lot·관측시각을
  가진 157행을 제거하고 analytics cache 264행을 무효화했다. 이후 DB 중복과 history API 중복
  timestamp는 모두 `0`이었다.
- 백업 UI는 `EXERCISE_LIVE_BACKUP=true`를 지정한 exact live E2E에서 실제 dump 생성까지 수행해
  `5 passed`했다. 기본 CI는 공유 운영 DB를 변경하지 않도록 backup mutation을 실행하지 않는다.
- d312c98의 preflight strict gate에서 한 샘플이 `319.7s`가 된 원인을 확인한 뒤 5분 threshold는
  유지하고 server14 safety buffer를 120초로 늘려 effective tick을 180초로 조정했다.
- aefaf8c runtime의 exact live E2E는 실제 backup 생성 UI를 포함해 `5 passed (13.0s)`였고,
  fresh strict gate는 50초 간격 7회 모두 `failure_count=0`, `failed_samples=0`,
  `gate_duration_seconds=339.9`, `source_lots=53`, `target_lots_checked=53`으로 통과했다.
- frontend full `48 passed`, backend full `71 passed`, proxy `5 passed`와 production build를
  확인했다.
- 이후 scheduler safety 기본값/배포 guard를 fail-closed로 맞추고, scheduler 실행 중 restore를 `409`
  유지보수 창으로 제한했다. 해당 최종 기능 release의 fresh strict gate도 7회 모두 통과해
  `failed_samples=0`, `gate_duration_seconds=339.6`, `source_lots=53`, `target_lots_checked=53`이었다.

- 사용자 요청으로 SQLite 기반 운영 앱을 PostgreSQL/Docker 기반으로 전환하는 작업을 시작했다.
- `kor-travel-map`의 `docs/tasks.md`, `resume.md`, `tasks-done.md`, `tasks-rule.md` 방식과
  `AGENTS.md`/`CLAUDE.md`/`SKILL.md`/AI agent·skill 구조를 기준으로 삼았다.
- 192.168.1.13은 Docker 소켓이 `root:docker`이고 `digitie`가 해당 그룹에 없어 Docker
  조작을 하지 않기로 했다. 192.168.1.14는 Docker Compose와 Docker 접근이 가능하다.
- `kor-travel-map` 방식의 AI 작업 문서와 docs backlog 구조를 이식했다. `AGENTS.md`,
  `CLAUDE.md`, `SKILL.md`, `.claude`, `.codex`, `.agents` 경로를 포함한다.
- PostgreSQL 16/Alembic clean upgrade와 14번 runtime을 확인했다. remote status는
  Alembic `0003_legacy_source_identity (head)`, API `14000`, web `14001`, configured scheduler
  `300s`, effective scheduler `180s`, safety buffer `120s`다.
- HTTP migration은 7일 prewarm `imported_snapshots=36878`, 1일 delta
  `imported_snapshots=5192`, `source_lots=53`, `failures=0`으로 완료했고, reconciliation 후
  duplicate lot `0`을 확인했다. 2026-08-22 현재 DB query는 `parking_snapshots=38946`,
  distinct lots `44`, reference lots `53`, legacy IDs `53`이다.
- 14번 target collector run은 최종 검증 시 id `36`, observed `2026-08-22T04:13:03Z`,
  success, snapshot_count `44`였다. strict 7회 × 50초(총 300초) HTTP-only cutover
  observation은 각 `failure_count=0`, final `failed_samples=0`이었다. verifier는 stable
  legacy lot identity, reviewed empty-lot allowlist, freshness/source lag/run gap `300s`를
  epsilon 없이 검사한다.
- 로컬 WSL 검증은 backend `59 passed`, frontend `9 files / 43 tests passed`, TypeScript와
  production build 통과였다. GitHub Actions run `32547913806`에서도 backend, frontend,
  live-e2e가 모두 통과했다.
- exact live UI 검증은 `E2E_BASE_URL=https://pr.digitie.mywire.org npm run test:e2e`로
  5 passed였고, 14번 직접 origin에서도 5 passed였다. API `https://pr-api.digitie.mywire.org`
  health와 web same-origin backend health도 정상이다.
- 두 적대적 reviewer James(Frontend)와 Popper(Backend/Ops)의 P0/P1 지적을 반영했다.
  무인증 backup/restore는 사용자의 명시 요구라 유지하되 gateway/private network 보호를
  runbook에 남겼다.
- `digitie/parking-radar`의 Draft PR [#1](https://github.com/digitie/parking-radar/pull/1)은
  runtime candidate `b7944ad`와 일치한다. 새 레포 CI와 두 reviewer의 재검토가 끝나면
  merge한다. 이전 `airport-parking-radar` PR은 대상 레포가 아니며, 13번에는 Docker 명령을
  실행하지 않았다.
- Hallmark 최종 정리로 메인 화면에서 중복 KPI, 보조 브랜드 문구, 수집기 내부 동기화 시각을
  제거하고, 요일/공휴일의 중복 상세 카드를 히트맵 중심으로 통합했다. 핵심 분석·요금·백업/복원
  기능은 유지했으며 frontend 테스트 `47 passed`, TypeScript와 production build가 통과했다.
- 적대적 재리뷰에서 발견된 P1/P2를 반영한 runtime candidate는 `b7944ad`다. 히트맵/버튼
  대비, 백업 롤백 파일 보존과 quota 선검사, server14 clean artifact·정확한 포트/수집 계약,
  legacy ODROID fail-closed, future timestamp 차단, live collector readiness 검증을 추가했다.
- candidate `b7944ad`의 WSL 백엔드는 `67 passed`, 프론트는 `47 passed`와 TypeScript/build를
  통과했다. `E2E_BASE_URL=https://pr.digitie.mywire.org EXPECTED_RELEASE_SHA=<candidate>`로
  live E2E `5 passed (13.3s)`를 확인했고, strict cutover gate는 `samples=7`,
  `failed_samples=0`, `gate_duration_seconds=300`, `source_lots=53`, `target_lots_checked=53`이었다.
- GitHub Actions push run `32559078722`와 PR run `32559082014`는 live job 재실행을 포함해
  backend/frontend/live-e2e 모두 통과했다. 첫 live job은 배포 경합으로 구 SHA를 읽었고,
  재실행은 `b7944ad`를 읽어 통과했다.
- `T-030`(주차 현황·주차요금 → `python-krairport-api`)을 구현하고 PR
  [#3](https://github.com/digitie/parking-radar/pull/3)으로 머지했다. 실 서비스 키로 live
  검증하는 과정에서 krairport 자체의 KAC HTTPS 스킴 버그(모든 KAC 호출이 `https://`로 고정돼
  있었으나 실제로는 `http://`에서만 응답)와, parking-radar `parse_kac_fee`의 사전 존재하던
  필드명 버그(SCREAMING_SNAKE_CASE로 기대했으나 실제 응답은 camelCase — KAC 주차요금 수집이
  이전부터 항상 0건이었을 가능성)를 함께 발견했다. krairport 버그는 원칙대로
  `python-krairport-api` 자체(별도 PR [#6](https://github.com/digitie/python-krairport-api/pull/6))에서
  고쳤고, parsers.py 버그는 이 PR 안에서 고쳤다.
- `T-032`(PostgreSQL을 `docker-compose.db.yml` 별도 컨테이너로 분리, 포트 재배치: DB
  `14000`/API `14001`/web `14002`)를 구현하고 PR
  [#4](https://github.com/digitie/parking-radar/pull/4)로 머지했다. 14번 운영 데이터는
  `pg_dump` 사전 백업 후 기존 named volume을 재사용하는 방식으로 무손실 전환했고,
  `parking_snapshots` 56,039건을 전환 후 재확인했다. 외부 reverse proxy는 사용자가 직접
  새 포트로 갱신했다.
- ADR-005(백엔드 API `/v1` 버저닝 + RFC7807 에러 통일 + `docs/openapi.json` 기계 정본)를
  구현하고 PR [#5](https://github.com/digitie/parking-radar/pull/5)로 머지했다. hostile
  review(Popper)가 지적한 `RequestValidationError`의 RFC7807 미적용과
  `scripts/verify_cutover.py` target 호출의 버저닝 누락을 같은 PR에서 고쳤다. `{data, meta}`
  envelope는 범위 밖으로 명시적으로 미뤘다(ADR-005 "후속" 참고). `live-e2e`는 14번이 이
  candidate로 아직 배포되지 않아 예상대로 실패했다.
- PR #5(`/v1` API 버저닝)를 14번에 배포하고 live 검증까지 완료했다. `scripts/deploy-server14.sh`를
  WSL에서 SSH로 실행했다(Windows Git Bash에는 SSH 키 접근이 없어 실패, WSL은 성공 —
  스크립트 자체는 CRLF 문제로 WSL bash에서 shebang 파싱에 실패해 `sed`로 LF 정규화한
  임시 사본을 실행했다. 원본 스크립트 파일 자체는 git상 LF로 저장돼 있고, 로컬 체크아웃의
  Windows `core.autocrlf` 변환이 원인이었다). 배포는 서버14가 여러 다른 프로젝트
  (`kor-travel-map`, `pinvi` 등)의 동시 빌드로 혼잡해 예상보다 오래 걸렸을 뿐 실제로는
  정상 진행 중이었다 — 폴링 출력이 오래 멈춰 보일 때 별도 SSH 연결로 실제 프로세스 상태를
  재확인해 멈춘 게 아님을 확인했다. 배포 후 `release_sha=03bd6f3`로 `/health`,
  `/v1/airports`, `/v1/parking/current`, `/v1/admin/collector-status`가 모두 정상
  응답했고, hostile review에서 Popper가 지적한 `RequestValidationError`의 RFC7807
  누락 수정도 실제로 `422` + `application/problem+json`으로 확인했다. 외부 도메인
  (`pr-api.digitie.mywire.org`, `pr.digitie.mywire.org`)도 같은 SHA로 응답해 reverse
  proxy 추가 변경 없이 그대로 동작했다.
- 사용자 요청으로 공휴일(KASI 특일 정보) 조회도 krairport와 같은 패턴으로
  `python-kasi-api`(`kasi`)로 이관했다(`T-030`/ADR-004와 동일한 provider 라이브러리
  원칙). ADR-006 신규 작성, `codex/kasi-holiday-migration` 브랜치 PR
  [#7](https://github.com/digitie/parking-radar/pull/7)로 구현 완료. krairport 때와 달리
  이번에는 필드명/endpoint 불일치 같은 새 버그를 발견하지 못했다 — 순수 provider 교체였다.
- hostile review(James/Popper) 모두 P0/P1 없음을 확인했다. Popper가 지적한 P2(공휴일은
  `CollectionService`처럼 별도 rate-limit backoff 스케줄링이 없다는 점)는 의도적 범위
  선택으로 판단해 ADR-006에 근거를 남겼다. PR #7을 머지(`986d64e`)하고 14번에 배포해
  live 검증까지 완료했다: `release_sha=986d64e`, `GET /v1/holidays/summary`가 실제
  서비스 키로 `source=kasi_holiday_info`, 광복절/대체공휴일 데이터를 정상 반환했다.
- `T-031`(Docker 컨테이너에서 `test_cutover_guards.py`가 `ModuleNotFoundError`로 깨지던
  사전 버그)을 고쳤다. `sys.path` 계산이 로컬 repo-root 깊이(`parents[2]`)를 하드코딩해
  Docker 이미지(`backend/`가 `/app`으로 flatten됨)에서만 깨졌던 것을, `parents[1]`/
  `parents[2]` 둘 다 시도해 `observe_cutover.py`가 실제로 존재하는 디렉터리를 찾는
  `_scripts_dir()`로 교체했다. hostile review에서 `is_dir()`만으로는 우연히 존재하는
  다른 `scripts/`를 잘못 고를 수 있다는 지적을 받아 파일 존재까지 확인하도록
  강화했다. PR [#9](https://github.com/digitie/parking-radar/pull/9) 머지, WSL/Docker
  양쪽 `82 passed`(제외 없이 전부 통과).
- `T-029`(`flight_status.py` → `python-krairport-api`)를 완료해 ADR-004 전체 범위를
  마무리했다. KAC ODCloud(`FlightStatusListDTL`)는 krairport의 다른 KAC 서비스와 다른
  호스트(`api.odcloud.kr`)를 쓰는 별도 provider라, `python-krairport-api`에
  `KacClient.flight_status_detail_raw_items()`를 새로 추가하고(별도 저장소 PR
  [#7](https://github.com/digitie/python-krairport-api/pull/7), 커밋 `cbe4d13`) parking-radar의
  pin을 갱신했다. IIAC는 krairport의 기존 `iiac_raw_items`가 endpoint와 정확히 일치해
  라이브러리 수정 없이 전환했다. hostile review(James/Popper)에서 두 가지를 지적받아
  고쳤다: (1) IIAC 출발/도착 테스트가 공유 mock return value 때문에 두 호출을 구분하지
  못하던 것을 `side_effect`로 강화, (2) `KrairportRateLimitError`가 다른 upstream 오류와
  동일하게 처리돼 캐시되지 않던 것 — 비행편은 페이지 조회마다 즉시 호출되므로 rate limit
  창 동안 방문자마다 upstream을 재호출해 창을 계속 갱신하는 문제가 있어, `status:
  "rate_limited"`로 구분하고 `upstream_rate_limit_backoff_seconds` 동안 캐시하도록
  고쳤다. PR [#10](https://github.com/digitie/parking-radar/pull/10) 머지(`9961579`), 14번에
  배포해 live 검증 완료: `release_sha=9961579`, KAC(`GMP`)와 IIAC(`ICN`) 양쪽
  `/v1/flights/status`가 실제 서비스 키로 `status=success`와 실제 항공편 데이터를
  반환했다.

## 2026-08-24

- 사용자 요청으로 운영 호스트 `192.168.1.14`의 별칭을 "server14"/"14번"에서 "n150"으로
  통일했다(과거 기록 문서는 그대로 보존). `docs/journal.md`/`docs/tasks-done.md`/
  `docs/runbooks/migration.md`처럼 히스토리를 다루는 문서는 고치지 않았다.
- n150이 느리다는 신고를 받아 조사했다: CPU 4코어에 load average `30.57`(1분), swap
  `4.0Gi/4.0Gi`(거의 꽉 참), 컨테이너 42개가 동시에 떠 있었다(kor-travel-map,
  kor-travel-geo, pinvi, tvnm05 등 parking-radar 외 다른 프로젝트가 대부분). 원인은
  parking-radar 자체가 아니라 여러 프로젝트가 4코어 호스트를 공유하며 용량을 초과한
  것으로 판단했다. `tvnm05-current-*`/`tvnm05-live-*`가 동시에 떠 있어 중복처럼 보였지만
  생성 시각을 확인해 보니 candidate/live 두 환경이 의도적으로 공존하는 blue/green
  패턴이라 정리 대상이 아니라고 판단하고 손대지 않았다. `vm.swappiness`가 아무 파일에도
  설정돼 있지 않아(커널 기본값 60) `/etc/sysctl.d/99-parking-radar-swappiness.conf`에
  `vm.swappiness=10`을 등록해 적용했다(load average `30.57`→`25.01`로 소폭 개선). 이미
  swap에 올라간 4GiB를 강제로 비우는 `swapoff -a && swapon -a`는 당시 free 메모리가
  2.1GiB뿐이라 OOM 위험이 있어 실행하지 않았다.
- 사용자 요청으로 PostgreSQL dump를 3일마다 자동 생성하도록
  `scripts/n150-backup-cron.sh`를 추가했다(PR
  [#13](https://github.com/digitie/parking-radar/pull/13)). 앱 코드 변경 없이
  `POST /v1/admin/backups`를 `localhost:14001`로 호출만 하는 독립 스크립트이며, 오래된
  dump 정리는 기존 `BACKUP_RETENTION_COUNT`가 그대로 담당한다. n150의 crontab(다른
  프로젝트 백업 job과 공존, `CRON_TZ=UTC`)에 `0 18 */3 * *`(3일마다 03:00 KST)로
  등록하고 dry-run으로 실제 dump 생성을 확인했다. Windows 로컬 체크아웃의
  `core.autocrlf`가 `scp`로 옮긴 스크립트를 CRLF로 깨뜨려(`deploy-server14.sh`와 동일한
  문제) 원격에서 `sed -i 's/\r$//'`로 정규화해야 했다.

## 2026-09-06

- 사용자 요청으로 ADR-007(저장소/패키지/n150 운영 식별자를 `kor-travel-airport`로 개명,
  배포되는 웹앱 브랜드는 `parking-radar`로 분리 유지)을 PR
  [#15](https://github.com/digitie/kor-travel-airport/pull/15)로 구현·머지했다(`395717b`).
  이 세션에서 n150 live 상태를 직접 재확인했다: 외부 게이트웨이(`pr-api.digitie.mywire.org`,
  `pr.digitie.mywire.org`)와 n150 로컬 모두 `release_sha=395717b`로 응답했고, DB
  ready/seeded, scheduler 정상 수집(180초 effective tick, 연속 5회 success, rate-limit
  없음)까지 확인해 rename 자체가 이미 무중단으로 n150에 정착해 있음을 검증했다.
- rename 작업 중 발견한 사전 버그(두 배포 스크립트 `scripts/deploy-server14.sh`,
  `scripts/n150-backup-cron.sh`가 git에 100644로 추적돼 `git archive` 재배포 때마다 n150에서
  실행 권한이 초기화되는 문제, PR #13 활성화 당시 크론이 exit 126으로 실패해 수동
  chmod로 우회했던 것)를 PR
  [#16](https://github.com/digitie/kor-travel-airport/pull/16)로 100755로 고쳤다.
- 이 세션(Windows 로컬)에는 n150 SSH 공개키가 등록돼 있지 않아 처음엔 배포가 막혔다 —
  사용자가 WSL에는 이미 `digitie@192.168.1.14` SSH 접근이 되어 있음을 알려줘 이후
  모든 `scripts/deploy-server14.sh` 실행은 `wsl.exe -e bash -lc '... bash
  scripts/deploy-server14.sh'`로 진행했다(Windows Git Bash에는 여전히 키가 없다는 사실을
  `docs/dev-environment.md` 또는 이 파일에 남겨 다음 세션이 반복 조사하지 않도록 한다).
- hostile review(James/Popper)를 PR #16에 대해 실행했다. James는 P0/P1/P2 없음. Popper는
  P1(파일모드 fix가 git에만 있고 n150에 실제로 재배포·검증됐는지 diff/문서 어디에도 없다는
  점)과 P2 2건(향후 mode 회귀를 잡는 CI 가드 부재, `backend/Dockerfile`의 `COPY scripts`가
  mode-only 변경에도 이미지 캐시를 무효화하는 점)을 지적했다. P1은 실제로 HEAD(`605fa80`)를
  n150에 배포한 뒤 `stat -c '%a'`로 두 스크립트가 `775`인지 확인하고
  `n150-backup-cron.sh`를 직접 실행해 exit `0`과 실제 `parking-radar-*.dump` 생성까지
  재현·검증하는 것으로 해소했다(수정 코드는 필요 없었다 — 지적대로 "검증이 없었다"는
  공백 자체를 이 세션에서 메웠다). P2 두 건은 이번 PR 범위 밖으로 판단해 코드는 고치지
  않았다 — CI mode 가드는 별도 task로 남길 만하지만 지금 백로그에 넣지 않았고, Dockerfile
  캐시 무효화는 기능에 영향이 없는 빌드 시간 이슈라 그대로 뒀다.
- PR #16을 squash-merge(`b893d0b`)했다. squash 특성상 main의 최종 SHA가 배포에 썼던 브랜치
  팁(`605fa80`)과 달라져, `release_sha`를 main과 정확히 맞추기 위해 `b893d0b`를 다시
  n150에 배포했다(내용은 동일해 Docker 레이어 대부분 캐시 히트). 최종적으로 외부
  게이트웨이가 `release_sha=b893d0be8c534d5392ed08453b292ce3493db7e3`로 응답하고 web도
  200을 반환하는 것까지 확인했다.
- 사용자 요청으로 shadcn/ui 전환 + 과거 자료 조회 기능 + Hallmark 재감사/재설계
  initiative를 시작했다(`docs/tasks.md` T-033~T-038, 계획 파일
  `C:\Users\digit\.claude\plans\iridescent-finding-parasol.md`). 조사 결과 프론트엔드는
  Tailwind/컴포넌트 라이브러리 없이 순수 CSS(1844줄 `globals.css` + oklch `tokens.css`)로
  된 단일 페이지 앱이었고, 백엔드 history/analytics API는 전부 상대 `days` 조회만
  지원해 임의 과거 날짜 조회가 불가능했다. `F:\dev\pinvi`의 `AppShell.tsx`(데스크톱
  상단 탭 / 모바일 하단 탭바 4+더보기)를 IA 참고 패턴으로 확인했다.
- T-033(shadcn/ui 기반 도입, PR [#18](https://github.com/digitie/kor-travel-airport/pull/18))을
  구현했다. `npx skills add shadcn/ui`로 스킬을 저장소 루트 `.agents/skills`(관례에 맞춰
  `.claude/skills`는 심볼릭 링크가 아닌 실제 복사본으로 — 이 환경은 `core.symlinks=false`라
  심볼릭 링크를 커밋하면 세션 로컬 절대경로가 박힌 깨진 텍스트 파일이 된다)에 설치한 뒤
  `npx shadcn@latest init --defaults`(Tailwind v4 + Base UI, nova style)로 초기화했다.
  init이 자동으로 저지른 세 가지 사고를 감지·수정했다: (1) 이 프로젝트가 이미 쓰던
  `--muted`/`--accent`/`--radius`를 shadcn 자체 기본값으로 덮어써 기존 ~30곳의 규칙이
  깨질 뻔한 것을 소스 토큰(`--muted-foreground`/`--color-accent`/`--radius-card`)으로
  재배선, (2) `next/font/google`의 Geist를 주입해 한글 최적화 Pretendard 스택을 덮어쓴
  것을 되돌림, (3) Next.js 16이 `frontend/AGENTS.md`/`CLAUDE.md`를 자동 생성한 것을
  `agentRules: false`로 차단(저장소는 루트에만 CLAUDE.md/AGENTS.md를 둠, CLAUDE.md §1).
  hostile review(James/Popper)에서 James가 P0(Tailwind Preflight가 h1~h6의
  font-weight/font-size를 inherit로 리셋해 헤딩이 굵기·크기를 잃는 것, 브라우저에서
  `getComputedStyle`로 재현 확인 — h1 400/h2·h3 16px)를 지적해 원래 UA 기본값(h1 bold,
  h2 1.5em/700, h3 1.17em/700)을 명시적으로 복원했다. Popper가 지적한 P1(Tailwind v4
  네이티브 바이너리가 n150의 Alpine(musl) 이미지에서 실제로 빌드되는지 CI만으로는
  증명 못 한다는 점)은 WSL Docker로 `frontend/Dockerfile`을 직접 빌드해 성공을
  확인하는 것으로 해소했다. PR #18을 squash-merge(`67e9199`)하고 n150에 배포,
  release_sha 일치와 live E2E `5 passed`(320/375/414/768px 무-오버플로 포함)까지
  확인했다. 컴포넌트 JSX는 아직 바꾸지 않았다 — T-034(shadcn 프리미티브 치환)가 다음
  단계다.
- T-034(컴포넌트를 shadcn 프리미티브로 교체, PR
  [#20](https://github.com/digitie/kor-travel-airport/pull/20))를 구현했다.
  native button/table/`window.confirm()`/`.metric-card`/`.notice`를 shadcn
  Button/Card/Table/Alert/AlertDialog로 바꾸되 기존 className·`data-testid`를 전부
  보존해 Tailwind utility layer가 항상 unlayered legacy CSS에 밀린다는 걸 활용했다.
  `<select>`/`ResponsiveSection`의 `<details>`/daily-flight-overlay-chart의 토글·
  체크박스는 기존 테스트가 native DOM 구조(`getByDisplayValue`, `open` 속성,
  `aria-pressed`)에 의존해 이번엔 일부러 안 건드렸다 — 근거를 커밋 메시지와
  tasks-done.md에 남겼다. hostile review(James/Popper)가 이번엔 진짜 결함을 여럿
  찾았다: James가 성공 메시지까지 shadcn Alert(항상 `role="alert"`)로 감싸 매 수동
  수집 성공마다 assertive 알림이 뜨던 것(P1), 다운로드 버튼 `variant="link"`가 없던
  hover 밑줄을 추가한 것(P2, cascade layer는 "겹치는 속성"만 보호한다는 걸 이번에
  확인), AlertDialogCancel의 onClick+onOpenChange 중복 취소(P2)를 지적했다. Popper는
  더 무겁게 봤다 — 무인증 destructive 백업/복원 API(ADR-003)의 유일한 안전장치를
  바꾸면서 `AlertDialogAction`에 `disabled={busy}`가 빠진 것(P1)과 회귀 테스트가
  하나도 없는 것(P1)을 지적했다. 전부 수정하고 `backup-panel.test.tsx`에 4개 테스트를
  추가했는데, 그 중 하나(dialog 열린 동안 배경 버튼이 `inert` 처리되어 접근성 트리에서
  완전히 사라지는지)가 Popper 본인이 "jsdom은 검증 불가"라고 적었던 것과 달리 실제로
  jsdom에서 검증 가능함을 확인했다 — `disabled` 속성이 아니라 Base UI의 `inert`
  처리 자체를 `queryByRole`로 직접 증명했다. PR을 머지하고 CI에서 `tsconfig.test.json`
  기준 타입에러(`pre_restore_backup: null` vs 실제 타입 `| undefined`, 기본
  tsconfig는 tests/를 제외해서 로컬에서 못 잡았었다)를 한 번 더 고쳤다. n150 배포,
  release_sha `95ac97d` 일치, live E2E `5 passed`(백업 패널 노출 확인 포함) 확인했다.
- T-035(라우트 기반 앱 셸, PR [#22](https://github.com/digitie/kor-travel-airport/pull/22))를
  구현했다. 531줄 단일 컨트롤러 `dashboard-app.tsx`를 `DashboardProvider` context +
  라우트별 view 5개(`/`·`/analytics`·`/history`·`/fees`·`/backup`)로 쪼개고, pinvi
  `AppShell.tsx` 패턴을 참고한 새 `AppShell`(데스크톱 상단 탭 전부 인라인, 모바일 하단
  탭바 4 primary + shadcn `Popover` 기반 "더보기"로 백업을 뒤로 뺌)을 얹었다. 데스크톱/
  모바일 마크업을 CSS-only(`hidden lg:block`/`lg:hidden`)로 동시에 렌더링해 기존 JS
  뷰포트 분기(`useViewportMode()`)를 제거했고, `/analytics`엔 2차 탭(요일별/공휴일/
  임계치/일별 흐름)을 둬 사용자가 요청한 "PC 화면도 메뉴나 탭으로 상세 뷰 분리"를
  달성했다. hostile review(James/Popper, 서로 다른 렌즈의 독립 서브에이전트 2개)에서
  P1을 다섯 건 이상 발견했다 — 분석/과거조회 fetch 에러가 라우트 분리 과정에서 완전히
  조용히 사라지던 것(두 리뷰어가 공통으로 지적), 공항/주차장 변경 시 분석 데이터가
  이중으로 fetch되던 것, 모바일 "더보기" popover가 라우트 이동 후에도 안 닫히던 것,
  요금계산 화면이 bootstrap 실패 시 "불러오는 중"에 영원히 멈추던 것, 임계치 탭
  패널이 그리드 CSS 없이 고아 클래스로 남아 레이아웃이 무너진 것, `/backup`이 무인증
  destructive 관리 UI인데 크롤러가 바로 찾을 수 있는 고정 링크가 된 것(ADR-003 전제
  변경, 관련 addendum을 ADR-003에 남김). 전부 재현·수정하고 회귀 테스트를 추가했다.
  PR #22를 squash-merge(`0f15751`)하고 n150에 배포, release_sha 일치와 live E2E
  `15 passed`(첫 회는 실시간 collector 상태가 마침 `partial_success`였던 기존
  단언 1건만 일시 실패, 다음 스케줄러 사이클에서 재확인해 `success`로 통과 — 코드
  회귀 아님)까지 확인했다. 상세는 `docs/tasks-done.md` T-035 참고.
- T-035 docs 갱신 PR(#23) 작업 중 CI live-e2e에서 데스크톱 "일별 흐름" 탭 클릭과
  모바일 "더보기" popover 클릭이 CI에서만(로컬 재실행은 계속 통과) 실패하는 걸
  발견했다. 무시하지 않고 Chrome DevTools Protocol로 실제 n150 사이트에 직접
  500kbps/300ms RTT 스로틀링을 걸어 로컬에서 재현했다 — 라우트 전환 직후 바로
  클릭하면 React가 그 요소의 이벤트 핸들러를 아직 재연결하지 못한 상태(hydration
  타이밍)라 클릭이 조용히 무시되고(같은 조건에서 클릭 전 3초 대기를 추가하면
  통과함을 확인해 가설 검증), CI 러너가 한국 서버까지의 네트워크 지연이 로컬보다
  훨씬 커서 이 레이스가 CI에서만 결정적으로 드러났다. T-035의 Popover 제어 로직
  자체는 정상이었다 — 느린 연결의 실사용자도 겪을 수 있는 클라이언트 라우팅 앱
  공통의 특성. `e2e/live-dashboard.spec.ts`에 `clickUntilEffective()`
  (`expect(...).toPass()`로 클릭→결과 확인을 통째로 재시도)를 추가해 해소했고,
  throttling으로 3회 연속 재현·수정 확인 후 스크래치 테스트는 삭제했다. 상세는
  `docs/tasks-done.md` T-035 "후속 발견" 참고.
- T-036(과거 자료 조회 기능, PR [#24](https://github.com/digitie/kor-travel-airport/pull/24))을
  구현했다. 원래 계획한 `/v1/parking/history`가 프론트에서 전혀 안 쓰인다는 걸 조사로
  발견해, 실제로 `/history`가 렌더링하는 `/v1/parking/analytics/timeseries`에
  `start_date`/`end_date`를 추가하는 쪽으로 범위를 재조정했다. hostile
  review(James/Popper)에서 Popper가 P0를 하나 발견했다 — `build_time_series`를 직접
  실행해 재현: 이 함수가 버킷 배치 기준점을 요청한 end_date가 아니라 "실제 마지막
  관측 스냅샷"으로 잡아서, 요청 범위 끝에 수집 공백(백업 복원 중 scheduler 중지,
  업스트림 rate-limit 등)이 있으면 응답이 조용히 요청 범위보다 앞으로 밀리는데
  응답의 start_date/end_date 필드는 원래 요청을 그대로 주장한다. 실제로 트레일링
  갭이 있는 데이터로 회귀 테스트를 만들어 수정 전 실패·수정 후 통과를 확인했다.
  James가 지적한 달력 타임존 버그(disabled 범위가 브라우저 로컬 타임존으로 비교돼
  Asia/Seoul과 최대 하루 어긋남)도 반영했는데, 이번엔 반대로 James가 같이 지적한
  `toDateKey()` 자체의 타임존 버그 주장은 5개 타임존으로 직접 재현 시도해본 결과
  실제로는 버그가 아님을 확인하고 그 부분은 고치지 않았다 — hostile review 지적도
  "재현해서 확인 후 반영"이 원칙이지 무조건 수용이 아님을 보여준 사례. 그 외 Popover
  접근성 이름 누락, 한글 앱에 영어 달력, 포커스 유실, 임의 범위의 무제한 버킷 수 등도
  전부 재현·수정했다. PR #24를 squash-merge(`b9bdf1a`)하고 n150에 배포,
  release_sha 일치 확인. 배포 직후 외부 게이트웨이가 잠깐 504를 반환했지만 n150
  로컬 컨테이너는 SSH로 직접 확인한 결과 둘 다 healthy였다 — 외부 게이트웨이 쪽
  일시 장애로 판단했고 2분 뒤 재확인해 정상화됐다. live E2E 15개 중 14개 PASS,
  나머지 1개는 T-035에서 이미 기록한 것과 같은 기존 `collector-status` 플레이크.
  상세는 `docs/tasks-done.md` T-036 참고.


## 2026-11-13 — PR193 source5 실제 충돌 해소

source4 de6079f를 동결한 뒤 main에 PR191 b353a44가 머지돼 실제 문서 충돌과 CI 미등록이 발생했다. 요청된 예외에 따라 정상 merge로 journal/resume 양쪽 기록을 보존하고 PR191의 주차 이력·하루 흐름 line 코드·시험·보고서·원본 원장을 그대로 가져왔다. 실질 충돌 없이 main을 계속 따라잡는 작업은 하지 않는다.
Ruff3 두 파일과 Motion14.13 공개/관리자/공유 UI 선언·lock은 source4 그대로다. parking-lines 원장의 현재 소비 버전도14.13.0으로 맞췄고 이전14.12 선택은 명시적인 이전_소비_버전과 소비자_버전_재정의 기록에 보존했다. 원본 revision/source hash/license 및 코드·두 lock은 변경하지 않았다. backend 전체는 source4와 같아 해당469→466 기준선·mock4PASS/DB2deselected·원문을 동일 입력 증거로 연결하고 새 실행으로 표기하지 않는다.
다음은 정확 source5의 원2 리뷰·실제 CI·최종 main 머지 후 정상 제품3종 빌드다. Common36 refs를 유지하고 미래 Common ref는 이 앱 수용 대기 조건이 아니다. 최종 codepin 전파와 workflow 최적화는 마지막 별도 workflow-only PR이다. downgrade P2 OPEN·제품 HOLD·Geo confirm 우선/Weather R4 대기·Map0을 유지한다.

## 2026-11-13 — PR193 source4 최신 main 통합과 최종 앱 수용 순서

Ruff3·Motion14.13 source3 a92f31f에 실제 main12c65b9(PR194)를 정상 merge했다. 양쪽 journal/resume 기록을 보존하고 main의 sample-data 코드/시험·workflow·task는 원본 blob 그대로 가져왔다. 본 작업에서 CI 순서 감사/재배치는 수행하지 않았다.
두 migration 스타일 파일과 Motion14.13 선언/lock/원장은 source3 그대로다. 기존 full Ruff465는 이전 source의 관측이며 새 main을 검사한 성공으로 표기하지 않는다. 실제 DB/DDL/이미지/운영/Map 실행0이다.
다음은 원2의 Ruff3+Motion+통합 검토와 정확 최종 앱 SHA CI·실제 main 머지·정상 제품3종 빌드다. 기존 Common36 refs를 유지하며 미래 Common ref는 앱 머지/빌드의 대기 조건이 아니다. 최종 codepin 전파와 workflow 최적화는 마지막 별도 workflow-only PR이며 그 변경만으로 앱 코드/lock·이미지를 다시 만들지 않는다.
T-DOWNGRADE-GUARDS-20261113 P2 OPEN과 최종 reviewed actual merged SHA/tree 전 제품 HOLD는 유지한다.

## 2026-11-13 — Motion14.13.0 exact 후속 후보

- 공식 registry에서 확인한 새 목표 Motion14.13.0을 공개/관리자 frontend와 공유 parking-ui package에 적용했다. Node22.23.1/npm12.0.1, engine-strict의 정상 package-lock-only/ignore-scripts 명령으로 두 lock을 갱신했고 force/legacy-peer-deps·실제 node_modules 설치는 사용하지 않았다.
- 각 lock 변화는 root 선언과 motion/framer-motion/motion-dom 3개 항목뿐이다. 모두14.13.0이고 다른 graph·SRI/C11 원본은 그대로다. vendor 소비 의존성 원장도14.13.0으로 맞추고 원본 registry/source SHA와 파일 provenance는 그대로 보존했다.
- 이는 설치/런타임 검증 완료가 아니다. 새 Motion을 실제 설치한 정확 source의 CI·타입/단위/Doctor/빌드·원2 독립 재검토가 필요하며 기존89c06a0 CI를 이 후보의 성공으로 소급하지 않는다. Common의 optional chart/Motion 정책 실제 후속 merge ref도 최종 연결 전이다.
- SQL/guard·제품 API/컴포넌트·Docker/producer·키/환경은 수정하지 않았다. source1/source2 원문·P2 OPEN을 보존하고 최종 reviewed merged SHA/tree 전 Forest 제품3종 HOLD·Map0·CI 순서 감사 NOT_STARTED다.

## 2026-11-13 — Ruff3 source2 최신 main 정상 통합

source1 121e001에 actual main3ed6335(PR192)를 정상 merge했다. 충돌 문서2곳은 양쪽 앞삽입 기록과 공통 이력을 모두 보존했다. 외부 상세32px CSS·E2E·보고서/PNG·task는 최신 main blob 그대로이며 PR191은 이 시점 미병합이다.
backend 두 스타일 파일은 source1 그대로다. 기존 Ruff 대상0/전체465잔존·mock4PASS/DB2deselected·AST/CodeGraph 검증은 동일 backend 입력 증거로 연결하며 새 전체 시험으로 표기하지 않는다.
다음은 PR193 정확 source2의 원2 리뷰·새 CI·최종 main 머지다. T-DOWNGRADE-GUARDS-20261113 P2 OPEN과 제품3종 HOLD를 유지한다. DB/DDL/이미지/운영/Map/CI 순서 감사 실행0이다.

## 2026-11-13 — PR188에서 가져온 Ruff 스타일 3건만 정리

- 현재 main b3c9942에서 별도 브랜치를 만들고 PR188의 두 파일만 수정했다. 0037 migration import 순서(I001), 두 세션 시험의 중첩 async with 병합(SIM117), mock의 빈 dict factory(PIE807)다. SQL·revision/down_revision·잠금/격리 guard·제품 API·프론트·라이브러리·빌드 producer는 변경하지 않았다.
- Ruff0.16.5 전체 backend 기준선468건에서 대상3건만 제거해465건이 남았다. 나머지 위치·규칙·메시지는 동일하며 전체 lint 통과로 표기하지 않는다. 대상 두 파일 Ruff는0건이다.
- 기존 mock 시험4PASS/DB시험2개 deselected이며 PostgreSQL/실제DDL은 실행하지 않았다. plugin 자동 로딩을 끈 좁은 실행의 asyncio_mode 설정 경고1개는 원문으로 보존했다. 정규화 AST는 두 스타일 변환과 import 순서를 제외하고 같고, migration downgrade 함수 AST·문자열 상수는 그대로다.
- 기존 CodeGraph로 backend249파일/6537nodes/6221edges를 인덱싱했다. affected 결과0은 importlib 동적 로딩의 영향 부재 증명이 아니므로 해당 migration을 직접 읽는 mock4개와 AST 검산을 함께 사용했다. 새 회귀 시험을 추가하거나 기존 기대를 약화하지 않았다.
- T-DOWNGRADE-GUARDS-20261113은 OPEN이며 0038/0039/0041/0042의 destructive downgrade 보호 완료로 바꾸지 않는다. 이 패치로 DB rollback/downgrade를 허용하지 않는다. 원2 독립 리뷰·정확한 새 SHA의 CI·머지가 남았으며 Forest 제품 이미지3종은 최종 검토·머지 SHA까지 HOLD다. 이미지/운영/Map/CI 순서 감사 실행0이다.


2026-11-20 최종 contract cut: Common76 frozen694b814(tree8d5ced2)를 기존 정책 checkout에 연결하고, 포착된 동일 batch의 AWS SDK/core 두 lock 노드만1.44.6→1.44.7로 맞췄다. 그 밖의 package entry와 앱/테스트/UI 바이트는 이전02ce0da와 같다. 실제 ext4 설치의 strict source/installed profile과 pip check를 다시 확인했고, 앱89 PASS 증거는 상속하며 새 앱 시험이나 추가 PyPI 최신 추적은 하지 않았다. Common76·SDK20의 검토/정확 CI/canonical main 편입과 소비자 새 head CI를 확인하기 전 배포하지 않는다.
