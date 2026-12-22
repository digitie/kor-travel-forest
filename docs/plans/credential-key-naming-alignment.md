# 자격증명 암호화 키 이름·위치 정렬(향후)

## 상태와 범위

2026-12-18 기록한 계획이며, **릴리스 N(저장소 쪽)은 #422에 합쳐 구현됐다**(소유자 결정: #423을 #422에 합침).
구현: compose 매핑(backend·dagster-code-server·live backend), `scripts/deploy-prod-remote.sh`의 공용 `.env` 한 줄 읽기,
`.env.prod.example`·런북·compose 계약 시험(`backend/tests/test_credential_key_compose.py`). **남은 것**: odroid 호스트 작업
(아래 1·2·4·7단계 — 값 이전·bringup.sh 변경·확인, 배포 담당)과 릴리스 N+1(옛 이름 제거).
백로그 항목은 [tasks.md](../tasks.md)의 `CRED-KEY-NAMING-ALIGN-20261218`이다.

**결정(2026-12-18, 소유자 결정)**: 아래 선택지 1번 — 컨테이너 안 이름 `FOREST_CREDENTIAL_ENCRYPTION_KEY`는 유지하고,
compose가 새 호스트 이름 `KOR_TRAVEL_FOREST_CREDENTIAL_ENCRYPTION_KEY`에서 매핑한다(concierge 방식).
위치는 `forest.env`에서 weather 키와 같은 odroid 공용 `/opt/kor-travel-odroid/.env`로 옮긴다.
**옮기는 것은 이 키 하나뿐이다.** `forest.env`의 다른 설정을 공용 `.env`로 옮기는 일은 이 계획의 범위 밖이며,
소유자가 따로 정하지 않는 한 하지 않는다.

## 현재(#422 배포 뒤 기준, 2026-12-18 odroid 확인)

- 앱은 `credential_key_env_name("FOREST_")`(common 1.8.1 `kortravelcommon.secrets`)가 만드는
  `FOREST_CREDENTIAL_ENCRYPTION_KEY`를 읽는다.
- #422 compose는 이 키를 `"${FOREST_CREDENTIAL_ENCRYPTION_KEY:-}"`로 세 곳에서 전달한다:
  `docker-compose.yml`(backend), `docker-compose.shared.yml`의 공용 env anchor와 그 아래 서비스 하나.
  서비스에는 `env_file`이 없으므로 compose `environment:` 전달이 있어야 컨테이너에 닿는다.
- odroid 호스트 파일(이름만 확인, 값은 보지 않음):
  - `/opt/kor-travel-odroid/forest.env`(root 0600)에 `FOREST_CREDENTIAL_ENCRYPTION_KEY`가 있다.
  - `/opt/kor-travel-odroid/.env`(root 0600)에 `KOR_TRAVEL_WEATHER_CREDENTIAL_ENCRYPTION_KEY`가 있고 forest 키는 없다.
  - 앱 디렉터리의 `.env.prod`는 README상 `forest.env`와 같은 내용이다(배포 스크립트가 읽는 파일).
- **`/opt/kor-travel-odroid/bringup.sh`(root 0700, 21줄)는 공용 `.env`를 forest compose에 넘기지 않는다.**
  core 스택은 `cd /opt/kor-travel-odroid; docker compose up ...`(project dir의 `.env` 자동 로드)로 띄우지만,
  forest는 `cd /home/digitie/apps/kor-travel-forest` 뒤
  `docker compose -p kor-travel-forest --env-file /opt/kor-travel-odroid/forest.env -f docker-compose.yml -f docker-compose.shared.yml -f /opt/kor-travel-odroid/forest/forest.override.yml -f docker-compose.forest-admin.yml -f /opt/kor-travel-odroid/forest/forest-admin.override.yml up -d --no-build`
  로 띄운다. `--env-file`을 명시하면 기본 `.env` 탐색은 꺼지고, project dir도 앱 디렉터리라 공용 `.env`는 보이지 않는다.
