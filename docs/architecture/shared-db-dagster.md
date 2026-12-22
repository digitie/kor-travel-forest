# 공용 DB와 Dagster 운영 경계

## 목적

`kor-travel-forest`는 국내 여행 교통정보를 주기 수집해 자체 PostgreSQL에 저장하고,
저장 데이터·통계·외부 OpenAPI를 즉시 제공한다. 운영 수집은 FastAPI web process의
background task가 아니라 Dagster가 맡는다. 이 경계는 고속도로·유가처럼 짧은 주기의
데이터와 열차·여객선처럼 변동이 적은 기준정보를 같은 운영 기준으로 다루기 위한 것이다.

## 프로세스 분리

운영은 `docker-compose.yml`과 `docker-compose.shared.yml`을 함께 사용한다. 후자는
`kor-travel-weather`와 같은 역할 분리를 따른다.

| 서비스 | 책임 | 사용자 코드 import |
| --- | --- | --- |
| `backend` | 읽기 API, 교통 조회, 즉시 통계 | 하지 않음 (`SCHEDULER_MODE=dagster`) |
| `migrate` | 애플리케이션 Alembic migration 1회 실행 | Alembic만 |
| `dagster-code-server` | job 코드와 run worker 실행(`dagster code-server start`, 공용 plane의 location `kor-travel-forest`) | 함 |
| `dagster-migrate` *(legacy-dagster)* | 옛 전용 Dagster metadata schema 1회 초기화·업그레이드 | Dagster instance migration만 |
| `dagster-webserver` *(legacy-dagster)* | 옛 전용 Dagster UI/GraphQL | 하지 않음, gRPC workspace만 연결 |
| `dagster-daemon` *(legacy-dagster)* | 옛 전용 schedule, queue, run monitoring | 하지 않음, gRPC workspace만 연결 |
| `dagster-gateway` *(legacy-dagster)* | 옛 전용 UI의 loopback Basic Auth gateway | 하지 않음 |

2026-10부터 schedule·queue·run monitoring·UI는 Manager의 **공용 Dagster 제어 평면**이 맡는다(아래
"공용 Dagster 제어 평면" 절). *(legacy-dagster)* 서비스는 되돌리기용으로 compose에 남지만 평소 `up`은 띄우지
않는다.

`dagster dev`는 운영에서 사용하지 않는다. code-server는 독립 컨테이너라 실제 crash/OOM이면
`restart: unless-stopped`로 재기동하고, webserver/daemon은 child-process heartbeat를 관리하지
않는다. `dagster.yaml`의 `run_monitoring`은 사라진 worker가 STARTED 상태로 남아 queue를
막는 경우를 5분 시작 제한과 4시간 실행 상한으로 회수한다.

### healthcheck 계약

Manager #426·Map #1284와 같은 계약이며 `backend/tests/test_dagster_healthcheck_contract.py`가
command에서 Dagster 서비스를 찾아 검사한다.

- 모든 Dagster probe는 exec 형식(`CMD`)이고 Python probe는 `python -I`다. `CMD-SHELL`이나
  `CMD sh -c`는 timeout 때 셸만 죽이고 그 아래 Python을 고아로 남긴다. healthcheck를
  `disable`하지 않는다.
