# 배포

운영 서버는 n150(amd64)이다([ADR-021](../adr/021-n150-amd64-host.md)). 첫 배포는 2026-12-23에 했다. 서버 주소와 접속 방법은 공개 저장소에 적지
않는다. Manager 문서와 비공개 설정에서 확인한다.

## 구성

Compose project는 `kor-travel-forest` 하나다. DB와 Dagster 화면·예약 실행기는 Manager가 함께 쓰라고 띄운 것을 쓴다
([공용 DB와 Dagster](../architecture/shared-db-dagster.md)).

| 서비스 | compose 파일 | 하는 일 |
|---|---|---|
| `migrate` | `docker-compose.yml` + `docker-compose.shared.yml` + `forest.override.yml` | 스키마를 올리고 끝난다. 실패하면 아래 둘이 뜨지 않는다 |
| `backend` | 같음 | API |
| `dagster-code-server` | 같음 | 수집 실행 |
| `forest-api-gateway` | `docker-compose.forest-admin.yml` | 바깥에서 부르는 API의 허용 목록 |
| `forest-admin-web` | 같음 | 관리 화면 |
| `forest-public` | `docker-compose.forest-public.yml` | 공개 지도 웹과 공개 API의 허용 목록. 따로 켜고 끈다 |

### 포트와 도메인

| 포트 | 쓰는 곳 | 도메인 | 설정 이름 |
|---:|---|---|---|
| 12401 | API gateway | `forest-api` | `FOREST_PUBLIC_API_PORT` |
| 12402 | 백엔드 | 없음 | `PUBLIC_API_PORT` |
| 12405 | 관리 화면 | `forest` | `FOREST_PUBLIC_WEB_PORT` |
| 12406 | 코드 서버(loopback) | 없음 | 고정 |
| 12407 | 공개 API gateway | `fr-api` | `FOREST_MAP_API_PORT` |
| 12408 | 공개 지도 웹 | `fr` | `FOREST_MAP_WEB_PORT` |
| 12404 | 캐시용으로 비워 둔다 | 없음 | 없음 |

