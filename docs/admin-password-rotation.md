# 관리자 비밀번호

관리 화면의 비밀번호는 **설정 > 비밀번호·키**에서 바꾼다. 바꾼 비밀번호는 전용 볼륨의 저장소에 남아 컨테이너를 다시 만들어도 유지된다.
운영 compose는 첫 배포부터 이 저장소를 켠다. 환경 파일로 끌 수 없다.

| 항목 | 값 |
|---|---|
| 저장소 경로 변수 | `FOREST_UI_PASSWORD_DB` (compose에 고정) |
| 저장소 파일 | `/var/lib/kor-travel/forest-ui/auth/password.sqlite` |
| 볼륨 | `kor-travel-forest-ui-auth` (실제 이름 `kor-travel-forest_kor-travel-forest-ui-auth`), `/var/lib/kor-travel/forest-ui`에 연결 |
| 첫 비밀번호의 해시 | `FOREST_UI_PASSWORD` |
| 계정 | `FOREST_UI_USER` (기본 `admin`) |

**로그인이 막히는 경우(503).** 저장소 파일이 없음, 손상됨, 다른 사용자가 읽을 수 있음, 계정이 저장소와 다름, 첫 변경 전인데
`FOREST_UI_PASSWORD`가 해시가 아님. 어느 경우에도 저장소를 새로 만들거나 환경의 값으로 되돌아가지 않는다.

## 첫 배포 전에 한 번

**1. 해시를 만든다.** 비밀번호는 12자 이상으로 정하고 화면에 찍지 않는다. 관리 웹 이미지(`$IMAGE`)로 만든다.

```sh
read -rs PASSWORD && printf %s "$PASSWORD" | docker run --rm -i --network none --entrypoint node "$IMAGE" -e '
  const { pbkdf2Sync, randomBytes } = require("node:crypto");
  const password = require("node:fs").readFileSync(0, "utf8"), salt = randomBytes(16);
  if ([...password].length < 12) throw new Error("12자 이상이어야 합니다");
  const digest = pbkdf2Sync(password, salt, 600000, 32, "sha256");
  console.log(["pbkdf2_sha256", 600000, salt.toString("base64url"), digest.toString("base64url")].join("$"));'
unset PASSWORD
```

환경 파일에는 **작은따옴표로 감싸** 넣는다. 감싸지 않으면 compose가 `$` 뒤를 변수로 읽어 해시가 깨지고 로그인이 막힌다.

```dotenv
FOREST_UI_PASSWORD='pbkdf2_sha256$600000$...$...'
```

**2. 볼륨과 저장소를 만든다.** 순서와 명령은 kor-travel-docker-manager `docs/prod-deployment.md`의 "UI 비밀번호 교체"를 따른다. 요점은 다음과 같다.

- 볼륨은 compose로 만든다(`docker compose … run --rm --no-deps --entrypoint /bin/true forest-admin-web`). 그래야 볼륨이 compose project에 속한다.
- 빈 볼륨에 `auth` 디렉터리를 `node` 소유, 모드 0700으로 만든다. 볼륨이 비어 있지 않으면 멈춘다.
- `node` 사용자로 `initializePasswordStore(경로, 계정)`을 한 번 실행한다. 파일이 이미 있으면 실패하며 덮어쓰지 않는다.

`scripts/deploy-forest-admin-prod.sh`는 해시 형식과 볼륨이 있는지 먼저 확인하고, 없으면 배포하지 않는다.

**3. 배포 뒤 확인하고 바꾼다.** 첫 비밀번호로 로그인하고, 설정 화면에서 바로 바꾼다. 새 비밀번호로는 로그인되고 이전 비밀번호로는 안 되는지 본다.
CI의 실환경 시험이 쓰는 Actions secret `FOREST_ADMIN_E2E_PASSWORD`도 새 비밀번호로 바꾼다.

첫 변경 뒤에는 `FOREST_UI_PASSWORD`를 쓰지 않는다. compose가 빈 값을 거부하므로, 버릴 무작위 비밀번호로 만든 해시로 바꿔 둔다.
처음 쓰던 해시를 남기면 옛 저장소를 복원했을 때 그 비밀번호가 되살아난다.

## 변경 규칙

- `admin` 역할이 있는 세션만 바꿀 수 있다(`FOREST_ADMIN_SESSION_ROLES`). 허용된 Origin이 아니면 403이다.
- 지금 비밀번호를 함께 보내야 한다. 새 비밀번호는 12자 이상이고 지금 것과 달라야 한다.
- 10분 안에 틀린 시도가 5번이면 429다. 로그인 시도 제한은 따로 센다. 로그인 제한에는 `FOREST_UI_TRUST_PROXY=true`와,
  `X-Forwarded-For`를 덮어쓰는 신뢰 프록시가 필요하다.
- 두 사람이 동시에 바꾸면 한쪽은 409다. 화면을 새로 고치고 다시 한다.
- 이미 로그인한 세션은 유지된다. 모두 내보내려면 `FOREST_UI_SESSION_SECRET`을 바꾸고 다시 띄운다.
- API는 `GET /api/auth/password`(현재 버전)와 `POST /api/auth/password`(`current_password`, `new_password`, `expected_version`)다.
- 공개 웹(`forest-public-web`)에는 저장소와 로그인 값을 주지 않는다.

## 백업과 복구

저장소에는 해시와 변경 기록이 있다. 관리 웹을 멈추고 볼륨 전체를 백업한다. 복구할 때는 같은 경로, `node` 소유, 디렉터리 0700, 파일 0600으로 되돌린다.

- 오래된 백업은 그때의 비밀번호를 되살린다. 복구한 뒤 비밀번호를 다시 바꾼다.
- 저장소를 다시 만들거나, `FOREST_UI_PASSWORD_DB`를 지우거나, compose project 이름을 바꾸거나, `down -v`로 복구하지 않는다.