- code-server·webserver·daemon은 `init: true`다. PID 1인 dagster는 고아를 거두지 않는다.
- code-server probe는 Manager 공용 code-server와 같은 판정이다. 2026-12-12(H1)부터 healthcheck마다 Python을 띄우지 않고 Common
  `kortravelcommon.heartbeat` 래퍼가 같은 프로세스에서 `dagster code-server start`를 실행하며, 그 스레드가 30초마다
  `kortravelcommon.dagster_heartbeat:code_server_probe`(옛 `x-dagster-code-server-probe`와 같은 규칙)로 판정하고 성공할 때만
  `/tmp/kt-heartbeat`를 갱신한다. Docker healthcheck은 `find /tmp/kt-heartbeat -mmin +2 -exec python -I -m
  kortravelcommon.heartbeat check --max-age 120 --escalate-after 600 --escalate-never-healthy-after 1800
  --hold-while-run-workers --escalate-ceiling 7200 --file {} +`다 — 파일이 2분 넘게 낡았을 때만 check(별도 프로세스)가 떠서
  unhealthy(1)를 돌려주고, 10분 넘게 낡았으면(첫 healthy 전 30분, run worker가 있으면 2시간 천장까지 대기) 파일에 적힌 writer
  PID를 SIGKILL해 `init`이 끝나고 `restart`가 다시 띄운다. 앞 컨테이너 실행이 남긴 파일로는 죽이지 않는다(Common py 0.1.0.dev7).
  dagster를 import하지 않고 `grpc_health`로 proxy의 `DagsterApi`를 4초 deadline으로 묻고, proxy가 자식에
  전달하는 `ListRepositories`로 자식의 load error·죽음·멈춤을 본다. 확정되면(run worker가 없을 때, 시간 기준)
  PID 1(init)을 끝내 `restart`가 다시 띄운다. 컨테이너가 새로 뜨면 그 전에 시작한 이 location의 STARTED run을
  실패로 닫는다. 판정 실행 테스트는 Manager에 있고, 여기서는 조각·deadline·heartbeat를 본다. 옛 단순 probe를
  쓰는 code-server가 생기면 실제 gRPC health 서버 앞에서 `SERVING`일 때만 exit 0인지 실행해 본다.
- daemon `liveness-check`는 timeout 60s, interval 120s, retries 2다.
  `DAGSTER_DAEMON_HEARTBEAT_TOLERANCE`는 300s다. dagster는 마지막 heartbeat 뒤 heartbeat
  주기(30s) + tolerance가 지나야 낡았다고 본다. docker는 이전 probe가 끝난 뒤에야 interval을
  다시 세므로, 끼인 daemon이 unhealthy로 보이기까지 최악 30 + 300 + 60(진행 중이던 probe) +
  2 × (120 + 60) = 750s다. 이 시간을 기다리는 소비자는 없어 테스트는 상한으로 걸지 않는다.
- healthcheck는 상태를 보이게만 한다. docker는 unhealthy 컨테이너를 재시작하지 않는다.
  2026-09-27 code-server가 gRPC worker 8개를 모두 막힌 호출에 잃고 8시간 unhealthy로 남은
  사례는 `docs/journal.md`에 있다.

## 공용 PostgreSQL 계약

`kor-travel-docker-manager`가 host-network로 관리하는 `kor-travel-shared-postgres`와
RustFS를 소비한다. 이 저장소의 compose는 PostgreSQL superuser 권한을 받거나 DB/role을
생성하지 않는다. bridge 컨테이너에서는 Docker의 `host-gateway` 별칭인
Manager의 정식 Weather 운영 패턴과 같이 모든 runtime 컨테이너를 n150 host-network로
실행한다. 따라서 공용 PostgreSQL은 `127.0.0.1:11000`, RustFS는
`127.0.0.1:12101`로 접근한다. 일반 Compose bridge와 임시 TCP relay는 사용하지 않는다.
Manager 소유 bootstrap이 `kor_travel_forest`와 전용 role(`kor_travel_forest_app`)을 먼저 준비해야 한다.
`kor_travel_forest_dagster`는 2026-10 공용 plane 합류 **전**의 옛 bootstrap 산물이며, 현재 Manager `db-init-forest`는
만들지도 CONNECT를 주지도 않는다(Manager origin/main `094d397` `backend/tests/test_forest_shared_bootstrap_contract.py:37-38,47`
`"DAGSTER" not in script`).

| 용도 | DB | 환경변수 |
| --- | --- | --- |
| 애플리케이션 데이터·Alembic | `kor_travel_forest` | `DATABASE_URL` |
| Dagster run/event/schedule metadata(legacy-dagster profile 전용; n150에만 존재, Manager가 더 만들지 않음) | `kor_travel_forest_dagster` | `DAGSTER_POSTGRES_URL` |

두 DB를 합치면 양쪽 Alembic이 `alembic_version` 테이블을 서로 덮어쓰므로 절대 합치지 않는다.

엔진 버전은 Manager가 정한다. 운영(n150) 공용 instance는 PostgreSQL 18.6 + PostGIS 3.6이다(2026-12-22 확인).
CI는 `postgres:18`(`.github/workflows/ci.yml`)이다. 운영 기본 collation은 libc `en_US.utf8`이다. 운영 호스트 부하에서
한글 키 230개 정렬이 `COLLATE "C"`보다 15배 이상 느렸으므로 한글 키를 대량 정렬하는 쿼리는 `COLLATE "C"`를 검토한다([성능](performance.md)).
운영 DSN은 `127.0.0.1:11000`을 사용하며, 비밀번호·service key·RustFS key는
n150의 비추적 환경 파일에만 둔다.

