# 배포 및 실행


## Manager 호스트별 instance 정본 전달

공식 backend/code-server 배포에는 Manager559의 `dagster-instance-config show --json` 계약이
필요하다. 정상 Manager installer의 명시적 prepare·설치를 먼저 완료하고, 외부 Forest가
prepare를 자동 호출하지 않는다. 기존 registry·주소·NVMe·drain·rollback 검사는 계속 적용한다.

`deploy-prod-remote.sh`는 env를 읽은 뒤 다음 명령을 읽기 전용으로 호출한다.

```bash
sudo -n ktdctl dagster-instance-config show --json
```

정확 네 필드 `host`, `max_concurrent_runs`, `path`, `sha256`을 받아 forest target의 host와
맞추고 전체64자리 SHA를 검증한다. 숫자는 Manager가 소유하며 caller가 n150/Odroid 상한을
다시 선언하지 않는다. 설치/미준비/권한·JSON·필드 불일치면 Docker 변경 전에 exit2다.
Manager stdout/stderr·원 env를 오류에 재출력하지 않는다.

얻은 path만 `KOR_TRAVEL_DAGSTER_SHARED_INSTANCE_CONFIG`로 export하고 runtime·cutover·rollback
환경에도 보존한다. 미리 지정한 값이 정본과 다르면 거부한다. Compose의 tracked 기본값은 로컬
호환용이며 공식 배포의 대체 경로가 아니다. trusted 기본 설치 alias는 허용하지만 임의 경로·
부모 이동·개행·보간/volume 구문은 거부한다. Odroid의 content-addressed root 파일은 일반
사용자가 직접 읽거나 복사하지 않으며 Manager CLI가 소유·mode·호스트 bytes/SHA를 검증한다.

긴 build/drain 뒤 실제 up·cutover handoff와 실패 rollback 직전 같은 show 결과인지 재확인한다.
path/SHA/host/max가 달라지면 교체/rollback을 거부하고 운영자가 Manager 상태를 확인한다.
이 재검증이 외부 배포 전체와 Manager installer를 잠그는 보장은 아니다. 기존 lock 범위를
유지하며, 정본 전환은 승인된 순서로 수행한다. 현재 코드의 실제 두 호스트 effective mount·digest
수용은 후속 운영 readback으로 남긴다. 이 문서 갱신만으로 배포·서비스 변경 완료를 뜻하지 않는다.
[설계와 검증 상태](../reports/2026-10-26-manager-host-instance-caller.md).


## 배포 검증 실패와 자동 rollback 범위(2026-10-27, 설계 변경)

`deploy-prod-remote.sh`의 `compose up -d --no-build`는 migrate service가 끝난 뒤에 backend와 code-server를
띄운다. 그래서 그 뒤의 검증 실패 시점에는 후보의 Alembic migration이 이미 적용돼 있을 수 있다. 예전 EXIT trap은
실패 종류를 가리지 않고 code-server만 옛 이미지로 다시 만들었다. migration이 있던 release라면 새 스키마 위에서
옛 수집기가 새 API와 함께 도는 혼합 release가 되었다. 이제 자동 rollback은 다음 두 조건을 모두 만족할 때만 한다.

1. **스키마 불변**: drain 전에 기존 `database_at_release_head`로 운영 DB가 이미 후보의 Alembic head인지
   기록한다. head가 아니면(이번 `compose up`이 migration을 적용하면) 이후 어떤 실패에도 자동 rollback하지 않는다.
2. **code-server 단계 실패**: 실패가 `compose up`, `wait_code_server_health`, `wait_location_loaded`에서 났다.
   code-server와 location 검증을 통과하면 자격을 지운다. 그 뒤 backend `/health`·`release_sha`·frontend 실패는
   code-server rollback으로 고칠 수 없다.

자격이 없으면 trap은 "자동 rollback 없음 … forward-fix" 배너와 원인을 stderr에 크게 내고 exit≠0으로 끝난다.
운영자는 원인을 고친 release로 다시 배포한다(forward-fix). 옛 이미지로 수동 복귀가 꼭 필요하면 스키마 하향
migration 가능 여부를 먼저 확인한다. 하향 없이 code-server만 옛 이미지로 되돌리지 않는다.
`wait_code_server_health`는 Docker health가 실행 중 `starting`인 동안 compose healthcheck의 냉기동 창
(`docker-compose.shared.yml` dagster-code-server의 start_period 600초 + interval 90초 + probe timeout 10초 = 700초)만큼
기다린다. start_period 동안은 start_interval 5초마다 probe하므로 창 안에 뜬 자식은 늦어도 창 끝 뒤 첫 interval probe에서
healthy가 된다. compose 값과 스크립트 값은 `test_code_server_health_wait_matches_the_compose_healthcheck`가 대조한다.
unhealthy·정지 등 다른 상태는 기존 5분 예산이다.
Manager instance 정본 재검증 gate는 rollback 직전에도 그대로다. 외부 운영 controller가 배포를 감싸 직접
rollback을 판단할 때도 같은 두 조건을 따른다. 회귀는 `backend/tests/test_deploy_prod_remote_guard.py`가 실제
스크립트 본문을 stub로 실행해 고정한다.


## T-TRN-01 source 배포 계약(2026-10-17)

