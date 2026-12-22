# 정상 이미지 빌드 진입점

## 범위와 정본

이 진입점은 clean tracked Git 소스에서 이미지를 산출하는 B1·B2·B3의 소스 구현이다.
운영 적용은 하지 않는다. 기존 [배포 런북](../runbooks/deployment.md),
[ADR-014](../adr/014-odroid-host-and-deploy-host-flag.md)와
[prebuilt handoff](2026-10-27-prebuilt-deploy-handoff.md)가 실제 역할 선택·상태·스키마·적용의 정본이다.
Manager SDK508의 기존 Forest core/public/admin 역할 지원을 재사용한다.
빌드 receipt를 운영 handoff나 SDK current/pin 대신 사용하지 않는다.

## 실행

Python3.12와 Docker/Buildx를 선택한 격리 Linux 빌드 환경에서 실행한다.
repo는 canonical GitHub HTTPS origin의 전체 소스이며 clean HEAD를 사용한다.
SHA와 tree는 검토 대상의 전체40자리 값이다. branch 이름·HEAD 같은 이동 참조는 받지 않는다.
output은 repo 밖의 새 디렉터리여야 한다. CLI는 설치·fetch·clone·SSH를 대신 실행하지 않는다.

OCI --output은 하나의 argv 안에서도 CSV로 해석된다. stdlib CSV writer로 type과 dest를 두 필드로
직렬화하여 경로의 쉼표·인용부호·dest= 문자열이 추가 exporter 옵션이 되지 않게 한다.
이 직렬화는 파일 생성 전에 수행하며 Docker mode의 iid 출력 경로 의미는 바꾸지 않는다.

```bash
make image-build BUILD_OPTIONS="--repo /work/forest --revision <40자리SHA> --expected-tree <40자리TREE> --role forest-admin-web --architecture arm64 --output docker --output-dir /work/build-output/new --public-inputs /work/private/public-inputs.json"
```

입력 파일은 소유자만 읽게 두고 출력과 함께 공개하지 않는다. --public-inputs - 로
stdin JSON도 받는다. 키·URL의 실제 값은 shell 인자나 make 변수에 넣지 않는다.
NEXT_PUBLIC 값은 웹 산출물에 포함될 수 있지만 빌드 로그·receipt에는 원문을 남기지 않는다.
고정 옵션 외 임의 Docker 옵션·tag·secret·push는 받지 않는다.

| 옵션 | 의미 |
|---|---|
| --role | 아래 역할을 반복 선택. 중복 역할은 거절 |
| --architecture amd64 또는 arm64 | 단일 Linux architecture. 쉼표 다중 값은 거절 |
| --output docker | 기본 docker build의 iid 검산. builder/cache 지정 시 Buildx --load 후 metadata config/manifest digest와 고유 tag의 실제 image ID 대조 |
| --output oci | 정상 Buildx OCI export. manifest/config/layer hash와 실제 config ID·architecture 검산. load/push 없음 |
| --public-inputs | 역할별 허용 JSON. 값 대신 공급된 값의 SHA-256 기록 |
| --builder | 기존 persistent Buildx builder 선택. 생성·삭제·전역 기본값 변경 없음 |
| --cache-from | Buildx 외부 캐시 import 사양. 반복 가능 |
| --cache-to | Buildx 외부 캐시 export 사양. 반복 가능 |

| 요청 역할 | 실제 이미지와 Dockerfile | 허용 public 입력 |
|---|---|---|
| backend, dagster-code-server, migrate | 동일 backend 이미지, backend/Dockerfile | 없음 |
| frontend | frontend/Dockerfile의 production runner target | NEXT_PUBLIC_API_BASE_URL, NEXT_PUBLIC_API_PORT |
| forest-admin-web | 관리자 Dockerfile runner, repo root context·공유 frontend 유지 | NEXT_PUBLIC_VWORLD_API_KEY, NEXT_PUBLIC_FOREST_DAGSTER_URL |
| dagster-gateway | 비활성 LEGACY 소유 산출물, backend/Dockerfile.dagster-gateway | 없음 |

migrate는 이미지 별칭일 뿐이며 컨테이너나 migration을 실행하지 않는다.
현재 forest-api-gateway는 upstream nginx의 실제 pinned image ID와 추적 mounted template를
선택하는 기존 SDK508 admin paired-role 계약이다. 위 비활성 LEGACY Dagster gateway와 다르다.
외부 API gateway를 이 CLI의 legacy 산출물로 덮지 않으며 새 custom nginx 이미지를 만들지 않는다.
legacy 산출물에는 roleProfile: legacy-disabled-owned-artifact를 명시한다.