공용 Dagster 제어 평면 합류(아래 절) 뒤 `kor_travel_forest_dagster`는 **legacy-dagster profile만 쓰는 옛
DB**다 — 활성 code-server는 공용 instance(`dagster_shared`)를 쓰고 이 DSN을 받지 않는다
(`docker-compose.shared.yml`). forest는 이 DB를 만들지 않는다. `DAGSTER_POSTGRES_URL` env는 compose의 `:?` 필수 보간과 배포 스크립트의
모양 검사(`scripts/deploy-prod-remote.sh`) 때문에 **값만 남는다**. 그때부터 "두 DB 분리 유지"는
"env 두 개 분리 유지, 실체는 하나"로 읽는다.

## 수집 일정과 저장 경계

| job | KST schedule | 저장 대상 | 호출량 경계 |
| --- | --- | --- | --- |
| `realtime_collection_job` | 5분 | 고속도로 소통·돌발 snapshot → 기준정보 본문 준비 | KREX quota/backoff |
| `fuel_collection_job` | 8시간 | 주유소·유가 snapshot | Playwright provider throttle |
| `rail_reference_collection_job` | 매일 03:00 due 평가 | KRIC 공개 XLSX 역사 기준정보 | 마지막 성공 뒤 48시간이 지난 경우만 1회 |
| `maritime_reference_collection_job` | 매월 1·4·7…일 03:00 | 항구·터미널·선박종류 기준정보 | data.go.kr 요청 세 건을 순차 실행 |
| `ferry_timetable_collection_job` | 4시간마다 45분 | 항구별 운항일 시간표 snapshot | run당 최대 280건, 배치 전용 2초 간격, 다음 run 재개 |

[추가 교통 원천 4개](../design/2026-12-20-mobility.md)는 `mobility_*_collection_job`에서 수집한다. 매월 7·9·10일 각각 02:10에 한 원천씩 실행하고, 운항예보는 매일 07:00에 당일분을 수집한다. 4개 모두 운영자 시작 전까지 기본 정지다.

KRIC는 인증 OpenAPI도 과도한 GET 대신 하루 한 번 이하의 batch 호출을 요청한다. 철도
기준정보 job은 매일 due만 평가하지만 마지막 성공 수집 뒤 **48시간**이 지나기 전에는
provider를 호출하지 않는다. 따라서 월 경계도 실제 수집 간격은 2일 이상이다. 한 run은 공개
XLSX를 한 번만 읽고, 인증 OpenAPI를 전국 역·열차 단위로 순회하지 않는다.
인증 OpenAPI의 역 상세·시간표는 이용자 요청에 필요한 단건 조회로 분리하고, 별도 cache
정책을 구현하기 전에는 Dagster batch에 포함하지 않는다. 여객선 기준정보는 저변동 기준으로
수집하고, 운항계획은 아래의 호출 예산을 가진 전용 job에서만 보충한다.

항구 운항시간표는 `ferry_timetable_snapshots`에 오늘 포함 10일만 저장한다.
`GET /v1/forest/ports/{port_id}/timetable?date=YYYY-MM-DD`는 DB를 먼저 반환하고, 누락된
항구·날짜 한 건만 provider에 비동기로 요청해 저장한다. Dagster는 한 run에 최대 280건만
보충하고, 배치 전용 2초 간격과 최대 15초 요청 timeout을 포함해 3시간 30분 예산 안에서 각 성공을
즉시 commit하므로 4시간 runtime 상한이나 일시 오류 뒤에도 다음 run이 남은 범위를 재개한다.
실시간 cache miss의 30초 보호는 유지하며 배치와 별도 설정이다. 배치의 기본 간격 대기는
최대 279회 × 2초 = 9분 18초이며 실제 실행에는 응답·DB 처리 시간이 추가된다.
provider가 호출 제한을 돌려주면 전 항구 요청을
`UPSTREAM_RATE_LIMIT_BACKOFF_SECONDS` 동안 429와 `Retry-After`로 차단한다.

## 배포 진입