- 배포 경로 `scripts/deploy-prod-remote.sh`는 ssh 사용자(digitie)로 돌며 앱 `.env.prod`를 `set -a; source`하고
  runtime env 사본을 `--env-file`로 넘긴다. 공용 `.env`는 root 0600이라 이 사용자는 그대로 읽지 못한다
  (스크립트는 이미 `sudo -n`을 override 설치에 쓴다).

## 다른 앱의 관례

| 앱 | 호스트 키 이름 | 호스트 파일 | 컨테이너 안 이름 |
| --- | --- | --- | --- |
| weather | `KOR_TRAVEL_WEATHER_CREDENTIAL_ENCRYPTION_KEY` | odroid 공용 `/opt/kor-travel-odroid/.env` | (착수 시 weather compose에서 확인) |
| concierge | `KOR_TRAVEL_CONCIERGE_CREDENTIAL_ENCRYPTION_KEY` | n150 Manager 루트 `/opt/kor-travel-docker-manager/.env` | Manager compose가 `KTC_CREDENTIAL_ENCRYPTION_KEY`로 매핑 |
| forest(현재) | `FOREST_CREDENTIAL_ENCRYPTION_KEY` | 앱 전용 `/opt/kor-travel-odroid/forest.env` | (같은 이름) |
| forest(결정 뒤) | `KOR_TRAVEL_FOREST_CREDENTIAL_ENCRYPTION_KEY` | odroid 공용 `/opt/kor-travel-odroid/.env` | `FOREST_CREDENTIAL_ENCRYPTION_KEY`(compose 매핑) |

호스트 수준 관례는 **호스트 공용 배포 `.env`의 `KOR_TRAVEL_<APP>_CREDENTIAL_ENCRYPTION_KEY`**다.

## 컨테이너 안 이름 — 결정

**1번으로 결정(2026-12-18, 소유자 결정).** 앱은 계속 `FOREST_CREDENTIAL_ENCRYPTION_KEY`
(`credential_key_env_name("FOREST_")`)를 읽고, compose `environment:`가 호스트 이름에서 매핑한다.
앱 코드·common 헬퍼 사용·시험은 바뀌지 않고, 바뀌는 것은 배포 계층(호스트 이름·파일·compose·bringup·배포 스크립트)뿐이다.

(검토했으나 채택하지 않은 2번: 앱이 `KOR_TRAVEL_FOREST_CREDENTIAL_ENCRYPTION_KEY`를 직접 읽기. `FOREST_` 접두사 규약에서
벗어나 이름을 코드에 박고, 이름 이전 기간의 양쪽 수용도 앱 코드에 들어가야 해서 제외했다.)

## 공용 `.env` 전체를 forest compose에 넘기면 안 되는 이유(2026-12-18 확인)

처음 떠올린 방법은 bringup.sh에 `--env-file /opt/kor-travel-odroid/.env`를 하나 더 붙이는 것이다. 이름만 대조한 결과
(공용 `.env` 65개, `forest.env` 95개, forest compose 5개 파일의 `${...}` 참조 143개) 이 방법은 쓰지 않는다:

- forest compose가 참조하는데 `forest.env`에는 없고 공용 `.env`에만 있는 이름이 5개 있다:
  `KT_OPS_APP`, `KT_OPS_LIVE_ALLOWED_ORIGINS`, `KT_OPS_PROMETHEUS_URL`, `KT_OPS_TELEGRAM_BOT_TOKEN`, `KT_OPS_TELEGRAM_CHAT_ID`.
  공용 `.env`를 넘기면 이 값이 새로 들어간다. 특히 compose 기본값 `${KT_OPS_APP:-forest}`가 다른 앱 값으로 바뀔 수 있다.
- 두 파일에 모두 있는 이름이 3개다: `KOR_TRAVEL_DAGSTER_SHARED_APP_PASSWORD`, `NEXT_PUBLIC_VWORLD_API_KEY`,
  `PUBLIC_PARKING_COLLECTION_ENABLED`. Compose는 `--env-file`을 여러 개 받으면 **뒤 파일이 이긴다**(odroid compose 2.40.3에서 확인).
  순서를 잘못 두면 forest 값이 덮인다.

