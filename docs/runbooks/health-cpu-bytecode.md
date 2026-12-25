# 컨테이너 점검의 주기와 비용

운영 서버는 CPU가 4코어이고 여러 서비스가 함께 쓴다. 점검마다 파이썬을 띄우면 쉬는 동안에도 CPU를 쓴다. 그래서 점검은 가벼운 실행 파일 하나로 끝낸다.

| 서비스 | 점검 | 주기 |
|---|---|---:|
| 백엔드 | 이미지의 `curl`로 `/readyz` | 30초 |
| gateway | 이미지의 `curl`로 `/health` | 45초 |
| 관리 웹 | 이미지의 `curl`로 `/login` | 45초 |
| 코드 서버 | `/tmp/kt-heartbeat`의 갱신 시각만 `find`로 확인 | 90초 |

- `curl`은 loopback만 부르고 2xx만 성공으로 본다. redirect를 따라가지 않고 4초에서 끊는다.
- 새 이미지에 `curl`이 없으면 건강한 서비스가 비정상으로 보인다. `docker run --rm --entrypoint sh <이미지> -c 'command -v curl'`로 먼저 확인한다.
- 코드 서버는 스스로 30초마다 확인하고 파일을 갱신한다. 규칙은 [공용 DB와 Dagster](../architecture/shared-db-dagster.md#상태-점검)에 있다.
- `/readyz`는 DB를 한 번 읽고 `/health`는 읽지 않는다. gateway가 `/health`를 보는 것은 DB가 멈췄을 때 gateway까지 비정상으로 보이지 않게 하고,
  백엔드가 옛 버전이어도 점검이 되게 하려는 것이다.
- 백엔드 이미지는 빌드 때 표준 라이브러리와 앱을 미리 컴파일한다. 실행 중에는 `.pyc`를 쓰지 않는다.

주기와 형식은 `backend/tests/`의 healthcheck 계약 시험이 지킨다. 바꾸면 시험과 이 표를 함께 고친다.
