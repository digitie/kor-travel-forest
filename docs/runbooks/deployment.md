# 배포 및 실행

> forest는 아직 배포된 적이 없다. 운영 대상은 n150(amd64)이고 등록·포트·DB·공용 Dagster·비밀값은 Manager의
> [forest 등록 계획](https://github.com/digitie/kor-travel-docker-manager/blob/main/docs/proposals/2026-12-22-forest-onboarding.md)을
> 따른다([ADR-021](../adr/021-n150-amd64-host.md)). 아래 날짜·운영 실측은 원본 `kor-travel-transport`(Odroid)의 기록이라
> 숫자는 참고값이다. forest와 관계없는 원본의 전환·마이그레이션 배포 기록은 원본 저장소에 있다.

## Manager 호스트별 instance 정본 전달

공식 backend/code-server 배포에는 Manager559의 `dagster-instance-config show --json` 계약이
필요하다. 정상 Manager installer의 명시적 prepare·설치를 먼저 완료하고, 외부 Forest가
prepare를 자동 호출하지 않는다. 기존 registry·주소·저장소·drain·rollback 검사는 계속 적용한다.

`deploy-prod-remote.sh`는 env를 읽은 뒤 다음 명령을 읽기 전용으로 호출한다.

```bash
sudo -n ktdctl dagster-instance-config show --json
```

정확 네 필드 `host`, `max_concurrent_runs`, `path`, `sha256`을 받아 forest target의 host와
맞추고 전체64자리 SHA를 검증한다. 숫자는 Manager가 소유하며 caller가 호스트별 상한을
다시 선언하지 않는다. 설치/미준비/권한·JSON·필드 불일치면 Docker 변경 전에 exit2다.
Manager stdout/stderr·원 env를 오류에 재출력하지 않는다.

얻은 path만 `KOR_TRAVEL_DAGSTER_SHARED_INSTANCE_CONFIG`로 export하고 runtime·cutover·rollback
환경에도 보존한다. 미리 지정한 값이 정본과 다르면 거부한다. Compose의 tracked 기본값은 로컬
호환용이며 공식 배포의 대체 경로가 아니다. trusted 기본 설치 alias는 허용하지만 임의 경로·
부모 이동·개행·보간/volume 구문은 거부한다. content-addressed root 파일은 일반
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
   code-server와 location 검증을 통과하면 자격을 지운다. 그 뒤 backend `/health`·`release_sha` 실패는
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

아래 entry는 state mount가 없는 legacy core와 관리자 배포에 적용한다. core의 현재 경로는
[Manager v2 배포](#forest-dagster-compute-로그-보존)를 따른다. source의 entry는 scripts/deploy-prod.sh --host <IPv4>, scripts/deploy-prod-remote.sh --host <IPv4>, scripts/deploy-forest-admin-prod.sh --host <IPv4>다. env 정본은 .env.prod와 .env.prod.example이며 app dir·project·실행 사용자는 유지한다. 구 env의 실제 개명·배포를 이 PR이 자동 수행하지 않는다. 구 .env.server14와 .env.server14.legacy/.env.server14.shared-dagster-cutover 세 파일은 정확한 exclude로 보존하며 root의 별도 확인 없이 정리하지 않는다.

주소는 필수 인자다. 원격 IPv4에 주소가 있고, sudo -n ktdctl targets validate --json의 targets.forest.host가 가리키는 hosts.<key>.addr와 같으며 호출자가 env를 읽을 수 있어야 한다. Manager PR530 설치 전 hosts 필드가 없거나 sudo/registry 조회가 실패하면 복사·Docker 변경 전에 exit2다. 코드에 허용 주소표나 호스트 기본값을 두지 않는다. 운영 UI도 forest 키를 사용한다.

공식 Manager installer는 backend venv의 ktdctl을 설치하며 전역 /usr/local/bin/ktdctl 진입점까지 만들지는 않는다. 이 계약의 sudo -n ktdctl 조회 전에 root가 정식 설치 경로의 실행 파일과 기존 전역 진입점을 확인한다. 아래 프로비저닝은 전역 경로가 없을 때만 수행하며, 기존 파일·symlink가 있으면 출처를 확인하고 임의로 덮어쓰지 않는다.

    if test -x /opt/kor-travel-docker-manager/backend/.venv/bin/ktdctl &&
       ! test -e /usr/local/bin/ktdctl && ! test -L /usr/local/bin/ktdctl; then
      sudo ln -s /opt/kor-travel-docker-manager/backend/.venv/bin/ktdctl /usr/local/bin/ktdctl
    fi
    sudo -n ktdctl targets validate --json

2026-10-17 root는 최초 CLI 부재 거절을 보존하고 이 root 소유 진입점 준비 뒤 실제 승인/비로컬/env 없음 효과 검사를 각각 exit0/2/2로 확인했다. tracked source와 env 정렬·기존 UI34 수용을 완료했지만 runtime build/recreate는 0이다. 전체 ARM build·새 bundle·첫 full cutover 및 아래 역사적 정책의 정산은 T-TRN-01/02 후속과 T-TRN-03a/04에서 구분한다. Manager530 제품의 실제 설치를 PR530 머지 완료로 해석하지 않는다.

DSN의 loopback11000/DB 이름, 공용 Dagster 버전, location absent 거절·PythonError 재로드 대기, 이 location의 run/worker drain·release lock은 바꾸지 않았다. 최신 사용자 지시에 따라 공용 daemon은 RUNNING을 유지한다. Forest 배포에서는 이 location의 schedule·sensor 원래 상태를 저장한 뒤 일시 중지하고, queued/run과 실제 worker의 자연 종료를 모두 확인한다. 검증된 전환 또는 복구 뒤 원래 instigator 상태를 복원한다. 공용 PG·daemon·다른 테넌트를 함께 재생성하지 않는다.

### 환경 회전 백업 보존

공식 staging의 `rsync --delete`는 `.env.prod.bak-*`를 전송·삭제 대상에서 제외한다.
키 회전·설정 수정 전에 보관한 운영 백업을 후보 archive의 같은 이름 파일로 덮거나 지우지 않는다.
이 규칙은 `.env.prod.example`까지 보존하는 광범위한 `.env.prod*` 패턴이 아니므로 추적된 예시
설정은 후보 내용으로 갱신한다. 실제 배포 전에는 기존 파일의 bytes·권한·지문을 새로 확인하고,
백업 삭제·키 값 출력·과거 백업으로의 임의 복원은 하지 않는다.

## 운영 대상: n150(amd64)

- project는 `kor-travel-forest` 하나다. 공개 웹은 별도 project `kor-travel-forest-public`이며 산림 화면이 준비된 뒤 올린다.
- 이미지는 개발 PC(WSL2)에서 amd64로 빌드해 파일로 옮긴다. n150에서는 빌드하지 않는다.
  `python3 scripts/build-images.py --architecture amd64 ...`([빌드 문서](../design/2026-11-13-normal-image-build.md)).
- 첫 배포에서는 남아 있는 교통 수집 스케줄을 모두 끈다. transport(odroid)와 같은 제공자를 두 곳에서 부르지 않는다.

| 끝자리 | 용도 | 포트 | 변수 | 공개 도메인 |
|---:|---|---:|---|---|
| 1 | API gateway | 12401 | `FOREST_PUBLIC_API_PORT` | `forest-api` |
| 2 | 백엔드 | 12402 | `PUBLIC_API_PORT` | 내부 |
| 4 | Valkey(쓸 때만) | 12404 | `FOREST_VALKEY_URL` | loopback |
| 5 | 관리 웹 | 12405 | `FOREST_PUBLIC_WEB_PORT` | `forest` |
| 6 | Dagster 코드 서버(gRPC) | 12406 | compose 고정값 | loopback |
| 7 | 공개 API gateway | 12407 | `FOREST_PUBLIC_APP_API_PORT` | `fr-api` |
| 8 | 공개 웹 | 12408 | `FOREST_PUBLIC_APP_WEB_PORT` | `fr` |

도메인은 모두 `<이름>.digitie.mywire.org`다. Dagster 화면은 공용 gateway(11001)로 이어지는 `forest-dagster`다.

- 앱은 `/home/digitie/apps/kor-travel-forest`, 임시 파일과 배포 잠금은 그 옆의 `/home/digitie/apps/.kor-travel-forest-build`에 둔다.
  두 경로는 같은 로컬 디스크여야 하고 staging은 digitie 소유 0700이다. 운영자가 첫 배포 전에 만든다.
- Dagster code-server 포트는 공용 workspace/Manager registry와 같은 12406이다. [`forest.override.yml`](../../forest.override.yml)은 release에
  든 파일을 그대로 읽으며 외부 상태 볼륨을 더한다. 렌더된 command와 healthcheck를 확인하기 전에는 컨테이너를 바꾸지 않는다.
- 관리자 배포는 같은 project의 gateway/admin 두 역할만 바꾼다. 소비자 export는 GET과 승인한 CIDR만 받고 빈 설정은 모두 거부한다.
- 공용 daemon은 RUNNING을 유지한다. 배포 시간 초과로 하위 작업의 종료가 불명확하면 pause를 유지한 채 따로 정산한다.

### curl healthcheck

compose의 healthcheck은 `curl` exec이다. curl이 없는 이미지에 붙으면 건강한 서비스가 unhealthy가 되므로, 새 이미지마다
`docker run --rm --entrypoint sh <이미지> -c 'command -v curl'`로 확인한다.

### 공개 gateway template 변경 반영(2026-11-25, PR #293)

12401 `forest-api-gateway`는 template bind mount라 admin 배포의 `--force-recreate`로 반영된다. 12407
`forest-public-api-gateway`는 template을 이미지에 COPY하므로 `scripts/build-images.py`의 `forest-public-api-gateway` 역할로 새 이미지를
만들어 `FOREST_PUBLIC_APP_GATEWAY_IMAGE`를 바꿔야 반영된다(재생성만으로는 옛 template이다). 배포 뒤 temp file 경고 0,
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

전제: n150에 `service-release`를 포함한 Manager가 설치되어 있어야 한다. 표식 수동 등록·되돌리기는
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

## provider 자격증명 암호화 key 배치(#422, 2026-12-18)

- 앱(API·Dagster code-server)은 컨테이너 안 `FOREST_CREDENTIAL_ENCRYPTION_KEY`(common `credential_key_env_name("FOREST_")`)를 읽는다.
  운영 값의 정본 위치는 n150 공용 `/opt/kor-travel-docker-manager/.env`(root 0600)의 `KOR_TRAVEL_FOREST_CREDENTIAL_ENCRYPTION_KEY`다.
- compose `environment:`(backend·dagster-code-server)가 `${KOR_TRAVEL_FOREST_CREDENTIAL_ENCRYPTION_KEY:-${FOREST_CREDENTIAL_ENCRYPTION_KEY:-}}`로
  매핑한다. 서비스에 `env_file`이 없으므로 이 전달이 있어야 컨테이너에 닿는다. 새 이름이 없으면 `.env.prod`의 옛 이름으로
  대체한다(이전 릴리스 동안만).
- `scripts/deploy-prod-remote.sh`는 공용 `.env`에서 **이 한 줄만** 읽어 compose 명령의 셸 env로 준다.
  공용 `.env` 전체를 `--env-file`로 넘기지 않는다(`KT_OPS_*` 등 다른 이름이 섞인다). 값은 출력·로그·runtime env 사본에 남기지 않는다.
- 첫 배포 때 transport의 키를 복사하지 않고 새로 만든다. 저장한 키가 생긴 뒤에는 바꾸지 않는다 — DB 암호문이 이 값으로 만들어진다.
  절차·확인·다음 릴리스의 옛 이름 제거는 [계획](../plans/credential-key-naming-alignment.md).
- 키가 없거나 틀리면: 없음 → 키 저장 503 + 저장된 키는 비어 있음(env·표본으로 대신하지 않음), 틀린 목록 → 기동 실패.
  교체는 common AC-16 4단계(`python -m app.services.runtime_settings rotate`).

## 배포 전후 Forest pause·drain·restore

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
5분 주기 수집이 30~90분 끊겼다(2026-12-03 실측: 5분 주기 schedule 공백 11/11이 배포 교체와 겹침). 이제
긴 run을 기다리는 동안에는 짧은 주기 schedule을 멈추지 않는다. code-server 교체가 run worker(컨테이너 안 프로세스)를
죽이므로 마지막에 모두 멈추고 비우는 것은 그대로다 — 모두 멈춘 시간만 짧아진다.

```bash
SRC=<승인된 release source clone>
Q="python3 $SRC/scripts/dagster-forest-quiesce.py"
S=/home/digitie/apps/.kor-travel-forest-build/quiesce-$(date -u +%Y%m%dT%H%M%SZ).json   # 배포마다 새 파일
ls /home/digitie/apps/.kor-travel-forest-build/quiesce-*.json   # 앞선 배포가 남긴 snapshot이 있으면 그것으로 restore부터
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
  - **연속 tick 간격이 `--short-max-minutes`(기본 15) 이하인 schedule** — forest에서는 5분 실시간 수집(`realtime_collection_job`, 고속도로).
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

## Forest Dagster compute 로그 보존

`forest.override.yml`은 `dagster-code-server`에만 기존 Docker local 볼륨
`kor-travel-forest-dagster-state`를 `/opt/dagster/state`에 `nocopy: true`로 붙인다.
core는 Manager의 `ktdctl service-release apply-core-candidate forest`를 사용한다.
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
`/home/digitie/apps/.kor-travel-forest-build/.kor-travel-forest-deploy.lock`를 획득해 명령이 끝날 때까지
유지한다. lease가 사용 중이면 다음 실행 기회로 미룬다. 이 lease는 첫 이관 검증과 이후
Manager 교체 과정 동안 prune 실행을 막는다. 컨테이너 내부에서는
compute-log 디렉터리의 배타 잠금이 동시 sweep을 막는다. 동시 sweep은 파일을 삭제하기 전에
실패하고 JSON의 `ok`에 `false`를 반환한다.

## 배포 직후 best-effort warm(기준정보 본문 준비·loopback export 확인, 2026-11-24)

기준정보 본문(ADR-016 artifact)의 입력 revision에는 2026-11-25부터 `RELEASE_SHA`가 아니라 **본문 코드 지문**
(`/health`의 `reference_payload_fingerprint`)이 들어간다. 본문 코드·page schema·형제 라이브러리 버전이 그대로인 배포는
본문을 재사용하고(준비 결과 `reused`), 바뀐 배포만 rail·ferry·bus 본문이 모두 무효가 된다. 이 변경이 처음
배포될 때는 지문 namespace가 한 번 바뀌므로 모든 본문을 **한 번** 다시 만든다(ADR-016 결정 갱신 2026-11-25). 그 첫
배포에서 옛 code-server(v1 namespace, `RELEASE_SHA`)와 새 API(v2, 지문)가 잠깐 함께 돌면 두 쪽이 head를 짧게 주고받을 수
있다 — 본문 정합성은 그대로이고 code-server도 새 이미지가 되면 멈춘다. 무효가 된
배포에서 5분 수집의 준비 step은 code-server 냉기동·다음 tick·고속도로 수집 뒤에야 돌므로, 그
사이의 첫 Map 호출이 요청 안에서 전체를 구성한다(감사 WLH-03·MC-07·RT-03). 배포 검증도 `/health`와
`release_sha`만 보므로 export 토큰·허용 peer·Map current 플래그 불일치는 Map 실패로만 드러난다(RT-11).
[`scripts/post-deploy-warm.sh`](../../scripts/post-deploy-warm.sh)가 두 가지를 best-effort로 한다. 인수 오류(exit 2)를
빼면 결과와 상관없이 exit 0이고, 문제는 stderr `post-deploy-warm: WARN ...` 줄로만 남긴다(배포 rollback·실패
판정에 쓰지 않는다).

### 언제·어디서 부르나

**운영 정본(Manager v2) — 자동(2026-11-25, kor-travel-docker-manager#651)**: `ktdctl service-release
apply-core-candidate forest ... --confirm`이 게시에 성공하면(`success: true`) 전역 lock과 Forest 배포 lease를
푼 뒤, 승인된 `--source-sha`의 git 객체에 든 이 스크립트를 `--project kor-travel-forest --api-port 12402`로 부른다.
dry-run·실패에서는 부르지 않는다. 바깥 상한은 600초(넘으면 `timeout`, 신호는 `interrupted`)이고, 결과는 명령 JSON의
`post_deploy_warm`(status, exit code, WARN 줄 수·목록, 비밀값을 가린 출력, `clean`)과 stderr에 남는다. 스크립트는 거의
항상 exit 0이므로 **`clean`으로 판단한다**(`false`면 아래 "결과 해석"의 WARN을 본다). warm 결과는 배포 exit code와
게시된 release를 바꾸지 않는다.

이때 운영자는 아직 소유 일정·sensor를 복원하기 전이다. 그래서 warm 시간만큼 실시간 수집 공백이 는다 — 본문 재사용
(`reused`)이면 몇 초, 지문이 바뀐 배포(첫 #294 배포 포함)는 준비(최대 약 3분)·smoke(최대 약 4분)로 최대 약 8분이다.
소유자 결정(2026-11-25)으로 자동 실행을 기본으로 받아들였다. 공백을 피해야 하는 배포는 `--skip-post-deploy-warm`을
넘기고, 일정·sensor 복원 뒤 아래 수동 절차로 부른다. 두 번 불러도 해롭지 않다(두 번째는 `reused`).

legacy `deploy-prod-remote.sh`(배포 스크립트 안, lock·일정 STOPPED 동안)는 자동으로 부르지 않는다. 이 스크립트는
state mount가 있는 현재 core를 거절하므로 운영에서는 어차피 쓰이지 않는다.

**수동(자동 warm을 건너뛰었거나 `clean: false`를 다시 확인할 때)**:

1. `ktdctl service-release apply-core-candidate forest ... --confirm`이 성공으로 끝났는지 본다(실패·중단이면
   warm하지 않는다).
2. location이 다시 실렸는지 본다: `docker inspect -f '{{.State.Health.Status}}' kor-travel-forest-dagster-code-server-1`이
   `healthy`이고, 공용 Dagster UI(또는 관리 콘솔 작업 카탈로그)에서 `kor-travel-forest` location이 오류 없이
   로드돼 있어야 한다.
3. 배포한 이미지와 **같은 revision**의 승인된 source clone(`apply-core-candidate --source-clone`에 넘긴 디렉터리)에서
   실행한다. `git -C <clone> rev-parse HEAD`가 `curl -fsS http://127.0.0.1:12402/health`의 `release_sha`와 같은지 먼저
   본다(배포 확인용이다. 스크립트 자체는 release가 아니라 API와 code-server의 본문 코드 지문을 대조한다).

   ```sh
   cd <승인된 source clone>
   bash scripts/post-deploy-warm.sh --project kor-travel-forest --api-port 12402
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
   bus는 5분 실시간 수집의 준비가 맡는다. 전체 예산은 120초이고 준비 뒤 제한 정리도 한다. stdout은 종류별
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
| `busy` | 다른 준비(5분 수집 등)가 같은 본문을 만드는 중이다 | 없음. 상대가 끝내면 재사용된다. 5분 run에서 같은 종류가 연속 3회면 실패로 올라온다 — 그때는 `pg_stat_activity`에서 오래된 `idle in transaction` 세션을 확인한다 |
| `deferred` | 전체 예산(120초)을 다 써 시작하지 못했거나 예산 끝에서 멈췄다 | 다음 5분 수집 준비가 만든다. 반복되면 DB·CPU 부하를 본다 |
| `failed` | 준비 실패(`error_type`·`sqlstate`·`reason`) | 다음 준비나 첫 Map 페이지가 다시 구성한다. 같은 종류가 반복되면 `reason`(membership 불일치·크기 상한)과 원천을 확인 |
| `source_unavailable` | 원천이 아직 완결되지 않았다(head 없음·실패) | 해당 기준정보 수집 job 결과를 본다 |
| `unsupported_revision` | 본문 코드 지문을 만들 수 없어(소스 없는 이미지 등) 입력 revision이 없다. `RELEASE_SHA`와는 무관하다. 이 배포 직후 단계에서는 그 전에 `fingerprint_unavailable`(exit 6)로 끝난다 — 이 status는 Dagster 준비 op에서 본다 | code-server 로그의 `reference payload code fingerprint unavailable` 경고와 이미지에 `app/services/*.py` 소스가 있는지 확인 |

전체 `status`와 종료 코드(모듈 → wrapper):

| status | exit | wrapper 표시 | 뜻 |
| --- | --- | --- | --- |
| `success`(busy·deferred 없음) | 0 | `reference prepare (Ns): {...}` | rail·ferry 본문이 준비됐다 |
| `disabled` | 0 | 같음 | `FOREST_MAP_CURRENT_ENABLED`가 꺼져 있다(할 일 없음) |
| `success`(busy·deferred 있음)·`deferred`·`not_ready` | 5 | `WARN reference prepare incomplete` | 고장은 아니지만 본문이 다 준비되지 않았다 — 성공으로 보지 않는다. 다음 5분 수집 준비나 첫 Map 페이지가 만든다 |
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

운영은 이 스택이 아니라 n150의 공용 PostgreSQL(11000)을 쓴다.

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
USE_SAMPLE_CLIENT_WHEN_NO_KEY=false \
DATA_GO_KR_SERVICE_KEY=... \
docker compose -f docker-compose.live.yml --project-name kor-travel-forest-live up -d
```

이 스택은 빠른 검증이 끝나면 반드시 바로 내린다.

종료:

```bash
docker compose -f docker-compose.live.yml --project-name kor-travel-forest-live down
```

주의:

- 검증용 스택을 켠 채 방치하면 운영과 같은 인증키 쿼터를 같이 소모한다.

## Alembic 버전

- 첫 배포는 빈 `kor_travel_forest` DB에 `0001_initial` 하나를 적용한다. 전부 한 transaction이라 실패하면 아무것도 남지 않는다.
- 첫 배포가 끝나면 `0001_initial.py`는 더 고치지 않는다. 이후 변경은 0002부터 새 파일로 한다([스키마 버전](../architecture/data-model.md#스키마-버전)).
- `alembic downgrade base`는 모든 자료를 지운다. 운영에서는 쓰지 않고 백업으로 되돌린다.

## trigger를 거치지 않고 입력을 고친 뒤

`session_replication_role = replica`이거나 trigger를 끈 채 철도·버스·여객선 기준정보, 주소, KRIC 연결을 고치거나 데이터만 복원했다면
입력 revision이 올라가지 않는다. `TRUNCATE reference_export_revision_memos`로 공유 memo를 비우고 backend를 다시 시작한다. 다음 계산이
다시 채운다.

## 공개 유가 웹의 주유소 가격 업데이트

- 같은 출처의 Fuel 웹에서 주유소 한 곳 또는 지도 범위 안 1–9곳의 가격을 갱신한다. 서버가 대상 주유소를 확인하고, 저장된 오피넷 시군구와 탭별로 공개 브라우저 화면을 조회한다. 공급자 시각이 있는 대상 ID의 가격을 사용한다.
- 개별 확인 가격은 별도 행에 저장하고 지도의 현재가에 반영한다. 일괄 통계와 기존 수집 이력은 수집 세대 기준으로 유지한다.
- 백엔드 비공개 환경에 0보다 큰 일일 주유소 갱신 상한 `FUEL_REFRESH_DAILY_LIMIT`과 전용 `FUEL_REFRESH_INTERNAL_TOKEN`을 넣는다. Fuel 웹에도 동일한 전용 토큰을 사용하며 `FUEL_REFRESH_INTERNAL_URL`은 백엔드의 내부 주소, `FUEL_REFRESH_PUBLIC_ORIGIN`은 Fuel 웹의 HTTPS 출처로 설정한다.
- 수동 갱신의 백엔드 처리 시간은 최대 75초이며 Fuel 웹은 내부 정리 시간을 포함해 최대 90초를 기다린다. 15초가 지나면 Fuel 웹이 JSON 앞 공백을 보내기 시작하며, 10초 간격으로 반복해 공개 프록시의 유휴 제한을 넘겨도 연결을 유지한다.
- Fuel 웹이 기존 읽기 전용 게이트웨이와 별개로 내부 갱신 경로에 접근할 수 있는지 확인한다. 내부 토큰은 서버 사이에서만 사용한다.
- 요청을 받아 공급자 가격을 확인한 경우만 업데이트 완료를 표시한다. 일부 실패나 요청 제한은 따로 알린다. 내부 토큰과 일일 상한이 설정되면 실제 주유소 한 곳을 골라 가격 반영과 응답을 확인한다.

## 운영 권장 사항

- SQLite 런타임 파일은 Docker named volume에 둔다.
- 실데이터 환경 변수는 `.env`로 고정해 두고 재기동 시 일관되게 사용한다.

관련 문서:

- [current-state.md](../current-state.md)
- [../architecture/collection.md](../architecture/collection.md)

## WSL 테스트 기준

- 테스트 기준 환경은 `WSL2`이다.
- Windows 로컬 테스트는 지양한다.
- 1차 테스트는 `WSL2` 셸에서 실행한다.
- 2차 테스트는 `WSL2 + Docker`에서 실행한다.
- 테스트 합격 기준은 1차/2차가 모두 통과한 결과를 따른다.
- 사용자가 명시하지 않으면 WSL2에서 실행 중인 다른 프로젝트의 컨테이너, 타이머, 프로세스는 중지하거나 변경하지 않는다.


## 공개 Dagster UI 링크 빌드 설정

`NEXT_PUBLIC_FOREST_DAGSTER_URL`은 관리자 UI가 쓰는 공개 origin이다. 배포 env에서 이 값을 지정하면
`docker-compose.forest-admin.yml`이 Docker builder에 전달하고 Next 빌드에 포함한다. 미설정·빈 값은
기존 기본 공개 origin을 사용한다. 내부 GraphQL 주소와 admin token은 이 공개 변수에 넣지 않는다.
주소를 바꾸면 관리자 UI 이미지를 재빌드해야 하며 실행 중 컨테이너의 env만 바꿔서는 링크가 바뀌지 않는다.
최소 배포 인수 뒤 실제 로그인·Dagster 화면에서 링크 목적지를 확인하고 live gate를 남긴다.
