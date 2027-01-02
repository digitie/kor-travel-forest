# 멈춘 수집의 회수와 재시도

수집은 코드 서버 컨테이너 안의 별도 프로세스에서 돈다. 컨테이너가 다시 뜨거나 프로세스가 죽으면 실행 기록이 `running`으로 남을 수 있다. 이를 정리하는 장치와,
손으로 확인할 때의 순서를 적는다.

## 자동으로 하는 일

| 장치 | 하는 일 | 기본 |
|---|---|---|
| Dagster 실행 감시 | 실행 상한(4시간)을 넘긴 실행을 실패로 끝낸다 | 켜짐 |
| 수집 자체 상한 | 실행 상한보다 60초 먼저 스스로 멈추고 실패를 기록한다 | 켜짐 |
| 센서 `forest_worker_recovery` | Dagster에서 끝났거나 사라진 실행의 `collection_runs` 행을 `failed`로 바꾸고, 데이터셋 상태에 `RUN_WORKER_LOST`를 적는다 | 켜짐 |
| 센서 `forest_infra_retry_<작업>` | 프로세스가 죽어 끝난 실행을 한 번만 다시 띄운다. [보강 자료](../architecture/added-sources.md#키와-일정)의 작업에는 없다 | 켜짐 |
| 센서 `forest_collection_rerun` | 제공기관 장애나 호출 한도로 실패한 수집을 6시간 간격으로 최대 4번 다시 실행한다. 정규 일정이 꺼져 있으면 실행하지 않는다 | 꺼짐. 수집 일정과 함께 켠다 |
| 센서 `forest_native_incarnation_recovery` | 옛 컨테이너가 남긴 실행을 실패로 닫는다 | 등록하지 않음 |

- 어떤 실패를 다시 실행하는지는 [실패 종류](../architecture/collection.md#실패-종류)에 있다. 키 오류, 형식 변경, 축소 거절은 다시 실행하지 않는다. 원인을 본 뒤 손으로 실행한다.
- 다시 실행할 시각은 실패한 실행의 태그 `kortravelforest/rerun_at`에 `시각:실행 ID`로 있다. 다른 실행에서 물려받은 태그는 무시한다. 그 전에 손으로 실행하면 예약은 사라지고 새 실행의 결과를 따른다.
- 숲길 지점은 받아 둔 페이지가 남아 있으므로 다시 실행하면 실패한 페이지부터 이어 받는다.
- 다시 실행해도 안전하다. 원천 식별자로 갱신하고 한 transaction으로 끝낸다.

## 회수 센서

- 한 번에 100행씩, 45초 안에서 본다. 다 보지 못하면 다음 차례에 이어서 본다.
- Dagster에서 실행이 끝났으면 바로 회수한다. 실행 기록이 아예 없으면 5시간이 지난 것만 회수한다.
- Dagster 정보를 읽지 못하면 회수하지 않는다. 읽지 못한 것은 죽었다는 증거가 아니다.
- 회수된 실행이 늦게 깨어나도 저장하지 못한다. 저장하기 전에 자기 행이 아직 `running`인지 잠그고 확인한다.

### 정체 경보

센서가 DB나 Dagster를 계속 읽지 못하면 15분 뒤 한 줄을 남기고 1시간마다 다시 남긴다. Dagster의 센서 기록과 코드 서버 로그에 같은 줄이 있다.

```text
forest_worker_recovery.stalled key=forest_worker_recovery first_failed_at=<UTC> stalled_seconds=<n> last_failure=<오류 이름>
```

코드 서버가 통째로 멈추면 센서도 돌지 않아 이 줄이 남지 않는다. 그때는 컨테이너 점검이 다시 띄운다([공용 DB와 Dagster](../architecture/shared-db-dagster.md#상태-점검)).

## 손으로 확인하는 순서

1. 관리 화면의 운영 콘솔에서 실행의 상태와 실패 이유를 본다.
2. `collection_runs`의 최근 행과 `forest_collection_states`의 `last_error_code`와 `last_error`를 본다.
3. 실행이 Dagster에서는 끝났는데 표에는 `running`이면 회수 센서가 켜져 있는지 본다.
4. 원인을 고친 뒤 운영 콘솔에서 작업을 한 번 실행한다. 표를 직접 고치지 않는다.

## 옛 컨테이너의 실행을 닫는 센서

코드 서버의 자체 점검이 새로 뜰 때 옛 실행을 닫으므로 보통은 필요 없다. 첫 배포에서는 `FOREST_DAGSTER_NATIVE_RECOVERY_REPOSITORY_ORIGIN_ID`를
비워 둔다. 나중에 필요하면 운영 code location의 식별자(40자 hex)를 넣는다.

값을 넣으면 센서가 하나 늘고, 보통 배포 명령은 도는 컨테이너의 환경을 그대로 옮긴다. 그래서 보통 배포로는 넣을 수 없다. Manager의
[forest 등록 문서](https://github.com/digitie/kor-travel-docker-manager/blob/main/docs/forest-onboarding.md) 4.1절에 있는 순서로 코드 서버를
손으로 다시 만든다. 등록돼도 정지 상태이므로 Dagster 화면에서 켠다.

식별자는 이렇게 구한다.

```bash
python -c "from dagster._core.remote_origin import GrpcServerCodeLocationOrigin as G, RemoteRepositoryOrigin as R; \
print(R(G(host='127.0.0.1', port=12406, location_name='kor-travel-forest'), '__repository__').get_id())"
```

공용 workspace의 주소나 포트가 바뀌면 식별자도 바뀐다. 맞지 않으면 오류 없이 0건만 처리한다.
