# 이미지 빌드

`scripts/build-images.py`는 정해진 커밋에서 이미지를 만들고 무엇으로 만들었는지 기록한다. 배포, 접속, DB 작업은 하지 않는다. 배포는
[배포 런북](../runbooks/deployment.md)을 따른다.

## 실행

개발 PC의 WSL2에서 실행한다. 저장소는 커밋하지 않은 변경이 없어야 하고, 출력 폴더는 저장소 밖의 새 폴더여야 한다.

```bash
python3 scripts/build-images.py --repo <저장소> --revision <커밋 40자> --expected-tree <tree 40자> \
  --role backend --role dagster-code-server --role forest-admin-web --architecture amd64 --output docker \
  --output-dir <새 폴더> --public-inputs <공개 값 JSON>
```

| 옵션 | 뜻 |
|---|---|
| `--role` | 만들 역할. 여러 번 쓸 수 있다 |
| `--architecture` | 운영은 `amd64` |
| `--output` | `docker`는 로컬 Docker에 넣고 `oci`는 파일로 만든다 |
| `--public-inputs` | 화면 이미지에 들어가는 공개 값. `-`면 표준 입력으로 받는다 |
| `--builder`, `--cache-from`, `--cache-to` | 이미 있는 Buildx builder와 캐시를 다시 쓴다 |

| 역할 | Dockerfile | 받는 공개 값 |
|---|---|---|
| `backend`, `dagster-code-server`, `migrate` | `backend/Dockerfile`(같은 이미지) | 없음 |
| `forest-admin-web` | `packages/kor-travel-forest-admin/frontend/Dockerfile` | `NEXT_PUBLIC_VWORLD_API_KEY`, `NEXT_PUBLIC_FOREST_DAGSTER_URL` |

API gateway는 nginx 공식 이미지에 저장소의 설정 파일을 붙여 쓰므로 만들지 않는다.

## 확인하는 것

- 저장소의 주소, 커밋, tree가 넘긴 값과 같고 바뀐 파일이 없는가
- 빌드에 들어간 파일이 그 커밋의 파일과 같은가. 추적하지 않는 파일은 들어가지 않는다
- 만든 이미지의 CPU 종류, 커밋 표시, 들어간 release 값이 맞는가

모두 맞을 때만 출력 폴더에 `build-receipt.json`(이미지 ID와 입력의 해시)과 `source-manifest.json`(파일 목록)을 쓴다. 공개 값의 원문은 로그와 기록에
남기지 않는다. 실패하면 성공 기록을 만들지 않는다.

## 캐시

- 같은 builder를 계속 쓰면 패키지 설치 단계를 다시 하지 않는다. 의존성 파일이 바뀌면 그 단계부터 다시 만든다.
- 캐시를 오래됐다는 이유만으로 지우지 않는다. 다른 저장소의 빌드도 같은 캐시를 쓴다.
- 이미지를 파일로 옮겨도 캐시는 따라가지 않는다.

## 화면 이미지에 들어가는 것

실행에 쓰는 파일만 넣는다. `next.config.ts`의 `output: "standalone"`이 추린 서버(`server.js`와 필요한 패키지), `.next/static`, `public`이다. npm 설치와
빌드 도구는 들어가지 않는다. 컨테이너는 `node server.js`로 뜨고 주소와 포트는 `HOSTNAME`, `PORT`로 받는다.

- 공용 비밀번호 모듈 두 개(`@kor-travel/ui`의 `admin-password`, `admin-password-rotation`)는 파일 그대로 남긴다. Manager의 `ktdctl ui-password prepare`가
  배포할 이미지 안에서 직접 불러온다. 설정은 `next.config.ts`의 `outputFileTracingIncludes`다.
- 이미지는 builder CPU에서 만든 JavaScript만 담는다. native 모듈이 섞이면 아래 확인이 거절한다.
- 시험과 로컬 확인의 `npm run start`도 같은 `server.js`를 띄운다(`scripts/start-standalone.mjs`).

## 화면 이미지의 권한

- 실행 사용자는 `node`다([ADR-017](../adr/017-web-production-runner-non-root.md)). 앱 파일은 root 소유라 실행 중에 바꿀 수 없다.
- 쓸 수 있는 곳은 `/app/.next/cache`와 비밀번호 볼륨뿐이다.
- 이미지마다 아래로 확인한다. 사용자를 바꾸거나 폴더를 붙이지 않고 실행해야 한다.

```bash
docker run --rm --network none --entrypoint node <이미지 ID> /app/verify-web-runtime.cjs forest-admin-web <커밋 40자>
```

이 확인은 파일, 권한, 빌드 도구가 남았는지, 비밀번호 모듈을 불러올 수 있는지만 본다. CI의 `admin-image`가 관리 화면에 영향을 주는 PR마다
이미지를 만들어 이 확인을 돌리고, 띄워서 로그인 화면이 열리는지 본다. 로그인과 화면은 [시험 실행](../runbooks/testing.md)의 e2e로 본다.