아래 entry는 state mount가 없는 legacy core와 관리자 배포에 적용한다. Odroid core의 현재 경로는
[Manager v2 배포](#odroid-forest-dagster-compute-로그-보존)를 따른다. source의 entry는 scripts/deploy-prod.sh --host <IPv4>, scripts/deploy-prod-remote.sh --host <IPv4>, scripts/deploy-forest-admin-prod.sh --host <IPv4>다. env 정본은 .env.prod와 .env.prod.example이며 app dir·project·실행 사용자는 유지한다. 구 env의 실제 개명·배포를 이 PR이 자동 수행하지 않는다. 구 .env.server14와 .env.server14.legacy/.env.server14.shared-dagster-cutover 세 파일은 정확한 exclude로 보존하며 root의 별도 확인 없이 정리하지 않는다.

주소는 필수 인자다. 원격 IPv4에 주소가 있고, sudo -n ktdctl targets validate --json의 targets.forest.host가 가리키는 hosts.<key>.addr와 같으며 호출자가 env를 읽을 수 있어야 한다. Manager PR530 설치 전 hosts 필드가 없거나 sudo/registry 조회가 실패하면 복사·Docker 변경 전에 exit2다. 코드에 허용 주소표나 호스트 기본값을 두지 않는다. 운영 UI도 forest 키를 사용한다.

공식 Manager installer는 backend venv의 ktdctl을 설치하며 전역 /usr/local/bin/ktdctl 진입점까지 만들지는 않는다. 이 계약의 sudo -n ktdctl 조회 전에 root가 정식 설치 경로의 실행 파일과 기존 전역 진입점을 확인한다. 아래 프로비저닝은 전역 경로가 없을 때만 수행하며, 기존 파일·symlink가 있으면 출처를 확인하고 임의로 덮어쓰지 않는다.

    if test -x /opt/kor-travel-docker-manager/backend/.venv/bin/ktdctl &&
       ! test -e /usr/local/bin/ktdctl && ! test -L /usr/local/bin/ktdctl; then
      sudo ln -s /opt/kor-travel-docker-manager/backend/.venv/bin/ktdctl /usr/local/bin/ktdctl
    fi
    sudo -n ktdctl targets validate --json

2026-10-17 root는 최초 CLI 부재 거절을 보존하고 이 root 소유 진입점 준비 뒤 실제 승인/비로컬/env 없음 효과 검사를 각각 exit0/2/2로 확인했다. tracked source와 env 정렬·기존 UI34 수용을 완료했지만 runtime build/recreate는 0이다. 전체 ARM build·새 bundle·첫 full cutover 및 아래 역사적 정책의 정산은 T-TRN-01/02 후속과 T-TRN-03a/04에서 구분한다. Manager530 제품의 실제 설치를 PR530 머지 완료로 해석하지 않는다.

DSN의 loopback11000/DB 이름, 공용 Dagster 버전, location absent 거절·PythonError 재로드 대기, 이 location의 run/worker drain·release lock은 바꾸지 않았다. 최신 사용자 지시에 따라 공용 daemon은 RUNNING을 유지한다. Forest 배포에서는 이 location의 schedule·sensor 원래 상태를 저장한 뒤 일시 중지하고, queued/run과 실제 worker의 자연 종료를 모두 확인한다. 검증된 전환 또는 복구 뒤 원래 instigator 상태를 복원한다. 공용 PG·daemon·다른 테넌트를 함께 재생성하지 않는다.

예전 n150/파일명으로 적힌 아래 절은 당시 이력이다. 현재 명령에는 위 prod entry·--host·.env.prod를 적용하고, 이전 정책 문구·실제 source 배포/ARM/live 수용은 T-TRN-03a/04에서 별도로 정산한다. 현재 source의 tracked-file/효과 검사 적용과 runtime image 재빌드·전체 cutover는 별개다.

### 환경 회전 백업 보존

공식 staging의 `rsync --delete`는 `.env.prod.bak-*`를 전송·삭제 대상에서 제외한다.
키 회전·설정 수정 전에 보관한 운영 백업을 후보 archive의 같은 이름 파일로 덮거나 지우지 않는다.
이 규칙은 `.env.prod.example`까지 보존하는 광범위한 `.env.prod*` 패턴이 아니므로 추적된 예시
설정은 후보 내용으로 갱신한다. 실제 배포 전에는 기존 파일의 bytes·권한·지문을 새로 확인하고,
백업 삭제·키 값 출력·과거 백업으로의 임의 복원은 하지 않는다.

## 현재 Odroid 정본(2026-10-19)

사용자 승인에 따라 현재 대상은 Manager가 지정한 Odroid다. project는
`kor-travel-forest` 하나이며 API12302/web12303/gateway12301/admin12305/CS12306을 사용한다.
앱·이미지·빌드·DB·환경 파일의 실제 장치는 NVMe여야 한다. staging과 공유 checkout 잠금은
`/mnt/media/kor-travel/build/forest` 아래에 두며 이 디렉터리는 digitie 소유0700이다.
상위 디렉터리의 권한을 확대하지 않는다. 부팅 조건을 추가하지 않는다.

앱 `/home/digitie/apps/kor-travel-forest`와 중앙 환경
`/opt/kor-travel-odroid/forest.env`·Manager override를 함께 확인한다.
Dagster code-server의 Odroid 포트는 공용 workspace/Manager registry와 같은 12306이다. 정본
[`forest.override.yml`](../../forest.override.yml)은 release archive에 포함되며, 배포 도구가
`/opt/kor-travel-odroid/forest/forest.override.yml`에 NVMe 저장 여부를 확인해 원자적으로 설치하고
Compose에 명시적으로 추가한다. 렌더된 command와 healthcheck가 모두 12306인지 검증하기 전에는 이미지 빌드나
컨테이너 교체를 시작하지 않는다. 기본 compose의 14005는 n150 호환 기본값으로만 유지한다.
관리자 배포는 같은 project의 gateway/admin 두 역할만 선택하며 다른 역할을 제거하지 않는다.
소비자 export는 GET과 기존 승인 IP/CIDR에 한정하고 빈 설정은 모두 거부한다.
기존 env 보호 exclude를 지우거나 HAProxy를 직접 수정하지 않는다. 공용 daemon RUNNING을 유지한다. DB 조회·worker 확인에 상한을 두고, 배포 시간 초과로 하위 작업의 종료가 불명확하면 pause를 유지한 채 별도 정산한다. 종료를 증명하기 전에 자동 rollback과 정방향 배포를 겹치지 않는다.

### 배포 보류(해제됨): export 503 상태 코드 변경(2026-11-24, PR #277)

**해제(2026-11-25, 소유자 결정)**: Map #1542(e2e7e66, 2026-11-24 11:44Z 머지)가 #1549의 forest 503 code 분류와 "나이 기준 혼합" 정책을 흡수했다. 소유자가 이 보류를 해제했다. #277 이후 릴리스는 일반 절차로 배포한다. 배포 뒤 Map 상태 job metadata에서 503 code가 정책대로(경고 기준 안 초록·넘으면 빨강) 분류되는지 한두 주기 확인한다.

PR #277(export 503 `code`·`Retry-After`)부터의 forest 릴리스는 아래 조건이 서기 전에는 Odroid에 배포하지 않는다.
이 릴리스는 export 경로의 두 가지 500을 503으로 바꾼다 — 일시 DB 불가(`TRANSIENT_DB`)와 T2/T3 snapshot statement
timeout(`EXPORT_PREPARE_TIMEOUT`). Map이 이 503을 초록 건너뜀으로 다루면 DB 장애가 보이지 않는다.

배포 조건은 둘 다다. (1) **Map #1549(forest 503 code 분류·HTTP 층 재시도)가 소유자가 정한 "나이 기준 혼합" 정책과
함께 Map 운영에 배포됐다** — code 있는 not-current 503과 재시도를 다 쓴 `EXPORT_BUSY`·`TRANSIENT_DB`·
`EXPORT_PREPARE_TIMEOUT`에서 직전 세대를 유지하고, 서비스 중인 세대의 **원천 나이**가 데이터셋별 경고 기준(예: 주유소
16시간, 휴게소 유가 8시간, 돌발 20분, 하루 주기 집합 2일, 모두 max_age보다 작음) 안이면 초록, 넘으면 빨강(step 재시도
없음). (2) **Map #1542(상태 적재 job 상류 신호 통일)를 맞출 때 같은 규칙을 유지한다.** #1549가 이미지에 들어 있는 것만으로는
부족하다: 작성된 #1542는 재시도 가능한 실패를 모두(재시도를 다 쓴 busy·일시 DB 불가와 code 있는 not-current 503까지)
초록 `skipped=upstream_not_ready`로 바꾸고 원천 나이가 아니라 적재 나이로만 실패시킨다. 그 상태라면 11월 주유소 export
503 16.6시간은 전부 초록이었다(주유소 max_age 48시간).

배포 전에 Map 운영 이미지와 #1542의 머지 상태를 확인하고, 조건이 서지 않으면 이 릴리스와 그 뒤 릴리스를 보류한다.
`code`·`Retry-After`만 보면 순수 가산이지만 이 보류는 위 상태 코드 변경 때문이다
([ADR-013 개정 2026-11-24](../adr/013-internal-service-exports-for-map.md),
[Map 인계 문서](../map-service-exports-handoff.md#503-사유-code와-retry-after-2026-11-24)).

### 장소 지도 관리·공개 몫(2026-11-24, PR #289)

backend와 관리 웹(forest-admin-web)을 **같은 배포에서**(관리 웹을 backend와 함께 또는 바로 뒤에) 올린다. backend만
새 판정으로 올라가면 옛 관리 웹은 관리 줄 증명(`x-forest-places-lane`)을 보내지 않아 관리 화면이 공개 몫을 쓰고, 관리용으로
남겨 둔 1슬롯은 관리 웹이 올라올 때까지 쉰다(공개 동시 3건). 관리 웹만 먼저 올라가면 옛 backend는 모르는 header를 무시한다.
배포 뒤 backend 로그 `places_admission_configured`에서 `admin_lane=enabled`·`admin_reserved=1`을 확인한다(disabled면
`FOREST_ADMIN_WRITE_TOKEN` 32자 이상인지 본다). 공개 parking-radar 웹(:12303)·두 공개 gateway는 표지를 덮어쓰도록
같은 릴리스에 들어 있다. 확인 절차는 [성능 기준](../architecture/performance.md) "25초 시한과 앞단 30초 여유".

### H1 curl healthcheck — 이미지와 compose를 같은 배포에서(2026-12-12, PR #372)

compose의 새 healthcheck은 `curl` exec이다. **curl이 없는 옛 이미지에 새 compose가 붙으면 건강한 서비스가 unhealthy가 된다.**
운영(odroid) 실측: `fuel-api-gateway`(nginx alpine)·backend 이미지에는 이미 `/usr/bin/curl`이 있고, frontend·forest-admin-web·
**fuel-web**의 지금 이미지에는 없다(`node -e` probe).

- frontend·forest-admin-web: 이 PR의 Dockerfile(정적 `deploy/healthcheck-curl/install.sh`로 curl 설치)로 새 이미지를 만들어 같은
  배포에서 바꾼다.
- **fuel-web**: 별도 Dockerfile이 없다 — `packages/kor-travel-forest-admin/frontend/Dockerfile`을 fuel 빌드 인자
  (`FOREST_FUEL_RELEASE_SHA`·공개 VWorld key 등, `docker-compose.fuel.yml`의 `fuel-web.build`)로 다시 빌드한 **새 검증 이미지**가
  필요하다. 같은 배포에서 `FOREST_FUEL_WEB_IMAGE`를 그 이미지(sha256 고정)로 바꾸고, Manager service release의 `images.yml`
  (manifest 전체 서비스 image overlay — Manager `service_release.py`)에도 같은 digest를 넣는다. compose만 먼저 바꾸면 옛 fuel-web이
  unhealthy가 되고 그 뒤 `depends_on`이 없으므로 다른 서비스는 영향이 없지만 Manager 상태는 실패로 보인다. 이미지만 먼저 바꾸면 옛
  compose의 `node -e` probe가 새 이미지에서도 그대로 돈다(Node 있음) — 그래서 **이미지가 먼저, compose가 같은 배포에서 뒤**다.
- 배포 전 확인: `docker run --rm --entrypoint sh <새 이미지> -c 'command -v curl'`이 `/usr/bin/curl`. 배포 뒤 `docker inspect
  <c> --format '{{json .State.Health}}'` 마지막 로그의 ExitCode 0, 호스트 fork율 비교.
- 1 MiB 상한은 curl ≥ 8.4이거나 응답에 Content-Length가 있을 때만 걸린다(bookworm curl 7.88은 chunked 본문에 적용하지 않는다 —
  그때 상한은 `--max-time`뿐이다).

### 공개 gateway template 변경 반영(2026-11-25, PR #293)

12301 `forest-api-gateway`는 template bind mount라 admin 배포의 `--force-recreate`로 반영된다. 12307
`fuel-api-gateway`는 template을 이미지에 COPY하므로 `scripts/build-images.py`의 `fuel-api-gateway` 역할로 새 이미지를
만들어 `FOREST_FUEL_GATEWAY_IMAGE`를 바꿔야 반영된다(재생성만으로는 옛 template이다). 배포 뒤 temp file 경고 0,
places 동시 상한 거절(`limiting connections by zone`) 평소 0, 메모리 여유를 확인한다. 명령은
[요청 소요 시간 로그 읽기](request-timing-logs.md#배포와-배포-뒤-확인).

### Manager current release 표식(2026-10-28, Manager #568·ADR-60)

현재 실행 이미지의 정본은 Manager의 `/srv/ktdm-releases/current/forest` 표식이다(Manager
`docs/service-current-release.md`). 두 배포 스크립트는 공용 helper
[`scripts/manager-release-pointer.sh`](../../scripts/manager-release-pointer.sh)로 다음을 한다.

- **교체 전**: `sudo -n ktdctl service-release verify forest`가 exit 0이어야 한다. drift(exit 1)·표식 없음·
  `service-release`가 없는 Manager(exit 2)·비밀번호 없는 sudo 불가면 공유 checkout(`deploy-prod.sh`·관리자 배포의
  rsync 전)·override·컨테이너를 바꾸기 전에 멈춘다. `deploy-prod-remote.sh`도 수동 실행에 대비해 다시 본다.
  `prepare-shared-dagster-cutover`와 stage-only는 컨테이너를 바꾸지 않으므로 보지 않는다.
- **forward-fix 예외**: 직전 배포가 검증 뒤 실패해(예: migration 적용 후) 발행되지 않은 이미지가 돌고 있으면
  `ALLOW_RELEASE_POINTER_DRIFT=forward-fix`로 그 고치는 배포만 drift(exit 1)를 넘긴다. 표식 없음·CLI 없음은 넘기지 않는다.
- **health 뒤**: `adopt forest --confirm --replace-current`로 실제 실행 이미지를 새 current로 발행한다.
  adopt는 core·admin 모든 runtime이 Docker `healthy`여야 하므로 방금 재생성한 컨테이너의 `starting` 동안 15초 간격
  16회까지 재시도한다. one-shot `migrate`는 backend 배포가 resolved Compose의 이미지 ID를, 관리자 배포가 현재 표식의
  값을 넘긴다. 발행만 실패하면 배포는 healthy지만 **exit 3**과 다시 실행할 명령을 출력한다(외부 controller는 이것을
  배포 실패로 복구하지 않는다). 다음 배포의 교체 전 검사가 그 drift를 멈춤으로 잡는다.
- 같은 project·서비스 label을 가진 남은 one-off 컨테이너(`compose run`, 진단용 `kt-forest-schema-guard-*` 등)가
  있으면 Manager verify/adopt가 "정확히 하나" 조건으로 거절한다. 배포 전에 지운다.
- `.release-sha`·`.staged-release-sha`·`.forest-admin-release-sha`는 준비·소스 표식으로 그대로 둔다(ADR-60 D6).
  현재 실행 상태는 이 파일들이 아니라 표식의 이미지 ID로 읽는다.

전제: Odroid에 `service-release`를 포함한 Manager가 설치되어 있어야 한다. 표식 수동 등록·되돌리기는
Manager 런북을 따른다.

### 사전 빌드와 공식 staging의 metadata

state mount가 없는 legacy core에서 외부 controller가 일정 중지 전에 빌드를 끝낸 뒤 공식
자식을 호출할 때에는 `deploy-prebuilt` 계약을 사용할 수 있다. backend 자식은 checksum으로 고정한 새
receipt의 세 image ID·전체 release·운영 schema·원본 CS CID·복사 뒤 state fingerprint와
소유 일정 STOPPED·run 다섯 상태·실제 worker를 재검산하고 busy면 대기 없이 거절한다.
관리자 자식은 별도로 두 image ID와 baked 관리자 release를 검산한다. 둘 다 빌드·pull·
마이그레이션을 기동하지 않는다. strict 자식의 자동 CS rollback은 없으며 실제 종료와
새 probe 뒤 부모만 복구를 결정한다. 교체 전에 state가 바뀌어 거절됐으면 과거 복사본을
현재 state 위에 복원하지 않는다.
[정확 입력·receipt 권한·부모 책임·남은 launch 경합](../design/2026-10-27-prebuilt-deploy-handoff.md)을
먼저 따른다. 이 경로의 추가를 운영 배포나 원자적 launch fence 수용으로 간주하지 않는다.

사전 빌드는 가능하면 공식 `DEPLOY_STAGE_ONLY=true`로 준비한 같은 staging과 같은 사용자·파일 metadata를 사용한다. 별도 Python tar 추출의 `filter=data`는 group write를 제거하므로 GNU tar staging과 Git tree/내용이 같아도 COPY 캐시가 달라질 수 있다. 캐시 재사용은 실제 build 로그로 확인하며 동일 tree만으로 단정하지 않는다. BuildKit의 자원 상한과 Docker daemon 이미지 적재의 자원 사용도 구분한다.

실행 중인 배포의 source mode를 바꾸지 않는다. 불필요한 build를 취소해야 한다면 정확한 소유 PID뿐 아니라 공식 script/controller와 BuildKit solve의 종료, 기존 앱/schema 및 instigator 복원을 확인한다. 그 뒤 Manager global lock→Forest release lock 순으로 확보하고 tracked 일반 파일의 hash·실행 비트·경로와 보호 파일 보존을 확인한 경우에만 metadata를 정리한다. 종료가 불명확하면 재시도와 겹치지 않는다.

아래 n150 절과 이전 계획의 당시 미완 항목은 역사다. 최신 수용 증거는
[운영 계약 검증](../reviews/2026-10-19-track2-runtime-contract.md)와
[ARM 관리자 번들 수용](../audits/2026-10-19-admin-bundle-acceptance.md)을 따른다.
ADR accepted 여부는 별도 증거 정산 후 표시한다.

## provider 자격증명 암호화 key 배치(#422, 2026-12-18)

- 앱(API·Dagster code-server)은 컨테이너 안 `FOREST_CREDENTIAL_ENCRYPTION_KEY`(common `credential_key_env_name("FOREST_")`)를 읽는다.
  운영 값의 정본 위치는 odroid 공용 `/opt/kor-travel-odroid/.env`(root 0600)의 `KOR_TRAVEL_FOREST_CREDENTIAL_ENCRYPTION_KEY`다.
- compose `environment:`(backend·dagster-code-server)가 `${KOR_TRAVEL_FOREST_CREDENTIAL_ENCRYPTION_KEY:-${FOREST_CREDENTIAL_ENCRYPTION_KEY:-}}`로
  매핑한다. 서비스에 `env_file`이 없으므로 이 전달이 있어야 컨테이너에 닿는다. 새 이름이 없으면 `forest.env`·`.env.prod`의 옛 이름으로
  대체한다(이전 릴리스 동안만).
- `scripts/deploy-prod-remote.sh`와 odroid `bringup.sh`는 공용 `.env`에서 **이 한 줄만** 읽어 compose 명령의 셸 env로 준다.
  공용 `.env` 전체를 `--env-file`로 넘기지 않는다(`KT_OPS_*` 등 다른 이름이 섞인다). 값은 출력·로그·runtime env 사본에 남기지 않는다.
- **키를 새로 만들지 않는다** — DB 암호문은 이 값으로 만들어졌다. 옮길 때는 같은 값을 파이프로만 옮기고 env 파일 3종을 백업한다.
  절차·확인·다음 릴리스의 옛 이름 제거는 [계획](../plans/credential-key-naming-alignment.md).
- 키가 없거나 틀리면: 없음 → 키 저장 503 + 저장된 키는 비어 있음(env·표본으로 대신하지 않음), 틀린 목록 → 기동 실패.
  교체는 common AC-16 4단계(`python -m app.services.runtime_settings rotate`).

## Odroid 배포 전후 Forest pause·drain·restore(T-DEPLOY-02, 2026-11-30)

Manager `apply-core-candidate forest`는 receipt의 `instigators`와 비교해 Forest schedule·sensor가 모두 STOPPED이고
나머지 테넌트는 그대로인지, Forest active run(`NOT_STARTED`·`QUEUED`·`STARTING`·`STARTED`·`CANCELING`, 출처 불명 포함)과
code-server worker가 0인지 **검사만** 한다(교체 전과 새 code-server 기동 뒤 두 번). 멈추고 되돌리는 일은 배포 담당이
[`scripts/dagster-forest-quiesce.py`](../../scripts/dagster-forest-quiesce.py)로 한다(소유자 결정 2026-11-30).
운영 호스트에서 `digitie`로(빌드 폴더 0700·`docker exec` 필요, 권한을 넓히지 않는다) `python3`(표준 라이브러리)로 돌리고 공용
webserver loopback GraphQL(`127.0.0.1:11002`)만 쓴다. 공용 daemon은 RUNNING 그대로 둔다. 스크립트는 승인된 release source
clone(`apply-core-candidate --source-clone`에 넘기는 디렉터리)의 것을 쓴다.

**쓸 수 있는 조건**: 새 release의 Forest schedule·sensor **집합이 운영과 같아야** 한다. Manager 사후 검사는 receipt와 키 집합을
그대로 비교하므로, 추가·삭제가 있으면 교체 뒤 검사에서 거절된다. 새로 생긴 기본값 RUNNING instigator는 restore 전에 돌기
시작한다. 집합이 바뀌는 release는 이 절차로 배포하지 않고 따로 정산한다.

**2단계 drain(2026-12-03부터 기본).** 전에는 `pause`(전부 정지) 뒤 긴 run을 기다려, 2시간짜리 run 하나가 남으면
5분 주기 공항·고속도로 수집이 30~90분 끊겼다(2026-12-03 실측: 5분 주기 schedule 공백 11/11이 배포 교체와 겹침). 이제
긴 run을 기다리는 동안에는 짧은 주기 schedule을 멈추지 않는다. code-server 교체가 run worker(컨테이너 안 프로세스)를
죽이므로 마지막에 모두 멈추고 비우는 것은 그대로다 — 모두 멈춘 시간만 짧아진다.

```bash
SRC=<승인된 release source clone>
Q="python3 $SRC/scripts/dagster-forest-quiesce.py"
S=/mnt/media/kor-travel/build/forest/quiesce-$(date -u +%Y%m%dT%H%M%SZ).json   # NVMe, 배포마다 새 파일
ls /mnt/media/kor-travel/build/forest/quiesce-*.json   # 앞선 배포가 남긴 snapshot이 있으면 그것으로 restore부터
# 0. 다른 배포 도구와 겹치지 않는다(스크립트도 snapshot·pause-long·pause에서 같은 검사로 거절한다).
pgrep -af 'apply-when-ready|rollout\.py' && echo "중단: 다른 배포 도구가 돈다"
systemctl list-units --no-legend --plain 'codex-*'      # 출력이 있으면 중단
$Q status
$Q snapshot --out "$S"          # 원래 상태. $S 경로를 배포 기록에 바로 적는다. 원래 STOPPED가 있으면 --expect-stopped NAME
# 1단계 — 긴 것만 멈추고 긴 run을 기다린다. 5분 주기(연속 tick 간격 15분 이하) schedule은 계속 돈다.
$Q pause-long --snapshot "$S"   # 멈춘 것·계속 도는 것을 출력한다
$Q drain-long --snapshot "$S"   # 기본 상한 3시간, 30초 간격. 상한을 넘어도 짧은 주기는 돌고 있다(종료 3)
# 2단계 — 나머지까지 멈추고 짧은 run을 비운다. 여기부터 교체·restore까지가 "모두 멈춘" 창이다.
$Q pause --snapshot "$S"
$Q drain --snapshot "$S" --timeout 600
#   receipt의 instigators 값: python3 -c 'import json,sys;print(json.dumps(json.load(open(sys.argv[1]))["instigators"]))' "$S"
#   apply-core-candidate --dry-run → --confirm   (빌드·이미지 적재는 1단계 전에 끝내 둔다)
$Q restore --snapshot "$S"
```

- `pause-long`은 이 location의 RUNNING instigator 중 다음만 남기고 멈춘다(출력에 남긴 것·멈춘 것이 나온다).
  - **연속 tick 간격이 `--short-max-minutes`(기본 15) 이하인 schedule** — forest에서는 5분 실시간 수집(`realtime_collection_job`, 공항·고속도로).
  - **그 schedule들의 job만 겨누는 sensor, run을 내지 않는 sensor** — 5분 수집을 지키는 `forest_worker_recovery`(회수, 겨누는
    job 없음)·`forest_infra_retry_realtime_collection_job`가 자동으로 남는다.
    긴 job을 하나라도 겨누는 sensor(`forest_infra_retry_rest_area_*`, address refresh)는 멈춘다 — 1단계 동안 긴 run을 다시
    띄우면 대기가 끝나지 않는다.
  - `--keep NAME`(여러 번). 없는 이름·schedule과 sensor에 같은 이름이 있는 경우는 거절(종료 2), 이미 STOPPED면 경고만 한다.
  다른 테넌트는 건드리지 않고, snapshot 뒤 바뀐 것이 있으면 아무것도 바꾸지 않고 거절한다.
- `drain-long`은 이 location(또는 출처 불명)의 active run 중 **짧은 job**(지금 RUNNING인 schedule의 job)이 아닌 run이 0이
  되기를 기다린다. instigator가 아니라 job으로 가른다 — 남겨 둔 sensor가 낸 run이라도 긴 job이면 기다린다. job을 모르는 run,
  손으로 띄운 긴 job run도 기다린다. 상한을 넘으면 종료 3 — 짧은 주기는 계속 돌고 있으므로 급할 것이 없다. 다시 `drain-long`
  하거나 배포를 접고 `restore`한다.
- **종료 코드 2는 멈춤 신호다**(snapshot 뒤 instigator drift, 잘못된 `--keep`, code-server 불일치, GraphQL 오류). 다음 단계로 가지
  말고 원인을 본 뒤 `restore`로 되돌린다(1단계 중이면 멈춘 긴 instigator가 그대로 멈춰 있다).
- 2단계 `drain` 상한은 짧게(600초) 둔다. 짧은 run이 그 안에 끝나지 않으면(걸린 run) 모두 멈춘 채 오래 기다리지 말고 `restore`로
  되돌린 뒤 원인을 본다.
- **빌드·이미지 적재·dry-run은 1단계 전에 끝낸다.** 모두 멈춘 창에 넣으면 그만큼 5분 주기 공백이 길어진다.
- 같은 스크립트를 같은 공용 plane의 weather location에도 쓴다(`--location kortravelweather_dagster.definitions
  --code-server kor-travel-weather-dagster-code-server-latest`) — 절차는 weather 저장소 `docs/runbooks/odroid-deploy-drain.md`.
  기본 location이 아니면 `--code-server`가 **필수**다(기본 forest 컨테이너로 worker를 보면 drain이 거짓 통과한다). snapshot이
  code-server를 적어 두고, 다른 값으로 부른 drain·check·restore는 거절한다.
- 옛 순서(`pause` → `drain`)도 그대로 동작한다. 긴 run이 없음을 `status`로 확인했다면 1단계를 건너뛰어도 된다.

- `snapshot`은 이미 파일이 있거나, STOPPED 집합이 `--expect-stopped NAME`(여러 번) 목록과 **정확히** 같지 않으면 거절한다
  (옛 `--allow-stopped`는 없앴다 — 무엇이든 받으면 앞선 pause 잔재를 원래 상태로 굳힌다). 2026-12-03 forest는 원래 STOPPED가
  없다(옵션 없이). 명시 STOPPED는 앞선 배포의 pause 잔재일 수 있고, 기본값 STOPPED는 새 release가 기본값을 바꾸면 교체 직후 돈다.
- **다른 배포 도구와 절대 함께 돌리지 않는다.** Codex의 `apply-when-ready.sh`·`rollout.py`(와 `codex-*` systemd unit)는 자체
  pause→drain→restore를 한다. 둘이 겹치면 한쪽이 다른 쪽의 pause를 "원래 상태"로 저장하거나 상대가 멈춘 것을 되살린다.
  `snapshot`·`pause-long`·`pause`는 `pgrep -af 'apply-when-ready|rollout\.py'`·`systemctl list-units 'codex-*'`에 무엇이 있거나
  확인할 수 없으면 거절한다(종료 2). `drain`·`check`·`restore`는 막지 않는다(사고 중에도 되돌릴 수 있게).
- `drain-long`이 drift·오류로 끝나면 `RESTORE REQUIRED`를 출력한다 — 1단계 pause가 남아 있으니 원인을 본 뒤 `restore`.
- `pause`는 snapshot 뒤 다른 테넌트나 Forest 상태가 바뀌었으면 아무것도 바꾸지 않고 멈춘다(Manager 검사도 거절한다).
  일부만 멈춘 뒤 다시 실행해도 된다. 끝나면 다시 읽어 기대 상태인지 확인한다.
- `drain`은 webserver·docker 일시 실패를 상한 안에서 다시 시도한다. 상한을 넘으면 종료 코드 3으로 끝나고 **pause를 유지한다** —
  원인을 본 뒤 다시 `drain`하거나 배포를 접고 `restore`한다. QUEUED run도 기다린다(공용 daemon이 꺼내 실행하고 끝낸다).
- `restore`는 원래 코드 기본값을 따르던 instigator는 reset으로 기본값 추종에 돌리고, 명시 RUNNING은 start, 명시 STOPPED는 그대로
  둔다. 하나가 실패해도 나머지를 끝까지 되돌린 뒤 종료 코드 2로 알린다. 집합이 snapshot과 다르면 되돌릴 수 있는 것은 되돌리고
  2로 끝난다. 다시 실행해도 안전하다.
- **실패 처리**: `--confirm`까지 간 apply는 성공이든 rollback이든 끝난 뒤 반드시 `restore`한다. Manager가
  `rollbackDeferredForQuiet=true`로 rollback을 미뤘으면 run·worker가 스스로 끝나 rollback이 마무리될 때까지 pause를 유지하고,
  그 뒤 `restore`한다. 배포를 시작하지 않고 접을 때도 `restore`한다.
- `check`는 Manager와 같은 조건을 한 번 본다(0 통과, 1 미통과, 2 오류).
- snapshot 파일에는 비밀이 없다(instigator 이름·상태). 배포 기록과 함께 두고 git에는 넣지 않는다.

## 고속도로 이력 유일 키·원본 열·하루 분할 배포(창 B·C0·C1·C2, 2026-12, PR #349·#350·#351)

**전제·이미지**

| 이미지 | 빌드 기준 | 쓰는 창 |
|---|---|---|
| IMG54 | `5835aa81`(#349 머지, alembic head 0054) | B |
| IMG55 | `4e262235`(#350 머지, head 0055) | C0 |
| IMG57 | #351 머지 commit(head 0057) | C1·C2 |

창 B 이미지는 **main HEAD가 아니라 `5835aa81`**로 빌드한다. main HEAD는 이미 0055라서 그 이미지로 migrate하면 0055까지 한 번에 올라간다.

| 창 | 내용 | 수집 | 시간 | 디스크 | 롤백 |
|---|---|---|---|---|---|
| **A** | #345(0053)·#346·#347·#348 | 계속 | 수 분 | −1.4 GB | 0053 새 인덱스 DROP CONCURRENTLY + stamp 0052 |
| ≥24 h | `collection_runs` seq_scan, 고속도로 INSERT 행당 WAL·FPI(`kor_travel_geo`의 `pg_stat_statements`, forest dbid) | | | | |
| **B** | IMG54: 0054 유일 키 CIC | 계속. CIC 중 backend 재시작 금지 | 40~120분 | 정점 +7 GB → 순 −0.5~−2 GB | stamp 0053 |
| ≥24 h | wal_bytes/rows 목표 약 1.5 KB(기준 6.95 KB), wal_fpi/rows(기준 0.89) | | | | |
| **C0** | IMG55: 0055 열 삭제 | 짧은 quiesce(고속도로) | 수 초(잠금 재시도 최대 약 4분) | 0 | downgrade 0054(빈 열, 즉시) |
| **C1** | IMG57로 0056만 **온라인**: CHECK NOT VALID + VALIDATE | 계속. quiesce 없음 | 10~40분(heap 26 GB 한 번 읽기) | 0 | downgrade 0055(CHECK 삭제, 즉시) |
| **C2** | IMG57: 0057 전환 + `deploy-prebuilt` | **forest 수집기 전부** 짧은 quiesce(FK 삭제가 `collection_runs`를 잠근다) | 수 초 + 잠금 재시도 | −248 MB | 아래 롤백 |

**C0**
1. `alembic_version` = `0054_highway_uq_time_first`인지 확인한다.
2. PR #350 본문의 전수 대조를 돌린다. 실행 응답이 없는 관측 0, NULL 0이어야 한다.
3. quiesce(`pause-long`→`drain-long`→`pause`→`drain`) → IMG55 one-shot `migrate` → `deploy-prebuilt` → restore.

**C1 — C0 직후 언제든, 수집은 계속 돈다**
1. `docker compose -f docker-compose.shared.yml run --rm migrate alembic upgrade 0056_highway_partition_bound`를 **IMG57로** 실행한다.
2. VALIDATE 진행은 `pg_stat_activity`로 본다. 그동안 backend·code-server를 재시작하지 않는다.
3. 끝나면 `alembic_version` = `0056_highway_partition_bound`이다. 이미지는 아직 IMG55 그대로이고, 0055 코드는 0056 schema와 호환된다.
   - 다만 backend 시작 검사는 head가 같아야 하므로 C1과 C2 사이에 backend를 재시작하지 않는다.

**C2 — C1에서 48시간 안**(T는 C1에서 72~96시간 뒤 UTC 자정, 0057은 T가 1시간 안이면 다시 검증한다)
1. `SELECT pg_get_constraintdef(oid), convalidated FROM pg_constraint WHERE conname='ck_highway_traffic_snapshots_legacy_bound'` 결과가 검증됐고 T가 미래여야 한다.
2. **forest 수집기 전부** quiesce(`pause-long`→`drain-long`→`pause`→`drain`)
3. IMG57 one-shot `migrate`(0057) → 곧바로 `deploy-prebuilt` → restore.

**실패 처리**
- `55P03`(잠금 재시도 소진)이나 "전환 시각이 너무 가깝다" 예외면 그대로 다시 실행한다. 0057의 단계는 멱등이고 전환은 원자적이다.
- 전환 전 확인 예외("정의가 기대와 다르다" / "FK가 남았다")면 멈추고 원인을 본다. 이름 변경 전에 멈추므로 상태는 그대로다.
- C2를 48시간 안에 못 하면 `ALTER TABLE highway_traffic_snapshots DROP CONSTRAINT ck_highway_traffic_snapshots_legacy_bound`(즉시) + `alembic stamp 0055_highway_drop_raw_item`으로 풀고 C1부터 다시 한다. **T가 지나면 수집 INSERT가 실패한다.**

**배포 뒤 확인**
- 분할 목록: `SELECT c.relname, pg_get_expr(c.relpartbound,c.oid) FROM pg_inherits i JOIN pg_class c ON c.oid=i.inhrelid WHERE i.inhparent='highway_traffic_snapshots'::regclass` 결과가 legacy와 7일치 분할이어야 한다.
- 고속도로 run metadata: `traffic_out_of_range_rows`·`traffic_expired_rows`가 0이어야 한다. 부분 성공(격리)이면 분할 유지 실패다.
- 다음 날 04:20의 첫 `highway_retention_job`: `created_partitions`, `deleted_raw_responses`(첫날 약 1,700개·약 330 MB).
- T+1일: `legacy_autovacuum_disabled=true`.
- T+35일: `dropped_partitions`에 legacy가 나온다(약 33~37 GB 회수).

**롤백(C2 뒤) — downgrade가 아니라 stamp**

downgrade는 모든 분할의 행을 한 표로 옮기는 동안 표가 잠기므로 운영 롤백이 아니다. 대신:
1. 하루 분할마다 `CREATE INDEX CONCURRENTLY ON highway_traffic_snapshots_pYYYYMMDD (id);`를 만든다. 0055 코드는 id로 UPDATE한다. legacy에는 기본키가 있다.
2. `CREATE TABLE highway_traffic_snapshots_default PARTITION OF highway_traffic_snapshots DEFAULT;`를 만든다. 0055 코드에는 분할 유지 job이 없어, 미리 만든 7일이 지나면 INSERT가 실패한다.
3. `alembic stamp 0055_highway_drop_raw_item` → IMG55.

**다시 앞으로 갈 때**: retention job·IMG57을 다시 켜기 **전에**, default 분할의 행을 해당 날짜 분할로 옮기고 default를 떼어(DETACH) 지운다. default 분할이 있으면 새 분할 ATTACH가 default를 훑고, 겹치는 행이 있으면 실패한다.

## 쓰기 전용 인덱스·FK·중복 원본 열 정리 배포(0059, 2026-12, PR #367)

> 운영 반영은 0060·0061과 함께 한다 — 아래 [0059·0060·0061 묶음 배포](#deploy-0059-0061) 절차를 따른다. 이 절은 0059 단계의 내용·잠금·확인 항목이다.

0059는 단계마다 따로 commit한다(인덱스는 CONCURRENTLY, FK·열 삭제는 순간 잠금, 문장마다 잠금 5초 × 24회 재시도 — 55P03·40P01).
마지막 단계 `CLUSTER fuel_price_snapshots`(+ `ANALYZE`)만 길다: 운영 542만 행·heap 5.9 GB를 다시 쓰는 동안 **`fuel_price_snapshots`만**
ACCESS EXCLUSIVE(가격 이력 export·통계 부분집계·유가 수집이 기다린다. 다른 표는 잠그지 않는다). 로컬 188만 행 7초 → 운영 수십 초~수 분 예상.
디스크는 새 heap(약 0.6 GB)·인덱스만큼 잠깐 더 쓰고 끝나면 약 5 GB 줄어든다.

**옛 이미지와 섞이면 안 된다**: 옛 유가 저장은 지운 `raw_item_json`을 쓰므로 migrate 뒤 옛 이미지로 유가를 돌리면 실패한다. 옛 backend의
시작 검사(`init_database`)도 head 0059를 거부한다. 그래서 migrate와 이미지 교체 사이에 수집이 돌지 않게 전부 멈춘다.

1. 유가 수집(`forest_dagster_fuel`, 하루 2회·약 84분)이 돌고 있지 않은 시각을 고른다(`collection_runs`에 `status='running'`인 fuel 실행 0).
2. **forest 전부 quiesce**: `pause`→`drain`(`pause-long`만으로는 안 된다 — #366 뒤 5분 `realtime_collection_job`이 돌발·영수증·실행 행을 쓴다).
   공항 주차·실시간 수집은 quiesce부터 restore까지 비며(보통 수 분, CLUSTER가 길면 그만큼), 다음 실행이 따라잡는다.
3. 새 이미지 one-shot `migrate`(0059) → 곧바로 `deploy-prebuilt` → restore.
4. 실패 처리: 잠금 재시도 소진(55P03)·중단이면 그대로 다시 실행한다(모든 단계 멱등, 실패한 CONCURRENTLY가 남긴 INVALID 인덱스는 다음
   실행이 지우고 다시 만든다). CLUSTER 단계에서 끊겼으면 표는 그대로(옛 heap)이고 다시 실행하면 CLUSTER부터 한다.

**배포 뒤 확인**
- `SELECT pg_size_pretty(pg_relation_size('fuel_price_snapshots'))` 약 0.6 GB, 인덱스 4개.
- 다음 유가 수집 두 번 뒤 `pg_stat_user_tables`의 `fuel_latest_prices` `n_tup_hot_upd / n_tup_upd` 증가분이 90% 이상.
- `kor_travel_geo`의 `pg_stat_statements`(forest dbid): `raw_api_responses` 대상 영수증 조회 평균 36 ms → 1 ms 미만.

**롤백** — 반드시 **downgrade 0058 뒤에** 옛 이미지(옛 backend는 0059를 거부한다):
1. forest 전부 quiesce(`pause`→`drain`).
2. 새 이미지로 `alembic downgrade 0058_highway_current_set`. 인덱스 다섯 개를 542만 행에 CONCURRENTLY로 되살리므로 수 분 걸린다(잠금은 짧다).
   FK는 NOT VALID로 돌아오고 `raw_item_json`은 빈 열로 돌아온다(지운 값은 없다).
3. 옛 이미지 `deploy-prebuilt` → restore.

<a id="deploy-0059-0061"></a>
## 0059~0062 묶음 배포(2026-12, PR #367·#369·#370)

> **2026-12-12 운영 반영 완료**(odroid head 0062 — T4 적대 리뷰 읽기 전용 확인). 0063은 아래 [0063 단독 배포](#deploy-0063) 절을 따른다.

운영은 0058이고 지금 도는 이미지는 0058 시절 코드다(시작 검사 `init_database`가 0058이 아닌 head를 거부한다). 다음 배포는 0059·0060·0061·0062를
**한 번에** 올린다. 각 버전의 내용·잠금은 위 0059 절과 아래 요약을 따른다.

- 0059: 단계마다 따로 commit(CONCURRENTLY 인덱스·순간 잠금 DDL), 마지막 `CLUSTER fuel_price_snapshots`가 길다(수십 초~수 분).
- 0060: `fuel_statistics_points`(3만 행) 한 표 짧은 ACCESS EXCLUSIVE — `fuel_station_id` generated 열 추가(표 다시 쓰기·인덱스 재생성),
  기본키 재생성, 세대 인덱스 둘 삭제. 1초 안팎, 잠금 5초 × 24회 재시도. 열은 DB가 계산하므로 채우기·빈 구간이 없다.
- 0061: 빈 표 `reference_export_revision_memos` 생성.
- 0062: 주차 분석 누적 집계 — 작은 파생 표 여섯 개·`analytics_caches.payload_digest`, `parking_snapshots` trigger 네 개(생성이
  SHARE ROW EXCLUSIVE를 순간 잡는다, 잠금 5초 × 24회 재시도), 전체 재구성 표지 한 행. 수 초. 아래 "주차 분석 누적 집계" 절.

**버전 표지**: `alembic/env.py`는 `transaction_per_migration=True`다 — 버전마다 그 버전의 `alembic_version` 갱신과 함께 commit한다. 예전처럼
한 transaction이면 0060·0061이 실패할 때 0059 표지까지 되돌아가 다시 실행하면 0059(CLUSTER 포함)를 처음부터 반복했다. 지금은 실패한
버전 바로 앞에서 멈춘다(로컬 재현: 0061을 일부러 실패시키면 표지는 0060).

절차:

1. 유가 수집(`forest_dagster_fuel`, 하루 2회·약 84분)이 돌고 있지 않은 시각을 고른다(`collection_runs`에 `status='running'`인 fuel 실행 0).
2. **forest 전부 quiesce**: `pause`→`drain`. head가 0062가 되고 새 이미지가 뜰 때까지 유지한다 — 0059 뒤 옛 이미지의 유가 저장은
   지운 `raw_item_json`을 쓰므로 실패하고, 옛 backend는 새 head에서 시작하지 못한다.
3. 새 이미지 one-shot `migrate`(0059 → 0060 → 0061 → 0062) → 곧바로 `deploy-prebuilt` → restore.
4. **실패·중단 시 다시 실행**: `SELECT version_num FROM alembic_version`으로 어디까지 올라갔는지 본 뒤 같은 `migrate`를 다시 실행한다
   (quiesce는 유지). 이미 표지된 버전은 다시 하지 않는다. 0059 안에서 끊겼으면 0059만 처음부터 다시 하며 모든 단계가 멱등이다
   (CLUSTER가 끝나지 않았으면 표는 옛 heap이고 다시 CLUSTER한다). 0060·0061·0062는 각각 한 transaction이라 반쯤 된 상태가 없다.
   잠금 재시도 소진(55P03)은 그대로 다시 실행한다.

**배포 뒤 확인**
- 0059 절의 확인 항목(유가 원본 크기·HOT 비율·영수증 조회 평균).
- `pg_indexes_size('fuel_statistics_points')` 수 MB(전 205 MB), 인덱스 2개(`fuel_statistics_points_pkey`, `ix_fuel_statistics_points_bbox`),
  `SELECT count(*) FROM fuel_statistics_points WHERE source = 'opinet_browser' AND fuel_station_id IS NULL` = 0.
- 하루 뒤 `kor_travel_geo`의 `pg_stat_statements`(forest dbid): `INSERT INTO fuel_statistics_points` 호출이 게시당 수십 회,
  `encode(sha256(...string_agg` 문장 호출이 5분마다가 아니라 입력이 바뀔 때만 늘어난다, 등급 문장
  (`JOIN fuel_stations ON fuel_stations.id = fuel_statistics_points.fuel_station_id`) 평균 1초 미만.
- 0062: 아래 "주차 분석 누적 집계" 절의 확인 항목.

**롤백** — 지금 이미지(0058 시절)로 돌아가려면 반드시 **0058까지 downgrade한 뒤** 옛 이미지:
1. forest 전부 quiesce(`pause`→`drain`).
2. 새 이미지로 `alembic downgrade 0058_highway_current_set`. 0062(trigger·파생 표·열 삭제, 수 초) → 0061(표 삭제) → 0060(짧은 잠금, 예전 기본키·인덱스 둘, 열 삭제) → 0059(0059 절
   롤백 — 인덱스 다섯 개 CONCURRENTLY, 수 분)를 차례로 되돌린다. 버전마다 commit하므로 중간에 끊기면 그 자리에서 다시 실행한다.
3. 옛 이미지 `deploy-prebuilt` → restore.

**기준정보 입력 revision 공유 memo(0061)를 비워야 할 때** — memo 키는 0043 trigger가 올리는 입력 카운터다. trigger를 지나친 쓰기
(`session_replication_role = replica`, 꺼진 trigger, trigger 없이 데이터만 넣는 복원·수동 수정) 뒤에는 카운터가 그대로라 옛 revision을
돌려줄 수 있다(코드는 trigger가 모두 켜져 있고 `session_replication_role = origin`일 때만 memo를 읽고 쓴다 — 지나친 쓰기가 이미 끝난
뒤는 알 수 없다). 그런 작업 뒤에는 `TRUNCATE reference_export_revision_memos`를 하고 API를 재시작한다(프로세스 memo도 같은 키다).
표를 비우는 것은 안전하다 — 다음 계산이 다시 채운다. `pg_restore --clean` 전체 복원은 카운터·memo·원본이 같은 시점이라 필요 없다.

<a id="deploy-0062"></a>
## 주차 분석 누적 집계(0062, 2026-12, PR #370)

> 운영 반영은 위 [0059~0062 묶음 배포](#deploy-0059-0061)로 했다(2026-12-12). 이 절은 0062 단계의 내용·첫 갱신·확인 항목이다.

0062는 파생 표 여섯 개(`parking_analytics_*`)·`analytics_caches.payload_digest`를 만들고 `parking_snapshots`에 문장 단위 trigger 네 개를
건 뒤 전체 재구성 표지 한 행을 넣는다. 원본은 건드리지 않는다. 파생 표는 같은 이름이 있으면 먼저 지우고 만든다(0062 이전 덤프를 복원한
뒤 남은 표가 있어도 다시 migrate가 실패하지 않는다).

**첫 갱신**: 배포 뒤 첫 공항 갱신 한 번이 최근 22일 원본으로 누적 집계를 채운다. 주차장마다 한 문장씩 읽어 수집 엔진 문장 상한(60초)에
닿지 않게 한다. 운영 추정 30~120초(odroid 부하 약 400에서 같은 범위 원본 조회 5.1초 실측, 로컬 47만 행 8.6초·DB 2.8초) — 공항 op 상한
900초 안. 실패하면(문장 상한 등) 그 갱신은 예전처럼 원본 21일로 계산하고 결과 metadata에 `analytics_rollup_fallback: sync_failed`를 남기며,
표지는 그대로라 다음 갱신이 다시 한다.

**대체 경로**: 누적 집계를 믿을 수 없으면 갱신은 원본으로 계산하고(`analytics_rollup_fallback`) 표지를 전체 재구성 표지 하나로 줄인다 —
trigger 네 개 중 하나라도 없거나 꺼짐(`tgenabled <> 'O'`)·갱신 세션이 `session_replication_role <> origin`(`trigger_untrusted`),
시간대 오프셋이 정시 단위가 아님(`timezone_unsupported`). trigger 정의 지문(pg_trigger xmin)이 직전 갱신과 다르면(꺼졌다 켜짐 등) 전체 재구성한다.

**trigger를 지나친 쓰기 뒤에는 재구성 표지를 넣는다**: 다른 세션의 `session_replication_role = replica` 쓰기, trigger 없이 데이터만 넣는
복원, `parking_snapshots`를 직접 고친 뒤에는 갱신이 그 변경을 알 수 없다. 그런 작업 뒤에는
`INSERT INTO parking_analytics_dirty (parking_lot_id) VALUES (NULL);`. 0062 이전 덤프를 복원한 뒤(trigger가 없어지고 alembic이 0061 이하로
돌아간다)에는 다시 `migrate`하면 표지가 들어간다. `pg_restore --clean` 전체 복원(같은 시점의 원본·파생 표·표지)은 따로 할 일이 없다.

**배포 뒤 확인**
- 첫 공항 run 결과 metadata `analytics_cache_count` 232(공항 14·주차장 44 × 4), `analytics_rollup_fallback` 없음. 다음 run부터 갱신 시간 감소.
- `kor_travel_geo`의 `pg_stat_statements`(forest dbid): `row_number() OVER (PARTITION BY parking_snapshots.parking_lot_id ...)` 공항별 21일
  원본 조회가 run마다 14회 → 0회(바뀐 범위 조회와 요일×시간 창 앞 조각만 남는다), 갱신 첫머리 `analytics_caches` 전체 SELECT 평균
  1,133 ms → 수 ms(payload를 읽지 않는다).
- `SELECT count(*) FROM parking_analytics_dirty`가 수집 사이에 주차장 수 안팎(쌓이면 lock 경합으로 갱신이 계속 건너뛰는 것).
- 관리 화면 홈 사전집계 경보(`kortravel/analytics-refresh`) `ok`.

**0062만 되돌리기**(0059~0061은 둔다): forest 전부 quiesce → 새 이미지로 `alembic downgrade 0061_reference_revision_memos`(head가 0063이면 0063 downgrade가 먼저 함께 돈다; trigger·함수·
파생 표·열 삭제, 수 초) → 0061 시절 이미지. 0058 시절 이미지로 돌아가려면 묶음 배포 절의 롤백(0058까지)을 따른다.

<a id="deploy-0063"></a>
## 0063 단독 배포 — 7일 시계열 칸 표 읽기(2026-12, T4, PR #374)

운영은 0062(2026-12-12 배포)이고 지금 도는 이미지는 0062 시절 코드다. 0063은 **혼자** 올라간다.

**내용**(원본은 건드리지 않는다, 각 단계 수 초):
- 파생 표 `parking_analytics_airport_slots`(공항 × 10분 칸 합계)를 만들고 **지금 주차장 칸에서 바로 채운다**(`INSERT ... SELECT ... GROUP BY`,
  운영 주차장 칸 약 12만 7천 행). 전체 재구성 표지는 넣지 않는다.
- `parking_analytics_rollup_state`(한 행)에 `synced_at`·`lot_count`·`lot_id_sum` 열(잠금 10초 상한).
- 새 코드: 사전집계 payload에 생성 시각을 넣지 않고(응답의 `generated_at`은 행을 쓴 시각 `updated_at`), 누적 집계 경로의 7일 시계열 행에는
  항목을 저장하지 않는다 — 읽는 쪽이 행의 `updated_at`과 `synced_at`이 같고 주차장 지문이 같을 때 칸 표에서 만든다(data-model.md "7일 시계열을
  읽을 때 칸 표에서"). 새 코드의 첫 갱신은 `synced_at`이 비어 있으므로 공항 칸 합계를 주차장 칸에서 통째로 다시 만든다(migrate와 새 이미지
  사이에 옛 코드 갱신이 주차장 칸만 바꿨어도 맞춘다 — 결과 metadata `rollup.airport_slots_backfilled: true`, 한 번).

**왜 quiesce하나**: migrate 뒤 옛(0062) backend는 시작 검사(`init_database`)가 새 head를 거부하고, 이미 떠 있는 옛 backend도 새 코드가 쓴
항목 없는 시계열 행을 읽으면 응답 검증에서 500이 난다(옛 코드는 `items`·`generated_at`이 payload에 있다고 본다). 옛 공항 갱신이 그 사이 돌아도
데이터는 망가지지 않는다(위 첫 갱신이 맞춘다).

절차:
1. **forest 전부 quiesce**: `pause`→`drain`(공항 수집 run 0).
2. 새 이미지 one-shot `migrate`(0062 → 0063) → 곧바로 `deploy-prebuilt` → restore.
3. 실패·중단 시: `SELECT version_num FROM alembic_version`을 본 뒤 같은 `migrate`를 다시 실행한다(0063은 한 transaction — 반쯤 된 상태가 없다).
   잠금 시간 초과는 그대로 다시 실행한다.

**배포 뒤 확인**
- 첫 공항 run 결과 metadata에 `rollup.airport_slots_backfilled: true`(그 뒤 run은 false), `analytics_rollup_fallback` 없음.
- `SELECT synced_at, lot_count FROM parking_analytics_rollup_state`가 최근 공항 갱신 시각·`parking_lots` 행 수와 같다(`analytics_caches`의
  timeseries `generated_at`·`updated_at`과 같은 값).
- 공개 `/v1/parking/analytics/timeseries`·`/v1/dashboard/analytics`(공항 하나·주차장 하나)가 `X-Analytics-Source: cache`(backend 직접 요청),
  시계열 그래프가 배포 전과 같은 모양(공항 전체 값이 0으로 비지 않음).
- 하루 뒤 `kor_travel_geo`의 `pg_stat_statements`(forest dbid): `UPDATE analytics_caches SET ... payload_json=` 호출이 공항 run당 약 172회
  → 약 60회(요일×시간 58행 + 바뀐 인사이트·이벤트), 호출당 WAL 8 KB → 수 KB(payload 없는 `UPDATE analytics_caches`가 그만큼 는다).
  칸 표 읽기 문장(`FROM parking_analytics_airport_slots`가 들어간 `UNION ALL` SELECT) 평균이 수 ms.

**0063만 되돌리기**: forest 전부 quiesce → 새 이미지로 `alembic downgrade 0062_parking_analytics_rollup`(표·열 삭제, 시계열·인사이트 사전집계
행 삭제 — 0062 시절 코드는 항목·생성 시각 없는 payload를 읽지 못한다. 다음 공항 갱신이 다시 만들고 그 사이 요청은 원본으로 계산한다) →
0062 시절 이미지 `deploy-prebuilt` → restore.

## 돌발 사건 이력 재구성(PR 383)

**병합·배포 전 확인.** 합의한 순서는 [Console 원장 #380](https://github.com/digitie/kor-travel-transport/pull/380) 0064 →
[Console 브리지 #381](https://github.com/digitie/kor-travel-transport/pull/381) 0065 →
[돌발 이관 #383](https://github.com/digitie/kor-travel-transport/pull/383) 0066이다.
`0066_highway_incident_identity`의 직전 revision은 `0065_ops_console_bridge`다.
#381 병합 후 검토한 통합 소스에서 `alembic heads` 하나와 직전 실제 배포 revision부터의 upgrade 및
`alembic check`를 확인한다.

### 승인된 배포 창

1. 사전 복원본에서 원본 행 수, 최종 성공 수집 시각과 활성 사건 집합, 여유 디스크, 예상 시간을 기록한다.
   활성 집합 비교에는 0066의 `IDENTITY_SQL`을 사용해 배포 전 마지막 성공 수집의 상태 행을 새 키로 투영한다.
   백업을 검증하고 첫 새 수집 전까지 이관 후 집합을 대조할 수 있게 준비한다.
2. Forest instigator를 pause하고 run·worker를 drain한다. 별도 API·지름길·스케줄에서 돌발을 쓸
   수 있는 writer까지 차단하고 이관 커밋 및 호환 이미지 교체가 끝날 때까지 멈춘다. 이관은 읽기로
   임시 결과를 만든 뒤 `TRUNCATE highway_incident_snapshots`와 INSERT를 수행한다. 임시 표를 만든 뒤
   커밋된 기존 writer의 행은 재삽입 대상에 없어서 사라진다. `lock_timeout=10s`는 잠금 대기만 제한한다.
   ACCESS EXCLUSIVE는 TRUNCATE부터 커밋까지 읽기도 막는다. 인계 측정은 로컬 tmpfs 92만 행에서
   52초였으며 Odroid의 수행 시간은 복원본 측정으로 산정한다.
3. 승인된 공식 one-shot 배포 경로로 이관하고 그 head에 맞는 backend·code server로 교체한다.
   단일 이관 transaction의 실패는 롤백된다. 실패 후 실제 revision과 원본 행 수를 확인한 뒤 복구를 결정한다.
   커밋 후 downgrade는 지워진 행이나 옛 `series:` 키를 재구성할 수 없다. 원본 이력 복구에는 이관 전 백업이나
   보관한 원본 응답 재생이 필요하다. SQLite 경로는 시험용이며 기존 스냅샷을 지운다.
4. writer를 재개하기 전에 지표를 비교한다. 사건 행의 포인터가 존재하고 키·source가 일치하는지,
   첫/마지막 확인과 활성 집합이 사전 대조값과 같은지 복원본에서 확인한다. 같은 새 키·같은
   `observed_at`에 여러 옛 행이 있으면 `collected_at`이 가장 늦은 행의 상태와 확인 시각을 함께 보존한다.
   같은 확인 시각이면 ID가 가장 작은 행을 택한다. **집합 차이가 있으면 배포를 보류한다**. 수집이 멈춰
   신선도 창을 넘기면 export가 503일 수 있으므로 우선 DB에서 대조한다. 호환 이미지가 올라오면 승인 절차에 따라
   수집을 복구하고 첫 성공 뒤 활성 export·Map 상태·지도/이력·통계가 새 계약대로인지 확인한다.

## Odroid Forest Dagster compute 로그 보존

Odroid의 `forest.override.yml`은 `dagster-code-server`에만 기존 Docker local 볼륨
`kor-travel-forest-dagster-state`를 `/opt/dagster/state`에 `nocopy: true`로 붙인다.
Odroid core는 Manager의 `ktdctl service-release apply-core-candidate forest`를 사용한다.
운영자가 Manager 등록 경로의 overlay를 승인한 소스와 맞추고 볼륨을 준비한다. 최초 연결에는
전체 이관을 증명하는 Manager v2 receipt의 `state.seed`를 포함한다. 이후 배포는 현재 code-server의 CID와 고정 볼륨 증거를 담은 v2 receipt를 사용하며
`state.seed`를 생략한다. 각 전환 전에 `--dry-run`으로 증거를 확인하고 승인된 적용은
`--confirm`으로 실행한다. 원래의 공용 `dagster.yaml` 읽기 전용 bind와
`/app/collector-state`의 Opinet 볼륨도 함께 유지한다.

`deploy-prod-remote.sh`의 기존 source·v1 prebuilt·공용 plane 전환 준비는 후보 또는 현재
code-server에 Dagster state mount가 있으면 중단한다. 자동 rollback도 동일한 검사 뒤에만
실행한다. 현재 code-server가 이미 볼륨을 사용하면 overlay가 빠진 후보도 거절한다. 소스 staging
(`DEPLOY_STAGE_ONLY=true`)과 [이미지 빌드 전용 경로](../design/2026-11-13-normal-image-build.md)는
사용할 수 있다. mounted core의 복구는 Manager 절차로 같은 상태 볼륨을 유지한다.

보존 명령은 공용 PostgreSQL의 Dagster run 기록과 `LOGS_CAPTURED` 이벤트를 읽고, 코드 위치
origin과 두 소유권 태그가 일치하는 Forest run만 대상으로 한다. UTC 종료 시각이 현재보다
168시간 넘게 이전인 SUCCESS·FAILURE·CANCELED run의 이벤트에 등록된 로컬 로그 키만 확인한다.
최근 1시간 안에 mtime 또는 ctime이 바뀐 키는 보류된다. 초기 복사 뒤 ctime이 갱신된 파일도 이
유예가 적용된다. run에 `kortravelforest/compute-log-retention-hold` 태그가 있는 동안은 값과
관계없이 보존한다. 외부·미확인 키, 심볼릭 링크와 하드 링크는 건너뛴다. 삭제 범위는 각 키의
stdout·stderr·부분 파일과 완료 표식이다. 디렉터리·Dagster 이력·로컬 artifacts·Opinet 체크포인트는
보존한다.

운영자가 Manager의 볼륨 검증과 최초 이관 뒤 대상 컨테이너에서 확인한다. 수동 apply도
아래의 배포 lease를 획득한 상태에서 실행한다.

```sh
docker exec kor-travel-forest-dagster-code-server-1 /opt/venv/bin/python -m app.dagster.compute_log_retention --dry-run
docker exec kor-travel-forest-dagster-code-server-1 /opt/venv/bin/python -m app.dagster.compute_log_retention --apply
```

### 호스트 유지보수 명령 계약

프로젝트별 구현은 코드 서버 내부에서 실행하며 인수 없이 호출하거나 `--dry-run`을 전달하면
삭제 없이 집계한다. `--apply`를 명시해야 삭제한다. 정상 종료는 0, 실행 실패는 1, 인수 오류는
2다. 유효한 인수로 실행하면 stdout에 JSON 한 줄을 내고 진단은 stderr로 보낸다. Manager는
종료 코드 0과 JSON의 `ok: true`를 함께 확인할 수 있다. 오류가 발생하면 이미 삭제한 파일 수를
같은 응답에 포함한다. 다시 실행할 때는 남은 파일의 적격성을 다시 검사한다.

- `schema_version`은 `1`이고 `mode`는 `dry-run` 또는 `apply`다.
- `runs_seen`은 확인한 UUID 형식의 run 항목 수다. `eligible_keys`, `eligible_files`, `eligible_bytes`는
  조건을 통과한 키 수, 파일 수, 파일 크기 합이다. `removed_files`, `removed_bytes`는 실제 삭제한 파일의
  수와 크기 합이다. dry-run의 삭제 수와 크기는 0이다.
- `skipped_runs`, `skipped_keys`, `skipped_entries`는 각각 run·로그 키·파일 시스템 항목을 이유별로
  집계한다. 누락된 이유의 개수는 0이다. 검사 후 파일이 바뀐 경우 후보 수와 실제 삭제 수가 다를 수 있다.

### 하루 한 번 실행하는 host 유지보수

최초 dry-run과 apply 검증 후 Manager의 호스트 유지보수에서 하루에 한 번 호출한다.
타이머는 호출 시점에 고정된 이름으로 실행 중인 컨테이너를 찾으므로 일반 core 재생성 때
다시 설치할 필요가 없다. Dagster 스케줄 및 legacy 복원 카탈로그에는 추가하지 않는다.

호스트 runner는 apply 전 기존 Forest 배포 lease
`/mnt/media/kor-travel/build/forest/.kor-travel-forest-deploy.lock`를 획득해 명령이 끝날 때까지
유지한다. lease가 사용 중이면 다음 실행 기회로 미룬다. 이 lease는 첫 이관 검증과 이후
Manager 교체 과정 동안 prune 실행을 막는다. 컨테이너 내부에서는
compute-log 디렉터리의 배타 잠금이 동시 sweep을 막는다. 동시 sweep은 파일을 삭제하기 전에
실패하고 JSON의 `ok`에 `false`를 반환한다.

## 배포 직후 best-effort warm(기준정보 본문 준비·loopback export 확인, 2026-11-24)

기준정보 본문(ADR-016 artifact)의 입력 revision에는 2026-11-25부터 `RELEASE_SHA`가 아니라 **본문 코드 지문**
(`/health`의 `reference_payload_fingerprint`)이 들어간다. 본문 코드·page schema·형제 라이브러리 버전이 그대로인 배포는
본문을 재사용하고(준비 결과 `reused`), 바뀐 배포만 rail·ferry·bus·parking 본문이 모두 무효가 된다. 이 변경이 처음
배포될 때는 지문 namespace가 한 번 바뀌므로 모든 본문을 **한 번** 다시 만든다(ADR-016 결정 갱신 2026-11-25). 그 첫
배포에서 옛 code-server(v1 namespace, `RELEASE_SHA`)와 새 API(v2, 지문)가 잠깐 함께 돌면 두 쪽이 head를 짧게 주고받을 수
있다 — 본문 정합성은 그대로이고 code-server도 새 이미지가 되면 멈춘다. 무효가 된
배포에서 5분 공항 수집의 준비 step은 code-server 냉기동·다음 tick·공항 수집 뒤에야 돌므로, 그
사이의 첫 Map 호출이 요청 안에서 전체를 구성한다(감사 WLH-03·MC-07·RT-03). 배포 검증도 `/health`와
`release_sha`만 보므로 export 토큰·허용 peer·Map current 플래그 불일치는 Map 실패로만 드러난다(RT-11).
[`scripts/post-deploy-warm.sh`](../../scripts/post-deploy-warm.sh)가 두 가지를 best-effort로 한다. 인수 오류(exit 2)를
빼면 결과와 상관없이 exit 0이고, 문제는 stderr `post-deploy-warm: WARN ...` 줄로만 남긴다(배포 rollback·실패
판정에 쓰지 않는다).

### 언제·어디서 부르나

**Odroid 정본(Manager v2) — 자동(2026-11-25, kor-travel-docker-manager#651)**: `ktdctl service-release
apply-core-candidate forest ... --confirm`이 게시에 성공하면(`success: true`) 전역 lock과 Forest 배포 lease를
푼 뒤, 승인된 `--source-sha`의 git 객체에 든 이 스크립트를 `--project kor-travel-forest --api-port 12302`로 부른다.
dry-run·실패에서는 부르지 않는다. 바깥 상한은 600초(넘으면 `timeout`, 신호는 `interrupted`)이고, 결과는 명령 JSON의
`post_deploy_warm`(status, exit code, WARN 줄 수·목록, 비밀값을 가린 출력, `clean`)과 stderr에 남는다. 스크립트는 거의
항상 exit 0이므로 **`clean`으로 판단한다**(`false`면 아래 "결과 해석"의 WARN을 본다). warm 결과는 배포 exit code와
게시된 release를 바꾸지 않는다.

이때 운영자는 아직 소유 일정·sensor를 복원하기 전이다. 그래서 warm 시간만큼 주차 수집 공백이 는다 — 본문 재사용
(`reused`)이면 몇 초, 지문이 바뀐 배포(첫 #294 배포 포함)는 준비(최대 약 3분)·smoke(최대 약 4분)로 최대 약 8분이다.
소유자 결정(2026-11-25)으로 자동 실행을 기본으로 받아들였다. 공백을 피해야 하는 배포는 `--skip-post-deploy-warm`을
넘기고, 일정·sensor 복원 뒤 아래 수동 절차로 부른다. 두 번 불러도 해롭지 않다(두 번째는 `reused`).

legacy `deploy-prod-remote.sh`(배포 스크립트 안, lock·일정 STOPPED 동안)는 자동으로 부르지 않는다. 이 스크립트는
state mount가 있는 현재 Odroid core를 거절하므로 운영에서는 어차피 쓰이지 않는다.

**수동(자동 warm을 건너뛰었거나 `clean: false`를 다시 확인할 때)**:

1. `ktdctl service-release apply-core-candidate forest ... --confirm`이 성공으로 끝났는지 본다(실패·중단이면
   warm하지 않는다).
2. location이 다시 실렸는지 본다: `docker inspect -f '{{.State.Health.Status}}' kor-travel-forest-dagster-code-server-1`이
   `healthy`이고, 공용 Dagster UI(또는 관리 콘솔 작업 카탈로그)에서 `kor-travel-forest` location이 오류 없이
   로드돼 있어야 한다.
3. 배포한 이미지와 **같은 revision**의 승인된 source clone(`apply-core-candidate --source-clone`에 넘긴 디렉터리)에서
   실행한다. `git -C <clone> rev-parse HEAD`가 `curl -fsS http://127.0.0.1:12302/health`의 `release_sha`와 같은지 먼저
   본다(배포 확인용이다. 스크립트 자체는 release가 아니라 API와 code-server의 본문 코드 지문을 대조한다).

   ```sh
   cd <승인된 source clone>
   bash scripts/post-deploy-warm.sh --project kor-travel-forest --api-port 12302
   ```

Manager 자동 warm의 결과가 `clean: true`면 이 수동 절차는 필요 없다.

### 하는 일

1. **본문 준비** — 먼저 backend `/health`의 `reference_payload_fingerprint`(본문 코드 지문, 64자리 hex)를 읽는다.
   읽지 못하면(API 다운, 지문 필드가 없는 옛 API) 준비를 건너뛰고 경고한다. 값이 `null`이면 API가 지문을 못 만들어
   artifact 경로가 꺼진 성능 저하 상태(`/health`의 `reference_artifacts: "disabled"`)라 따로 경고한다. 읽으면
   code-server 안에서
   `python -I -B -m app.deploy.prepare_references --timeout-seconds 180 --expect-payload-fingerprint <API 값>`을 실행한다.
   모듈이 자기 프로세스의 지문과 대조해 다르면(한쪽만 롤백 등 본문 코드가 다름) 준비하지 않는다(exit 4) — API가 읽지
   않을 revision의 본문을 만들고 head를 되돌리게 되기 때문이다. `RELEASE_SHA`는 대조하지 않는다: `compose build`
   (legacy `deploy-prod-remote.sh` 일반 모드)처럼 code-server의 `RELEASE_SHA`가 `unknown`이어도 코드가 같으면 같은
   지문이라 준비한다(2026-11-24판까지는 이 모드에서 항상 건너뛰고 Dagster 준비 op도 `unsupported_revision`이었다).
   일치하면 Map이 읽는 rail·ferry 본문만 같은
   `prepare_reference_exports`로 Dagster run 없이 직접 준비한다. 공용 run 큐·`reference` run_group 대기를 피하고,
   bus·parking/current는 5분 공항 수집의 준비가 맡는다. 전체 예산은 120초이고 준비 뒤 제한 정리도 한다. stdout은 종류별
   결과 JSON 한 줄(kind·status·duration_ms·error_type·sqlstate)이며 DSN·토큰은 없다.
2. **loopback smoke+warm** — backend 컨테이너 안에서 `python -I -B -m app.deploy.export_smoke --port <API 포트>`가
   T1 여섯 종(`limit=1`, rest-area-food는 2026-12-01 운영 성공 확인 뒤 추가)과 `FOREST_MAP_CURRENT_ENABLED`일 때 rail·ferry 첫 페이지를 한 번씩 부른다. `-B`는 런타임처럼
   pyc를 쓰지 않게 한다. 운영 backend는 host network로 `PUBLIC_API_PORT`에서 들으므로 컨테이너 안 127.0.0.1:<그 포트>가
   서빙 프로세스다. bridge network compose라면 `--api-port 8000`을 넘긴다. 토큰은 컨테이너 env
   (`FOREST_SERVICE_EXPORT_TOKEN`)에서만 읽고 argv·출력에 넣지 않는다. 출력은 경로·상태·(2xx가 아니면) problem
   `code`·지연과 마지막 요약 한 줄이다. 서빙 중인 uvicorn 프로세스의 지문 memo·커넥션을 데우는 유일한 경로다.

### 결과 읽기

준비 JSON의 종류별 `status`:

| status | 뜻 | 대응 |
| --- | --- | --- |
| `prepared` | 새 revision 본문을 만들었다 | 없음 |
| `reused` | 같은 revision 본문이 이미 있었다(본문 코드가 그대로인 배포의 정상 결과) | 없음 |
| `busy` | 다른 준비(5분 공항 수집 등)가 같은 본문을 만드는 중이다 | 없음. 상대가 끝내면 재사용된다. 공항 run에서 같은 종류가 연속 3회면 실패로 올라온다 — 그때는 `pg_stat_activity`에서 오래된 `idle in transaction` 세션을 확인한다 |
| `deferred` | 전체 예산(120초)을 다 써 시작하지 못했거나 예산 끝에서 멈췄다 | 다음 공항 수집 준비가 만든다. 반복되면 DB·CPU 부하를 본다 |
| `failed` | 준비 실패(`error_type`·`sqlstate`·`reason`) | 다음 준비나 첫 Map 페이지가 다시 구성한다. 같은 종류가 반복되면 `reason`(membership 불일치·크기 상한)과 원천을 확인 |
| `source_unavailable` | 원천이 아직 완결되지 않았다(head 없음·실패) | 해당 기준정보 수집 job 결과를 본다 |
| `unsupported_revision` | 본문 코드 지문을 만들 수 없어(소스 없는 이미지 등) 입력 revision이 없다. `RELEASE_SHA`와는 무관하다. 이 배포 직후 단계에서는 그 전에 `fingerprint_unavailable`(exit 6)로 끝난다 — 이 status는 Dagster 준비 op에서 본다 | code-server 로그의 `reference payload code fingerprint unavailable` 경고와 이미지에 `app/services/*.py` 소스가 있는지 확인 |

전체 `status`와 종료 코드(모듈 → wrapper):

| status | exit | wrapper 표시 | 뜻 |
| --- | --- | --- | --- |
| `success`(busy·deferred 없음) | 0 | `reference prepare (Ns): {...}` | rail·ferry 본문이 준비됐다 |
| `disabled` | 0 | 같음 | `FOREST_MAP_CURRENT_ENABLED`가 꺼져 있다(할 일 없음) |
| `success`(busy·deferred 있음)·`deferred`·`not_ready` | 5 | `WARN reference prepare incomplete` | 고장은 아니지만 본문이 다 준비되지 않았다 — 성공으로 보지 않는다. 다음 공항 수집 준비나 첫 Map 페이지가 만든다 |
| `partial_success`·`failed` | 1 | `WARN reference prepare did not fully succeed` | 종류별 `error_type`·`reason`을 본다 |
| `timeout`·`error` | 1 | 같음 | 모듈이 상한 안에 못 끝났거나 실행 오류(`error_type`) — code-server 상태·DB 연결 확인 |
| `fingerprint_mismatch` | 4 | `WARN reference prepare skipped: code-server payload fingerprint differs from the API` | code-server와 API의 본문 코드가 다르다(한쪽만 롤백 등) — 배포 상태 확인(준비하지 않았다). `RELEASE_SHA`만 다른 것은 불일치가 아니다 |
| `fingerprint_unavailable` | 6 | `WARN reference prepare skipped: the code-server could not compute its payload fingerprint` | code-server가 지문을 못 만들었다(소스 없는 이미지) — 그 컨테이너의 artifact 경로가 꺼져 있다. 이미지 확인 |
| (argparse) | 2 | `WARN reference prepare skipped: code-server image predates the payload fingerprint` | code-server 이미지가 `--expect-payload-fingerprint`를 모른다(옛 이미지) — API와 같은 이미지로 맞춘다 |
| (wrapper만) | — | `WARN backend /health has no reference_payload_fingerprint` | API 이미지가 지문 이전 것이다. 준비를 건너뛰고 smoke만 한다 |
| (wrapper만) | — | `WARN backend reference artifacts are DISABLED` | API `/health`의 지문이 `null`(`reference_artifacts: "disabled"`) — 매 Map 첫 페이지가 요청 안에서 완전 구성한다. 이미지에 소스가 있는지 확인 |
| (wrapper만) | — | `WARN backend /health reference_payload_fingerprint is unavailable` | API가 다운이거나 값 형식이 이상하다. 준비를 건너뛰고 smoke만 한다 |

smoke 종료 코드: 0 = 모두 2xx. 3 = 설정 불일치(토큰이 있는데 404, 또는 토큰이 32자 미만이라 export가 닫힘 — 토큰·
`SERVICE_EXPORT_ALLOWED_CLIENTS_CSV`·라우터 확인). 1 = rail·ferry 첫 페이지가 2xx가 아니거나 시간 초과·연결 실패(다음 Map
호출이 요청 안 구성·503을 볼 수 있다. 연결 실패면 포트·기동 상태 확인). 5 = T1 일부가 2xx가 아니다. 줄마다 붙은
problem `code`(예: `EXPORT_SOURCE_NOT_CURRENT`·`EXPORT_EMPTY_SET`)로 원천 신선도·비활성을 가르며, 배포 문제가 아니다.
4 = 토큰이 없어 건너뜀(export가 의도적으로 닫혀 있다 — 통과가 아니다).

### 배포 직후 Map이 볼 수 있는 것

준비가 rail·ferry 본문을 만드는 동안 같은 revision의 Map 첫 페이지가 들어오면, 요청은 2초 잠금 상한(HTTP)에서
admission 행을 기다린다. 한 번 더 시도한 뒤에도 겹치면 503 `EXPORT_BUSY`(`Retry-After: 10`, export 실패 계약)를
받을 수 있다. Map은 재시도에서 준비된 본문을 재사용한다. Map T3 호출은 주 1회(월 04:30·04:40 KST)라 이 창과
겹치는 일은 드물다. 겹칠 수 있는 시각에는 배포 직후 warm을 미룬다.

## 과거 n150 운영 절차

1. n150에 `/home/digitie/apps/kor-travel-forest/.env.server14`를 만들고
   `.env.server14.example`(지금은 `.env.prod.example`로 대체돼 저장소에 없다)의 실제 DB 비밀번호와 운영
   API key를 입력한다.
2. WSL 로컬 테스트와 `docker compose config`를 통과시킨다.
3. `scripts/deploy-server14.sh`(지금은 `scripts/deploy-prod.sh --host`로 대체돼 저장소에 없다)를 실행한다. 이
   스크립트는 대상 host가 `192.168.1.14`이고 Compose project가 `kor-travel-forest`인지 먼저
   확인한 뒤 현재 Git `HEAD`를 candidate artifact로 만들어 n150의 `docker compose`만
   호출하며 다른 Compose project를 중지하지 않는다. 배포 직후 `/health.release_sha`가
   candidate SHA와 일치하는지도 확인한다. Dagster는 공용 제어 평면(Manager ADR-54)에 합류했다 —
   공용 daemon은 다른 프로젝트도 돌리므로 멈추지 않는다. 이미지 빌드 뒤 공용 webserver
   (`127.0.0.1:11002`)에 이 location(`kor-travel-forest`)의 진행 중 run과 code-server worker가 0이
   되기를 최대 30분 기다린 직후 교체한다. 그 사이 schedule이 새 run을 띄우면 교체가 그 run을 끊고, 공용
   instance의 run monitoring이 실패로 닫는다(다음 tick이 다시 수집한다). 교체 뒤 code-server가 healthy이고
   공용 webserver가 location을 `RepositoryLocation`으로 다시 실어야 배포가 성공한다. 공용 plane이 아직
   location을 모르거나 옛 전용 daemon·webserver가 돌면 배포를 거부한다(합류는 아래 전환 절차로만 한다).
4. [migration.md](migration.md)의 prewarm → final delta → 180초 scheduler와 300초 이내 cutover 검증을
   완료한다.
   브라우저 live E2E 뒤 n150에서
   `python3 scripts/verify-dagster-workers-server14.py`를 실행해 GraphQL의
   `STARTED` run과 code-server의 실제 worker 프로세스, 앱의 `running`
   `collection_runs`와 Dagster 활성 job·시작 시각을 대조한다. 이 검사는
   읽기 전용이고 짧은 시작 경합을 재시도한 뒤에도 worker가 없거나 앱
   수집 실행에 대응하는 Dagster run이 없으면 실패한다. 앱 `collection_runs`의
   성공만으로 Dagster 실행 종료를 증명하지 않는다. 역방향으로 Dagster
   실행 기록 없이 남은 code-server worker도 실패로 보고한다.
5. release 이미지 보존: 배포마다 `kor-travel-forest-backend:rel-<sha12>` 태그가 남는다(ADR-010).
   n150에서 하나가 약 2.5 GB다. 지금 Dockerfile은 `pyproject.toml`·`uv.lock`만 먼저 복사해 의존성과
   playwright 층을 `COPY backend` 앞에서 만들므로 lock이 같으면 그 층은 release 사이에 재사용된다(#129 전에는
   `COPY backend`가 `pip install` 앞이라 release마다 따로였다). `docker image prune`은 태그가 붙은 이미지를 지우지 않는다. 배포가 health를
   통과한 뒤 지금 release와 바로 전 release(되돌릴 이미지)만 남기고 나머지 `rel-*`를 지운다. 운영 식별자
   개명 cutover의 관찰 기간에는 지우지 않는다. 배포 스크립트가 자동으로 지우지 않는 것은 다른 세션의
   되돌리기가 쓰는 태그를 지울 수 있어서다.

   ```bash
   docker inspect -f '{{.Config.Image}}' kor-travel-forest-backend-1        # 지금 release
   docker image ls kor-travel-forest-backend --format '{{.CreatedAt}}  {{.Tag}}' | sort -r
   docker image rm kor-travel-forest-backend:rel-<지울 sha12>   # 지금·바로 전 밖만. -f는 쓰지 않는다
   ```

2026-09-30 운영 메모: Manager의 `db-backup create forest --timeout 600`이 시간 초과로
실패했는데, 그 뒤 `pg_dump` 자식 프로세스가 삭제된 임시 dump에 계속 쓰며 n150 디스크를
포화시켰다. 백업 실패 뒤에는 성공으로 간주하지 말고 해당 실행의 자식 프로세스가
남았는지 확인한다. 이번에는 식별된 고아 프로세스만 종료하고 기존 앱 DB 백업의
SHA-256을 확인했다. Dagster DB는 별도 새 백업을 만들었다. 배포 동기화가 SSH 종료로
끊기더라도 현재 `.release-sha`와 `.forest-admin-release-sha`를 보존하도록 했다.
이 SHA-256 검사는 파일 무결성만 확인하며, 복원 성공이나 배포 직전 데이터 보존을
입증하지 않는다. 이번 릴리스에는 DB migration이 없었다.
공유 checkout의 backend 또는 관리자 소스 동기화는 시작 전에 `.staged-release-sha`를
무효화한다. backend 전체 동기화가
끝난 뒤에만 이를 새 SHA로 발행한다. 이 두 경로와 수동 원격 배포는 공통
`/home/digitie/apps/.kor-travel-forest-deploy.lock`을 복사·빌드가 끝날 때까지
유지하며, 경합하면 대기하지 않고 실패한다.
원격 배포
단계는 이 stage 완료 표식까지 검사한다. 관리자 동기화 뒤 수동 backend 원격 배포가
필요하면 `deploy-server14.sh`로 동일 후보를 다시 stage해야 한다.

공용 DB 최초 cutover는 일반 배포와 달랐다(완료). 먼저 WSL checkout에서
`DEPLOY_STAGE_ONLY=true ./scripts/deploy-server14.sh`로 reviewed artifact만 n150에 올린 뒤,
n150에서 `scripts/cutover-shared-db-server14.sh`를 실행했다. 이 한 번짜리 스크립트는 ADR-011로
지웠다(재현은 `git show 07d3848:scripts/cutover-shared-db-server14.sh`). cutover는 staged artifact의
receipt-gated remote deploy를 호출하므로 n150에 `.git`이 없어도 된다. `.env.server14.legacy`는
동기화 삭제 대상이 아니며 live E2E 수용 전까지 보존한다.

과거 n150의 backend·Dagster 전용 `deploy-forest-runtime-server14.sh`는 현재 호스트
검증과 Forest 전용 범위를 지키지 않아 제거했다. 다시 실행하거나 공용 Dagster
webserver·daemon을 Forest 이미지 교체에 포함하지 않는다. 현재 부분 배포에도 위의
공식 prod entry·Manager 대상 검증·G→서비스 잠금·Forest 수집 자연 종료·원 일정 복원
계약을 적용한다. 실제 backend의 후보 `release_sha`, 대상 역할의 정상 상태와 Manager
current 표식을 확인하며, 다른 서비스와 공용 daemon은 보존한다.

> **롤백 시 주의(T-035 이후)**: frontend만 이전 이미지로 되돌리고 PostgreSQL 상태는
> 그대로 유지하는 롤백을 하면, T-035 이후 추가된 `/analytics`·`/history`·`/fees`·`/backup`
> 라우트는 롤백된(라우트 분리 이전) 빌드에서 404가 된다. 그 사이 공유되거나 북마크된 딥링크는
> 롤백 창에서 깨질 수 있다는 것을 감안하고, 필요하면 롤백 공지에 "/"로 이동하라고 안내한다.

```bash
REMOTE_HOST=192.168.1.14 \
REMOTE_APP_DIR=/home/digitie/apps/kor-travel-forest \
./scripts/deploy-server14.sh
```

### 최신 유가 테이블(0022) 배포 뒤 1회

0022는 `fuel_latest_prices` materialized view를 증분 테이블로 바꾸고 migration 안에서 한 번 채운다.
`deploy-server14.sh`는 daemon을 멈추고 활성 실행을 비운 뒤 교체하므로 보통은 빈틈이 없다. 그래도 드레인을
건너뛴 수동 반영이나 혼합 릴리스 창에서는 옛 Dagster 코드가 (1) 지워진 view를 refresh하려다 실패하고
(2) 그 전에 커밋한 유가 행이 새 테이블에 반영되지 않아 다음 오피넷 수집(최대 약 8시간)까지 빠질 수 있다.
배포가 health를 통과한 뒤 아래를 실행한다. 단조 upsert라 수집과 겹쳐도 안전하고 다시 실행해도 같다.

```bash
# n150. 먼저 읽기 전용으로 어긋난 (주유소, 유종) 수를 본다.
docker exec kor-travel-forest-backend-1 python scripts/backfill-fuel-latest-prices.py
# 0이 아니면 반영한다(남은 어긋남 0이어야 exit 0).
docker exec kor-travel-forest-backend-1 python scripts/backfill-fuel-latest-prices.py --apply
```

`--apply`는 전 이력 upsert를 한 트랜잭션으로 돌려(statement timeout 15분) `fuel_latest_prices` 행 잠금을
끝날 때까지 쥔다. **오피넷 수집 시각(KST 00·08·16시, 약 35분 소요)을 피해서** 돌린다 — 겹치면 수집기의
증분 upsert가 같은 행 잠금을 기다리다 앱 `statement_timeout`(60초)에 걸려 그 수집이 실패할 수 있다(다음 수집이
회복한다). 읽기 전용 점검은 잠금을 잡지 않는다.

### 공용 Dagster 제어 평면 합류(1회)와 그 뒤

2026-10 forest는 Manager의 공용 Dagster 제어 평면(ADR-54)에 합류했다. 옛 전용 webserver·daemon·
gateway와 `dagster-migrate`는 `profiles: [legacy-dagster]`로 내려갔고, 옛 Dagster 세 서비스만 다시 만들던
`scripts/redeploy-dagster-services-server14.sh`는 지웠다(되살리면 공용 daemon 옆에 옛 daemon을 띄운다).
합류 전환·되돌리기 절차와 계약은 [shared-db-dagster.md](../architecture/shared-db-dagster.md)의
"공용 Dagster 제어 평면" 절이 정본이다. 요약:

0. 사전: 운영 DB가 이 release의 Alembic head에 있어야 한다(전환은 migrate를 돌리지 않는다 — prepare가 확인하고
   거부한다). 합류 release에 새 migration이 있으면 합류 전 release로 먼저 일반 배포한다. `.env.server14`에
   `KOR_TRAVEL_DAGSTER_SHARED_APP_PASSWORD`를 더하고, `FOREST_DAGSTER_INTERNAL_URL`이 있으면 지우거나
   `http://127.0.0.1:11002`로 바꾼다(운영 UI 배포 preflight가 그 밖의 값을 거부한다).
1. WSL(머지된 main): `DEPLOY_MODE=prepare-shared-dagster-cutover ./scripts/deploy-server14.sh` — stage·이미지
   빌드만 하고(이미지의 dagster가 공용 plane과 다르면, DB가 head가 아니면 거부) `.env.server14.shared-dagster-cutover`
   (0600, 전환이 쓸 env)를 남긴다. 컨테이너는 그대로다.
2. n150 root: Manager 전환 release를 설치한 직후
   `systemd-run --unit=dagster-cutover-forest --collect -E EXTERNAL_ENV_FILE=/home/digitie/apps/kor-travel-forest/.env.server14.shared-dagster-cutover /opt/kor-travel-docker-manager/scripts/dagster-shared-cutover.sh forest forward <manager-sha>`.
3. WSL: `./scripts/deploy-server14.sh`(일반 배포 — backend·frontend를 같은 release로 맞춘다), 이어서 **바로**
   `./scripts/deploy-forest-admin-server14.sh`(공용 webserver를 부르는 운영 UI, 옛 12302 gateway 제거 — 그
   전까지 옛 UI의 Dagster 화면은 지워진 14004를 불러 실패한다).
4. 운영 UI 배포 직후 `.env.server14.shared-dagster-cutover`(운영 비밀 전체의 사본)를 `shred -u`로 지운다. 되돌리기는
   지원하지 않는다(보장 없는 수동 best-effort).

이후 Dagster 정의·healthcheck가 바뀌는 반영도 일반 배포 하나로 한다(code-server만 Dagster 프로세스다).

n150의 기본 구성은 PostgreSQL 16, Alembic `0003_legacy_source_identity`,
`COLLECT_INTERVAL_SECONDS=300`, `SCHEDULER_SAFETY_BUFFER_SECONDS=120`,
`MANUAL_COLLECT_MIN_INTERVAL_SECONDS=300`, `ENABLE_MANUAL_COLLECT=false`이다. 백업 UI는 별도 인증이 없으므로
인터넷에 직접 노출하지 않고 내부망/게이트웨이 접근 제어를 전제로 한다. 백업 생성·복원 명령은
각각 최대 120초, restore 업로드는 최대 600초이며, web의 backup proxy timeout은
`900000ms`로 이 합계와 여유 시간을 수용한다.
운영 scheduler가 켜진 동안에는 restore endpoint가 `409`를 반환하므로, 복원은 scheduler를 중지한
유지보수 창에서만 수행한다.

보안 예외: 사용자가 별도 application auth를 요구한 backup/restore UI와 `/v1/admin/backups*`만
의도적으로 인증 없이 남겨 둔다. 수동 수집 endpoint는 public n150에서 비활성화하고
웹 proxy에도 노출하지 않는다. 백업 endpoint는 DB dump 다운로드와 복원을 포함하는
destructive 운영 API이므로, 외부 gateway가 private ACL/mTLS 등으로 차단되었음을 확인하기
전에는 릴리스 승인 대상이 아니다. UI의 경고 문구는 보안 경계가 아니다.

운영 포트 계약 (T-032, 2026-08-23 개편 — PostgreSQL을 별도 compose 스택으로 분리하며 포트를
한 자리씩 밀었다):

- DB: `14000` (loopback 전용, `127.0.0.1:14000` — 외부 노출 없음, `docker-compose.db.yml`)
- API: `14001` (`http://192.168.1.14:14001`)
- web: `14002` (`http://192.168.1.14:14002`)
- Docker 내부 backend: `http://backend:8000`
- 외부 API: `https://pr-api.digitie.mywire.org`
- 외부 live E2E: `https://pr.digitie.mywire.org`
- 배포 candidate: `GET /health`의 `release_sha`가 배포한 Git full SHA와 일치해야 한다.

외부 reverse proxy가 두 host를 각각 n150의 `14001`(API)/`14002`(web)로 전달해야 한다 —
이전 `14000`/`14001` 매핑에서 바뀌었으므로 reverse proxy 설정도 함께 갱신해야 한다. n150
host에는 443 listener가 없을 수 있으므로 Compose 배포만으로 기존
`pr.digitie.mywire.org`의 외부 라우팅이 바뀐다고 가정하지 않는다.

## 백엔드 내부 식별자 개명 배포 (ADR-011)

[ADR-011](../adr/011-backend-internal-identity-forest.md) release는 DB schema를 바꾸지 않는다.
바뀌는 운영 효과는 백업 dump 파일 이름 접두어 하나다: 앱은 `kor-travel-forest-<UTC>Z*.dump`만
목록·다운로드·복원·보존 개수에 넣고, 옛 `parking-radar-*.dump`는 보지 않는다. 그래서 배포 직후
기존 파일 이름을 바꾼다. 비밀값은 출력하지 않는다.

1. 복원 지점: `/home/digitie/backups/forest.log`의 마지막 Manager standalone 백업이 90시간 안인지
   본다. 오래됐으면 crontab의 `run-standalone-backup.sh forest 3` 줄을 손으로 한 번 돌린다.
2. 평소처럼 `scripts/deploy-server14.sh`로 머지 SHA를 배포한다(마이그레이션 없음).
3. 배포 직후 앱 백업 디렉터리(`/home/digitie/apps/kor-travel-forest/backups`, root 소유)에서
   이름을 바꾼다. `mv -n`이라 같은 이름이 있으면 덮지 않는다.

   ```bash
   cd /home/digitie/apps/kor-travel-forest/backups
   sudo ls -la -- parking-radar-*.dump .parking-radar-* 2>/dev/null   # 바꿀 대상 확인
   for f in parking-radar-*.dump; do [ -e "$f" ] || continue
     sudo mv -n -- "$f" "kor-travel-forest-${f#parking-radar-}"; done
   sudo ls -- parking-radar-*.dump 2>/dev/null && echo "STOP: 남은 옛 이름이 있다"
   ```

   `.parking-radar-*`(점으로 시작)는 끝나지 않은 업로드·백업의 staging 파일이다. 새 코드는 이
   접두어를 청소하지 않으므로 1시간보다 오래된 것은 `sudo rm --`로 지운다.
4. 관리 UI 백업 목록(또는 관리 인증으로 `GET /v1/admin/backups`)에 옮긴 파일이 보이는지 본다.

되돌리기: 이전 `kor-travel-forest-backend:rel-<sha12>`로 다시 배포하고, 같은 디렉터리에서
`for f in kor-travel-forest-*.dump; do sudo mv -n -- "$f" "parking-radar-${f#kor-travel-forest-}"; done`.

## 운영 식별자 개명 cutover (ADR-010)

> 완료된 기록이다(2026-09-28 cutover). 실행 스크립트와 그 테스트는 ADR-011로 지웠다. 아래 명령을
> 다시 봐야 하면 `git show 07d3848:scripts/rename-deploy-identity-server14.sh`로 꺼낸다.

n150의 배포 식별자를 `kor-travel-airport`에서 `kor-travel-forest`로 옮기는 한 번짜리 절차다.
결정과 이름 목록은 [ADR-010](../adr/010-deploy-identity-rename-forest.md)이 정본이다. 실행은
`scripts/rename-deploy-identity-server14.sh`(ADR-011로 삭제, `07d3848`에서 꺼낼 수 있다)가 맡았고,
단계마다 조건이 어긋나면 `STOP:`을 출력하고 exit 1로 끝난다. 비밀값은 출력하지 않는다.

| 바뀌는 것 | 전 | 후 |
|---|---|---|
| 앱 디렉터리 | `/home/digitie/apps/kor-travel-airport` | `/home/digitie/apps/kor-travel-forest` |
| Compose project | `kor-travel-airport` | `kor-travel-forest` |
| 컨테이너 | `kor-travel-airport-<service>-1` | `kor-travel-forest-<service>-1` |
| 백엔드 이미지 | `.env.server14`의 `BACKEND_RUNTIME_IMAGE` | 배포 스크립트가 셸 env로 주는 `kor-travel-forest-backend:rel-<sha12>` |
| 빌드 이미지 | `kor-travel-airport-{frontend,dagster-gateway}` | `kor-travel-forest-{frontend,dagster-gateway}` |
| 백업 cron | digitie crontab의 `n150-backup-cron.sh` 줄 | 없음(Manager standalone backup으로 이관) |

바뀌지 않는 것: 포트(14001~14005, 12301·12302·12305), 공개 hostname, 공용 DB
`kor_travel_forest`·`kor_travel_forest_dagster`, RustFS bucket, Dagster location
`kor-travel-forest`, `kor-travel-forest-admin` project 이름, 공항 주차 도메인(`airports` 테이블,
`/v1/airports`, `airport_collection_job`(2026-12-11 `realtime_collection_job`으로 통합), `AIRPORT_CODES_CSV`, trigger `dagster_airport`). 비밀값은
돌리지 않고 legacy volume `parking-radar_parking_radar_postgres_data`도 지우지 않는다(소유자 결정).

### 전제

- PR #44(`codex/query-collection-reliability`)가 main에 머지됐고, 이 개명 PR은 그 뒤 main에서
  rebase돼 머지됐다. 운영 스키마는 이미 #44의 `0015`다. #44가 없는 release는 `migrate`가 모르는
  revision에서 실패한다. 이 머지 커밋을 R(40자리)이라 한다. main이 움직여 다시 rebase했으면 새 머지
  커밋이 R이다. rebase 전 SHA나 브랜치 head를 R로 쓰지 않는다(모든 단계에 같은 R).
- **n150 freeze: R 머지부터 `finish`까지**(2026-09-28 계획: 약 10:30Z~13:30Z). 다른 세션에 미리 알린다.
  - forest·관리 UI 배포를 하지 않는다. 옛 디렉터리의 배포·재시작·`.env.server14` 편집도 하지 않는다.
    #44 세션의 미추적 worker 스크립트는 옛 이름을 쓰므로 창 뒤에 돌리지 않는다. (#47 뒤로 잡혀 있던
    parking-radar DB 이전은 #48에서 이미 공용 PostgreSQL을 쓰는 것으로 확인돼 할 일이 없다.)
  - Map·Manager 빌드·재구축·rebind를 하지 않는다(창 뒤 Manager 개명 release 설치만 예외).
  - 정리 단계까지 `docker system prune`·`docker image prune`·`docker builder prune`을 하지 않는다(아래).
  - 이유: 관리 UI는 #46의 `cda9a4d83c3d`가 아니라 #47 head `1db261e`를 손으로 올린 `4580a5ca3c61`
    (`local/forest-weather-ui:runtime`, 2026-09-28 07:24Z, 옛 디렉터리의 관리 project)로 돈다.
    `forest-api-gateway`·관리 `forest-dagster-gateway`는 다시 만들지 않았다. 지금은 두 빌드
    서비스 모두 `:latest`가 실행 중 이미지와 같아 `admin`이 통과한다. 그 사이 누가 관리 UI를 다시
    올리면 `:latest`가 달라져 `admin`이 STOP이고, 다른 빌드는 창을 디스크 대기로 늘리고, prune은
    rollback 태그를 지운다(2026-09-28 08:10Z 빌드 캐시 51.9 GB 중 35.9 GB 회수 가능).
  - `prebuild`·`window`는 빌드 프로세스(`docker compose … build`, `… up -d --build`, `docker build`,
    `docker image build`, `docker-buildx`)가 보이면 STOP이다. 두 단계 직전에 손으로도 본다.

    ```bash
    pgrep -fa '[d]ocker-buildx|docker( image)? build|compose .*[[:space:]](build|--build)([[:space:]]|$)' || echo "빌드 없음"
    ```
- Manager의 `chore/retire-dedicated-postgres` release는 창 전에 따로 설치·검증한다. Manager 개명
  release(target `forest`)는 CI를 통과해 두고, 창이 끝난 뒤 설치한다.
- 창 전에 에이전트 공용 메모(n150 상시 서비스 목록)의 `kor-travel-airport`를 `kor-travel-forest`로
  고친다. 옛 메모를 읽은 에이전트가 옛 컨테이너를 되살리지 않게 한다. 같은 메모에 "정리 단계까지
  n150에서 `docker system prune`·`docker image prune`·`docker builder prune`을 하지 않는다"를 적는다
  (2026-09-28 08:35Z 고쳤다: 메모 본문과 색인 줄, freeze, `docker compose -p kor-travel-airport up` 금지,
  ADR-010 포인터).
  관찰 기간의 되돌리기 재료(멈춘 `*-retired-<날짜>` 컨테이너, 멈춘 컨테이너만 쓰는
  `kor-travel-airport-rollback:*`·`:pre-rename` 태그)는 Docker가 보기에 "안 쓰는" 것이라
  `prune --all`이 지운다. 설치된 Manager의 디스크 카드는 회수 가능 공간이 20 GiB를 넘으면
  `sudo -n docker system prune --all --volumes`를 다음 조치로 보여 주고, n150은 이미 그 선을 넘었다
  (2026-09-28 08:10Z: 이미지 22.2 GB, 빌드 캐시 35.9 GB 회수 가능). 그 안내를 따르면 `rollback`이
  "rollback 태그가 없다"로 멈추고 앞으로 고치는 것만 남는다. 창 전 재빌드도 캐시가 비어 길어진다.
- 다른 세션의 이미지 빌드(`docker compose … build`, `… up -d --build`, `buildx bake`)가 돌지 않는다.
  n150 부하는 디스크 대기라 겹치면 창이 길어진다. `prebuild`와 `window`는 빌드 프로세스가 보이면 STOP이다.
- 공용 PostgreSQL prewarm(소유자 요구: 모든 DB에 prewarm이 필요하다)은 이 창 밖의 Manager 변경이다.
  2026-09-28 확인: `kor-travel-shared-postgres`(PostgreSQL 16.9, `postgres` 포함 DB 10개, 합계 약 71 GB,
  `kor_travel_forest` 14 GB·`kor_travel_forest_dagster` 117 MB)는 `shared_preload_libraries=
  pg_stat_statements`와 `shared_buffers=128MB`뿐이다. `pg_prewarm.*` 설정과 autoprewarm worker가 없고
  forest 두 DB에는 `plpgsql`만 있다(이미지에 `pg_prewarm` 1.2는 있다). autoprewarm은 instance
  전체의 shared buffer 목록을 저장해 재시작 때 다시 읽으므로 한 번 켜면 모든 DB에 걸린다. 다만
  되살리는 양은 `shared_buffers`가 한도라 128 MB로는 거의 없다(n150 RAM 15 GiB). 그래서
  `shared_preload_libraries`에 `pg_prewarm`, `pg_prewarm.autoprewarm=on`, `shared_buffers` 크기를 함께
  정한다. 10개 DB를 쓰는 instance를 재시작하므로 이 cutover 창에 넣지 않고 따로 창을 잡는다. cutover는
  PostgreSQL을 재시작하지 않으므로 prewarm이 없어서 나빠지는 것은 없다. 창 전에 해야 하면 `prepare`
  전에 하고, 그 뒤 `prepare`를 다시 실행해(창 전이면 다시 실행해도 된다) 조건을 다시 본다.

### 타이밍

n150 시계는 UTC이고 Dagster schedule은 `Asia/Seoul`이다(`backend/app/dagster/definitions.py`).

| 작업 | KST | UTC | 비고 |
|---|---|---|---|
| 공항 주차·고속도로 수집 | 5분마다 | 5분마다 | 고속도로 run이 17분까지 걸린 적이 있다 |
| KRIC 시간표 | 매시 정각 | 매시 정각 | 48시간 guard라 대부분 곧 끝난다 |
| 유가 | 00:00·08:00·16:00 | 15:00·23:00·07:00 | 09-21~28 성공 run 0~52분(00:00·08:00 KST 회차가 길다), 09-25 16:00 KST 회차는 `max_runtime_seconds` 4시간에서 실패 |
| 배편 시간표 | 00:45부터 4시간마다 | 15:45부터 4시간마다 | 04:45·08:45·12:45·16:45·20:45 KST. #44 배포(09-28) 뒤 약 10분, 그 전 140분 |
| 철도·항구 기준정보 | 03:00(항구는 3일마다) | 18:00 | |
| 버스 기준정보 | 03:30 | 18:30 | |
| 옛 forest 백업 cron | 03:00, 3일마다 | 18:00 | `finish`가 지운다 |
| Manager standalone 백업(geo_dagster·concierge·pinvi) | 12:15~12:55 | 03:15~03:55 | 디스크 I/O가 크다 |
| Manager forest_dagster 백업 | 01:50 | 16:50 | 매일, dump 4 MB |
| Manager forest 백업 | 02:15, 3일마다 | 17:15(UTC 1·4·…·28·31일) | 785 MB custom dump 약 8분(09-28 06:55Z 실측 467초). 09-28이 해당일 |

- `window`는 옛 daemon을 멈춘 뒤 `STARTED`·`STARTING`·`CANCELING` run이 0이 되기를 기다린다(기본
  상한 1800초). 유가 run은 52분까지 걸렸으므로 유가·배편 run이 돌고 있으면 창을 열지 않는다(Dagster
  UI에서 먼저 본다). 권장 시작은 KST 10:05~11:30 (UTC 01:05~02:30, 08:00 유가와 08:45 배편이 끝났는지
  먼저 본다) 또는 KST 21:30~23:00(UTC 12:30~14:00)이다. 뒤쪽 창은 16:50·17:15·18:00 UTC 백업보다
  앞서 `finish`까지 끝낸다.
- `QUEUED` run은 기다리지 않는다. 같은 metadata DB라 새 daemon이 이어서 꺼낸다. schedule마다 놓치는
  tick은 많아야 하나다.
- daemon이 멈춘 동안에는 run monitoring도 돌지 않아 `STARTING`에 남은 run은 스스로 끝나지 않는다.
  대기가 상한에 닿으면 스크립트가 옛 daemon을 다시 띄우고 멈춘다. 되살아난 daemon이
  `start_timeout_seconds`(300초)가 지난 `STARTING` run을 실패로 정리하므로 5분 이상 지난 뒤 다시
  연다. `STARTED`로 끼인 run은 Dagster UI에서 원인을 본 뒤 종료한다(종료 요청이 60초 안에 돌아오지
  않으면 code-server가 막힌 것이다. 2026-09-27 사례).
- `restore-point`는 `kor_travel_forest`(디스크 14 GB)를 custom format으로 dump한다. 2026-09-28
  06:55~07:03Z Manager 백업의 같은 dump가 785 MB, 467초(약 8분)였다. Dagster DB(117 MB)는 1분 안이다.
  dump는 14 GB를 읽으며 OS page cache를 흔든다(PostgreSQL은 재시작하지 않는다). Manager 백업
  시간(위 표)과 겹치지 않게 창 전에 돌린다.

### 단계

스크립트는 R 체크아웃에서 n150으로 옮겨 tmux 안에서 실행한다. SSH가 끊겨도 `window`는 옛 스택을
되살리지만, 창을 끝까지 보려면 tmux가 필요하다. 스크립트는 대상 경로·URL(`OLD_DIR`·`NEW_DIR`·작업
디렉터리·`API_URL` 등)을 셸 env에서 받지 않는다. tmux 셸에 남은 같은 이름의 export는 무시된다. env로
바꿀 수 있는 것은 대기 상한(`DRAIN_TIMEOUT_SECONDS` 등)과 `PG_CLIENT_IMAGE`·`SHARED_PG_CONTAINER`뿐이다.

```bash
# WSL: 전용 worktree를 R에 둔다(공유 checkout은 다른 세션이 쓴다).
git -C /mnt/f/dev/kor-travel-forest worktree add --detach /mnt/f/dev/kor-travel-forest-R "$R"
cd /mnt/f/dev/kor-travel-forest-R
git show "$R:scripts/rename-deploy-identity-server14.sh" > /tmp/rename-deploy-identity-server14.sh
scp /tmp/rename-deploy-identity-server14.sh digitie@192.168.1.14:~/

# n150 (tmux)
bash ~/rename-deploy-identity-server14.sh prepare "$R"
bash ~/rename-deploy-identity-server14.sh restore-point

# WSL, R worktree: 새 디렉터리에 R을 올리기만 한다(컨테이너는 그대로).
DEPLOY_STAGE_ONLY=true ./scripts/deploy-server14.sh

# n150 (tmux)
bash ~/rename-deploy-identity-server14.sh prebuild "$R"
bash ~/rename-deploy-identity-server14.sh window "$R"   # 창
bash ~/rename-deploy-identity-server14.sh admin
bash ~/rename-deploy-identity-server14.sh finish
bash ~/rename-deploy-identity-server14.sh status
```

1. `prepare R`(라이브 변화 없음): 옛 project가 여섯 서비스로 돌고 새 project는 없는지 본다.
   `~/forest-rename/`(0700)에 스냅숏(컨테이너·이미지 ID·config-hash, Manager release, release
   파일, env 키 이름, `backups/` 목록, in-flight run), `crontab.before`, 옛 컨테이너 이미지 목록을
   남긴다. 새 디렉터리(0700)를 만들고 `.env.server14`를 `RELEASE_SHA`·`BACKEND_RUNTIME_IMAGE`만 빼고
   복사한다(0600). 되돌리기 이미지에 이 작업 전용 태그를 붙인다: `kor-travel-airport-rollback:backend`
   (옛 backend), `:code`(옛 code-server, webserver·daemon도 이것으로 되돌린다. 그들이 돌던 `c8b47811`은
   store에 없다), `:frontend`, `:gateway`(돌던 `f9f648a9`가 store에 없으면
   `kor-travel-airport-dagster-gateway:latest`로 대신하고 그렇게 출력한다). 다른 세션의
   `local/forest-pr4x:*` 태그가 지워져도 되돌리기가 이미지를 찾는다. 창 전이면 다시 실행해도 된다.
2. `restore-point`: 공용 PostgreSQL과 같은 major의 client(기본은 `kor-travel-shared-postgres`
   컨테이너의 이미지)로 두 DB를 `pg_dump -Fc`해 `~/forest-rename/restore-point/`에 둔다.
   비밀번호는 0600 passfile에만 쓰고 docker 명령줄에는 비밀번호 없는 URI만 넘긴다. 각 dump를
   `pg_restore --list`로 읽어 `TABLE DATA`가 있어야 `.dump`로 확정한다. API 백업
   (`POST /v1/admin/backups`)은 기본 120초 제한에 약 8분 걸리는 dump가 끝나지 않으므로 쓰지 않는다.
3. stage: 새 디렉터리에 R을 rsync하고 `.release-sha`를 쓴다. `backups/`와 `.env.server14`는 옮기지
   않는다.
4. `prebuild R`: R의 alembic migration 파일(CRLF 무시 내용 hash)이 옛 backend 이미지와 같고 운영 DB
   `alembic_version`이 R의 head인지 본다. revision ID만 보지 않는다(`0015`는 첫 커밋 뒤에도 고쳐졌다).
   렌더링한 새 project에 network가 없고(운영 overlay는 host network라 `kor-travel-forest-net`이
   필요 없다) 백엔드 계열 여섯 서비스가 release 태그를 쓰는지 본다. `backend`·`frontend`·
   `dagster-gateway`를 지금 env 사본으로 미리 빌드하고, 빌드한 이미지와 `:code`의 dagster 버전이 같은지 본다(같아야
   `dagster instance migrate`가 no-op이고 되돌린 옛 daemon이 metadata DB를 읽는다). 통과한 세 이미지의
   층 지문(`RootFS.Layers`의 sha256)을 `~/forest-rename/release-images`에 적는다. 이미지 ID가 아니라
   층을 적는 것은 containerd image store(n150)에서는 모든 단계가 cache hit인 재빌드도 config의 생성
   시각이 바뀌어 ID가 새로 나오기 때문이다(2026-09-28 WSL Docker 29.1.3·compose 5.1.4에서 확인: ID는
   재빌드마다 다르고 층은 같다, 내용이 바뀌면 층도 바뀐다. n150 Docker 29.6.1도 같은 containerd
   snapshotter다). backend 이미지는 `uv export --locked --extra dev`로 `uv.lock`을 requirements로 뽑아
   `pip install --no-deps`로 설치하고, 프로젝트 자체만 마지막에 `pip install -e ".[dev]" --no-deps`로 올린다.
   그래서 이미지의 Dagster는 `uv.lock`의 버전이다(#129 전에는 `pip install -e ".[dev]"`가 의존성까지 풀어
   빌드할 때의 PyPI 최신을 받았다 — 2026-09-28: `uv.lock`·CI 1.13.23, 운영 code-server 1.13.24). gate는
   여전히 소스가 아니라 빌드 결과에 건다. 버전이 다르면 아래 "Dagster 버전이 다를 때"를 따른다.
5. `window R`(창): prepare 뒤 옛 컨테이너 이미지가 바뀌지 않았는지와 migration gate를 다시 본다.
   지난 시도나 rollback이 남긴 새 디렉터리 `backups/`가 옛 것과 다르면 옛 스택을 멈추기 전에 STOP이고,
   두 쪽을 hardlink로 합치는 명령(`sudo cp -a -l --update=none -T …`, 덮어쓰거나 지우지 않는다)을
   출력한다. `sudo rm -rf` 새 `backups/`는 하지 않는다. 새 backend가 쓴 dump는 거기에만 있다. 옛 스택이
   도는 동안 env를 다시 복사하고(frontend build arg `NEXT_PUBLIC_API_BASE_URL`·`NEXT_PUBLIC_API_PORT`가
   env에서 온다) 세 이미지를 다시 빌드하고 dagster 버전 gate를 다시 본다. 보통 cache hit이고, prebuild 뒤
   빌드 캐시가 비었거나 env가 바뀌었으면 긴 빌드와 새 Dagster 버전이 중단 밖에서 드러난다(층이 바뀌면
   그렇게 출력한다). 창 전 schedule 상태를 적는다. 옛 daemon을 먼저 멈추고 run을 기다린 뒤 나머지 옛 서비스를
   `docker stop`한다(rm·down 아님). 포트 14001~14005가 비었는지 본다. 옛 `.env.server14`를 새
   디렉터리에 다시 복사해(그 사이 다른 세션의 편집을 가져온다) 두 키 밖에서 같은지 비교하고, 옛
   파일을 `.env.server14.fenced-<날짜>`로 옮긴다. 이때부터 옛 배포 스크립트는 env가 없어 멈춘다.
   `sudo cp -al`로 `backups/`를 hardlink 사본으로 만든다(같은 파일시스템, 추가 공간 없음, root 소유
   유지, 옛 사본은 그대로). 새 디렉터리에서 `deploy-server14-remote.sh`로 올린다. 새 스택이 여섯
   서비스, 여섯 컨테이너의 이미지 층이 창 전 gate를 통과한 이미지(`release-images`)와 같음, Dagster 세 서비스
   healthy·`init`, 두 project를 통틀어 daemon 하나(`docker ps`가 실패하면 0으로 세지 않고 STOP),
   backend의 `backups` bind가 새 디렉터리, `/health.release_sha`가 R, frontend 응답, schedule 상태가
   창 전과 같음을 통과하면 옛 컨테이너를 은퇴시킨다. 배포 스크립트의 `up --build`는 창 전 재빌드의
   cache hit이어야 한다(ID는 새로 나오고 층은 같다). 그 사이 캐시가 비어 pip·apt 층이 다시
   만들어졌으면 층 확인에서 STOP이다. 이때
   `dagster-migrate`는 이미 그 이미지로 돌았으므로 새 이미지의 Dagster 버전을 보고, 다르면
   `restore-point`의 `kor_travel_forest_dagster` dump가 되돌릴 지점이다. 옛 daemon은 지우고(이미지가
   store에 없어 되돌리기 재료가 아니다) 나머지 다섯은 `restart=no`로 바꿔 `*-retired-<날짜>`로 이름을
   바꾼다. 이름으로 띄우는 `docker start`·Manager Start·재부팅이 옛 스택을 되살리지 못한다. 검증 전에
   어디서 멈추든(STOP·실패·Ctrl-C·SSH 끊김(exit 129)·출력 pipe 닫힘(exit 141)) 새 스택을 daemon부터
   멈추고, env를 되돌리고, 옛 컨테이너를 daemon 마지막으로 다시 띄운다. webserver·daemon·gateway는
   돌던 이미지(`c8b47811`, `f9f648a9`)가 store에 없어 `docker start`가 실패할 수 있다. 그렇게 뜨지 않은
   서비스는 rollback 태그로 재생성한다(`rollback`과 같은 `--no-deps --no-build --force-recreate`,
   daemon은 code-server가 healthy가 된 뒤 맨 나중). 그래도 뜨지 않으면 `실패:` 줄을 남기고, 그때는
   `rollback`을 실행한다.
6. `admin`: 관리 project는 이름이 그대로라 빌드하지 않는다. 떠 있는 `forest-admin-web`·
   `forest-dagster-gateway` 이미지에 `:pre-rename` 태그를 붙이고 새 디렉터리에서
   `up -d --no-build --force-recreate`로 세 서비스를 재생성한다(bind 경로만 바뀐다). 이미지가 그대로이고
   12301·12302·12305가 응답하는지 본다. 관리 UI release SHA 파일은 옛 값을 그대로 옮긴다. 재생성이
   중간에 실패해 컨테이너가 없어져도 `admin`을 다시 실행하면 된다. 없는 컨테이너는 첫 실행이 붙인
   `:pre-rename`(`:latest`와 같아야 한다)을 기준으로 삼는다. 스크립트 없이 손으로 할 때는 다음과 같다
   (`--no-build`를 빼면 관리 UI를 R로 다시 빌드한다).

   ```bash
   cd /home/digitie/apps/kor-travel-forest
   docker image inspect -f '{{.Id}}' kor-travel-forest-admin-forest-admin-web:{pre-rename,latest} \
     kor-travel-forest-admin-forest-dagster-gateway:{pre-rename,latest}   # 짝마다 같아야 한다
   docker compose --project-name kor-travel-forest-admin --env-file .env.server14 \
     -f docker-compose.forest-admin.yml up -d --no-build --force-recreate
   ```
7. Manager 개명 release 설치: `~/install-mgr.sh <sha>` → rebind → `ktdctl targets validate
   --check-coordinates`, `ktdctl status forest`(컨테이너 `kor-travel-forest-backend-1`·
   `-frontend-1`). 창과 이 설치 사이에는 Manager의 옛 airport 카드가 컨테이너를 찾지 못한다.
8. `finish`: 어떤 컨테이너도 옛 디렉터리를 bind하거나 working_dir로 쓰지 않는지 본다. digitie
   crontab에서 옛 `n150-backup-cron.sh` 줄만 지우고(지운 줄은 `crontab.removed`에 남긴다) 옛
   디렉터리를 `mv -T`로 `kor-travel-airport.retired-<날짜>`로 옮긴다(대상이 있으면 STOP).
9. 공개 확인: `https://pr-api.digitie.mywire.org/health`, `https://pr.digitie.mywire.org/api/backend/health`,
   `https://forest.digitie.mywire.org/login`, `https://forest-api.digitie.mywire.org/health`
   200, `https://forest-dagster.digitie.mywire.org/health` 204.

frontend는 R에서 다시 빌드된다. 이전 frontend 이미지 뒤에 머지된 frontend 변경도 이때 함께 나간다.
Dagster healthcheck·`init` 반영(#45)도 이 cutover가 한다. 여섯 서비스가 모두 R로 다시 만들어지므로
아래 `redeploy-dagster-services-server14.sh`를 따로 돌리지 않는다.

`.env.server14`에는 `RELEASE_SHA`와 `BACKEND_RUNTIME_IMAGE`를 두지 않는다. release SHA는 배포 스크립트가
runtime env에 붙이고, 이미지는 배포 스크립트가 `kor-travel-forest-backend:rel-<sha12>`로 export한다.
env 파일에 이미지를 적으면 다음 배포의 `up --build`가 같은 태그를 새 코드로 덮어써 이전 release
이미지가 dangling이 된다. 누가 env 파일에 두 줄을 다시 적어도 배포 스크립트가 `source` 뒤에 둘 다
candidate 값으로 export한다(`set -a; source`가 파일의 줄을 셸 env로 올리고, 셸 env는 `--env-file`보다
우선한다). `--env-file .env.server14`만 주는 즉석 compose 실행은 `:latest` fallback을 쓰므로 배포에는
스크립트만 쓴다.

### Dagster 버전이 다를 때

`prebuild`나 `window`가 `dagster 버전이 다르다(운영 X, 빌드 Y)`로 멈추면
`uv.lock`의 Dagster가 운영 code-server와 다른 것이다. backend Dockerfile은 `uv export --locked`로
`uv.lock`을 그대로 설치하므로(#129 이후) 이미지의 Dagster는 lock 버전이다. 대개 lock을 올린 PR이 원인이다. gate를 끄거나 태그를
손으로 옮기지 않는다. 버전이 다르면 `dagster instance migrate`가 공유 metadata DB를 앞으로 올릴 수 있고,
그 뒤에는 되돌린 옛 daemon(X)이 그 DB를 읽지 못할 수 있다.

1. 창을 미룬다. 옛 스택은 그대로 돈다(`window`는 옛 스택을 멈추기 전에 멈춘다).
2. 작은 forest PR로 `backend/pyproject.toml`의 Dagster 계열을 운영 버전 X에 고정한다
   (`dagster==X`, `dagster-webserver==X`, 그와 짝인 `dagster-postgres`. 예: 1.13.24와 0.29.24).
   `uv lock`으로 `uv.lock`도 같은 버전으로 맞춘다. CI가 운영과 같은 버전을 돈다. X는
   `docker run --rm --network none --entrypoint python kor-travel-airport-rollback:code -c
   'import dagster; print(dagster.__version__)'`로 읽는다.
3. 그 PR을 머지하고 새 머지 커밋을 R로 `prepare`부터 다시 한다(stage도 새 R로).
4. Dagster를 올리는 일은 이 cutover가 끝난 뒤 따로 한다. 그때는 metadata DB dump를 먼저 뜬다.

Dockerfile은 #129부터 `uv.lock`을 따른다. 그래도 lock과 운영 `:code`가 어긋나는 것은 이 gate만 잡는다.

### 되돌리기

72시간 관찰이 끝나 정리하기 전까지는 `bash ~/rename-deploy-identity-server14.sh rollback`으로
되돌린다. 되돌릴 cutover가 없으면(옛 여섯 서비스가 돌고, 새 project는 떠 있지 않고, env fence·은퇴
디렉터리가 없음. 예: `prepare`만 한 상태) STOP이다. 옛 디렉터리 자리에 빈 디렉터리가 다시
생겼으면(옛 배포 스크립트의 `mkdir -p`, 옛 backend bind가 만든 빈 `backups/`) 지운 뒤 `mv -T`로
되돌리고, 그 밖의 내용이 있으면 아무것도 멈추기 전에 STOP이다.

먼저 새 daemon을 멈추고 창처럼 `STARTED`·`STARTING`·`CANCELING` run이 0이 되기를 기다린다(같은
`DRAIN_TIMEOUT_SECONDS` 상한). 새 code-server를 멈추면 실행 중인 유가(Playwright, 상한 4시간)·배편 run이
끊겨 data.go.kr 오퍼레이션별 한도를 버린다. 상한에 닿거나 대기 중에 끊기면 새 daemon을 다시 띄우고
아무것도 옮기지 않은 채 멈춘다. run을 끊어도 되는 비상시에는 `rollback --no-drain`으로 기다리지 않는다
(끊긴 run은 되살린 옛 daemon의 run monitoring이 실패로 정리한다). 새 webserver가 떠 있지 않아 run을 셀
수 없을 때도 `--no-drain`이 필요하다. 이렇게 끊긴 유가 run은 결과를 남기지 못하므로 회수 sensor가 오피넷 상태에
`실행 소실`을 기록하고 `forest_fuel_freshness.lost_attempt` 한 줄을 남긴다(`docs/runbooks/dagster-recovery.md`). 복구가
끝나면 관리 화면에서 그 run을 "재시도"해 같은 회차를 체크포인트에서 이어 한다(정기 예약은 옮기지 않는다). 재시도하지
않으면 다음 정기 tick(최대 8시간)까지 유가가 갱신되지 않는다.

그다음 나머지 새 project를 멈추고, 옛 env를 되돌리고, 옛 스택을 rollback 태그로 재생성한다
(code-server·webserver → backend·gateway·frontend → daemon 마지막, `--no-deps --no-build
--force-recreate`). 관리 스택은 `:pre-rename` 이미지로 옛 디렉터리에서 재생성하고, 지운 crontab 줄을
다시 넣고, 새 디렉터리의 env는 `.env.server14.rolled-back-<시각>`으로 옮긴다. Manager는 스냅숏의 이전
sha로 다시 설치하고 rebind한다. Manager만 따로 되돌리지 않는다(live 필드가 함께 바뀐다).
migration gate와 dagster 버전 gate를 통과한 이미지만 떴으므로(검증이 이미지 층을 본다) 스키마는 그대로다.

### 관찰과 정리

72시간 동안 Dagster schedule run이 정상인지, Manager 상태가 초록인지 본다. Manager forest 백업
역할(#430)은 창 전에 설치됐다(digitie crontab: `forest_dagster` 매일 16:50Z, `forest` 3일마다
17:15Z, `~/backups/forest*/`). 창 뒤 첫 정기 dump가 생긴 것을 확인하기 전에는 `restore-point` dump를
지우지 않는다.

정리하기 전까지 n150에서 `docker system prune`·`docker image prune`·`docker builder prune`을 하지
않는다. Manager 디스크 카드가 `sudo -n docker system prune --all --volumes`를 권해도 따르지 않는다.
은퇴한 컨테이너는 멈춰 있고 rollback 태그는 그 멈춘 컨테이너만 쓰므로 `prune --all`이 모두 지운다.
그러면 `rollback`은 "rollback 태그가 없다"로 멈춘다. prune을 막을 수 없는 사정이면 창 뒤에 네 이미지를
파일로 남긴다(약 5 GB, 루트 디스크 여유를 먼저 본다). 지워졌으면 `docker load -i`로 태그가 돌아온다.

```bash
docker save -o ~/forest-rename/rollback-images.tar kor-travel-airport-rollback:{backend,code,frontend,gateway}
chmod 600 ~/forest-rename/rollback-images.tar
# 되돌리기 전에 태그가 없으면: docker load -i ~/forest-rename/rollback-images.tar
```

관찰이 끝나면 직접 실행한다(되돌릴 수 없다).

```bash
stamp=$(cat ~/forest-rename/stamp)
docker rm kor-travel-airport-{backend,frontend,dagster-code-server,dagster-webserver,dagster-gateway}-1-retired-$stamp
docker network rm kor-travel-airport_default kor-travel-airport-net
docker image rm kor-travel-airport-rollback:{backend,code,frontend,gateway} \
  kor-travel-forest-admin-forest-admin-web:pre-rename \
  kor-travel-forest-admin-forest-dagster-gateway:pre-rename \
  kor-travel-airport-backend:{latest,pr39-70a563e,pr39-f2d247f,pr40-0d7d292,pr41-3a6a1c3} \
  kor-travel-airport-frontend:latest kor-travel-airport-dagster-gateway:latest
sudo rm -rf /home/digitie/apps/kor-travel-airport.retired-$stamp   # .env.server14.* 백업 포함
```

legacy volume `parking-radar_parking_radar_postgres_data`는 n150에 없다(2026-10-02 확인).
`deploy-server14-remote.sh`의 임시 개명 guard와 그 테스트는 ADR-011에서 지웠다. 그 뒤로 쌓이는
`kor-travel-forest-backend:rel-*` 태그는 위 "n150 현재 운영 절차"의 보존 규칙(지금 release와 바로 전
release만 남긴다)을 따른다.

## PostgreSQL 별도 컨테이너 (T-032)

PostgreSQL은 `docker-compose.yml`(backend/frontend)이 아니라 `docker-compose.db.yml`에서
독립 lifecycle로 관리한다(`kor-travel-docker-manager`의 "DB는 앱과 분리된 컨테이너로
운영한다" 패턴을 단일 프로젝트 규모로 축소 적용). 두 스택은 외부 네트워크
`kor-travel-forest-net`으로 통신한다.

```bash
# DB 스택 (거의 재기동하지 않음 — 앱 배포와 무관한 lifecycle)
docker compose --project-name kor-travel-forest-db -f docker-compose.db.yml up -d

# 앱 스택 (배포마다 재빌드) — DB 스택이 먼저 떠 있어야 한다
docker compose --project-name kor-travel-forest -f docker-compose.yml up -d --build
```

`scripts/deploy-server14.sh`는 DB 스택이 이미 떠 있으면 건드리지 않고, 없을 때만 올린다 —
매 배포마다 postgres 컨테이너를 재생성하지 않는다.

운영 데이터는 공용 PostgreSQL로 옮겨 이 스택은 쉬고 있다. volume 이름은 ADR-011에서
`kor-travel-forest_postgres_data`로 바꿨다(옛 `parking-radar_parking_radar_postgres_data`는 n150에
없다). 다른 호스트에 옛 볼륨이 있으면 이름으로 이어 붙이지 말고 dump/restore로 옮긴다.

**전환 절차(운영 서버, 최초 1회)**: (1) `pg_dump`로 백업 생성, (2) 기존 `docker-compose.yml`
(postgres 포함 구버전)로 `docker compose stop postgres`(볼륨은 유지, 컨테이너만 중지),
(3) `docker-compose.db.yml`로 새 DB 스택을 올려 같은 볼륨에 연결, (4) 행 수·최신 관측
시각이 전환 전과 같은지 확인, (5) `.env.server14`의 포트 값을 갱신하고 앱 스택을 새 포트로
배포, (6) reverse proxy를 새 API(`14001`)/web(`14002`) 포트로 갱신.

## 로컬 개발 실행

DB 스택을 먼저 올려야 앱 스택이 연결할 `kor-travel-forest-net` 외부 네트워크가 생긴다(T-032). 운영
overlay(`docker-compose.shared.yml`)는 모든 서비스를 host network로 돌려 이 network를 쓰지 않는다.

```bash
docker compose -f docker-compose.db.yml up -d
docker compose build
docker compose up -d
```

접속:

- 프론트엔드: [http://localhost:3000](http://localhost:3000)
- 백엔드 문서: [http://localhost:8000/docs](http://localhost:8000/docs)

## odroid 배포 계획(ADR-014 — 2026-10-13 최초 전환 계획, 이력)

> **이력 절.** ADR-014는 accepted(2026-10-19 운영 수용)이고 아래는 최초 전환 때의 계획이다. 현재 절차는 위
> "현재 Odroid 정본"·"T-TRN-01 source 배포 계약" 절과 [Manager 대조](../audits/2026-10-19-manager-contract-alignment.md)가 정본이다
> (특히 아래의 odroid `ensure dagster`는 현재 Manager `dagster-plane converge`로 대체됐다). 아래의 B1~B11·결정 번호는
> [ADR-014 설계 원문](../audits/2026-10-13-odroid-transition-design.md)의 것이다.

[ADR-014](../adr/014-odroid-host-and-deploy-host-flag.md)·Manager ADR-58(proposed)에 따라 forest 스택 전체
(backend·frontend·code-server·forest-admin·gateway, 그리고 odroid 로컬 PG `kor_travel_forest`·RustFS·공용 plane)를
odroid `192.168.1.13`에서 운영한다. 포트·compose project(`kor-travel-forest`, `kor-travel-forest-admin`)·앱 디렉터리
`/home/digitie/apps/kor-travel-forest`는 n150과 같고 호스트만 바뀐다. **아래 명령·파일명(`deploy-prod.sh`, `.env.prod`)은
T-TRN-01이 만들기 전까지 존재하지 않는다.** 단계 번호(4a/4b/5·해체 11)는 Track 2 설계 최종본 §11.2·§11.5의 것이고, 저장소 안
정본은 Manager 런북 `docs/prod-deployment.md` §9(§9.2 플립 PR 배포 절차·§9.5 검증 체크리스트·§9.6 n150 해체 — Manager Track 2 문서
PR에 수록, 머지 예정)다. Manager ADR-58 본문은 절차를 그 런북에 위임하므로 "ADR-58 §11.x"라는 절은 없다.

### 전제(odroid 쪽, Manager 런북이 정본)

- odroid 초기화 완료: 2026-10-13 03:4xZ 기준 **완료** = WSL 직접 ssh(키)·NOPASSWD sudo(`sudo -n` 동작)·docker 그룹·NTP 수동
  동기(시계 2026). **미완** = timesyncd 부팅 순서 사이클 drop-in(재부팅 뒤 재발 가능), `docker compose` v2·buildx 설치, 방화벽,
  NVMe 디렉터리 트리·fstab bind, swapfile. 미완 항목은 Manager `docs/prod-deployment.md` §9.1(T-OPS-01)이 맡고, 이 런북은 **재검사하지
  않고 Manager §9.5 체크리스트의 해당 행이 PASS로 기록돼 있는지만 본다** — 효과가 오늘의 수동 상태로도 초록이 되는 검사는 쓰지
  않는다: NTP는 "재부팅 2회마다 `systemctl show systemd-timesyncd -p ConditionTimestamp`가 비어 있지 않음 ∧ synchronized yes ∧
  `/var/lib/systemd/timesync/clock` mtime 갱신"(§9.5 NTP 행 — `timedatectl`의 `synchronized: yes` 하나는 2026-10-13 수동
  `set-ntp true` 상태로도 통과하므로 **그것만으로는 통과시키지 않는다**); compose는 "Manager compose `docker compose config` 렌더
  성공"(§9.1-5·§9.5 compose 행 — 버전 문자열이 아니다); 디스크는 `swapon --show`에 `/mnt/media/kor-travel/swapfile` 4 G ∧
  `findmnt -T /home/digitie/kor-travel-shared-data/pgdata -o SOURCE`가 NVMe 장치(§9.5 디스크 행); 주소는 `ip -4 addr show eth0`에
  `192.168.1.13/24` ∧ §9.5 "DHCP 임대 갱신 뒤에도 `.13` 유지" 행 PASS(OPNsense 예약 — 설계 §14-20 소유자 결정; 이 절의 `.13`
  리터럴 전부의 전제).
- odroid Manager 설치(현지 arm64 wheelhouse) → `ensure dagster`(**PG 11000 포함**, 빈 workspace plane healthy) → 롤 bootstrap
  (`kor_travel_forest` / `kor_travel_forest_app`; `kor_travel_forest_dagster`는 **만들지 않는다**) → `ensure storage`
  (RustFS 12101, 버킷 `kor-travel-forest-raw`) → `ensure cadv`.
- `.env.prod`(101 키 — head `eb40e3b` `.env.server14.example`의 `KEY=` 줄 수) 반입: **시작점은 n150 실파일 `.env.server14`**(예시
  파일 `.env.server14.example:19`의 `BACKEND_INTERNAL_URL=http://backend:8000`은 원격 검사 `scripts/deploy-server14-remote.sh:71`의
  `http://127.0.0.1:14001`과 어긋난다 — T-TRN-02가 고친다)를 복사해 아래 네 값을 바꾸고, **호스트별 비밀 두 쌍은 odroid Manager
  root `.env`에서 가져온다**(표 아래 두 행). **소유·권한은 n150과 같이 `digitie:digitie 0600`**(ADR-014 결정 1 — 원격 단계가 digitie로
  `source`·`awk`·`docker compose --env-file`을 돌린다: `scripts/deploy-server14-remote.sh:43-44`, `:91`, `:121`; 운영 UI
  `scripts/deploy-forest-admin-server14.sh:23-51`, `:114`; 토큰 `scripts/set-forest-admin-write-token.py:14`, `:41-48`).
  root 0600으로 두면 4b의 `source` 단계가 권한 오류로 멈춘다. 대가: Samba `[homes]` 공유 루트가 `/home/digitie`라 digitie SMB
  자격으로 읽힌다 — ADR-014 결과(부정)·열린 결정 A(소유자). 비밀번호 SSH 단계에서는 보내지 않는다.

| 키 | n150 값 | odroid 값 | 규칙 |
|---|---|---|---|
| `TRUSTED_HOSTS_CSV` | `192.168.1.14,pr…,pr-api…,localhost,127.0.0.1,testserver,backend` | `192.168.1.13,…`(나머지 동일) | LAN 항목 = 배포 host addr |
| `CORS_ORIGINS_CSV` | `http://192.168.1.14:14002,https://pr…,https://pr-api…` | `http://192.168.1.13:14002,…` | 같음 |
| `SERVICE_EXPORT_ALLOWED_CLIENTS_CSV` | `127.0.0.1/32,::1/128` | `127.0.0.1/32,::1/128,192.168.1.14/32` | Map code-server가 n150에서 LAN peer로 부른다 |
| `NEXT_PUBLIC_FOREST_DAGSTER_URL`(T-TRN-02 신설 build arg) | (없음 — 코드 기본 `https://dagster.digitie.mywire.org`) | odroid plane 공개 host(Manager ADR-58 "열린 결정" 4 — 소유자) | 운영 UI 재build |
| `KOR_TRAVEL_DAGSTER_SHARED_APP_PASSWORD`(`.env.server14.example:12`) | n150 Manager `.env`의 값 | **odroid Manager root `.env`의 같은 키**(호스트별 발급; n150과 같게 할지는 소유자) | compose가 이 값으로 `KOR_TRAVEL_DAGSTER_SHARED_PG_URL`(`docker-compose.shared.yml:28`, loopback 리터럴)을 만든다 — 틀리면 code-server가 healthy가 되지 않아 배포가 exit |
| `RUSTFS_ACCESS_KEY_ID`·`RUSTFS_SECRET_ACCESS_KEY`(`:62-63`) | n150 RustFS 키 | **odroid Manager `.env`의 RustFS 키** | 틀리면 KRIC XLSX 업로드 403 |
| `DATABASE_URL`·`DAGSTER_POSTGRES_URL`·`RUSTFS_ENDPOINT_URL`·`BACKEND_INTERNAL_URL`·`FOREST_*_INTERNAL_URL` | loopback | **불변**(URL; 비밀번호 부분은 odroid 롤 bootstrap 값) | PG·RustFS·plane이 odroid 로컬 |

### 순서(설계 §11.2 = Manager `prod-deployment.md` §9.2: 4a → 4b → 5)

1. **4a(플립 PR, Manager)**: registry `forest: {host: odroid}` + 파생물(workspace ×2·compose 기본값 `.13:14001`·Prometheus
   타깃) 머지 → n150 Manager 재설치 → **n150 forest code-server `stop`**(수집 중지 = 공백 시작 — `SCHEDULER_MODE=dagster`라 cs가
   유일한 수집 프로세스; backend·frontend는 아직 둔다) → n150 `ensure dagster`(plane 재생성, map/pinvi/conc tick 공백 ≈2 min) →
   odroid Manager 같은 sha 재설치 → odroid root `.env` workspace digest 갱신 → `ktdctl targets validate` → **odroid `ensure dagster`**
   (플립 PR workspace 반영 — webserver가 location `kor-travel-forest`를 **load error 상태로 싣는다**; code-server는 아직 없다.
   ADR-014 결정 10·[B10](../audits/2026-10-13-odroid-transition-design.md#컨텍스트): 원격 배포 단계는 webserver workspace에 이 location이 없으면(`absent`) `scripts/deploy-server14-remote.sh:222-226`에서
   exit 2이므로 이 단계가 4b보다 **앞**이어야 한다. Manager §9.2 ②는 아직 이 순서를 적지 않았다 — Manager 쪽 전달 사항, T-TRN-04 대조).
   효과: odroid `curl 127.0.0.1:11002/graphql`의 workspace에 `kor-travel-forest` 항목이 있고 typename이 `RepositoryLocation`이
   아닌 load error(`PythonError` 류)다 — T-TRN-01이 첫 배포에서 그 값을 기록한다.
2. **4b(이 저장소)**: 전제 — T-TRN-03a(금지 문구 교체)가 머지돼 있어야 한다(아니면 `AGENTS.md`·`SKILL.md`·`CLAUDE.md`가 이 단계를
   금지한다). n150 또는 WSL에서, tmux/nohup 아래
   ```bash
   ./scripts/deploy-prod.sh --host 192.168.1.13                  # T-TRN-01 뒤에만 존재
   ./scripts/deploy-forest-admin-prod.sh --host 192.168.1.13  # 같은 T, 운영 UI(12301/12305) — Dagster 링크 build arg 포함
   ```
   효과 검사(두 스크립트가 한다, 거부 = exit 2): 원격 IPv4 집합 ∋ `192.168.1.13` ∧ Manager 설치됨 ∧
   `sudo -n ktdctl targets validate --json`에서 `k = targets.forest.host`(hosts **키**, 예 `odroid` — `host:`를 생략한 default
   target에서도 resolve된 키가 실린다, 비어 있으면 거부)를 읽어 `hosts.<k>.addr == "192.168.1.13"`(두 스크립트 모두 같은 키;
   registry에 `forest-admin` target은 없다; `hosts` 필드 부재·키 없음도 거부 — Manager T-MGR-01a 출력 계약, ADR-014 "후속") ∧
   `.env.prod`를 호출 사용자(digitie)가 읽을 수 있음 ∧ 이미지 dagster 버전 == odroid plane 버전(기존 검사 그대로) ∧ odroid webserver
   workspace에 location 있음(4a 마지막 단계의 결과 — 기존 가드 `remote.sh:222-226` 그대로). 이어서 fresh `migrate`(Alembic head) →
   backend·frontend·code-server 기동 → webserver가 code-server를 다시 로드해 `RepositoryLocation`(`wait_location_loaded`, 최대 3분 —
   ADR-014 결정 10 전제 ②; 당시 계획은 안 되면 odroid `ensure dagster` 1회로 webserver 재생성 뒤 재시도 — 현재는 Manager
   `dagster-plane converge`, [Manager 대조](../audits/2026-10-19-manager-contract-alignment.md)) → 운영 UI 배포. **첫 빌드 직후 Opinet
   Chromium headless smoke 1회(arm64)** — 실패면 `.env.prod`에 `OPINET_BROWSER_ENABLED=false`를 두고 진행한다(유가만 비활성;
   `FOREST_COLLECTION_ENABLED=false`는 고속도로 수집까지 끄므로 쓰지 않는다 — ADR-014 결정 7·[B9](../audits/2026-10-13-odroid-transition-design.md#컨텍스트)).
3. **참조 로드(쿼터 창)**: fresh DB이므로 KRIC 시간표(≤500회/48 h — `.env.server14.example:55-57`), 해상 기준정보(3일마다 03:00,
   run당 data.go.kr 요청 3건 — `backend/app/dagster/definitions.py:599`, `docs/architecture/shared-db-dagster.md` 수집 일정 표),
   휴게소 기준정보·유가(ADR-013), Opinet 유가(8시간 주기; 4b의 Chromium smoke가 통과한 경우만)가 각 schedule의 다음 tick에서
   채워진다. 1~2일 걸린다; 수동으로 앞당기지 않는다(한도).
4. **5(consumer 전환 — 공개 경로 먼저, 그 뒤 n150 stop → Map 게이트)**: n150 `ensure map`(forest URL `.13:14001` 기본값 반영,
   code-server 재생성 — Map은 HAProxy가 아니라 이 주소로 직접 부른다) → odroid `/health` 200·첫 5분 스냅샷 SUCCESS 확인 뒤
   **HAProxy(OPNsense) `pr`/`pr-api`/`forest`/`forest-api` backend → `.13:14002/14001/12305/12301`**(공개 경로 선전환; 공개
   `pr.`/`pr-api.` 4 host 200 확인) → **n150 forest backend·frontend stop** — n150 `/home/digitie/apps/kor-travel-forest`에서
   ```bash
   docker compose --project-name kor-travel-forest --env-file .env.server14 -f docker-compose.yml -f docker-compose.shared.yml stop backend frontend
   docker ps -a --filter name=kor-travel-forest-backend-1 --format '{{.Status}}'   # Exited …
   ```
   (원격 배포 스크립트의 `compose()` 모양 `scripts/deploy-server14-remote.sh:121`; 운영 UI project 12301/12305는 공개 host가 이미 `.13`이라
   그대로 둔다) → **Map export 1회 성공**을 n150 backend `Exited` 상태에서 확인(odroid access log peer `192.168.1.14`) → `pr2` host 제거
   (소유자 §14-2 미결 — ADR-014 가정) → n150 cron `run-standalone-backup.sh forest`를 odroid로 이동. 이 순서는 Manager §9.2 ④
   ("stop 상태에서 … 확인한 뒤 HAProxy")와 다르다 — `pr-api.`가 n150 backend로 가는 forest에서는 그 순서가 stop~전환 사이 공개 503을
   만들고, Map 게이트는 HAProxy와 무관하므로 선전환한다(ADR-014 결정 8, 설계 이탈 — Manager 쪽 전달). 대안을 택하면(§9.2 ④ 순서 유지)
   "n150 stop ~ HAProxy 전환" 사이 outage 창(Map export 다음 run까지, 분 단위)을 소유자가 수용한 것으로 적는다.
5. **해체(설계 §11.5 단계 11 = Manager `prod-deployment.md` §9.6)**: n150 forest 두 compose project `docker compose rm -sf <서비스 목록>`(bare `down` 금지 —
   map/pinvi/PG까지 내린다), 공용 PG `kor_travel_forest`·`kor_travel_forest_dagster` drop, 이미지 정리. 그 전까지는
   "n150 Manager 옛 sha 재설치 + code-server start(+ backend·frontend start, HAProxy `.14`로 복귀)"로 되돌릴 수 있는 상태를 유지한다.

### 게이트(효과 기반; 하나라도 빨강이면 다음 단계로 가지 않는다)

- [ ] 4a 끝: odroid webserver workspace에 `kor-travel-forest` 항목 존재(load error 상태; `absent`가 아님) — ADR-014 결정 10 전제 ①.
- [ ] odroid `/health`의 `release_sha` == 배포 SHA; code-server healthy(= `dagster_shared` 비밀번호가 맞다는 효과); odroid webserver가
      location `kor-travel-forest`를 `RepositoryLocation`으로 실음(결정 10 전제 ②); 12 schedule RUNNING; RustFS 버킷
      `kor-travel-forest-raw` 목록 조회가 odroid 키로 200(KRIC XLSX 업로드 경로).
- [ ] **같은 시각 run이 두 호스트에 0건**(n150 code-server stop 시각 ~ odroid 첫 tick 사이 n150 `collection_runs` 증가 0).
- [ ] 5분 스냅샷(공항·고속도로) 첫 run SUCCESS; 돌발 export `/v1/service/exports/highway-incidents/active`가 n150에서 200
      (토큰 + peer `.14`). 503이면 돌발 수집의 `last_error`를 본다 — `empty incident set after one re-fetch`는 상류 0건 거부라
      배포 결함이 아니다(다음 정상 수집에서 200).
- [ ] HAProxy 4 host 전부 200(`.13` backend) — n150 stop **전**.
- [ ] n150 backend·frontend 컨테이너 `Exited` 상태에서 Map forest export 1 run 성공 + odroid access log peer `192.168.1.14`.
- [ ] NTP(odroid): Manager §9.5 NTP 행 PASS 기록(재부팅 2회 뒤 `ConditionTimestamp` 비어 있지 않음 ∧ synchronized yes) — 수동
      `set-ntp true` 상태의 `synchronized: yes`만으로는 통과시키지 않는다. Map의 돌발 ±30 min 시계 검사가 fail-closed라 재부팅 뒤
      시계가 틀리면 Map 적재가 거부된다.
- [ ] 주소: `ip -4 addr show eth0`에 `192.168.1.13/24` ∧ Manager §9.5 "임대 갱신 뒤 `.13` 유지" 행 PASS.
- [ ] Opinet Chromium headless smoke 1회(arm64) — 실패면 `OPINET_BROWSER_ENABLED=false`(유가만 비활성, 고속도로 수집은
      그대로)로 두고 다른 게이트는 진행; 그 사실을 T-TRN-04가 기록한다. `FOREST_COLLECTION_ENABLED=false`로 두면 위의
      고속도로 스냅샷·돌발 export·Map export 게이트가 같이 비므로 그 fallback은 없다.
- [ ] 메모리(T-TRN-05 뒤): `docker inspect`의 `HostConfig.Memory`·`MemorySwap`이 다섯 서비스에서 같은 값(swap 0 효과); Opinet run
      ≥1회 포함 창에서 OOM-kill 0.
- [ ] `pr2` 404/제거(소유자 §14-2 미결 — ADR-014 가정).
- [ ] legacy 자산 삭제 조건(T-TRN-03b): 위 게이트 전부 초록 — 그 전까지 `docker-compose.odroid.yml`·`deploy/odroid/*`·
      `scripts/deploy-odroid.ps1`·`scripts/odroid-status.ps1`(ADR-014 결정 6의 [집합 M](../audits/2026-10-13-odroid-transition-design.md#결정); 그중 fail-closed 마커는
      `docker-compose.odroid.yml`·`deploy/odroid/remote-deploy.sh`·`scripts/deploy-odroid.ps1` 셋)는 그대로 둔다. (13번 금지 **문구**는
      이와 달리 4b **전**에 T-TRN-03a가 교체한다 — 소유자 §14-2 결정 직후.)

## Historical: 기존 13번/ODROID 설정 (실행 금지)

아래는 과거 SQLite/10분 운영의 참고 기록이며 현재 실행 절차가 아니다.
현재 Odroid 작업은 위 현재 정본 절·ADR-014를 따른다. legacy M6 삭제와 실제 서비스·볼륨의 은퇴는 구분한다.

이 절의 환경변수·포트·스크립트는 과거 기록이다. 당시의 `scripts/deploy-odroid.ps1`와
`deploy/odroid/remote-deploy.sh`는 #92에서 삭제돼 저장소에 없다(fail-closed 차단 파일도 아니다).
운영 변경은 위의 현재 Odroid 정본 절과 `scripts/deploy-prod.sh --host`만 사용한다.

## 기존 실데이터 설정

`.env` 또는 셸 환경 변수에 다음 값을 넣는다.

```env
ENABLE_SCHEDULER=true
SEED_SAMPLE_DATA=false
USE_SAMPLE_CLIENT_WHEN_NO_KEY=false
COLLECT_INTERVAL_SECONDS=600
MANUAL_COLLECT_MIN_INTERVAL_SECONDS=600
UPSTREAM_RATE_LIMIT_BACKOFF_SECONDS=3600
ENABLE_INCHEON_COLLECTION=true
ENABLE_INCHEON_FEE_COLLECTION=true
AIRPORT_CODES_CSV=CJJ,CJU,GMP,HIN,ICN,KUV,KWJ,MWX,PUS,RSU,TAE,USN,WJU,YNY
DATA_GO_KR_SERVICE_KEY=...
```

설명:

- `ENABLE_SCHEDULER=true`
  - 10분 주기 자동 수집
- `SEED_SAMPLE_DATA=false`
  - live 운영에서는 샘플 시계열을 다시 넣지 않도록 유지
- `USE_SAMPLE_CLIENT_WHEN_NO_KEY=false`
  - 인증키가 없을 때 샘플로 조용히 떨어지지 않도록 강제
- `COLLECT_INTERVAL_SECONDS=600`
  - 10분
- `MANUAL_COLLECT_MIN_INTERVAL_SECONDS=600`
  - 수동 수집도 10분 제한
- `ENABLE_INCHEON_COLLECTION=true`
  - 인천공항 주차 현황을 별도 API로 수집
- `ENABLE_INCHEON_FEE_COLLECTION=true`
  - 인천공항 주차요금 규칙을 별도 API로 수집
- `AIRPORT_CODES_CSV`
  - 인천공항까지 운영하려면 `ICN`을 반드시 포함

- `client_mode=live` 상태에서는 `SEED_SAMPLE_DATA=false`를 기본값으로 사용한다.
- 샘플 시드가 필요하면 `client_mode=sample`에서만 켠다.
- `15056803` 카탈로그의 개발계정 트래픽 표기와 별개로, ODROID 실측에서는 100회 성공 후 101번째부터 제한 에러가 재현됐다.
- 중복 수집기를 제거한 현재 기준으로는 ODROID live와 local live 검증 스택의 기본값을 10분 주기로 둔다.
- 같은 인증키를 쓰는 live 수집기는 동시에 하나만 유지한다.
- live 수집기가 한도 초과를 감지하면 `UPSTREAM_RATE_LIMIT_BACKOFF_SECONDS` 동안 API 호출을 건너뛴다.
- `15056803` 공식 문서상 개발계정 트래픽은 `5,000/일`이지만, 실제 운영에서는 더 이르게 `LIMITED NUMBER OF SERVICE REQUESTS EXCEEDS ERROR.`가 발생할 수 있다.
- 그래서 ODROID live는 하루 단위로 멈추지 않고, 짧은 backoff 뒤 다시 시도해 회복 시점을 놓치지 않도록 한다.
- ODROID live 저장 대상 공항은 `CJJ,CJU,GMP,HIN,ICN,KUV,KWJ,MWX,PUS,RSU,TAE,USN,WJU,YNY`다.
- 한국공항공사 `15056803`이 한도 초과 상태여도 인천공항 전용 `15095047`, `15095053`은 계속 시도한다.
- ODROID에는 `parking-radar` 외 별도 수집기(`airport-parking-monitor`)를 동시에 띄우지 않는다.
- 특히 `parking-collector.timer`가 살아 있으면 10분마다 `GMP,PUS,CJU,TAE`를 추가 호출해 같은 인증키를 소모한다.

임시 운영 예약:

- `2026-05-01` 기준 ODROID의 `UPSTREAM_RATE_LIMIT_BACKOFF_SECONDS`를 `409567`로 임시 변경해 다음 원 API 재시도를 `2026-05-06 00:00:00 KST` 이후로 미뤘다.
- `parking-radar-restore-backoff.timer`가 `2026-05-05 06:00:00 KST`에 실행되어 `.env.odroid`의 backoff 값을 `3600`으로 되돌리고 backend 컨테이너를 재생성한다.
- 예약 로그는 ODROID의 `/home/digitie/apps/parking-radar/logs/restore-backoff-20260505.log`에 남긴다.

## ODROID M1S 배포 파일

아래 파일은 저장소에 없다. legacy M6 은퇴(T-TRN-03b)와 #92에서 삭제됐고, `.env.odroid`는 원래 추적하지 않는
운영 파일이었다. 당시 이름만 기록으로 남긴다.

- 운영용 compose: `docker-compose.odroid.yml`
- 운영용 환경 파일: `.env.odroid`
- 로컬 배포 스크립트: `scripts/deploy-odroid.ps1`
- 상태 확인 스크립트: `scripts/odroid-status.ps1`
- 원격 실행 스크립트: `deploy/odroid/remote-deploy.sh`

비밀값 관리:

- 공공데이터 인증키 `DATA_GO_KR_SERVICE_KEY`는 ODROID의 `/home/digitie/apps/parking-radar/.env.odroid`에 저장한다.
- 배포 패키지는 `.env`, `.env.*`를 제외하므로 로컬의 `.env.odroid`가 서버의 운영 키를 덮어쓰지 않는다.
- 로컬 `.env.odroid`는 접속 대상, 포트, 배포 경로 같은 배포 연결 정보 확인용으로만 사용하고, 운영 비밀값의 기준은 서버 파일이다.
- 관리자 토큰 기능은 사용하지 않는다. 브라우저에는 공공데이터 API 키를 요구하거나 노출하지 않는다.

기본 저장 정보:

- `ODROID_HOST=192.168.1.13`
- `ODROID_USER=digitie`
- `ODROID_APP_DIR=/home/digitie/apps/parking-radar`
- `PUBLIC_WEB_PORT=3000`
- `PUBLIC_API_PORT=18000`
- `BACKEND_INTERNAL_URL=http://backend:8000`
- `NEXT_PUBLIC_API_BASE_URL=` 비움
- `CORS_ORIGINS_CSV=http://192.168.1.13:3000,https://pr2.digitie.mywire.org,http://localhost:3000`
- `TRUSTED_HOSTS_CSV=192.168.1.13,pr2.digitie.mywire.org,localhost,127.0.0.1,testserver,backend`
- `ENABLE_API_DOCS=false`

포트 메모:

- 현재 ODROID에서는 `8000` 포트를 Portainer가 사용 중이다. (과거 기록 — 2026-10-13 실측에서는 8000이 `parking-radar` uvicorn
  404이고 Portainer는 9443이다; ADR-014 [B7](../audits/2026-10-13-odroid-transition-design.md#컨텍스트).)
- 따라서 `parking-radar` 백엔드는 `18000` 포트를 기본값으로 사용한다.
- 프론트는 기본적으로 같은 origin의 `/api/backend`를 호출하고, Next.js 서버가 Docker 내부의 `BACKEND_INTERNAL_URL`로 프록시한다.
- 기존 13번 외부 서비스 주소는 `https://pr2.digitie.mywire.org/`를 기준으로 한다.

비밀번호는 저장하지 않으며, 배포 시에만 입력한다.

## ODROID 배포 절차 (비활성화됨)

ODROID 배포 절차는 폐기되었으며 실행하지 않는다.

1. `WSL2` 셸에서 1차 테스트를 실행한다.
2. `WSL2 + Docker`에서 2차 테스트를 실행한다.
3. 두 단계가 모두 통과하면 Windows PowerShell에서 배포 스크립트를 실행한다.
4. 배포 후 ODROID 웹/API 스모크 체크를 확인한다.

Windows 로컬 PowerShell 테스트만으로 ODROID에 배포하지 않는다. PowerShell은 배포 스크립트 실행과 원격 상태 확인 보조 도구로만 사용한다.

옛 `.\scripts\deploy-odroid.ps1`는 #92에서 삭제돼 저장소에 없다. 현재 운영에는 위 현재 정본 절·ADR-014 절차를 사용한다.

이 절은 당시 n150 배포의 역사적 기록이다. 현재 운영은 위 [현재 Odroid 정본](#현재-odroid-정본2026-10-19)과 scripts/deploy-prod.sh를 따른다.

호환성 메모:

- 원격 서버는 `docker compose` 플러그인만 있는 경우도 있고, `docker-compose` 바이너리만 있는 경우도 있다.
- 배포 스크립트는 두 방식을 모두 지원해야 한다.
- `.env.odroid`는 원격 셸에서 먼저 로드하므로 `--env-file` 지원 여부에 배포가 의존하지 않도록 유지한다.
- 배포 아카이브에는 `.env`, `.env.*`를 포함하지 않는다. 서버에 저장된 `.env.odroid`가 운영 환경의 단일 기준이다.
- `.env.odroid`는 원격 bash가 `source`로 읽으므로 UTF-8 without BOM, LF 줄바꿈을 유지한다. PowerShell `Set-Content -Encoding utf8`은 환경에 따라 BOM을 붙일 수 있어 원격에서 `$'\ufeffKEY=value\r': command not found` 오류를 만들 수 있다.
- Compose 구현에 따라 `sudo` 실행 시 셸 환경 변수가 사라질 수 있으므로, 원격 스크립트는 `.env.odroid`를 `.env`로도 연결해 Compose가 직접 읽게 한다.
- `docker-compose 1.29` 계열에서는 컨테이너 재생성 중 `ContainerConfig` 오류가 날 수 있다.
- 현재 n150 배포는 기존 Compose project를 내리지 않고 candidate artifact를 교체한다.
- 백엔드 healthcheck가 안정되기 전에는 프론트가 `depends_on`에서 실패할 수 있으므로, 원격 배포는 `backend -> health 확인 -> frontend` 순서로 올린다.

## 프론트 API 주소 결정 방식

- `NEXT_PUBLIC_API_BASE_URL`이 비어 있으면 브라우저는 같은 origin의 `/api/backend`를 호출한다.
- Next.js 서버의 `/api/backend/*` 라우트가 `BACKEND_INTERNAL_URL`로 요청을 프록시한다.
- Docker/ODROID 기본값은 `BACKEND_INTERNAL_URL=http://backend:8000`이다.
- WSL에서 Next.js를 직접 실행할 때는 `BACKEND_INTERNAL_URL=http://localhost:8000`을 사용한다.
- 명시적으로 내부/외부 API를 직접 호출해야 할 때만 `NEXT_PUBLIC_API_BASE_URL`을 채운다.

이 방식은 기존 13번 LAN IP(`http://192.168.1.13:3000`)와 외부 HTTPS 도메인(`https://pr2.digitie.mywire.org/`)을 같은 빌드로 처리하고, HTTPS 페이지가 별도 HTTP API 포트를 직접 호출하면서 생기는 mixed content/CORS 문제를 피하기 위한 것이다.

## 공개 서비스 보안 기준

- 운영에서는 `ENABLE_API_DOCS=false`로 `/docs`, `/redoc`, `/openapi.json`을 공개하지 않는다.
- `TRUSTED_HOSTS_CSV`에는 운영 도메인과 필요한 내부 호스트만 넣는다.
- `CORS_ORIGINS_CSV`에는 실제 웹 origin만 넣고 와일드카드를 쓰지 않는다.
- `ENABLE_MANUAL_COLLECT=false`인 운영 profile에서는 `POST /v1/admin/collect`가 404로
  비활성화되고 웹 proxy도 해당 경로를 전달하지 않는다.
- 브라우저에는 공공데이터 API 키를 요구하거나 노출하지 않는다.
- 백엔드는 `X-Content-Type-Options`, `X-Frame-Options`, `Referrer-Policy`, `Permissions-Policy`, HTTPS 접근 시 `Strict-Transport-Security`를 응답 헤더로 내려준다.

## 빠른 라이브 검증용 스택

별도 포트에서 짧은 주기로 수집을 시험하고 싶다면 `docker-compose.live.yml`을 사용한다.

예:

```bash
BACKEND_LIVE_PORT=8010 \
ENABLE_SCHEDULER=true \
SEED_SAMPLE_DATA=false \
USE_SAMPLE_CLIENT_WHEN_NO_KEY=false \
COLLECT_INTERVAL_SECONDS=15 \
DATA_GO_KR_SERVICE_KEY=... \
docker compose -f docker-compose.live.yml --project-name kor-travel-forest-live up -d
```

이 스택은 빠른 검증이 끝나면 반드시 바로 내린다.

종료:

```bash
docker compose -f docker-compose.live.yml --project-name kor-travel-forest-live down
```

주의:

- `COLLECT_INTERVAL_SECONDS=15` 같은 짧은 주기는 검증용으로만 잠깐 사용한다.
- 검증용 스택을 켠 채 방치하면 ODROID와 같은 인증키 쿼터를 같이 소모한다.

## 수집 상태 확인

```bash
curl http://localhost:8000/v1/admin/collector-status
```

중요 필드:

- `scheduler_enabled`
- `collect_interval_seconds`
- `client_mode`
- `enabled_sources`
- `upstream_rate_limited`
- `upstream_rate_limited_until`
- `last_run`
- `recent_runs`

운영 판별에 특히 중요한 항목:

- `client_mode=live`인지
- `scheduler_enabled=true`인지
- `data_go_kr_service_key_configured=true`인지
- `upstream_rate_limited=false`인지

## 현재 데이터 즉시 갱신

```bash
curl -X POST http://localhost:8000/v1/admin/collect
```

다만 원본 관측 시각이 직전 수집과 같으면 `snapshot_count=0`이 나올 수 있다.  
이 경우는 실패가 아니라 중복 저장 방지다.

웹 UI에서도 같은 수동 수집을 실행할 수 있다.

주의:

- 마지막 적재 후 제한 시간이 지나지 않았으면 UI와 백엔드 모두 실행을 막는다.
- 외부 API 요청 한도에 걸렸으면 백엔드는 `429`와 함께 다음 재시도 가능 시각을 반환한다.
- 배포 후에는 버튼 노출 여부와 에러 메시지 표기를 한 번 확인하는 것이 좋다.

### 공개 Fuel의 주유소 가격 업데이트

- 같은 출처의 Fuel 웹에서 주유소 한 곳 또는 지도 범위 안 1–9곳의 가격을 갱신한다. 서버가 대상 주유소를 확인하고, 저장된 오피넷 시군구와 탭별로 공개 브라우저 화면을 조회한다. 공급자 시각이 있는 대상 ID의 가격을 사용한다.
- 코어 DB에 `0046_fuel_manual_refresh`를 적용한다. 개별 확인 가격은 별도 행에 저장하고 지도의 현재가에 반영한다. 일괄 통계와 기존 수집 이력은 수집 세대 기준으로 유지한다.
- 백엔드 비공개 환경에 0보다 큰 일일 주유소 갱신 상한 `FUEL_REFRESH_DAILY_LIMIT`과 전용 `FUEL_REFRESH_INTERNAL_TOKEN`을 넣는다. Fuel 웹에도 동일한 전용 토큰을 사용하며 `FUEL_REFRESH_INTERNAL_URL`은 백엔드의 내부 주소, `FUEL_REFRESH_PUBLIC_ORIGIN`은 Fuel 웹의 HTTPS 출처로 설정한다.
- 수동 갱신의 백엔드 처리 시간은 최대 75초이며 Fuel 웹은 내부 정리 시간을 포함해 최대 90초를 기다린다. 15초가 지나면 Fuel 웹이 JSON 앞 공백을 보내기 시작하며, 10초 간격으로 반복해 공개 프록시의 유휴 제한을 넘겨도 연결을 유지한다.
- Fuel 웹이 기존 읽기 전용 게이트웨이와 별개로 내부 갱신 경로에 접근할 수 있는지 확인한다. 내부 토큰은 서버 사이에서만 사용한다.
- 요청을 받아 공급자 가격을 확인한 경우만 업데이트 완료를 표시한다. 일부 실패나 요청 제한은 따로 알린다. 내부 토큰과 일일 상한이 설정되면 실제 주유소 한 곳을 골라 가격 반영과 응답을 확인한다.

## 운영 권장 사항

- SQLite 런타임 파일은 Docker named volume에 둔다.
- 실데이터 환경 변수는 `.env`로 고정해 두고 재기동 시 일관되게 사용한다.
- 프론트 빌드 후에는 `docker compose up -d frontend`로 컨테이너를 재생성한다.

관련 문서:

- [current-state.md](../current-state.md)
- [../architecture/collection.md](../architecture/collection.md)

## WSL 테스트 기준

- 테스트 기준 환경은 `WSL2`이다.
- Windows 로컬 테스트는 지양한다.
- 1차 테스트는 `WSL2` 셸에서 실행한다.
- 2차 테스트는 `WSL2 + Docker`에서 실행한다.
- 테스트 합격 기준은 1차/2차가 모두 통과한 결과를 따른다.
- Windows PowerShell은 `deploy-odroid.ps1` 같은 배포 스크립트 실행과 상태 확인에 사용한다.
- 단, ODROID live 장애 조사와 운영 복구는 ODROID를 대상으로 한다.
- 사용자가 명시하지 않으면 WSL2에서 실행 중인 다른 프로젝트의 컨테이너, 타이머, 프로세스는 중지하거나 변경하지 않는다.


## 공개 Dagster UI 링크 빌드 설정

`NEXT_PUBLIC_FOREST_DAGSTER_URL`은 관리자 UI가 쓰는 공개 origin이다. 배포 env에서 이 값을 지정하면
`docker-compose.forest-admin.yml`이 Docker builder에 전달하고 Next 빌드에 포함한다. 미설정·빈 값은
기존 기본 공개 origin을 사용한다. 내부 GraphQL 주소와 admin token은 이 공개 변수에 넣지 않는다.
주소를 바꾸면 관리자 UI 이미지를 재빌드해야 하며 실행 중 컨테이너의 env만 바꿔서는 링크가 바뀌지 않는다.
최소 배포 인수 뒤 실제 로그인·Dagster 화면에서 링크 목적지를 확인하고 live gate를 남긴다.
