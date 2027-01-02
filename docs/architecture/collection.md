# 수집 실행의 공통 규칙

데이터셋별 내용과 고르기 규칙은 [숲·산 원천 수집](forest-sources.md)에 있다. 이 문서는 모든 데이터셋에 같은 규칙을 적는다.

## 실행

- 수집은 Dagster 작업으로만 한다. API에는 수집을 시작하는 경로가 없다. 손으로 돌릴 때는 운영 콘솔이나 Dagster 화면을 쓴다.
- 일정과 센서 `forest_collection_rerun`은 정지 상태로 등록한다. 운영자가 일정과 이 센서를 함께 켠다. 켜는 순간에는
  수집하지 않고 다음 정기 시각부터 돈다([켜는 방법](../runbooks/deployment.md#수집-일정-켜기)).
- 같은 작업은 한 번에 하나만 돈다. 앞 실행이 남아 있으면 새 예약은 합쳐진다.
- 실행 상한은 4시간이다. 상한보다 60초 먼저 수집을 스스로 멈춰 실패로 기록한다.
- 원천을 받는 동안 DB transaction을 잡지 않는다.

## 실행 기록

| 표 | 내용 |
|---|---|
| `collection_runs` | 실행 하나. 상태는 `running`, `success`, `failed` |
| `forest_collection_states` | 데이터셋마다 한 행. 마지막 시작, 마지막 성공(앞 실행이 받아 둔 것을 다시 썼으면 그것을 받은 시각), 마지막 오류와 그 종류(`last_error_code`) |
| `raw_api_responses` | 성공한 수집의 요약(받은 수, 저장한 수, 뺀 이유별 수, 받은 파일의 ID와 해시, 페이지 수) |

- 코드 서버가 실행 도중 죽으면 센서 `forest_worker_recovery`가 `running` 행을 `failed`로 바꾸고 데이터셋 상태에도 `RUN_WORKER_LOST`를 적는다([복구](../runbooks/dagster-recovery.md)).
- 소유권을 잃은 실행은 늦게 끝나도 저장하지 못한다.
- 오류 문장은 저장하기 전에 키, 비밀번호, 주소의 인증 부분을 가린다.

- 진행 로그(페이지, 응답 코드, 걸린 시간)는 Dagster 실행 화면에 나온다. HTTP 요청 로그의 `serviceKey`는 모든 수집과 API 서버에서 가린다.

## 실패 종류

수집 상태, Dagster 실패 정보, 관리 화면이 같은 코드를 쓴다. 정본은 `backend/app/services/collection_failures.py`다.

| 코드 | 뜻 | 자동 재실행 |
|---|---|---|
| `PROVIDER_UNAVAILABLE` | 연결 오류, HTTP 408·425·500·502·503·504, 본문 코드 01·02·04·05 | 예 |
| `PROVIDER_RATE_LIMIT` | HTTP 429, 본문 코드 22 | 예 |
| `PROVIDER_PAGE_MISMATCH` | 받는 도중 자료가 거듭 새로 만들어짐 | 예 |
| `DATABASE_RETRYABLE` | DB 경합, 접속 끊김 | 예 |
| `RUN_DEADLINE_EXCEEDED` | 실행 시간 상한 | 예 |
| `PROVIDER_AUTH` | HTTP 401·403, 본문 코드 20·21·30~33, 키 없음 | 아니요 |
| `SOURCE_SCHEMA_DRIFT` | 응답이나 파일의 형식 변경 | 아니요 |
| `SOURCE_FEATURE_EMPTY`, `SOURCE_FEATURE_SHRINK_REFUSED` | 0건, 이유 없는 대량 부재 | 아니요 |
| `SOURCE_FEATURE_CHANGE_REFUSED` | 원천 식별자가 다른 장소를 가리키거나 위치 값이 사라짐 | 아니요 |
| `FIELD_COMPLETENESS_BLOCKED` | 필드 채움률 검사가 저장을 막음 | 아니요 |
| `RUN_WORKER_LOST` | 수집 프로세스가 죽음 | 센서 `forest_infra_retry_<작업>`이 한 번. [보강 자료](added-sources.md#키와-일정)에는 센서가 없다 |
| `COLLECTION_FAILED` | 그 밖 | 아니요 |

자료 여럿이 함께 실패하면 사람이 고쳐야 하는 코드를 대표로 적는다.

## 재시도

| 대상 | 규칙 |
|---|---|
| 연결 오류, 일시 오류, 429, HTTP 200으로 온 HTML 안내 화면 | 한 실행 안에서 간격을 늘리며 다시 받는다. 제공기관의 `Retry-After`를 지키고, 상한보다 길면 실행을 끝낸다 |
| 위 표에서 자동 재실행이 "예"인 실패 | 6시간 뒤(`Retry-After`가 더 길면 그만큼, 최대 24시간) 센서 `forest_collection_rerun`이 다시 실행한다. 최대 4번이다. 센서와 정규 일정이 모두 켜져 있을 때만 한다 |
| 한도 초과(본문 코드 22) | 한 실행 안에서는 다시 부르지 않는다 |
| 원천 형식 변경, 0건, 이유 없는 대량 부재 | 다시 받지 않고 실패한다. 직전 집합을 유지한다 |
| 실행 프로세스가 죽은 경우 | 센서 `forest_infra_retry_<작업>`이 한 번만 다시 띄운다 |

## 필드 채움률 검사

수집이 성공해도 어떤 필드가 갑자기 비면 원천 형식이 바뀐 것일 수 있다. 저장한 집합에서 필드마다 값이 있는 비율을 재고 직전 기준과 비교한다.

| 판정 | 조건 |
|---|---|
| `all_null` | 값이 하나도 없다 |
| `dropped` | 직전 기준보다 `COLLECTION_FIELD_COMPLETENESS_MAX_DROP`(기본 0.3)보다 더 떨어졌다 |
| `collapsed` | 거의 차 있던 필드가 거의 비었다 |

- 보고서는 `collection_runs.field_completeness`에 남고 다음 실행의 기준이 된다.
- 기본은 기록과 경보만 한다. 실행은 성공이고 Dagster 태그 `kortravel/field-completeness=degraded`가 붙는다.
- `COLLECTION_FIELD_COMPLETENESS_BLOCKING=true`면 판정이 나쁠 때 아무것도 바꾸지 않고 실패로 끝낸다. 판정은 확정하기 전에 같은 transaction에서 한다.
- `dropped`와 `collapsed`가 `COLLECTION_FIELD_COMPLETENESS_REBASELINE_RUNS`(기본 3)번 이어지면 새 값을 기준으로 삼는다. `all_null`은 고치거나 확인할 때까지 남는다.
- 확인한 결측은 `COLLECTION_FIELD_COMPLETENESS_ACKNOWLEDGED_CSV`에 `데이터셋:필드`로 적는다.

코드의 정본은 `backend/app/services/field_completeness.py`다.

## 제공자 키

숲길 지점만 `DATA_GO_KR_SERVICE_KEY`를 쓴다. 관리 화면의 설정에서 바꾼 값이 있으면 환경 변수보다 먼저 쓴다. 값은 암호화해 저장하고 30초마다 다시 읽으므로
재시작이 필요 없다. 저장된 키를 풀지 못하면 환경 변수로 대신하지 않고 비운다. 그때 키가 필요한 수집은 실패한다.

## 시각

- 저장과 API는 UTC, 일정과 화면은 한국 시간이다.
- `first_seen_at`, `last_seen_at`, `changed_at`, `retired_at`은 forest가 수집한 시각이다. 원천이 준 기준일은 `attributes`에 따로 있다.
