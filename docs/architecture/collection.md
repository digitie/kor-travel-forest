# 수집 실행의 공통 규칙

데이터셋별 내용과 고르기 규칙은 [숲·산 원천 수집](forest-sources.md)에 있다. 이 문서는 모든 데이터셋에 같은 규칙을 적는다.

## 실행

- 수집은 Dagster 작업으로만 한다. API에는 수집을 시작하는 경로가 없다. 손으로 돌릴 때는 운영 콘솔이나 Dagster 화면을 쓴다.
- 일정은 모두 정지 상태로 등록한다. 다른 서비스가 같은 원천을 받고 있지 않은지 확인한 뒤 하나씩 켠다.
- 같은 작업은 한 번에 하나만 돈다. 앞 실행이 남아 있으면 새 예약은 합쳐진다.
- 실행 상한은 4시간이다. 상한보다 60초 먼저 수집을 스스로 멈춰 실패로 기록한다.
- 원천을 받는 동안 DB transaction을 잡지 않는다.

## 실행 기록

| 표 | 내용 |
|---|---|
| `collection_runs` | 실행 하나. 상태는 `running`, `success`, `partial_success`, `failed` |
| `forest_collection_states` | 데이터셋마다 한 행. 마지막 시작, 마지막 성공, 마지막 오류 |
| `raw_api_responses` | 성공한 수집의 요약(받은 수, 저장한 수, 뺀 이유별 수) |

- 코드 서버가 실행 도중 죽으면 센서 `forest_worker_recovery`가 `running` 행을 `failed`로 바꾼다([복구](../runbooks/dagster-recovery.md)).
- 소유권을 잃은 실행은 늦게 끝나도 저장하지 못한다.
- 오류 문장은 저장하기 전에 키, 비밀번호, 주소의 인증 부분을 가린다. 원천 형식이 바뀐 오류는 `SOURCE_SCHEMA_DRIFT`로 표시한다.

## 재시도

| 대상 | 규칙 |
|---|---|
| 원천 연결 오류, 429, 5xx | 간격을 늘리며 다시 받는다. 횟수와 간격은 데이터셋마다 다르다 |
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
- `COLLECTION_FIELD_COMPLETENESS_BLOCKING=true`면 그 배치를 저장하지 않고 실패로 끝낸다.
- `dropped`와 `collapsed`가 `COLLECTION_FIELD_COMPLETENESS_REBASELINE_RUNS`(기본 3)번 이어지면 새 값을 기준으로 삼는다. `all_null`은 고치거나 확인할 때까지 남는다.
- 확인한 결측은 `COLLECTION_FIELD_COMPLETENESS_ACKNOWLEDGED_CSV`에 `데이터셋:필드`로 적는다.

코드의 정본은 `backend/app/services/field_completeness.py`다.

## 제공자 키

숲길 지점만 `DATA_GO_KR_SERVICE_KEY`를 쓴다. 관리 화면의 설정에서 바꾼 값이 있으면 환경 변수보다 먼저 쓴다. 값은 암호화해 저장하고 30초마다 다시 읽으므로
재시작이 필요 없다. 저장된 키를 풀지 못하면 환경 변수로 대신하지 않고 비운다. 그때 키가 필요한 수집은 실패한다.

## 시각

- 저장과 API는 UTC, 일정과 화면은 한국 시간이다.
- `first_seen_at`, `last_seen_at`, `changed_at`, `retired_at`은 forest가 수집한 시각이다. 원천이 준 기준일은 `attributes`에 따로 있다.
