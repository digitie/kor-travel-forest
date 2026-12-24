# 관리자 계정과 비밀번호

계정과 비밀번호는 **비밀번호·키** 화면에서 관리한다. 전용 볼륨의 저장소에 남아 컨테이너를 다시 만들어도 유지된다.
운영 compose는 첫 배포부터 이 저장소를 켠다. 환경 파일로 끌 수 없다.

| 항목 | 값 |
|---|---|
| 저장소 경로 변수 | `FOREST_UI_PASSWORD_DB` (compose에 고정) |
| 저장소 파일 | `/var/lib/kor-travel/forest-ui/auth/password.sqlite` |
| 볼륨 | `kor-travel-forest-ui-auth` (실제 이름 `kor-travel-forest_kor-travel-forest-ui-auth`), `/var/lib/kor-travel/forest-ui`에 연결 |
| 첫 비밀번호의 해시 | `FOREST_UI_PASSWORD` |
| 첫 계정 | `FOREST_UI_USER` (기본 `admin`). 저장소를 만들 때 준 이름과 같아야 한다 |

**로그인이 막히는 경우(503).** 저장소 파일이 없음, 손상됨, 다른 사용자가 읽을 수 있음, 첫 계정이 저장소와 다름, 첫 변경 전인데
`FOREST_UI_PASSWORD`가 해시가 아님. 어느 경우에도 저장소를 새로 만들거나 환경의 값으로 되돌아가지 않는다.

## 계정

- 처음 있는 계정은 `FOREST_UI_USER` 하나이고 관리자다. 다른 계정은 관리자가 화면에서 더한다. 운영자 계정을 더할 때 화면이 임시 비밀번호를
  한 번 보여 준다. 그 계정은 처음 로그인할 때 새 비밀번호를 정해야 다른 화면을 쓸 수 있다.
- 권한은 둘이다. **관리자**는 모든 일을 한다. **운영자**는 조회, 수집 실행과 중지, 자동 수집 켜고 끄기, 실패 확인을 한다. 계정, 제공기관 키,
  수집 주기, 연결 검사, 강제 종료, 백업, 로그인 기록은 관리자만 쓴다. 나눈 표는 `backend/app/core/admin_roles.py`에 있다.
- 권한을 바꾸거나 계정을 멈추면 다음 요청부터 적용한다. 권한은 요청마다 저장소에서 읽는다.
- 이 기능이 없는 이전 이미지로 되돌려도 첫 계정의 비밀번호는 그대로다. 나머지 계정은 그동안 로그인하지 못한다.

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

**2. 볼륨과 저장소를 만든다.** kor-travel-docker-manager의
[docs/ui-password.md](https://github.com/digitie/kor-travel-docker-manager/blob/main/docs/ui-password.md)를 따른다
(`ktdctl ui-password prepare forest --image <관리 화면 이미지> --confirm`, `enable forest --image <같은 이미지> --confirm`). 해시 만들기도 이 명령이 한다.

`scripts/deploy-forest-admin-prod.sh`는 해시 형식을 먼저 보고, 컨테이너를 바꾸기 직전에 `ktdctl ui-password gate forest`로 볼륨, 저장소 파일, 계정,
이미지 기능을 확인한다. 통과가 아니면 배포하지 않는다.

**3. 배포 뒤 확인하고 바꾼다.** 로그인한 뒤 `GET /api/auth/password`의 본문에 `version`이 있고 `state`가 없는지 본다.
`GET /api/auth/accounts`의 `state`는 `ready`여야 한다. `"state": "unconfigured"`면 저장소 경로가 빠졌고 `"state": "read_only"`면 저장소에 쓸 수 없다. 둘 다 상태 코드는 200이다. 확인되면 설정 화면에서 첫 비밀번호를 바로 바꾼다. 새 비밀번호로는 로그인되고 이전 비밀번호로는 안 되는지 본다.
CI의 실환경 시험이 쓰는 Actions secret `FOREST_ADMIN_E2E_PASSWORD`도 새 비밀번호로 바꾼다.

첫 변경 뒤에는 `FOREST_UI_PASSWORD`를 쓰지 않는다. `ktdctl ui-password retire-initial forest --confirm`으로 버릴 해시로 바꿔 둔다.
처음 쓰던 해시를 남기면 옛 저장소를 복원했을 때 그 비밀번호가 되살아난다.

## 변경 규칙

- 누구나 자기 비밀번호를 바꾼다. 허용된 Origin이 아니면 403이다.
- 지금 비밀번호를 함께 보내야 한다. 새 비밀번호는 12자 이상이고 지금 것과 달라야 한다.
- 10분 안에 틀린 시도가 5번이면 429다. 로그인 시도 제한은 따로 센다([관리 화면](architecture/forest-admin.md#로그인)).
- 두 사람이 동시에 바꾸면 한쪽은 409다. 화면을 새로 고치고 다시 한다.
- 바꾸면 그 계정이 다른 기기에서 쓰던 세션이 끊긴다. 모든 계정을 내보내려면 `FOREST_UI_SESSION_SECRET`을 바꾸고 다시 띄운다.
- API는 `GET /api/auth/password`(현재 버전과 준비 상태)와 `POST /api/auth/password`(`current_password`, `new_password`, `expected_version`)다.

## 백업과 복구

저장소에는 해시와 변경 기록이 있다. 백업은 `ktdctl ui-password backup --keep <개수>`(켠 앱을 모두 뜬다), 복구는
`ktdctl ui-password restore forest --from <파일> --confirm`으로 한다. 순서와 조건은 Manager의 [docs/ui-password.md](https://github.com/digitie/kor-travel-docker-manager/blob/main/docs/ui-password.md)에 있다.

- 오래된 백업은 그때의 비밀번호를 되살린다. 복구한 뒤 비밀번호를 다시 바꾼다.
- 저장소를 다시 만들거나, `FOREST_UI_PASSWORD_DB`를 지우거나, compose project 이름을 바꾸거나, `down -v`로 복구하지 않는다.