공개 웹(`fr`)과 공개 API(`fr-api`)는 [공개 지도](#공개-지도)를 켤 때만 뜬다.

Dagster 화면은 공용 `https://dagster.digitie.mywire.org`다. forest 전용 Dagster 도메인은 없다. 관리 화면의 링크는
`NEXT_PUBLIC_FOREST_DAGSTER_URL`을 빌드할 때 넣으면 바꿀 수 있다.

### 볼륨과 폴더

| 이름 | 용도 | 만드는 곳 |
|---|---|---|
| `kor-travel-forest-dagster-state` | 실행 로그와 상태. 지우면 과거 로그가 사라진다 | Manager |
| `kor-travel-forest_kor-travel-forest-ui-auth` | 바꾼 관리자 비밀번호. 지우면 로그인이 막힌다 | Manager의 `ui-password prepare` |
| `/home/digitie/apps/kor-travel-forest` | 배포한 소스와 `.env.prod`(0600) | 손으로 한 번 |
| 그 아래 `backups` | 백엔드가 쓰는 백업 파일(10001:10001, 0750) | 손으로 한 번 |
| `/home/digitie/apps/.kor-travel-forest-build` | 배포 임시 파일과 잠금(0700) | 손으로 한 번 |

### 환경 변수

[.env.prod.example](../../.env.prod.example)이 목록과 설명이다. 실제 값은 운영 서버의 `.env.prod`에만 둔다. 비워 두면 기동이 멈추는 것은 다음과 같다.

| 이름 | 값 |
|---|---|
| `DATABASE_URL` | 공용 PostgreSQL의 `kor_travel_forest` DB와 전용 역할 |
| `KOR_TRAVEL_DAGSTER_SHARED_APP_PASSWORD` | Manager의 같은 이름 값과 같게 |
| `FOREST_UI_PASSWORD` | 첫 비밀번호의 PBKDF2 해시. 작은따옴표로 감싼다 |
| `FOREST_UI_SESSION_SECRET` | 32자 이상 무작위 값 |
| `FOREST_UI_PUBLIC_ORIGIN` | 관리 화면의 공개 주소 |
| `NEXT_PUBLIC_VWORLD_API_KEY` | 브라우저 지도 키. 이미지에 들어가는 공개 값이다 |

기능을 켜려면 다음도 필요하다.

| 이름 | 없으면 |
|---|---|
| `DATA_GO_KR_SERVICE_KEY` | 숲길 지점과 산사태 예보 수집만 실패한다. 기동과 다른 수집은 그대로다. 첫 배포에는 비워 둬도 된다. 화면에서 저장해도 된다 |
| `VWORLD_API_KEY` | 좌표가 없는 정원, 유아숲체험원, 명품숲의 위치를 찾지 않는다. 그곳들은 검색에만 나온다. 수집은 성공한다. 서버 키이며 `NEXT_PUBLIC_VWORLD_API_KEY`와 다르다. 화면에서 저장해도 된다 |
| `FOREST_ADMIN_WRITE_TOKEN` | 관리 화면의 조회와 실행이 모두 막힌다 |
| `KOR_TRAVEL_FOREST_CREDENTIAL_ENCRYPTION_KEY` | 화면에서 제공자 키를 저장하지 못한다(503) |
| `FOREST_SERVICE_EXPORT_TOKEN` | PinVi가 숲·산 장소를 읽지 못한다. 32자보다 짧거나 예시 값이면 백엔드가 뜨지 않는다. PinVi는 같은 서버의 `127.0.0.1:12402`로 이 토큰을 보내 읽는다. PinVi에도 같은 값을 넣고, 다른 서비스의 토큰과는 달라야 한다. gateway로는 읽지 않으므로 `FOREST_EXPORT_CONSUMER_CIDR`은 비워 둔다 |
| `KT_OPS_LIVE_TICKET_SECRET`, `KT_OPS_LIVE_ALLOWED_ORIGINS`, `FOREST_OPS_LIVE_URL` | 실시간 로그가 열리지 않는다 |
| `OPS_TELEMETRY_ENABLED=true` | 운영 콘솔의 조회가 막히고 호출 기록이 쌓이지 않는다 |
| `OPS_BRIDGE_ENABLED=true` | 수집 실행의 변화가 운영 콘솔에 바로 나타나지 않는다. 저장만 되고 반영되지 않은 수집 주기를 1분마다 다시 반영하는 일도 멈춘다. 위의 `OPS_TELEMETRY_ENABLED`도 켜야 한다 |

`KT_OPS_LIVE_TICKET_SECRET`은 32바이트 이상이고 `FOREST_ADMIN_WRITE_TOKEN`과 달라야 한다. `KT_OPS_LIVE_ALLOWED_ORIGINS`는 관리 화면의 주소,
`FOREST_OPS_LIVE_URL`은 `wss://<forest-api 도메인>/v1/ops/live`다. `KT_OPS_PROMETHEUS_URL`과 Telegram 값은 비워 둘 수 있다. Manager에 forest를 등록한 뒤
`ktdctl ops-console env forest`로 확인해 넣는다.

## 이미지

이미지는 개발 PC의 WSL에서 amd64로 빌드한다. 운영 서버에서 빌드하지 않는다. 관리 화면과 백엔드 두 개다.

`--repo`로 넘기는 저장소는 다음을 모두 만족해야 한다. 하나라도 다르면 스크립트가 빌드하지 않고 멈춘다.

- `HEAD`가 배포할 커밋이다(`git checkout --detach "$SHA"`).
- 작업 폴더가 깨끗하다. 새 파일도 없어야 하므로 새로 clone한 폴더를 쓰는 편이 낫다.
- `origin`이 `https://github.com/digitie/kor-travel-forest.git`이다. SSH 주소나 로컬 경로면 `git remote set-url`로 바꾼다.

```bash
SHA=<배포할 커밋 40자>
OUT=<저장소 밖의 새 폴더>
python3 scripts/build-images.py --repo "$PWD" --revision "$SHA" --expected-tree "$(git rev-parse "$SHA^{tree}")" \
  --role backend --role dagster-code-server --role forest-admin-web --architecture amd64 --output docker --output-dir "$OUT" --public-inputs "$INPUTS"
```

`INPUTS`는 저장소 밖에 권한 600으로 만든 JSON 파일이다. `NEXT_PUBLIC_VWORLD_API_KEY`와 `NEXT_PUBLIC_FOREST_DAGSTER_URL` 두 이름에 문자열 값을 적는다. 값은
화면과 명령 기록에 남기지 않는다.

코드 서버는 백엔드와 같은 이미지지만 `--role dagster-code-server`도 적는다. 빠지면 `apply-core-candidate`가 빌드 기록을 거절한다. 마지막 줄에 이미지 ID 두 개가 나온다. 받은 파일이 깨지지 않았는지 해시로 확인하고, 불러온 뒤의 ID가 이 값과 같은지 본다.

```bash
docker save <백엔드 태그> <관리 화면 태그> | zstd -3 > forest-images.tar.zst    # 태그는 docker image ls kor-travel-forest-build
sha256sum forest-images.tar.zst
rsync --bwlimit=10M forest-images.tar.zst <n150>:<받을 폴더>/                    # 다른 서비스가 느려지지 않게 속도를 제한한다
zstd -dc forest-images.tar.zst | docker load                                    # n150에서 실행한다
```

2026-12-22에 개발 PC에서 재 보니 빌드는 두 개에 약 4분(패키지 캐시가 있을 때), 압축한 파일은 약 270MB였다. 10MB/s로 옮기면 약 30초다.

gateway는 nginx 공식 이미지를 그대로 쓴다. 기동 명령이 `--pull never`라, n150에 `docker-compose.forest-admin.yml`에 적힌 digest의 이미지가 없으면 먼저 받는다.
옵션과 결과 파일은 [이미지 빌드](../design/2026-11-13-normal-image-build.md)에 있다.

## 첫 배포

배포 스크립트는 Manager에 등록된 주소와 release 표식을 먼저 확인하는데, 둘 다 앱이 한 번 떠 있어야 생긴다. 그래서 첫 기동은 손으로 한다. 순서와 명령의
정본은 Manager의
[forest 등록 문서](https://github.com/digitie/kor-travel-docker-manager/blob/main/docs/forest-onboarding.md) 4절이다. 요약하면 다음과 같다.

1. Manager에 forest의 DB 비밀번호와 주소를 넣고 DB, 역할, 상태 볼륨을 만든다.
2. 앱 폴더에 소스와 `.env.prod`를 두고 이미지를 불러온다. 컨테이너를 띄우기 전에 아래 [쓰기 폴더](#쓰기-폴더)를 준비한다.
3. `migrate`, `backend`, `dagster-code-server`를 띄운다.
4. 관리자 계정 저장소를 준비하고 켠다([관리자 계정과 비밀번호](../admin-password-rotation.md)). 그 뒤 관리 화면과 gateway를 띄운다.
5. 네 컨테이너(`backend`, `dagster-code-server`, `forest-api-gateway`, `forest-admin-web`)가 모두 `healthy`인지 `docker ps`로 확인한다. `ktdctl status`는
   백엔드만 보므로 이 확인에 쓰지 않는다. 그 뒤 forest가 등록된 Manager를 설치하고 공용 Dagster를 수렴시킨다. 이때부터 공용 Dagster 화면에 `kor-travel-forest`가 보인다.
6. 도는 이미지를 release 표식으로 등록한다. 이 뒤부터 배포 스크립트를 쓴다.
7. **배포한 날, 다른 PR보다 먼저** 배포한 `0001_initial`을 [배포 기록](#스키마)에 적은 PR을 병합한다. 그때부터 CI가 이 파일의 수정을 막는다.
   이 PR이 들어갈 때까지 `backend/alembic`을 바꾸는 PR은 받지 않는다. 그 사이에는 이미 배포한 파일을 고쳐도 CI가 통과한다.

수집 일정과 재실행 센서 `forest_collection_rerun`은 정지 상태로 올라온다. 첫 배포 때는 관리 화면에서 아래 순서로 작업을 하나씩 한 번 실행해 본다. 앞의 것이 성공한 뒤에 다음을 실행한다. 상태 볼륨에 실행 기록이 하나도
없으면 다음 배포 명령이 거절되므로 이 단계를 빼지 않는다.

| 순서 | 작업 | 받는 건수(2026-12) | 볼 것 | 나중에 켤 일정 |
|---:|---|---|---|---|
| 1 | `recreation_forest_collection_job` | 186 | 파일 하나. 제공자 키가 필요 없다. 저장과 화면을 먼저 확인한다 | 매월 4일 04:05 |
| 2 | `mountain_course_collection_job` | 26,641 | 파일 여섯 개. 키가 필요 없다 | 매월 16일 03:15 |
| 3 | `trail_point_collection_job` | 31,927 | `DATA_GO_KR_SERVICE_KEY`가 필요하다. 504로 실패하면 같은 날 다시 실행한다. 받은 페이지부터 이어받는다 | 매월 15일 03:15 |

위의 셋 다음에 `arboretum_collection_job`(212), `forest_welfare_collection_job`(16), `visitor_center_collection_job`(112),
`shelter_collection_job`(22), `campground_collection_job`(54), `restroom_collection_job`(600), `geosite_collection_job`(248),
`park_trail_collection_job`(1,890, 저장 476), `protected_area_collection_job`(1,516, 저장 472)을 실행한다. 모두 파일이고 키가 필요 없다. 뒤의 둘은 도형을 읽느라 1~2분 걸린다.
그다음 `mountain_trail_collection_job`(57,060, 저장 14,255, 약 5분), `dulle_trail_collection_job`(26, 저장 24),
`landslide_forecast_collection_job`(2026-12-23에 10,563, 저장은 끝난 지 7일이 안 된 것만이라 0건일 수 있다. 키가 필요하다)을 실행한다. 등산로는 탐방로 다음에, 둘레길은 숲길 코스 다음에 실행해야 같은 길을 가려낸다.
일정 시각은 [숲·산 원천 수집](../architecture/forest-sources.md)에 있다.

### 수집 일정 켜기

휴양림, 숲길 코스, 숲길 지점을 한 번씩 끝까지 받았으면 그 일정 세 개와 재실행 센서 `forest_collection_rerun`을 함께 켠다. 배포나 공용 Dagster 교체와 겹치면 그것이 정상으로 끝난 뒤에 켠다.
Map의 전환을 기다리지 않는다. 그때까지 자연휴양림은 Map과 forest가 따로 받는다.
나머지 일정은 그 작업을 한 번 끝까지 받은 뒤에 켠다. 산사태 예보는 소유자가 확인하기 전에는 켜지 않는다.

- **일정**: 켜는 순간에는 수집하지 않는다. 켠 시각 뒤의 첫 정기 시각부터 돈다. 켜 둔 동안 Dagster가 정기 시각에 멈춰 있었으면 다시 뜬 뒤 마지막 한 번만 돈다.
- **센서**: 작업마다 마지막 실행 하나만 보고, 그것이 실패했고 다시 실행할 시각이 적혀 있을 때만 다시 실행한다. 켜기 직전에 모든 작업의 마지막 실행이 성공인지 본다.
- 꺼 두면 504로 실패한 수집을 다음 달까지 다시 받지 않는다. 그래서 일정만 켜지 않는다.

### 쓰기 폴더

컨테이너는 uid 10001로 돈다. Docker가 만든 볼륨과 폴더는 root 소유라, 준비하지 않으면 수집 실행이 모두 실패하고 백업을 만들지 못한다. 볼륨을 만든 직후,
컨테이너를 띄우기 전에 운영 서버에서 한 번 실행한다. 다시 실행해도 된다.

```bash
STATE="$(docker volume inspect -f '{{.Mountpoint}}' kor-travel-forest-dagster-state)"
sudo install -d -m 755 -o 0 -g 0 "$STATE"
sudo install -d -m 755 -o 10001 -g 10001 "$STATE/artifacts" "$STATE/compute_logs"
sudo install -d -m 750 -o 10001 -g 10001 /home/digitie/apps/kor-travel-forest/backups
```

같은 볼륨에 세대 표식 `.ktdm-state-generation`도 만든다. 없으면 두 번째 배포와 되돌리기가 거절된다. 형식과 명령은 Manager의
[forest 등록 문서](https://github.com/digitie/kor-travel-docker-manager/blob/main/docs/forest-onboarding.md) 4절에 있다. 볼륨 루트와 표식은 root 소유로 둔다.

이미 도는 컨테이너의 소유권은 `scripts/align-runtime-volume-ownership.sh <백엔드 이미지>`로 확인하고 `--apply`로 고친다. 없는 폴더도 만든다.

## 이후 배포

순서는 백엔드와 코드 서버, 그다음 관리 화면이다. 어느 쪽도 운영 서버에서 이미지를 빌드하지 않는다.

**1. 소스를 옮긴다.** 컨테이너는 바꾸지 않는다.

```bash
./scripts/deploy-prod.sh --host <n150 IPv4>
```

**2. 백엔드와 코드 서버는 Manager 명령으로 바꾼다.** 먼저 `--dry-run`으로 보고 `--confirm`으로 적용한다. 바로 앞에 아래
[코드 서버를 바꿀 때](#코드-서버를-바꿀-때)의 절차로 일정을 멈춘다. 이 문서의 `ktdctl`은 Manager 설치 폴더의 `backend/.venv/bin/ktdctl`이다. sudo의 경로에 없으면 이 절대 경로로 부른다.

```bash
ktdctl service-release apply-core-candidate forest --source-sha <커밋> --source-clone <소스 폴더> \
  --receipt <상태 기록> --sha256 <해시> --build-receipt <빌드 기록> --build-sha256 <해시> --dry-run
```

스키마를 바꾸는 배포(`backend/alembic/versions`에 새 파일이 있는 배포)는 이 명령보다 먼저 새 이미지로 `migrate`를 한 번 돌린다. 일정을 멈추고 도는 수집이
끝난 뒤에 한다. 하지 않으면 명령이 멈춘다. 셸을 준비하는 방법은 Manager의 [forest 등록 문서](https://github.com/digitie/kor-travel-docker-manager/blob/main/docs/forest-onboarding.md) 4.1절에 있다. 아래 `core`는
그 문서가 정한 compose 호출이다.

```bash
core run --rm --no-deps migrate
```

배포한 날, 다른 PR보다 먼저 새 파일을 [배포 기록](#스키마)에 적은 PR을 병합한다. 그때까지 스키마 PR은 받지 않는다.

새 스키마에서도 옛 코드가 잠시 도는 상태가 된다. 열을 지우거나 이름을 바꾸는 변경은 두 번의 배포로 나눈다.

`scripts/deploy-prod.sh`는 소스만 옮긴다. 운영 서버에서 이미지를 만들거나 컨테이너를 바꾸지 않는다.

**관리 화면과 백엔드의 API 계약이 함께 바뀌는 배포**는 부르는 쪽을 먼저 바꾼다. 3을 먼저 하고, 관리 화면이 정상인 것을 본 뒤 2를 한다. 되돌릴 때는
백엔드를 먼저, 관리 화면을 나중에 되돌린다. 공개 지도는 백엔드보다 나중에 바꾸고 먼저 되돌린다. 오류의 `code`가 바뀌는 배포라면 그 값을 읽는
PinVi를 forest보다 먼저 배포한다. 공용 Python이 함께 올라가면 관리 화면만 바뀐 동안 수집 일정의 미리 보기가 422일 수 있다. 백엔드까지 바꾼 뒤에
일정을 고친다. 시작하기 바로 전에 두 컨테이너의 관리자 토큰이 같은지 본다. 같다는 답만 나오고 값은 나오지 않는다.

```bash
python3 - <<'PY'
import json, subprocess
def token(name):
    env = json.loads(subprocess.check_output(["docker", "inspect", "-f", "{{json .Config.Env}}", name]))
    return dict(item.split("=", 1) for item in env).get("FOREST_ADMIN_WRITE_TOKEN", "")
api, web = token("kor-travel-forest-backend-1"), token("kor-travel-forest-forest-admin-web-1")
print("같음" if api and api == web else "다름 — 배포를 멈춘다")
PY
```

**3. 관리 화면과 gateway를 바꾼다.** 불러온 이미지의 ID를 넘긴다.

```bash
PREBUILT_ADMIN_WEB_IMAGE_ID=sha256:<관리 화면> PREBUILT_GATEWAY_IMAGE_ID=sha256:<nginx> \
  ./scripts/deploy-forest-admin-prod.sh --host <n150 IPv4>
```

ID가 없으면 멈춘다. 운영 서버에서 빌드하는 `DEPLOY_MODE=deploy`는 직접 적을 때만 돈다. 쓰지 않는다.

스크립트는 컨테이너를 바꾸기 전에 아래를 확인하고 하나라도 다르면 멈춘다.

- `--host`가 Manager에 등록된 forest의 주소와 같은가
- 도는 이미지가 등록된 release와 같은가(`service-release verify forest --ui-password-gated`)
- 비밀번호 해시의 형식이 맞고 저장소가 준비됐는가(`ui-password gate forest`)

성공하면 새 이미지를 release 표식으로 등록한다. 등록만 실패하면 종료 코드가 3이다. 이때 앱은 이미 새 이미지로 정상 동작하므로 되돌리지 말고, 화면에 나온
`adopt` 명령을 다시 실행한다.

직전 배포가 검증에서 실패해 등록되지 않은 이미지가 돌고 있으면 `ALLOW_RELEASE_POINTER_DRIFT=forward-fix`를 붙여 고친 버전을 올린다.

### 코드 서버를 바꿀 때

수집이 도는 중에 코드 서버를 바꾸면 그 수집이 끊긴다. [공용 DB와 Dagster](../architecture/shared-db-dagster.md)의 규칙대로 일정을 멈추고 실행이
끝나기를 기다린 뒤 바꾼다. 도구는 공용 사본 `scripts/_common/dagster_quiesce.py`이고 운영 서버에서 실행한다.
같은 폴더의 `dagster_deploy_runs.py`와 함께 **앱 폴더 밖에 복사해 두고 멈출 때부터 되살릴 때까지 거기서 부른다.** 앱 폴더의 소스를 옛 커밋으로 되돌리면 앱 폴더의 도구가
사라지거나 다른 판으로 바뀌어 `restore`를 할 수 없다. 옵션과 종료 코드는 common의 [사용법](https://github.com/digitie/kor-travel-common/blob/0f6a57c7c04ab7e2afd30380aafa5a2bf91f8ddf/docs/runbooks/dagster-quiesce.md)에 있다.

```bash
q() { python3 <앱 폴더 밖의 절대 경로>/dagster_quiesce.py --location kor-travel-forest --code-server kor-travel-forest-dagster-code-server-1 "$@"; }
q status
q pause   --state <절대 경로> --expect-stopped <정지해 둔 일정 이름>   # 상태를 적고 멈춘 뒤 도는 실행이 끝날 때까지 기다린다
q check   --state <절대 경로>                                          # 바꾸기 직전
# 배포
q restore --state <절대 경로>                                          # 적어 둔 상태로 되돌린다
```

- 새 버전의 일정과 센서 목록이 운영과 같아야 한다. 이름은 `backend/tests/test_dagster_definitions.py`가 고정한다. 데이터셋을 더하거나 뺀 배포, 그리고
  `FOREST_DAGSTER_NATIVE_RECOVERY_REPOSITORY_ORIGIN_ID`를 처음 넣거나 지우는 배포는 목록이 바뀌어 Manager의 확인에서 거절된다. [일정과 센서가 늘어나는 배포](#일정과-센서가-늘어나는-배포)의 순서를 따른다.
- `--expect-stopped`는 정지한 것이 맞다고 확인한 일정이나 센서마다 하나씩 붙인다. 붙이지 않은 정지 항목이 있으면 멈춘다.
- 상태 파일은 앱 폴더 밖, 재부팅해도 남는 곳에 배포마다 다른 이름으로 둔다. 실행 상태 기록의 `instigators`에는 이 파일의 `instigators`를 그대로 넣는다.
- `check`의 1은 아직 도는 것이나 켜진 것이 있다는 뜻이다. 바꾸지 않는다. 2는 시작하지 못했다는 뜻이고, 앞에서 `pause`가 성공했으면 모두 꺼진 채다. `pause`의 3과 5는 멈추지 못해 모두 되살렸다는 뜻이고, 4는 꺼진 것이 남았다는 뜻이다. 어느 쪽이든 실행을 강제로 끝내지 않고
  원인을 본다. 4가 나오면 적힌 이름을 보고 `restore`를 다시 한다. 도구가 끄지 않았는데 꺼진 이름은
  `--turn-on`이나 `--leave-off`에 적는다. `restore`의 6은 이름이나 상태가 예상과 다르다는 뜻이니 적힌 이름을 본다.
- 오래 걸리는 일정만 먼저 멈추는 `pause --long-first`가 있지만, 산사태 예보(한 시간이나 네 시간마다) 말고는 모두 한 달에 한 번이라 쓸 일이 없다.

### 보강 자료 켜기

[숲·산 보강 자료](../architecture/added-sources.md)는 기존 자료를 모두 받은 뒤에 켠다.

1. 키가 필요한 자료는 공공데이터포털에서 활용 승인이 났는지 먼저 본다. 승인 전에 실행하면 키 오류로 실패한다.
2. 탐방로 통제는 경보 `KorTravelForestTrailControlStale`, `KorTravelForestTrailControlLinksDropped`, `KorTravelForestTrailControlTrailsLost`가 Manager의 경보 사본에 반영된 뒤에 켠다. forest의 경보 파일만 고쳐서는 울리지 않는다.
3. 작업을 하나씩 한 번 실행한다. 순서는 아래 이름 목록과 같다.
4. 켜기 전에 아래를 본다.
   - **탐방로 통제**: 첫 실행에서 `repeated_same`이 없거나 0이다. 이튿날 한 번 더 실행해 `eventId`가 그대로인지 본다. `added`와 `retired`가 거의 0이면 그대로다. 둘 다 전체 수에 가까우면 원천이
     번호를 날마다 새로 매기는 것이므로 켜지 말고 번호 규칙을 고친다. **이 확인이 끝나기 전에는 일정을 켜지 않는다.**
     첫 전체 수집 뒤에 기간(`periodText`)을 적는 법을 모두 뽑아 본다. 읽지 못하는 것이 있으면 `park_supplements.py`의 `control_time`과 시험에 더한다.

     ```sql
     SELECT attributes_json->>'record_type' AS kind, regexp_replace(attributes_json->>'period_text', '[0-9]', '9', 'g') AS written,
            count(*), min(attributes_json->>'period_text') AS example
     FROM source_features WHERE source = 'knps_trail_controls' AND retired_at IS NULL GROUP BY 1, 2 ORDER BY 3 DESC;
     ```
   - **숲길 시설**: 세 자료(`subsets`)에 모두 `generated_at`이 있다. 없으면 쪽 사이에 자료가 바뀐 것을 알 수 없다. 이어 돌린 실행의 시간을 더해 네 시간 안이다. 넘으면 이튿날 06:22 전에 다 받지 못한다.
5. 실행 기록의 `supplements`에서 `attached`와 `unattached`를 본다. 모두 `unattached`이면 켜지 말고 이름 규칙을 고친다.
6. 성공한 작업의 일정은 **그날 바로** 켠다. 탐방로 통제는 이튿날 확인한 뒤 바로 켠다. 한 번 받은 자료는 일정이 꺼져 있어도 오래되면 경보가 온다. 탐방로 통제는 이틀, 나머지는 45일이다.

`trail_facility_collection_job`은 한 번에 한 시간만 받고 `RUN_DEADLINE_EXCEEDED`로 끝날 수 있다. 첫 수집은 일정이 꺼져 있어 자동 재실행이 없다. **07:10 뒤에 시작해 같은 날 손으로 다시
실행한다.** 받은 쪽부터 이어 받는다. 산사태 예보 작업이 한 번 돈 것을 보고 다음 실행을 시작한다. 이튿날 06:20을 넘기면 원천이 자료를 새로 만들어 처음부터 다시 받는다.

배포 뒤 확인(`export_smoke`)은 한 번도 받지 않은 보강 자료만 `not_collected`로 따로 세고 종료 코드를 바꾸지 않는다. 원래 있던 자료가
`EXPORT_NO_HISTORY`이면 전처럼 5로 끝난다. 빈 DB에 잘못 붙은 것일 수 있다. 아직 받지 않은 보강 자료의 내보내기를 부르면 503이 나온다.
지표에 `code="EXPORT_NO_HISTORY"`가 붙어 5xx 경보에서 빠지지만, Manager의 경보 사본이 이 조건을 담기 전에는 되풀이해 부르면 경보가 울릴 수 있다. 관리 첫 화면도
"확인 필요"와 "아직 받지 않음"을 따로 센다. 통제의 `timing`은 조회할 때 계산하므로 날이 지나 바뀌어도 장소의 `revision`이 오르지 않는다.

둘레길 구간(15158968)은 실제 응답을 본 적이 없다. 첫 실행이 `source_schema_drift`로 실패하면 라이브러리를 고친다.

### 주소로 위치 찾기 켜기

`0007_address_positions`를 배포한 뒤 `VWORLD_API_KEY`를 백엔드와 코드 서버에 넣는다. 관리 화면의 외부 API 키에 저장해도 된다.

1. `garden_collection_job`, `renowned_forest_collection_job`, `kid_forest_collection_job`을 한 번씩 차례로 실행한다. 유아숲은 몇 분이 걸린다.
2. 실행 결과의 "주소로 위치 찾기"에서 결과별 수를 본다. `stopped`가 있으면 그 이유를 고친 뒤 다시 실행한다. 이미 찾은 곳은 다시 묻지 않는다.
3. 공개 지도에서 종류마다 한 곳을 열어 "주소로 찾은 위치"가 나오는지 본다. 지도에는 1분 안에 반영된다.

그 뒤에는 월 1회 수집이 바뀐 주소만 다시 찾는다.

### 일정과 센서가 늘어나는 배포

보강 자료를 더하는 배포는 일정 23개(정지)와 `0006_source_feature_supplements`를 더한다. 센서는 늘지 않는다. 늘어나는 이름은 다음 작업의 `<작업>_schedule`이다.

`trail_control_collection_job`, `visit_course_collection_job`, `trail_section_collection_job`, `camp_shelter_collection_job`,
`visitor_office_collection_job`, `park_overview_collection_job`, `reservation_unit_collection_job`,
`scenic_resource_collection_job`, `viewpoint_collection_job`, `recreation_detail_collection_job`,
`arboretum_detail_collection_job`, `healing_forest_collection_job`, `barrier_free_trail_collection_job`, `garden_collection_job`,
`kid_forest_collection_job`, `renowned_forest_collection_job`, `ecotour_place_collection_job`, `top_mountain_collection_job`,
`trail_grade_collection_job`, `mountain_info_collection_job`, `dulle_section_collection_job`, `trail_facility_collection_job`,
`mountain_peak_collection_job`

재시도 센서를 두는 데이터셋을 더하면 일정 하나와 센서 `forest_infra_retry_…` 하나가 함께 늘어난다. 이런 배포는 `apply-core-candidate`만으로 할 수 없다. 교체한 뒤 이름 목록이
전과 다르다고 거절한다. 아래 순서로 한다.

숲·산 이전 PR은 일정을 3개에서 15개로, 센서를 5개에서 17개로 늘리고 `0002_place_ids`를 더한다. 늘어나는 이름은 다음 12개 작업의 `<작업>_schedule`(정지)과
`forest_infra_retry_<작업>`(켜짐)이다.

`arboretum_collection_job`, `forest_welfare_collection_job`, `visitor_center_collection_job`, `shelter_collection_job`, `campground_collection_job`,
`restroom_collection_job`, `geosite_collection_job`, `park_trail_collection_job`, `protected_area_collection_job`, `mountain_trail_collection_job`,
`dulle_trail_collection_job`, `landslide_forecast_collection_job`

배포 스크립트의 Dagster 버전 검사를 바꾼 #37은 이미지에 들어가는 것이 없다. 둘을 모두 병합한 커밋 하나로 이미지를 만들어 한 번에 배포한다. 공용 Dagster host를 올리는 작업과는
겹치지 않게 한다. forest의 Dagster는 host와 같거나 낮아야 하므로 forest의 버전을 올리는 배포에서는 **host를 먼저 올린다.** 한쪽이 끝나고 공용 Dagster가 `healthy`인 것을 본 뒤 다른 쪽을 시작한다.

Manager는 허용하는 이름을 코드에 적어 둔다. 그래서 이름이 늘 때마다 Manager를 고치고 다시 설치해야 한다. 새 이미지가 자기 일정과 센서 목록을 파일로 내고, Manager가
"사라진 것이 없고, 늘어난 것은 모두 그 목록에 있으며, 늘어난 일정은 정지 상태"인지만 확인하면 설치를 되풀이하지 않아도 된다. 이 변경은 Manager의 일이고
아직 하지 않았다.

1. 첫 배포를 끝내고 [배포 기록](#스키마) PR을 병합한다. 그 뒤에 이 PR을 병합한다. 기록이 먼저 없으면 CI가 막는다.
2. Manager에서 늘어나는 이름을 허용하는 변경(숲·산 이전은 Manager #777, 보강 자료는 Manager #805)을 먼저 병합하고 설치한다. 둘 다 필요하다. 이름은 `backend/tests/test_dagster_definitions.py`의 목록과
   글자까지 같아야 한다. 이 변경이 없으면 여기서 멈춘다.
3. 새 이미지를 만든다. DB 백업은 따로 뜨지 않는다([운영 백업](../architecture/backup-restore.md#운영-백업)).
   백엔드의 환경 값(지표 토큰 등)도 함께 바꿀 때는 앱 폴더를 새 커밋으로 바꾸기 전에 `.env.prod`를 고치고 지금 이미지로 백엔드를 한 번 다시 만든다.
   `apply-core-candidate`는 도는 백엔드의 환경을 옮기므로 파일만 고치면 반영되지 않는다.
4. 위의 `pause`로 일정과 센서를 멈추고 도는 실행이 끝나기를 기다린다.
5. 새 이미지로 `migrate`를 한 번 돌린다. 도는 백엔드는 계속 동작하지만 다시 시작하면 뜨지 않는다. 이전 이미지는
   스키마 판이 자기 것과 같을 때만 기동하기 때문이다. 그래서 6을 바로 이어서 한다. 5와 6 사이에는
   공용 Dagster 수렴(`converge`)이나 다른 컨테이너 변경을 끼우지 않는다.
6. `apply-core-candidate`를 `--dry-run`, `--confirm` 순서로 실행한다. 실행 상태 기록의 `schema_revisions`는 `0002_place_ids`다.
7. 공용 Dagster에서 forest의 일정 15개와 센서 17개가 보이는지 확인하고 `restore`로 전에 있던 것을 되돌린다. 새 일정은 정지, 새 재시도 센서는 켜짐이어야 한다.
   늘어난 이름은 `restore`에 `--expect-added`로 하나씩 적는다. 모두 적으면 0으로 끝난다. 6이면 적힌 이름을 본다.
   새 백엔드 컨테이너에서 [장소 번호](#장소-번호)를 채운다. 이전 이미지에는 이 명령이 없으므로 교체한 뒤에 한다.
8. 배포한 날 `0002_place_ids`를 배포 기록에 적는다.
9. 관리 화면을 배포한다.
10. 새 작업을 [첫 배포](#첫-배포)의 순서대로 하나씩 실행한다. 산사태 예보는 소유자 확인을 받은 뒤에 실행한다.
11. Map 번호를 이어받고 [공개 지도](#공개-지도)를 띄운다. 이 앞까지는 바깥에서 보이는 것이 달라지지 않는다.

6이 거절되면 이전 이미지로 되돌리기 전에 새 이미지로 `alembic downgrade 0001_initial`을 먼저 실행한다. 명령은 Manager의
[forest 등록 문서](https://github.com/digitie/kor-travel-docker-manager/blob/main/docs/forest-onboarding.md) 4.1절에 있다. 장소 번호 표가 지워지지만 Map 번호를 이어받기
전이면 잃는 것이 없다. forest 번호는 다시 만들어도 같다. Map 번호를 이어받은 뒤에는 되돌리지 말고 고친 새 이미지로 나아간다.

### 0003_place_extras 배포와 되돌리기

일정과 센서의 이름이 그대로이므로 `apply-core-candidate`로 바꾼다. 스키마를 바꾸는 배포라 순서가 정해져 있다.

1. `pause`로 일정과 센서를 멈추고 도는 실행이 끝나기를 기다린다.
2. 새 이미지로 `migrate`를 한 번 돌린다. 떠 있는 옛 백엔드는 계속 동작하지만 다시 시작하면 뜨지 않는다. 3을 바로 이어서 한다.
3. `apply-core-candidate`를 `--dry-run`, `--confirm` 순서로 실행한다. 실행 상태 기록의 `schema_revisions`는 `0003_place_extras`다.
4. 멈춘 것을 `restore`로 되돌리고 관리 화면과 공개 지도를 바꾼다.
5. 배포한 날 `0003_place_extras`를 배포 기록에 적는다.
6. 탐방로, 경계, 산림청 등산로, 둘레길을 차례로 받고 Map 번호를 이어받은 뒤 [추천 명단과 사진](#추천-명단과-사진)을 넣는다.

**되돌릴 때는 스키마를 먼저 내린다.** 백엔드는 DB의 스키마 판이 자기 것과 다르면 뜨지 않는다. 옛 이미지로 바로 바꾸면 API가 멈춘다.

**PinVi를 forest로 바꾼 뒤라면 PinVi의 forest 주소를 먼저 비운다.** 바꾸기 전이면 할 일이 없다. 그다음 아래를 한다.

1. 일정과 센서를 멈추고 백엔드와 코드 서버를 멈춘다.
2. **새 이미지로** 스키마를 내린다. 옛 이미지에는 `0003_place_extras` 파일이 없어 내리지 못한다.

   ```bash
   core run --rm --no-deps migrate alembic downgrade 0002_place_ids
   ```
3. 옛 이미지로 백엔드와 코드 서버를 띄우고 Manager에 등록한다. 관리 화면과 공개 지도도 앞 이미지로 바꾼다.
4. 멈춘 것을 `restore`로 되돌린다.

지워지는 것은 추천 명단, 사진, 같은 곳의 번호, 일부만 읽은 수집의 시각이다. 다시 올린 뒤 명령을 한 번 돌리면 채워지고, 시각은 다음 수집이 적는다. 이어받은 장소 번호와 그동안 받은 자료는 남는다.

### 0004_place_list_ids 배포와 되돌리기

순서와 되돌리는 법은 [0003](#0003_place_extras-배포와-되돌리기)과 같다. 되돌릴 때는 `alembic downgrade 0003_place_extras`다. 다른 점은 다음과 같다.

- 시작하기 전에 공용 Dagster host의 버전이 `backend/pyproject.toml`의 `dagster`와 같거나 높은지 확인한다. 낮으면 host를 먼저 올린다. forest가 더 높으면 함께 쓰는 모든 앱의 Dagster 화면이
  영향을 받는다.
- 운영 백업과 겹치지 않는 시각에 한다. 스키마는 명단 표를 잠가야 바꿀 수 있는데, 백업은 끝날 때까지 그 표를 읽는다. 5초 안에 잠그지 못하면 `lock timeout`으로
  실패하고 바뀐 것은 없다. 백업이나 오래 읽는 연결이 끝난 뒤 다시 실행한다. 내릴 때도 같다.
- 백엔드를 바꾼 뒤 [추천 명단과 사진](#추천-명단과-사진) 명령을 **한 번 더** 실행한다. `--apply` 없이 먼저 돌려 `retired_places`가 비어 있는지 보고, 비어 있을 때만
  `--apply`를 붙인다. 그 전에는 명단 조회가 503이고, 나머지 조회는 그대로다.
- 이 조회를 쓰는 PinVi는 그 뒤에 배포한다.
- 내리면 관리 화면에서 바꾼 수집 주기와 부하 기록이 지워진다. 수집은 코드의 기본 주기로 돈다. 다시 올려도 돌아오지 않으므로 바꾼 주기는 내리기 전에 적어 둔다.

## 배포 뒤 확인

1. `/readyz`가 200인가. `/health`의 `release_sha`가 배포한 커밋인가.
2. 관리 화면에 로그인되고 데이터셋 목록이 보이는가. 비밀번호 저장소를 읽지 못하면 로그인뿐 아니라 관리 화면 전체가 503 안내 화면이 된다.
3. 공용 Dagster 화면에서 `kor-travel-forest`가 정상으로 실렸는가.
4. 토큰 없는 내보내기 요청이 거절되는가. 바깥 주소로 확인한다.
5. 내보내기 응답: `./scripts/post-deploy-warm.sh`. Manager 명령이 마지막에 부른다.

`post-deploy-warm.sh`는 내보내기를 한 번씩 불러 본다. 배포를 실패시키지 않으므로 종료 코드는 늘 0이고, 문제는 `WARN` 줄로 남는다.

| 줄의 뜻 | 할 일 |
|---|---|
| 설정이 어긋남(3) | 토큰과 허용 주소를 본다 |
| 토큰이 없음(4) | 내보내기를 닫아 둔 것이다 |
| 일부를 줄 수 없음(5) | 아직 수집하지 않았거나 낡았다. 배포 문제가 아니다 |
| 닿지 않음(1) | 포트와 컨테이너를 본다 |

## 공개 지도

[외부 키와 지도 인증 전환](external-keys.md)을 먼저 확인한다. 지도용 읽기 자격은 서버 실행 시에만 사용한다.
이미지만 만드는 compose 환경에는 필수 변수 검사에 쓸 별도 합성값을 둔다. 실제 값은 빌드에 쓰지 않는다.

첫 배포와 수집이 끝난 뒤에 켠다. 컨테이너는 `forest-public` 하나이고 백엔드(`127.0.0.1:12402`)에 지도 인증과 자료 조회를 요청한다. 끄려면 이 compose만 내린다. 수집과 관리
화면은 그대로다.

### Forest 자체 Google 로그인

이 절은 전환 준비 절차다. 공개 웹과 API, 백엔드가 같은 인증 규격을 사용해야 한다.

1. Common의 `service-login` 추가 의존성과 공용 UI의 `login`, `login-client`를 포함한 버전을 사용한다.
   Forest 전용 PostgreSQL에서 Common의 `kortravelcommon/service_login/sql/provision.sql`을 유지관리 DB에
   `auth_store=forest_auth`로 적용한다. 전용 역할의 암호는 별도로 관리하고 PinVi와 다른 서비스 DB 접근 권한이 없는지 확인한다.
2. Forest 백엔드 실행 환경에만 `FOREST_MAP_AUTH_DATABASE_URL`(postgresql+asyncpg, 역할과 DB 모두 `forest_auth`),
   `FOREST_MAP_AUTH_GOOGLE_CLIENT_ID`, `FOREST_MAP_AUTH_GOOGLE_CLIENT_SECRET`, `FOREST_MAP_AUTH_PKCE_SECRET`을 넣는다.
   PKCE에는 Google 비밀값과 다른 무작위 32자 이상을 쓴다. 다른 서비스와 환경 파일을 공유하지 않는다.
3. Google에 `https://fr-api.digitie.mywire.org/auth/oauth/google/callback`을 등록한다.
   기본 `FOREST_MAP_AUTH_DOMAIN`은 `digitie.mywire.org`다. 바꾸면 웹 출처(`https://fr.<도메인>`), API 주소(`https://fr-api.<도메인>`),
   Google 등록 주소도 맞춘다. 앞단에서 콜백 GET의 쿼리와 복귀 응답의 Location을 보존하되 요청 주소·헤더·본문·복귀 주소를 로그에 넣지 않는다.
4. 웹에서 같은 출처의 `/map-auth/forest/{start,exchange,session,logout}`만 호출한다. 게이트웨이는 세션 확인용
   `check`를 내부에서만 호출하고 204일 때만 지도 자격을 붙인다. 로그인과 콜백은 주소별 초당 5건, 순간 초과 20건까지 허용한다.
   설정이 빠졌거나 인증 저장소가 중단되면 유효한 로그인 요청은 503으로 닫힌다. 지도는 인증 없이 열지 않는다.
5. 전환 후 기존 세션을 새 저장소에서 확인할 수 없으면 다시 로그인한다. 유지 선택 시 30일, 해제 시 세션 쿠키와 서버 최대 12시간을 확인한다.
   로그아웃 후 조회가 차단되는지 확인한다. 복구가 필요하면 공개 지도를 먼저 닫고 백엔드와 게이트웨이의 호환성을 함께 확인한다.

### 공개 지도 준비

**켜기 전에 확인한다.**

- **앞단 HTTPS 프록시가 `X-Forwarded-For`에 접속한 사람의 주소를 적는지 확인한다.** 적지 않으면 모든 사람이 한 주소로 보여 속도 제한(초당 10건)을 함께 쓴다.
- 자료마다 마지막 성공 수집이 있고, Map 번호를 이어받았다([장소 번호](#장소-번호)). 번호를 이어받기 전에 켜면 나눈 주소가 나중에 옛 번호가 된다. 옛
  번호로도 열린다.

| 이름 | 값 |
|---|---|
| `FOREST_MAP_TRUSTED_PROXY` | 앞단 프록시의 주소. 비우면 켜지지 않는다. 저장소에 적지 않는다 |
| `NEXT_PUBLIC_VWORLD_API_KEY` | 관리 화면과 같은 지도 키. 빌드할 때만 쓰고 이미지에 들어간다 |
| `FOREST_MAP_WEB_ORIGIN`, `FOREST_MAP_API_ORIGIN` | 두 공개 주소. API 주소는 이미지에도 들어가므로 바꾸면 다시 빌드한다 |
| `FOREST_MAP_IMAGE`, `FOREST_MAP_RELEASE_SHA` | 이미지 이름과 소스 커밋 |

**이미지를 만든다.** 개발 PC의 WSL에서, 배포할 커밋만 담긴 깨끗한 폴더에서 한다. 서버에서는 만들지 않는다. `BUILD_ENV`는 저장소 밖에 권한 600으로 만든 파일이다.
`FOREST_MAP_IMAGE=kor-travel-forest-public:rel-<커밋 앞 12자>`, `FOREST_MAP_RELEASE_SHA`, `FOREST_MAP_API_ORIGIN`을 적는다.
`FOREST_MAP_TRUSTED_PROXY`는 빌드에 쓰지 않지만 비면 compose가 멈추므로 `127.0.0.1`을 적는다. 지도 키는 운영 앱 폴더의
`.env.prod`에서 바로 옮긴다. 키 값이 화면에 나오지 않게 `--quiet`로 만든다.

```bash
ssh <n150> "grep '^NEXT_PUBLIC_VWORLD_API_KEY=' <앱 폴더>/.env.prod" >> "$BUILD_ENV"
grep -c '^NEXT_PUBLIC_VWORLD_API_KEY=.' "$BUILD_ENV"             # 1이어야 한다. 0이면 배경 지도가 없는 이미지가 된다
docker compose --env-file "$BUILD_ENV" -f docker-compose.forest-public.yml build --quiet
rm "$BUILD_ENV"
docker image inspect -f '{{.Id}} {{index .Config.Labels "org.opencontainers.image.revision"}}' <이미지 이름>   # 커밋이 맞는지 본다
docker save <이미지 이름> | zstd -3 > forest-public.tar.zst     # 옮기고 불러오는 방법은 위의 "이미지"와 같다
```

**띄우고 확인하고 되돌린다.** 운영 서버의 순서는 Manager의
[forest 등록 문서](https://github.com/digitie/kor-travel-docker-manager/blob/main/docs/forest-onboarding.md) 6절이 정본이다. 앱 폴더와 다른 폴더
(`kor-travel-forest-public`)에 compose 파일과 `.env`만 둔다. 앱을 배포할 때 지워지지 않고 운영 비밀값과 섞이지 않는다. 내리면 두 도메인은 503이 되고 수집과 관리 화면은
그대로다. DB는 바뀌지 않는다.

## 되돌리기

자동으로 되돌리지 않는다. 스키마가 이미 올라갔으면 옛 코드가 새 스키마에서 돌지 않을 수 있다.

**백엔드를 되돌리기 전에 앱 폴더의 소스를 그 이미지를 만든 커밋으로 먼저 옮긴다.** Manager 명령은 상태 점검을 이미지가 아니라 앱 폴더의 compose 파일에서 읽는다. 새 파일은
`/readyz`를 보는데 옛 백엔드에는 이 경로가 없어서, 이미지만 바꾸면 백엔드가 `unhealthy`로 남고 다음 교체도 거절된다. 옛 커밋의 스크립트는 기본값이 실제 배포일 수 있으니
`DEPLOY_STAGE_ONLY=true`를 꼭 붙인다.

```bash
DEPLOY_STAGE_ONLY=true ./scripts/deploy-prod.sh --host <n150 IPv4>     # 되돌릴 커밋을 체크아웃한 곳에서
```

멈춘 일정은 앱 폴더 밖에 둔 [도구](#코드-서버를-바꿀-때)로 되살린다.

- 코드 서버와 백엔드: 이번 배포가 스키마를 바꾸지 않았으면 직전 이미지로 같은 명령을 다시 실행한다. 바꿨으면 고친 버전을 앞으로 올리거나, 새 이미지로 스키마를 먼저 내린
  뒤 직전 이미지로 바꾼다([0003의 순서](#0003_place_extras-배포와-되돌리기)).
- 관리 화면: 직전 이미지 ID로 같은 스크립트를 다시 실행한다. 비밀번호 변경 기능이 없는 옛 이미지로는 돌아갈 수 없다. 스크립트는 그 이미지를
  만든 커밋의 것을 쓴다. `d8d9822f`까지의 이미지는 [따로 정한 순서](#d8d9822f까지의-관리-화면으로-되돌릴-때)를 따른다.
- 자료까지 되돌려야 하면 [백업과 복원](../architecture/backup-restore.md)을 따른다.

직전 이미지는 다음 배포가 안정될 때까지 지우지 않는다. `.env.prod.bak-*`는 배포가 지우지 않는다.

관리 화면을 배포하면 `latest`가 새 이미지로 옮겨 간다. 직전 이미지에 다른 태그가 없으면 정리할 때 지워질 수 있으므로, 배포 전에
`docker tag <직전 이미지 ID> kor-travel-forest-admin-web:rel-<커밋 12자>`로 태그를 남긴다.

### d8d9822f까지의 관리 화면으로 되돌릴 때

이때까지의 스크립트는 이미지를 `latest`라는 이름으로 확인하고, 일부 Manager 명령을 경로 없이 부른다.

1. 운영 서버에서 `docker tag <직전 이미지 ID> kor-travel-forest-forest-admin-web:latest`를 실행한다.
2. sudo의 경로에 `ktdctl`이 없으면 그 커밋의 임시 clone에서 아래 두 파일을 고친다. 커밋하지 않는다. 커밋하면 이미지의 커밋과 달라 거절된다.
   - `scripts/validate-deploy-host.py`: `"ktdctl"` 두 곳을 절대 경로로 바꾼다.
   - `scripts/deploy-forest-admin-prod.sh`: `source "${stage}/scripts/manager-release-pointer.sh"` 바로 다음 줄에
     `release_pointer_cli() { sudo -n <절대 경로> service-release "$@"; }`를 넣는다.

   다른 파일을 고쳐도 소용없다. 서버로 가는 소스는 커밋된 내용이다.
3. 같은 clone에서 관리 화면 배포 명령을 실행한다.

## gateway 설정

`deploy/forest-admin/api-gateway.conf.template`은 파일을 그대로 연결해 쓴다. 파일을 바꿔도 돌고 있는 nginx에는 반영되지 않으므로 관리 화면 배포가 gateway를
항상 다시 만든다. 공개 지도의 `deploy/forest-public/nginx.conf.template`은 이미지에 들어가므로 바꾸면 이미지를 다시 만든다. 바꾼 뒤에는 `python3 scripts/gateway-probe.py`로 열린 경로와 닫힌 경로를 확인한다.

## 제공자 키의 암호화 키

- 관리 화면에서 저장한 제공자 키는 암호화해 DB에 둔다. 그 키가 `KOR_TRAVEL_FOREST_CREDENTIAL_ENCRYPTION_KEY`이고 Manager의 공용 환경 파일에
  둔다. 백엔드와 코드 서버가 같은 값을 받는다.
- 만드는 법: `python -c "from kortravelcommon.secrets import SecretCipher; print(SecretCipher.generate_key())"`
- 키를 저장한 뒤에는 바꾸거나 지우지 않는다. 바꾸면 저장한 값을 풀지 못한다. 이때 환경 변수의 키로 대신하지 않는다.
- 교체 순서: `OLD,NEW`로 배포 → `NEW,OLD`로 배포 → 백엔드 컨테이너에서 `python -m app.services.provider_keys rotate` → `NEW`만 남기고 배포.

## DB 접속 예산

공용 PostgreSQL은 여러 앱이 함께 쓴다. forest가 여는 접속은 최대 16개다.

| 쓰는 곳 | 최대 |
|---|---:|
| 백엔드 업무 API | 5 |
| 백엔드 운영 콘솔 | 4 |
| 백엔드 운영 콘솔의 단독 실행 잠금 | 1 |
| 수집 실행 하나에 3, 동시에 하나까지 | 3 |
| 회수 센서 | 2 |
| 코드 서버의 부하 기록(수집이 도는 동안 15초에 한 번씩 잠깐) | 1 |

아래는 사람이 실행할 때만 잠깐 더 쓴다. 겹치지 않게 한다.

| 쓰는 곳 | 최대 |
|---|---:|
| 배포할 때의 `migrate` | 1 |
| 백업 또는 복원(한 번에 하나) | 1 |
| 코드 서버가 뜨거나 수집 주기를 바꿀 때 저장한 주기를 읽기 | 1 |

수집이 없을 때는 최대 12개다. 동시 실행 수는 Manager의 공용 Dagster 설정이 정한다. pool 크기를 바꾸면 이 표와 Manager의 접속 예산 문서를 함께 고친다. 공용 Dagster가 forest의 실행을 기록하는 접속은 Manager
쪽에서 센다.

## Dagster 실행 로그 지우기

실행마다 표준 출력 파일이 상태 볼륨에 쌓인다. 7일이 지난 것만 지운다. 코드 서버 컨테이너에서 실행한다.

```bash
python -m app.dagster.compute_log_retention --dry-run
python -m app.dagster.compute_log_retention --apply
```

도는 실행, 끝난 지 1시간이 안 된 실행, `kortravelforest/compute-log-retention-hold` 태그가 붙은 실행의 로그는 지우지 않는다. 배포와 같은 잠금 파일을 쓰므로
배포 중에는 기다린다.

## 로컬에서 실행

```bash
docker network create kor-travel-forest-net          # 없을 때만
docker compose -f docker-compose.db.yml up -d
docker compose up -d --build backend
curl -fsS http://127.0.0.1:12402/readyz
```

DB까지 함께 버리는 실험은 `docker compose -f docker-compose.live.yml up -d --build`를 쓴다. 백엔드가 8010번에 뜬다. 끝나면 `down -v`로 지운다. 운영 서버에서는
쓰지 않는다. 시험은 [시험 실행](testing.md)에 있다.

## 로그인 제한을 주소별로 바꾸기

`FOREST_UI_TRUSTED_PROXY_HOPS`는 관리 화면 앞에 있는 프록시의 수(0~5)다. 1이면 바로 앞 프록시가 적은 주소를 로그인 제한에 쓴다. 비우면 옛 이름
`FOREST_UI_TRUST_PROXY`(`true`는 1)를 쓴다. 앞단 설정을 확인한 뒤 바꾼다. 확인하고 되돌리는 방법은 Manager의
[forest 등록 문서](https://github.com/digitie/kor-travel-docker-manager/blob/main/docs/forest-onboarding.md) 4절 10번에 있다. 값은 관리 화면 컨테이너를 만들 때만 읽으므로
바꾼 뒤 관리 화면을 다시 만든다. 앞단 프록시를 바꾸면 다시 확인한다.

## 접근 토큰 바꾸기

백엔드는 `FOREST_SERVICE_EXPORT_TOKEN`과 `FOREST_SERVICE_EXPORT_TOKEN_NEXT`를 함께 받는다. 평소에는 뒤의 값을 비운다. 순서는 공용
[접근 키 문서](https://github.com/digitie/kor-travel-common/blob/main/docs/runbooks/api-callers.md)의 "끊김 없이 바꾸기"를 따른다. 배포하기 전에 백엔드 이미지로
값을 보이지 않고 확인한다.

```bash
python -m kortravelcommon.service_tokens FOREST_SERVICE_EXPORT_TOKEN
```

옛 토큰이 아직 쓰이는지는 지표 `forest_service_token_last_used_timestamp_seconds{key="exports",slot="current"}`로 본다.

## 스키마

- 배포한 파일은 고치지 않고 새 파일을 더한다. `0006_source_feature_supplements`까지 배포했으므로 다음은 `0007`이다.
- CI가 공용 검사로 이를 막는다. 볼 폴더와 목록은 `kor-travel-common.policy.toml`의 `[[deployed]]`에, 배포한 파일의 해시는
  `backend/alembic/deployed.sha256`에 있다. 갈라진 뒤에 main에 적힌 것은 main을 합쳐야 걸리므로 병합하기 전에 main을 합친다. **스키마를 올린 배포가 끝나면** 배포한 커밋을 적어 PR로 올린다.
  그때부터 그 파일은 고칠 수 없다.

  ```bash
  python3 -B ../kor-travel-common/tools/deployed_migrations.py --root . record <배포한 커밋>
  ```
- 아직 배포하지 않은 변경은 새 파일 하나에 모은다. 배포 기록이 없는 파일이 둘이면 CI가 실패한다. 기록을 잊은 것도 이때 드러난다.
- 컨테이너는 스스로 스키마를 올리지 않는다. 운영에서는 `migrate`만 올린다.

### 장소 번호

`0002_place_ids`를 올린 뒤 백엔드 컨테이너에서 한 번 실행한다. 이미 저장된 항목에 번호를 붙인다. 다음 수집에서도 붙지만 그때까지 장소 조회에 나오지 않는다.

```bash
python -m app.deploy.place_ids
```

Map의 번호는 PinVi를 바꾸기 전에 이어받는다. 목록을 뽑는 쿼리는 [설계](../design/2026-12-22-forest-public-map.md#map-목록-뽑기)에 있다. 먼저 결과만 보고, 잇지 못한 장소를
확인한 뒤 `--apply`를 붙인다.

탐방로, 경계, 산림청 등산로, 둘레길은 서로 견주므로 `park_trail_collection_job`, `protected_area_collection_job`, `mountain_trail_collection_job`,
`dulle_trail_collection_job` 순서로 받은 뒤 이어받는다. 받지 않은 자료가 목록에 있으면 아무것도 바꾸지 않고 멈춘다. 이미 이어받은 자료가 목록에 다시 있어도 된다.

#### 추천 명단과 사진

`0003_place_extras`를 올리고 Map 번호를 모두 이어받은 뒤 실행한다. 추천 명단, 관광사진, 같은 곳의 Map 번호를 저장소의 `place_extras.json`대로 맞춘다. 먼저 `--apply` 없이 건수를 본다.
가리키는 장소가 하나라도 없으면 아무것도 바꾸지 않고 멈춘다. 다시 실행해도 결과가 같다. **`retired_places`가 비어 있지 않으면 `--apply`를 하지 않고 멈춘다.**
원천에서 사라진 장소에 명단이나 사진이 붙은 것이다. 어느 장소로 옮길지 사람이 정한다.

```bash
python -m app.deploy.place_extras              # 먼저 본다. retired_places가 비어 있어야 한다
python -m app.deploy.place_extras --apply
```

내용을 고칠 때는 파일을 고쳐 배포하고 다시 실행한다. 갱신하는 수집은 없다.
명령은 같은 곳의 Map 번호가 Map에 있는지 검사하지 않는다. 번호를 더했으면 `--apply` 전에 Map에서 그 번호의 이름, 주소, 원천을 확인한다.

#### 이름이 바뀐 장소

수목원, 산림복지, 대피소, 지질명소, 탐방로는 원천이 번호를 주지 않아 이름으로 식별자를 만든다. 이름이 바뀌면 옛 항목은 은퇴하고 새 항목이 생겨, 저장된 여행에서는
없어진 곳으로 보인다. 수집 결과에 은퇴한 항목이 있으면 확인한다.

```bash
python -m app.deploy.place_ids --renamed                       # 은퇴한 곳에서 200m 안에 새로 생긴 곳
python -m app.deploy.place_ids --move <옛 번호> <새 번호>          # 옮길 수를 보고, 맞으면 --apply를 붙인다
```

같은 곳인지 사람이 확인하고 하나씩 옮긴다. 옛 번호는 새 장소의 다른 번호가 된다.

## 보안 기준

- API 문서 경로는 운영 compose가 꺼 둔다. 환경 파일로 켤 수 없다. 바깥에는 gateway의 허용 목록만 열린다.
- 관리 경로는 관리자 토큰과 역할을 확인한다. `FOREST_ADMIN_ROLES_REQUIRED=true`를 유지한다.
- `/metrics`는 바깥에 열지 않는다. 지표를 켜려면 전용 토큰을 Manager와 맞춘다.
- 비밀값을 명령 인자, 로그, 문서, PR에 남기지 않는다.