운영에서 `docker compose up`을 직접 실행하지 않고 배포 스크립트나 Manager를 쓴다. Manager workspace가 Forest code-server를 12406에 연결한다. 수동 Compose 기동은
`forest.override.yml`의 상태 볼륨을 빠뜨릴 수 있다.

```bash
DEPLOY_MODE=deploy ./scripts/deploy-prod.sh --host <n150 IPv4>
```

배포 도구는 `forest.override.yml`을 archive에 포함하고, 이 파일을 포함한 최종
Compose 설정이 12406을 사용하는지 확인하고 서비스를 교체한다.

외부 Dagster UI는 Manager 공용 gateway(`https://forest-dagster.digitie.mywire.org`, 11001)다. 운영 값은 최소한
`DATABASE_URL`, `KOR_TRAVEL_DAGSTER_SHARED_APP_PASSWORD`, 그리고 legacy-dagster 서비스의 보간을 위한
`DAGSTER_POSTGRES_URL`·`DAGSTER_UI_PASSWORD`를 요구한다.
KRIC 파일 수집은 `RAIL_REFERENCE_COLLECTION_ENABLED=true`와 RustFS endpoint·bucket·접근키가,
여객항구 기준정보는 `MARITIME_REFERENCE_COLLECTION_ENABLED=true`와,
TAGO 버스 터미널 기준정보는 `BUS_REFERENCE_COLLECTION_ENABLED=true`와
`DATA_GO_KR_SERVICE_KEY`가 모두 있을 때만 실행한다. Manager의 RustFS 초기화는

여객항구 기준정보는 `MARITIME_REFERENCE_COLLECTION_ENABLED=true`와
`DATA_GO_KR_SERVICE_KEY`가 모두 있을 때만 실행한다. 휴게소 기준정보는
`REST_AREA_REFERENCE_COLLECTION_ENABLED=true`와 `DATA_GO_KR_SERVICE_KEY`가 있을 때만
3일 주기 job이 실행한다. Manager의 RustFS 초기화는
`kor-travel-forest-raw` bucket도 idempotent하게 준비한다. 비활성 상태는 실패가 아니라
명시적인 `skipped` run으로 남긴다.

provider는 HTTPS RustFS endpoint를 기본 요구한다. 현재 Manager RustFS는 host loopback의
사설 연결만 제공하므로 `RUSTFS_ALLOW_INSECURE_HTTP=true`는 그 host-gateway 경로에만
명시한다. 공용 인터넷 endpoint에는 이 값을 사용하지 않는다.

기존 `docker-compose.db.yml`은 기존 n150 데이터의 rollback과 local 개발 격리용이다.
공용 DB cutover가 완료되고 live E2E가 수용될 때까지 기존 DB volume을 삭제하거나 그 compose를
내리지 않는다.

## 공용 Dagster 제어 평면(2026-10, Manager ADR-54)

forest의 schedule·queue·run monitoring·UI는 Manager가 운영하는 **공용 Dagster 제어 평면**이 맡는다 —
공용 daemon(`kor-travel-dagster-daemon`), webserver(`127.0.0.1:11002`, 인증 없음, loopback), gateway(11001,
Basic Auth, 공개 host `https://forest-dagster.digitie.mywire.org`)와 공용 instance(`dagster_shared`, 공용 PostgreSQL
`:11000`, role `kor_travel_dagster_shared_app`). 이 저장소에 남는 Dagster 프로세스는 code-server 하나다.

### 계약(`backend/tests/test_shared_dagster_plane_contract.py`)

- code-server는 `dagster code-server start -h 127.0.0.1 -p 12406 -m app.dagster.definitions --location-name
  kor-travel-forest`다. `api grpc`는 공용 webserver의 location reload를 무시한다. location 이름은 옛 workspace의
  이름 그대로다 — run의 `dagster/code_location` tag(공용 instance의 테넌트 상한 key)와 schedule selector id가
  이 이름에서 나온다. 포트는 literal이고 healthcheck가 같은 포트를 부른다.
- healthcheck는 Manager 공용 code-server와 같은 heartbeat 래퍼 + 파일 신선도 점검(H1, Common `dagster_heartbeat`),
  proxy heartbeat `DAGSTER_GRPC_PROXY_HEARTBEAT_TTL_SECONDS=600`, `init: true` — Manager 공용 code-server와 같은
  규칙이다. Manager 전환 스크립트가 렌더끼리 대조하고 다르면 전환을 멈춘다. Manager가 probe를 바꾸면 그 원문을 다시
  복사한다.
