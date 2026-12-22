# 공용 DB와 Dagster

forest의 자료는 공용 PostgreSQL에 있고 수집은 공용 Dagster가 실행한다. 둘 다 `kor-travel-docker-manager`(Manager)가 운영한다. 결정의 이유는
[ADR-018](../adr/018-shared-postgres-and-dagster-plane.md)에 있다.

## 누가 무엇을 맡는가

| 일 | 맡는 곳 |
|---|---|
| PostgreSQL 설치, DB와 역할 만들기, 주기 백업 | Manager |
| 스키마 | 이 저장소의 Alembic(`migrate` 서비스) |
| 일정 발화, 대기열, 실행 감시, Dagster 화면, 실행 이력 DB | Manager의 공용 Dagster |
| 작업 정의와 실행 프로세스 | 이 저장소의 `dagster-code-server` |

이 저장소의 compose는 DB 관리자 권한을 받지 않고 DB나 역할을 만들지 않는다.

## PostgreSQL

- DB는 `kor_travel_forest`, 역할은 `kor_travel_forest_app`이다. 접속 정보는 운영 호스트의 `.env.prod`에만 둔다.
- 모든 서비스가 host network로 돌고 공용 PostgreSQL에 loopback으로 접속한다.
- PostgreSQL 버전은 Manager가 정한다. CI와 로컬 시험은 같은 18을 쓴다.
- 접속 수는 [성능 기준](performance.md#db-접속-수)의 표를 넘기지 않는다.

## 공용 Dagster

- code location 이름은 `kor-travel-forest`다. 실행의 태그, 동시 실행 상한, 일정 상태가 이 이름으로 묶이므로 바꾸지 않는다.
- 코드 서버는 `dagster code-server start`로 loopback에서만 듣는다. gRPC에는 인증이 없기 때문이다. 포트는 공용 workspace에 적힌 값과 같아야 한다.
- `DAGSTER_HOME`의 `dagster.yaml`은 Manager가 준 파일을 읽기 전용으로 붙인다.
- Dagster 버전은 공용 Dagster와 같아야 한다. 다르면 배포 스크립트가 멈춘다.
- 실행 로그와 상태는 볼륨 `kor-travel-forest-dagster-state`에 남는다. [`forest.override.yml`](../../forest.override.yml)이 이 볼륨을 붙인다.
- Dagster 화면은 여러 서비스가 함께 쓴다. 실패 문장과 로그에 원천 응답이나 비밀값을 남기지 않는다. 작업의 오류는 가린 문장으로 바꿔서 올린다.

## 작업

| 작업 | 일정(한국 시간) | 상태 |
|---|---|---|
| `recreation_forest_collection_job` | 매월 4일 04:05 | 기본 정지 |
| `trail_point_collection_job` | 매월 15일 03:15 | 기본 정지 |
| `mountain_course_collection_job` | 매월 16일 03:15 | 기본 정지 |

센서는 `forest_worker_recovery`, `forest_collection_rerun`과 작업마다 하나씩 있는 `forest_infra_retry_<작업>`이다. 하는 일은 [중단 복구](../runbooks/dagster-recovery.md)에 있다.
작업에는 태그 `kortravelforest/run_group=reference`가 붙는다. 이 묶음의 동시 실행 상한은 Manager의 공용 설정이 정한다.

## 상태 점검

- 코드 서버는 `kortravelcommon.heartbeat`로 감싸 실행한다. 30초마다 스스로 gRPC와 작업 목록을 확인하고 성공하면 `/tmp/kt-heartbeat`를 갱신한다.
- Docker 점검은 그 파일이 2분 안에 갱신됐는지만 본다. 10분 넘게 멈추면(실행 중인 수집이 있으면 2시간까지 기다림) 프로세스를 끝내고 다시 띄운다.
- 처음 뜰 때는 600초까지 기다린다. 디스크가 느릴 때 기동이 몇 분 걸릴 수 있다.
- 백엔드와 웹의 점검은 이미지에 든 `curl` 한 번이다. 셸이나 파이썬을 띄우지 않는다.

이 규칙은 `backend/tests/test_dagster_healthcheck_contract.py`와 `test_shared_dagster_plane_contract.py`가 지킨다.

## 배포

`docker compose up`을 직접 쓰지 않는다. `forest.override.yml`의 상태 볼륨을 빠뜨릴 수 있다. 코드 서버와 백엔드는 Manager의
`ktdctl service-release apply-core-candidate forest`로 바꾼다. 배포 스크립트는 상태 볼륨이 붙은 코드 서버를 바꾸지 않고 멈춘다. 첫 배포는 순서가 다르다.
둘 다 [배포 런북](../runbooks/deployment.md)에 있다.

## `legacy-dagster` profile

`docker-compose.shared.yml`에는 원본 서비스에서 온 전용 Dagster 서비스 네 개가 `legacy-dagster` profile로 남아 있다. 띄우지 않는다. 띄우면 같은
일정이 두 번 발화한다. compose가 값을 요구하므로 `.env.prod`에 `DAGSTER_POSTGRES_URL`과 `DAGSTER_UI_PASSWORD`의 자리만 채운다.