## GDAL·의존성 캐시 재사용

동일 빌드 환경에서 같은 builder를 계속 선택한다. 아래 builder 준비는 운영 중인 빌드와
분리된 승인 환경에서 최초 한 번만 수행하는 예시이며 CLI가 대신 실행하지 않는다.
`docker-container` driver는 BuildKit 상태를 전용 volume에 보존한다
([Docker 문서](https://docs.docker.com/build/builders/drivers/docker-container/)).
기존 default builder의 warm cache가 새 builder로 자동 이전되는 것은 아니다. 이미 warm인
builder를 우선 사용하고, 새 builder는 기존에 export한 외부 캐시를 복원해야 재컴파일을 줄인다.

```bash
docker buildx create --name forest-persistent --driver docker-container
python3 scripts/build-images.py --repo /work/forest \
  --revision <40자리SHA> --expected-tree <40자리TREE> \
  --role backend --architecture arm64 --output docker \
  --output-dir /work/build-output/new \
  --builder forest-persistent \
  --cache-from type=registry,ref=registry.example/forest-cache:backend-arm64 \
  --cache-to type=registry,ref=registry.example/forest-cache:backend-arm64,mode=max
```

registry 예시는 사용 가능한 저장소·인증을 호출자가 준비한다. `--cache-to`는 캐시만 저장하며
완성 이미지 push 옵션이 아니다. local 방식은 `--cache-from type=local,src=/cache/previous`와
`--cache-to type=local,dest=/cache/next,mode=max`로 복원·저장한다. 최초 캐시가 없으면
`--cache-from`을 생략하고 저장부터 한다. 입력·출력 local 경로를 구분하고 성공한 cache를
다음 실행의 입력으로 보존한다. cache 사양은 한 argv로 전달하므로 공백은 shell에서 인용한다.
여러 역할의 export가 같은 목적지를 덮어쓰지 않게 실제 이미지 역할·architecture별로
별도 호출/캐시 ref를 사용한다. `mode=max`는 중간 의존성 단계도 저장한다
([외부 캐시](https://docs.docker.com/build/cache/backends/)).

새 옵션이 없으면 기존 Docker 출력의 `docker build`를 유지한다. builder/cache 중 하나라도
지정하면 Buildx를 사용하고 Docker 출력은 `--load --provenance=false`로 명시한다.
Buildx metadata의 필수 `containerimage.config.digest`와 선택 `containerimage.digest`를
sha256 형식으로 검증한다. 고유 빌드 tag를 inspect하고 실제 `Id`가 이 digest 중 하나와
정확히 일치해야 한다. classic store의 config ID와 containerd store의 manifest ID를
모두 수용하며 receipt에는 inspect의 실제 `Id`를 기록한다. save/reload 변환은 하지 않는다
([Buildx metadata](https://docs.docker.com/reference/cli/docker/buildx/build/#metadata-file)).
OCI 출력은 기존처럼 `--provenance=false`인 단일 architecture archive만 만들며 load하지 않는다.
architecture·소스·release·실제 이미지 검증과 별도 native/runtime 수용 절차는 그대로다.
Docker load 대상은 현재 Docker 환경이며 실제 tag inspect나 metadata ID 대조가 실패하면 성공 receipt를 만들지 않는다.
캐시 사용만으로 native/ABI 검증 완료나 운영 적용을 선언하지 않는다.

GDAL apt/pip 설치는 현재 Dockerfile에서 lock/source COPY보다 앞에 있고 RELEASE_SHA는
끝에 있다. 이 RUN·base pin·단계 구성을 바꾸지 않아 기존 warm layer를 재사용한다.
소스만 바뀌면 동일 입력의 GDAL/의존성 layer를 재사용할 수 있다. base digest·architecture·
GDAL 설치 명령·ABI 입력이 바뀌면 해당 계층부터, lock이 바뀌면 Python 의존성 계층부터
다시 만든다. 버전 변경과 캐시 누락은 구분한다. 같은 버전도 builder 교체·GC·prune·외부
캐시 부재로 다시 빌드될 수 있으며 실제 `CACHED` 로그로 재사용을 확인한다.

warm 의존성 캐시는 나이만으로 지우거나 공용 `docker system prune`/`docker builder prune`/
`docker buildx prune`에 일괄 포함하지 않는다. 전용 builder volume과 외부 cache ref/local
디렉터리를 보존하고 BuildKit GC의 기간·용량 정책도 해당 비용을 고려해 관리한다.
캐시는 일반 이미지 보관과 별개다. 완성 이미지의 save/load만으로 전체 빌드 캐시가 복원된다고
가정하지 않는다. 이 CLI는 GC/prune·daemon 설정·기존 실행을 변경하지 않는다.

## 소스·입력·실제 이미지 결박

한 번 생성한 tracked archive의 모든 Git blob/실행 mode와 gitlink SHA를 검산한다.
gitlink는 기록만 하고 재귀 checkout하지 않는다. ignored 환경 파일·설치 cache를
작업 트리에서 context로 복사하지 않는다. canonical origin/HEAD/tree/dirty 상태와
context의 bytes·uid/gid/mode·inode·ctime 등을 매 빌드 전후 다시 확인한다.
같은 bytes 재작성도 거절한다. filesystem snapshot이나 악성 Docker daemon 격리 보장은 아니다.

Git archive 추출은 data_filter의 경로·소유자 보호를 유지한다. directory mode는 표준 data_filter가
생략하므로 제한 umask077에 의존하지 않게 tar_filter가 산출한 안전한 mode를 directory에만 적용한다.
현재 Git header0775는0755가 되며 제한 umask077 대조에서 private output/source root0700과 regular file 보호는 그대로다.
[Python 공식 data_filter 계약](https://docs.python.org/3.14/library/tarfile.html#tarfile.data_filter)을 따른다.
원15da context0700/startup EACCES는 보존하며 이 소스 수정만으로 새 이미지 수용을 주장하지 않는다.

현재 production Dockerfile의 literal COPY 및 dockerignore로 복사 파일 목록·SHA-256을 산출한다.
내부 COPY --from은 Docker 단계가 처리한다. 지원하지 않는 변수·glob COPY나 dockerignore
구문은 추정하지 않고 거절한다. 수량은 현재 tree에서 계산하며 예전909/298/263을
새 소스의 고정 기대값으로 쓰지 않는다. 공급된 public 입력 hash와 Dockerfile 소스가 결박된다.
미공급 ARG 기본값은 해당 Dockerfile의 의미다. 필요한 운영 입력의 정본/현재값 선택은
호출자 책임이며 wrapper가 읽거나 바꾸지 않는다.

정상 build 결과의 실제 immutable image ID, Linux architecture, OCI source URL의 .git,
전체 revision/tree/역할/COPY/input hash label과 baked release ENV를 검산한 뒤에만
normalDockerBuild: true를 기록한다. backend/public/Dagster gateway는 RELEASE_SHA,
admin은 FOREST_ADMIN_RELEASE_SHA를 전체 revision으로 명시한다.
단순 retag는 빌드가 아니며 CLI에 그 기능이 없다. 후보를 최종 머지 이미지로 바꾸어 부르지 않는다.
merge 뒤 실제 merged source/revision으로 정상 빌드를 다시 한다. 같은 입력의 캐시는 재사용한다.

## receipt와 실패

source-manifest.json은 archive/hash·파일별 Git blob/bytes/mode·gitlink를 기록한다.
build-receipt.json의 version1/kind forest-normal-build는 normalDockerBuild,
source/tree/역할별 immutable ID/architecture/COPY/input hash와 redacted log hash를 담는다.
actualApplyAllowed: false, deployReady: false는 항상 유지한다.
관측하지 않은 live schema·instigator·운영 state를 생성하지 않는다.

성공 receipt는 실제 명령과 image identity 검산 뒤에만 배타 생성한다.
실패 시 성공 receipt가 없으며 원 source/log를 보존한다. build 실패, 거부된 source/identity,
환경 오류는 원 command·종료 상태와 함께 QA 증거에서 구분한다.
미실행이나 skip을 성공으로 쓰지 않는다. 원 Docker 출력을 별도 tee하지 않는다.
취소 시 wrapper가 만든 자식 process group만 회수하고 전역 daemon/다른 build는 중지하지 않는다.

기존 M30의 actualMergedNormalBuildCompleted와 소비 측 normalDockerBuild 차이는
원문 hash·원본 필드 전체 동일·실제 완료 flag를 확인한 metadata 호환 copy로만 연결한다.
원본 덮기나 미관측 build의 true 생성은 금지한다. 기존 live-state handoff 검사는 그대로 유지한다.

## 검증과 남은 gate

독립 Python 시험은 real Git archive와 fake Docker를 사용한다. dirty·moved·wrong image/role/
args/OCI/release, ignored secret, 공유 frontend COPY, source 재작성, 출력 redaction,
소유 process group 취소와 원본 receipt 연결을 검사한다. 실제 image나 ABI smoke 결과가 아니다.
추적 지도 E2E는 absolute overlay wrapper와 panel bbox·읽을 수 있는 제목·overflow,
Escape 및 실제 목록 opener focus 복귀를 검사한다. 제품 CSS나 공통 라이브러리는 바꾸지 않는다.

- B1: 선택 Node22.23.1/npm12.0.1 clean Linux install/full gate 및 실제 병합된 Common guard ref 연결 후 publish.
- B2/B3: 승인된 격리 환경의 amd64/arm64 실제 정상 build, source/lock/C11 bytes,
  native worker·ABI·entrypoint 및 필요한 실제 실행 경로 검사. ignore-scripts 자체는 ABI PASS가 아니다.
- B4: 공개·관리자 production runner를 분리하고 USER node와 이미지 내부 cache 소유권을 구현했다.
  전체 node_modules/기존 start 계약을 보존한다. 실제 새 이미지의 uid/config/cache·정상 start·
  로그인fixture·worker·routes·SSR/readiness는 미실행이며 적용 전 필수다.
  backend/CS/gateway UID는 역할별 예외로 유지한다.
  [ADR-017](../adr/017-web-production-runner-non-root.md)과 아래
  [경로별 권한·수용 조건](#웹-production-runner-경로별-권한과-수용-조건adr-017-세부)을 따른다.
- B5/B6: 원 두 독립 리뷰, exact CI, 새 추적 E2E 및 기존 공식 Manager 역할별 인계·비선택 보존.
  실제 적용은 기존 런북과 SDK 절차의 별도 권한·증거로만 한다.
- downgrade/DB rollback은 T-DOWNGRADE-GUARDS-20261113 P2 OPEN gate다.
  정상 build/controller는 downgrade를 호출하지 않으며 이 patch에서 DDL을 고치거나 시험하지 않는다.

CI 순서·needs·fail-fast 분석과 재배치는 이 범위에 포함하지 않는다.


## 새 웹 이미지의 production probe

새 실제 이미지가 나온 뒤 기본 USER로 아래 두 역할을 각각 검사한다.
이 문서의 명령은 준비된 검사 절차이며 현재 실제 image 실행 증거가 아니다.

```text
docker run --rm --network none --entrypoint node <공개immutable-imageID> /app/verify-web-runtime.cjs frontend <전체mergedSHA>
docker run --rm --network none --entrypoint node <관리자immutable-imageID> /app/verify-web-runtime.cjs forest-admin-web <전체mergedSHA>
```

검사는 image 자체의 /app과 /home/node cache에서만 실행한다. host bind·임의 --user·키 값은 주지 않는다.
기본 node의 파일 읽기/캐시 쓰기·Next config/native loader·worker 파일 동일성 범위이며
서버 시작·HTTP/로그인·worker 실행/browser의 별도 실제 수용을 대체하지 않는다.
probe 단위 fixture는 make frontend-check/CI에서 실제 temp 파일과 negative permission control로 검사한다.


## 역할별 build와 최종 적용 인계

| 실제 역할 | build 산출물 / 적용 증거 |
|---|---|
| backend / dagster-code-server / migrate | 같은 소유 backend 이미지. migrate는 이미지 별칭만 제공하며 wrapper가 실행하지 않음 |
| 공개 frontend / forest-admin-web | 각 소유 production runner, 실제 merged source의 정상 build/immutable ID/OCI/default release·runtime QA |
| 비활성 LEGACY dagster-gateway | 선택 가능한 소유 Dockerfile 산출물. 현재 API gateway coverage나 활성 운영 역할로 쓰지 않음 |
| 현재 forest-api-gateway | 외부 upstream nginx의 pinned immutable image ID/architecture + 추적 template·helper의 경로/bytes hash + actual merged source tree. 기존 SDK508 admin paired-role receipt 사용 |

외부 API gateway는 소유 build output이 아니며 Forest OCI revision을 강제로 요구하지 않는다.
image ID/config receipt의 정본은 기존 SDK/prebuilt 계약이다. wrapper가 같은 정본을 새로 발행하지 않는다.
실제 최종 source의 gateway template delta가 있으면 reviewed merged source에서 해당 설정을 stage하고,
기존 공식 admin 선택 경로의 gateway recreate와 비선택 역할 보존을 검증해야 한다.
예전 운영 checkout 전체 sync·새 custom nginx·DB/lifecycle 변경으로 우회하지 않는다.

offline build CLI는 remote main 조회를 gate로 발명하지 않는다. clean canonical candidate도
build-only 산출물이 될 수 있다. 운영 factory는 별도로 actual merged M/source 전체 tree bridge와
정상 M build·입력·runtime·기존 공식 적용 gate를 증명해야 한다. 이 구분은 deployReady:false를 완화하지 않는다.

## 웹 production runner 경로별 권한과 수용 조건(ADR-017 세부)

결정은 [ADR-017](../adr/017-web-production-runner-non-root.md)에 있다. 아래는 2026-11-28 ADR에서 옮긴 이미지 세부다.
두 웹 이미지는 기존 Node22.23.1 Alpine digest/npm12.0.1과 npm start, 공개 shared Compose의 직접 next start 명령을
유지한다. 호스트 chmod·root ENV·volume·공유 DB·다른 역할은 바꾸지 않는다.

| 경로 | 내용과 권한 |
|---|---|
| /app/package.json·lock·.npmrc | 기존 start/설치 메타데이터. root 소유, node 읽기 |
| /app/node_modules | 기존 lock의 전체 설치 산출물. root 소유, node 읽기/필요 파일 실행 |
| /app/.next | 빌드 산출물. node 소유; 서버의 cache/재검증 쓰기 계약 보존 |
| /app/public | node 읽기. 공개는 tracked public이 없어 builder가 빈 디렉터리를 명시 생성; 관리자는 기존 worker·정적 자산 복사 |
| /app/next.config.ts·tsconfig.json | node 읽기. 실제 Next loader로 검증 |
| /app/proxy.ts | 관리자 기존 파일을 그대로 복사. 실제 인증/proxy 동작은 HTTP/browser QA로 별도 확인 |
| /home/node/.npm·.cache | 이미지 안에서만 생성·node 소유. HOME/npm/XDG cache 위치를 명시 |

**standalone을 쓰지 않는 근거(세부)**: 현재 Next config는 TypeScript이며 설치된 Next loader는 tsconfig와 SWC/native
binding을 읽는 경로가 있다. Compose는 공개의 직접 next binary와 관리자의 npm start를 사용한다. 관리자 parking-ui는
install-links=true로 설치된 package를 transpile하며 기존 worker는 prebuild가 생성한 두 public 파일을 함께 요구한다.
이를 별도 tracing 검증 없이 server.js/의존성 prune으로 바꾸지 않는다. 원본 UI·config 내용·인증 정책·공통 C11 bytes·
공유 frontend root context는 유지한다.

**역할별 예외의 현재 계약**: backend/CS는 같은 Python 이미지를 쓰며 entrypoint·이미지 내 bootstrap과 collector-state/
backup·root 소유 bind config 읽기 계약이 따로 있다. migrate는 이 이미지의 one-shot 역할이다. 비활성 LEGACY Dagster
nginx gateway Dockerfile은 시작 때 /etc/nginx/.htpasswd를 작성하고 master를 실행한다. 현재 관리자 API gateway는 별도
외부 nginx pinned ID + 추적 template/공식 SDK508 paired-role 선택이며, 비활성 소유 Dagster gateway를 현재 API gateway
coverage로 세지 않는다. 정상 build-only wrapper는 migration/downgrade/운영 lifecycle을 실행하지 않는다.

**검증과 적용 조건**: 소스 검사는 final runner 선택과 실제 image Config.User=node를 요구한다. 이미지에 포함한
verify-web-runtime.cjs는 해당 이미지의 기본 USER로 실행해야 하며 관측 uid/gid·Node/npm·baked release·config/manifest/
entry 파일·parking package·worker 원본 hash·cache의 실제 쓰기/삭제를 검사하고 실제 Next production loader도 실행한다
(명령은 위 "새 웹 이미지의 production probe"). 원문 config/ENV/key나 compiled JS는 출력하지 않는다. probe의 PASS는
파일/config/cache 범위다. 별도 새 amd64/arm64 이미지에서 정상 start·기존 Compose command·HTTP health·공개 proxy·관리자
로그인fixture/보호 경로·logout·SSR·worker 실행/browser를 검증해야 한다. 권한을 가짜로 넘기거나 --user root로 실행한
결과는 non-root 수용으로 쓰지 않는다. 기존 native QA/2db의100PASS는 새 Docker 이미지 수용으로 소급하지 않는다.
Common 실제 guard ref·원2리뷰·exact CI·머지 source의 새 이미지·공식 SDK 수용 전에는 적용하지 않는다.