그래서 **공용 `.env`에서 이 키 한 줄만 읽어 compose 실행 셸 env로 준다.** 셸 env는 `--env-file`보다 우선하므로
다른 이름은 건드리지 않는다.

## 이전 절차(키 재생성 금지)

#422 배포 뒤 DB의 자격증명은 이 키로 암호화돼 있다. **키를 새로 만들지 않는다 — 같은 값을 옮긴다.**
새 값을 만들면 기존 암호문을 복호화할 수 없다. 값은 화면·로그·셸 history·PR·journal 어디에도 출력하지 않는다.

### 릴리스 N(이전 릴리스) — 새 이름 추가, 옛 이름 대체 유지

1. **백업**: 바꾸기 전에 `/opt/kor-travel-odroid/.env`, `/opt/kor-travel-odroid/forest.env`, 앱 `.env.prod`를
   권한·소유자를 유지한 채(`sudo cp -p`) 타임스탬프 사본(`*.bak-credkey-<UTC>`)으로 백업한다. bringup.sh도 같이 백업한다.
2. **값 복사(출력 금지)**: `forest.env`의 `FOREST_CREDENTIAL_ENCRYPTION_KEY` 값을 공용 `.env`에
   `KOR_TRAVEL_FOREST_CREDENTIAL_ENCRYPTION_KEY=`로 추가한다. 값은 파이프로만 옮긴다(예: `sudo sed -n 's/^FOREST_CREDENTIAL_ENCRYPTION_KEY=//p'`
   결과를 셸 변수·화면에 두지 않고 `sudo tee -a`로 붙임). 공용 `.env`에 같은 이름이 이미 있으면 멈춘다. 붙인 뒤 0600·root 소유를 확인한다.
   확인은 키 이름 존재와 두 값의 해시 **일치 여부만**(해시 자체도 남기지 않음) 본다.
3. **compose 매핑(저장소, 착수 PR)**: 세 곳의 전달을 아래로 바꾼다. 새 이름 우선, 없으면 옛 이름, 둘 다 없으면 빈 값(지금처럼 키 저장 503).

   ```yaml
   FOREST_CREDENTIAL_ENCRYPTION_KEY: "${KOR_TRAVEL_FOREST_CREDENTIAL_ENCRYPTION_KEY:-${FOREST_CREDENTIAL_ENCRYPTION_KEY:-}}"
   ```

   중첩 기본값은 odroid의 Docker Compose 2.40.3에서 `docker compose config`로 확인했다(더미 값): 옛 이름만 → 옛 값,
   둘 다 → 새 값, 둘 다 없음 → `""`. 중첩을 지원하지 않는 compose를 만날 경우의 대안은 bringup·배포 스크립트가
   `KOR_TRAVEL_FOREST_CREDENTIAL_ENCRYPTION_KEY`가 비었을 때 옛 이름 값으로 채워 셸 env에 주고 compose는
   `"${KOR_TRAVEL_FOREST_CREDENTIAL_ENCRYPTION_KEY:-}"` 단일 참조로 두는 것이다(대체 논리가 셸로 옮겨갈 뿐 앱 코드는 그대로).