- code-server는 공용 instance URL(`KOR_TRAVEL_DAGSTER_SHARED_PG_URL`, `postgresql+psycopg2://…/dagster_shared`)을
  받고 옛 metadata DSN은 받지 않는다. `$DAGSTER_HOME/dagster.yaml`은 Manager의 공용 instance 정의
  (`/opt/kor-travel-docker-manager/config/dagster-shared/dagster.yaml`, `KOR_TRAVEL_DAGSTER_SHARED_INSTANCE_CONFIG`로
  바꿀 수 있다)로 읽기 전용으로 덮는다. compute log와 artifacts는 code-server의 `/opt/dagster/state` 아래에
  저장한다. 운영은 이 경로에 Forest 전용 외부 볼륨을 붙이며, compute log 보존 절차는
  [배포 런북](../runbooks/deployment.md#forest-dagster-compute-로그-보존)을 따른다.
- 옛 `dagster-webserver`·`dagster-daemon`·`dagster-gateway`와 옛 metadata DB의 `dagster-migrate`는
  `profiles: [legacy-dagster]`다. 활성 서비스는 그것에 기대지 않고 그 포트(14003·14004)를 부르지 않는다. 그
  profile로 직접 띄우지 않는다 — 공용 daemon이 같은 schedule을 이미 쏜다(이중 발화).
- 공용 instance의 상한은 Manager `config/dagster-shared/dagster.yaml`이 갖는다 — 이 location 3(옛
  `max_concurrent_runs`), `kortravelforest/run_group` 넷 각 1(옛 값 — 2026-12-11부터 forest는 `fuel`·`realtime`·`reference` 셋만 쓴다.
  5분 실시간 수집·고속도로 분할 정리가 `realtime`을 함께 쓴다. 공용 설정에 `realtime` 상한이 없으면 첫 배포 전에 Manager에 넣어야 한다). 실행 상한은 job tag
  `dagster/max_runtime`이다 — 기본 14400(옛 instance의 4시간), 5분 실시간 수집은 주기에 비례해 짧게(`OP_MAX_RUNTIME_SECONDS`), 기준정보 본문 준비 180(`JOB_MAX_RUNTIME_SECONDS`, `backend/app/dagster/definitions.py`).
  `dagster/priority`는 5분 실시간 수집 10,
  유가·휴게소 유가·본문 준비 5, 나머지 0(공용 큐 전체에서 비교되는 값이라 음수는 두지 않는다). 이 저장소의
  `backend/dagster_home/dagster.yaml`은 legacy-dagster(되돌리기)만 쓴다.
- 등록 작업은 27개, 일정은 기본 24개다. 코드 기본값은 기존 17개가 RUNNING, 새 교통 원천 7개가 STOPPED다. 메뉴 추천 키가 있으면 기존 RUNNING 일정 하나가 추가되어 25개다. 기존 명시 상태를 보존한다.
  최초 공용 전환 시 이력은 새로 시작한다(D1). 옛 metadata DB `kor_travel_forest_dagster`는 30일 보존한다(지금 지우지 않는다).
- 운영 UI(`kor-travel-forest-admin`)는 공용 webserver에 이 location으로 좁힌 이름 붙은 query만 보낸다
  (`packages/kor-travel-forest-admin/frontend/lib/dagster-scope.ts`). 브라우저의 GraphQL 문서는 넘기지 않는다
  — 공용 webserver에는 다른 프로젝트의 run·schedule이 있다. Dagster UI 링크는 공용 gateway의 `forest-dagster` host다.

### 현재 호스트·plane 계약

Forest는 n150의 공용 PG와 공용 Dagster plane을 사용한다([ADR-021](../adr/021-n150-amd64-host.md)). 공용 daemon은 RUNNING을 유지하고
배포 때는 Forest instigator만 일시 중지·복원한다. 배포 스크립트는 webserver workspace에 location이 없으면 거부하므로, 첫 배포 전에
Manager가 workspace에 `kor-travel-forest`(12406)를 먼저 실어 둔다. transport가 전용 plane에서 공용 plane으로 옮긴 기록은 원본
저장소에 있다.