4. **bringup.sh 변경(odroid 호스트 파일, 저장소 밖)**: forest `docker compose` 줄 바로 앞에서 공용 `.env`의 한 줄만 읽어
   그 명령에만 넘긴다. `--env-file /opt/kor-travel-odroid/.env`는 붙이지 않는다(위 절 참고).

   ```bash
   # 공용 .env에서 forest 암호화 키 한 줄만 읽는다(다른 공용 값은 forest compose에 넘기지 않는다). 값은 출력하지 않는다.
   KT_TRN_KEY="$(sed -n 's/^KOR_TRAVEL_FOREST_CREDENTIAL_ENCRYPTION_KEY=//p' /opt/kor-travel-odroid/.env | tail -n 1)"
   [ -n "$KT_TRN_KEY" ] || echo "$(date -u +%FT%TZ) WARN KOR_TRAVEL_FOREST_CREDENTIAL_ENCRYPTION_KEY missing in shared .env; falling back to forest.env name"
   KOR_TRAVEL_FOREST_CREDENTIAL_ENCRYPTION_KEY="$KT_TRN_KEY" \
   docker compose -p kor-travel-forest --env-file /opt/kor-travel-odroid/forest.env \
     ...(기존 -f 목록 그대로) up -d --no-build
   unset KT_TRN_KEY
   ```

   - bringup.sh는 root로 돌므로 0600 파일을 읽을 수 있다. `set -x`는 쓰지 않는다(로그 `/var/log/ktm-bringup.log`에 값이 남는다).
   - 값에 따옴표를 두르지 않는 Fernet 키(URL-safe base64, 쉼표 회전 목록)를 전제로 한다. 공용 `.env`에 따옴표로 적지 않는다.
   - 새 값이 비면 compose 중첩 기본값이 `forest.env`의 옛 이름으로 대체한다(릴리스 N 동안만).
5. **배포 스크립트 변경(저장소, 착수 PR)**: `scripts/deploy-prod-remote.sh`도 같은 한 줄을 읽어 셸 env로 export한다.
   ssh 사용자는 root 0600 파일을 못 읽으므로 이미 쓰는 `sudo -n`으로 그 한 줄만 읽는다
   (`sudo -n sed -n 's/^KOR_TRAVEL_FOREST_CREDENTIAL_ENCRYPTION_KEY=//p' /opt/kor-travel-odroid/.env | tail -n 1`).
   runtime env 사본에는 쓰지 않는다. 비었으면 bringup과 같은 경고(이름만)를 낸다. `deploy-forest-admin-prod.sh`의 admin compose는
   이 키를 전달하지 않으므로 바꾸지 않는다(착수 시 다시 확인).
6. **함께 갱신**: `.env.prod.example`(새 이름을 공용 `.env` 소관으로 설명, 옛 이름은 릴리스 N 동안 대체용으로 표시),
   `docs/runbooks/deployment.md`·README 운영 배포 절, compose 참조 시험(세 곳 모두 새 이름 우선·옛 이름 대체 구문 존재 검사).
7. **확인**: 재생성 뒤 컨테이너에 키 *이름*이 있는지(`docker exec ... sh -c 'test -n "$FOREST_CREDENTIAL_ENCRYPTION_KEY" && echo set'` —
   값 출력 금지), 저장된 provider 자격증명 하나가 복호화되는지(관리 화면 "설정됨" 상태 등 값을 노출하지 않는 경로)를 본다.
   bringup 로그에 경고가 없어야 한다.

### 릴리스 N+1 — 옛 이름 제거

1. 다시 세 env 파일을 백업한다.
2. `forest.env`와 앱 `.env.prod`에서 `FOREST_CREDENTIAL_ENCRYPTION_KEY=` 줄을 지운다.
3. compose 세 곳을 `"${KOR_TRAVEL_FOREST_CREDENTIAL_ENCRYPTION_KEY:-}"` 단일 참조로 줄이고, bringup.sh·배포 스크립트의
   대체 경고를 "키 없음(키 저장 503)" 경고로 바꾼다. `.env.prod.example`·런북·참조 시험에서 옛 이름을 지운다.
4. 같은 확인(7번)을 반복한다.

## 열린 질문

- 없음(컨테이너 안 이름·위치는 2026-12-18 소유자 결정으로 닫혔다).
- 범위 밖으로 명시: `forest.env`의 **다른 forest 설정**을 공용 odroid `.env`로 옮기는 일. 소유자가 따로 정하지 않는 한
  이 계획에서는 키 하나만 옮긴다. 위 대조에서 나온 `KT_OPS_*` 5개 이름의 공용 `.env` 값과 forest 값의 관계도 이 계획에서 다루지 않는다.
