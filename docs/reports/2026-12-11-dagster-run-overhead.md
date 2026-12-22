# 2026-12-11 Dagster run 기동 비용과 5분 수집 통합 (DAGSTER-RUN-OVERHEAD)

odroid(A55×4, RAM 7.6GB)가 CPU 기아 상태였다(부하 평균 53~97, swap 1.6GB 사용, sys CPU 약 40%). 공용 Dagster instance는
`DefaultRunLauncher`라 run마다 code-server가 새 Python 프로세스(run worker)를 띄워 code location 전체를 다시 import한다.
forest는 여기에 `multiprocess_executor`로 **step마다** 자식 프로세스를 하나 더 띄웠다. 측정은 모두 읽기 전용이다
(GraphQL 조회, `docker top`, `docker exec ... python -c "import ..."`).

## 1. 실측

### 1.1 run 단계별 시간(최근 25 run, 운영 Dagster event log)

| job | 프로세스 기동 → RunStart | RunStart → 첫 step 시작 | step 자식 기동(StepWorkerStarting→Started) | step 합 | run 전체 | 생성 → 끝 |
| --- | --- | --- | --- | --- | --- | --- |
| airport(2 step) | p50 25.5초 · p90 35.1 | p50 48.1 · p90 72.5 | p50 20.5 · p90 28.0 (step마다) | p50 99.7 | p50 210.0 · p90 311.2 | p50 370 |
| highway(1 step) | p50 27.3 · p90 41.1 | p50 49.5 · p90 80.8 | p50 20.6 · p90 37.1 | p50 115.5 | p50 168.5 · p90 276.4 | p50 345 |
| kric_timetable(1 step) | p50 25.6 | p50 44.5 | p50 18.2 | p50 22.6 | p50 79.2 | p50 955 |

- run 하나의 고정비(프로세스 기동 + RunStart→step 시작)가 **약 75초**로, 실제 수집 시간(83~116초)과 맞먹는다. 공항 run은
  두 번째 step(기준정보 본문 준비, p50 6.7초 일)을 위해 자식 프로세스를 하나 더 띄운다.
- 24시간 forest run 396개, Python 프로세스 **962개**(run worker 396 + step 자식 566). 그중 5분 job 둘이 run 356개·
  프로세스 876개(91%)다.
- 5분 job은 하루 288 tick인데 실제 run은 공항 167·고속도로 189개였다 — **tick의 35~42%가 합쳐져(coalescing) 버려졌다**. run 하나가
  생성부터 끝까지 p50 345~370초라 5분 안에 끝나지 못했다. 실효 주기는 이미 7.6~8.6분이었다.
- run 시간 합 1,533분 중 step 시간 합 1,005분 — run 안의 비수집 시간만 하루 528분(프로세스 기동 전 시간은 제외).

### 1.2 프로세스 크기와 import

- code-server 안 `docker top`(09:00 KST): run worker(부모 = gRPC 서버)와 step 자식(부모 = run worker)이 쌍으로 보였다. 각 RSS
  **140~230MB**. 동시 9개 spawn 프로세스(약 1.5GB)가 떠 있었다. code-server 컨테이너는 health check 시간 초과로 unhealthy였다.
- `import app.dagster.definitions`(WSL x86, warm): CPU 1.15초, RSS 143MB, 모듈 1,836개. 그중 dagster 자체 약 0.4초.
- 5분 수집에 필요한 모듈만 import(dagster + kortravelcommon.dagster + recovery + 공항·고속도로·본문 준비 서비스): CPU 1.11초,
  모듈 1,659개 — 전체 대비 **약 5%만 줄어든다**. recovery 모듈 하나가 이미 0.91초다.
- 운영(odroid) 같은 import: 부하 평균 약 70에서 벽시계 90초를 넘겼다(CPU 7% 할당).
- 운영 이미지의 앱 소스(`/app/app`)는 `.py` 104개·`.pyc` 0개이고 `PYTHONDONTWRITEBYTECODE=1`이다(site-packages는 5,176개 모두
  컴파일됨). 프로세스마다 앱 모듈을 소스에서 다시 컴파일한다 — x86에서 import된 앱 모듈 59개의 컴파일만 CPU 0.15초(import 전체의 약 13%).
  이미지 빌드에서 `compileall --invalidation-mode checked-hash /app/app`을 돌린다(2026-11-24 보고서 RT-14의 권고).
- forest에는 Prometheus multiprocess 수집기·`PROMETHEUS_MULTIPROC_DIR`·metrics 포트가 없다(weather의 주 원인과 다르다).

## 2. 선택지 평가

| 선택지 | 줄어드는 것 | 판단 |
| --- | --- | --- |
| A. job을 `in_process_executor`로 | step 자식 프로세스(24시간 566개 중 재시도 대기 job 몫 약 8개 빼고). run 하나 = 프로세스 하나 | **채택**. `multiprocess_executor.configured({"max_concurrent": 1})`와 직렬성·순서가 같고 run 종료 interrupt(`DagsterExecutionInterruptedError`)도 op 안에서 받는다. **예외**: in-process의 op `RetryPolicy` 대기는 막힌 `time.sleep`이라 그동안 종료 요청·`dagster/max_runtime`·배포 창 대기가 최대 그 지연만큼 늦는다(적대 리뷰 재현 40초 vs 8초). 재시도 대기가 있는 `fuel_collection_job`(300초 지수)·`rest_area_fuel_price_collection_job`(60초 지수)은 multiprocess(`RETRY_WAIT_EXECUTOR`)로 둔다 — 하루 8 run이다. 2026-11-24 보고서 §6 #10의 후속 |
| B. 5분 job 둘을 run 하나로(`realtime_collection_job`) | 5분 run 수 절반, run worker·큐·run monitoring·event 기록 절반 | **채택**. 두 사슬(고속도로, 공항 → 본문 준비)은 입력을 주고받지 않아 **한쪽의 예외**가 다른 쪽을 막지 않는다. 원천별 상태는 지금처럼 `collection_runs` trigger로 따로 남는다. 느림·프로세스 장애는 격리하지 않는다(아래) |
| C. 가벼운 definitions(op 본문 안 지연 import) | run worker import 비용 | **기각**. 5분 수집에 필요한 모듈만 import해도 1.11초 vs 1.17초(5%). 테스트가 module 속성(`CollectionService` 등)을 monkeypatch하는 2,000줄 정의를 흔들 값이 없다 |
| D. 앱 소스 bytecode 사전 컴파일 | 프로세스마다 앱 모듈 재컴파일 | **채택**(Dockerfile 한 줄, 시험으로 고정) |
| E. 고빈도 수집을 Dagster 밖 장기 프로세스로 | run 기동 비용 0 | **기각**. 운영 scheduler는 Dagster다(`SCHEDULER_MODE=dagster`, architecture.md 스케줄러 절) — 회수 sensor·infra 재시도·관리 콘솔 실행 이력·`dagster/max_runtime`이 모두 Dagster run에 기댄다. A+B로 5분 수집의 프로세스가 tick당 1개가 되어 남는 이득이 작다 |

B의 비용(격리하지 않는 것):
- **느림**: 한 프로세스라 고속도로와 공항이 **직렬**이다. 실측 step p50 100초 + 83초(+본문 준비 7초) ≈ 190초, p90 약 300초. 여기에
  프로세스 기동과 RunStart → 첫 step(지금 부하에서 p50 약 75초)이 붙는다 — 적대 리뷰 추정으로 지금 부하에서 run p50 약 390초다. 그러면
  5분 tick의 일부는 여전히 합쳐지고, 한쪽이 느리면 **두 원천 모두** 다음 tick이 밀린다. 하루 288 run은 상한이고 배포 뒤 실측해야 한다
  (프로세스가 줄어 부하가 내려가는 만큼 run도 짧아질 것으로 본다 — 추정).
- **상한**: op별 상한(고속도로 1,200초 먼저, 공항 900초 뒤, run 2,160초). run 상한 = 두 op의 deadline(상한 − 60초) 합 + step 기동 여유
  120초 + 여유 60초라 어느 op도 앞 op 때문에 deadline이 깎이지 않는다. 고속도로를 먼저 두는 이유: 고속도로는 provider 호출 전에 claim
  예약(2×120+900 = 1,140초)을 commit하고 취소·시간 초과에도 되돌리지 않는다(호출 예산 보호, `forest_collection.py`). 공항 뒤에 돌면
  deadline이 공항 시간만큼 깎여 끊길 수 있고, 그러면 예약이 최대 19분 남아 다음 tick들의 고속도로를 건너뛰게 했다(적대 리뷰 P1). 먼저
  돌면 deadline(1,140초)이 예약 창과 같다. 공항은 실측 최대 644초라 900초로 줄였다(옛 단독 job 1,800초).
- **프로세스 장애**: run worker가 죽으면(OOM 등) 두 원천 모두 그 run을 잃는다. code-server의 orphan 감시가 run을 실패로 끝내고 infra
  재시도 sensor가 한 번 다시 띄운다(시험 `test_in_process_run_worker_crash_is_retried_once`).
- **run group 공유**: `parking` 상한 1을 5분 실시간 수집·주차 통계 보관(매일 05:10, ≤900초)·고속도로 분할 정리(매일 04:20, ≤900초)가
  함께 쓴다. 예전에는 보관이 공항만, 분할 정리가 고속도로만 막았는데 이제 그동안 두 원천 모두 기다린다(하루 두 번, 평소 수 초~수 분).
  셋 다 같은 표의 쓰기와 분할 DDL을 직렬화하려는 것이라 group을 나누지 않았다.

지금은 run 둘이 각자 75초 고정비를 내고도 tick의 35~42%를 버리고 있었다.

## 3. 구현

- 일반 도구 `backend/app/dagster/runtime.py`(forest를 모른다 — kortravelcommon 이관 후보):
  - `SINGLE_PROCESS_EXECUTOR`(= `in_process_executor`), `RETRY_WAIT_EXECUTOR`(multiprocess, 상한 1), `executor_for(*ops)`(재시도
    대기가 있는 op가 있으면 후자), `single_process_job(**job_kwargs)`.
  - `consolidated_job(name=, chains=[(op, 꼬리 op...), ...], tags=, description=, **job_kwargs)`: 사슬끼리 독립(예외만), 실행 순서는 모든
    사슬의 첫 op를 선언 순서대로 → 꼬리 op들(op 호출 태그 `dagster/priority`로 고정, 이름 순서와 무관). 같은 op가 여러 번 나오면
    다른 이름과 겹치지 않는 `<op>_<n>` 별칭. executor는 `executor_for`, 나머지 `@job` 인자(`resource_defs`·`config`·`hooks`·
    `op_retry_policy`)는 그대로 넘긴다.
  - `escalate_run_tag(context, key, value, ranks, deferred_warning=)`: 한 run의 여러 op가 요약 태그를 더 나쁜 값으로만 올린다
    (`kortravel/collection-outcome`).
- forest 배선(`definitions.py`): 유가 두 job(재시도 대기)만 `RETRY_WAIT_EXECUTOR`, 나머지 job은 `SINGLE_PROCESS_EXECUTOR`. `airport_collection_job`·`highway_collection_job`을
  `realtime_collection_job`(schedule `staggered_cron(5, 1)`, priority 10, 멱등·infra 재시도 1회)으로 합쳤다. run group은 공용 instance에
  상한 1이 이미 있는 `parking`을 쓰고, 같은 표를 건드리는 주차 통계 보관·고속도로 분할 정리도 같은 group이다(`highway` group은 비었다).
  회수 sensor의 schedule 정지 판정은 두 trigger 모두 `realtime_collection_job_schedule`을 본다.
- 관리 화면: job 라벨 `실시간 수집 (공항 주차·고속도로)`, 공항 실행 링크가 새 job을 가리킨다. providers 목록의 `job_name`도 새 이름이다.
  옛 job 라벨은 실행 이력 표시용으로 남기고(`(옛 작업)`), 옛 job 실행의 재시도는 예약하지 않고 이어받은 작업을 안내한다.

## 4. 기대 효과(5분 수집, 하루)

| | 이전(정상 cadence라면) | 이전(실측, tick 38% 버림) | 이후 |
| --- | --- | --- | --- |
| run | 576 | 356 | 최대 288 |
| Python 프로세스 | 1,440 | 876 | 최대 288 |
| 시간당 프로세스 | 60 | 36.5 | 최대 12 |

"이후"는 모든 tick이 도는 경우의 **상한**이다(위 B의 비용 — 지금 부하에서는 일부 tick이 여전히 합쳐질 수 있다). forest 전체 24시간
프로세스는 962 → 최대 약 336(5분 288 + 나머지 run 40 + 재시도 대기 job의 step 자식 약 8)으로 **약 65% 감소**한다. 프로세스 하나가
140~230MB라 동시 상주 메모리도 run당 절반 이하가 된다. 배포 뒤 실측으로 확인한다.

## 5. 배포 순서·남은 일·다른 저장소

- **배포 순서**(짝 PR digitie/kor-travel-docker-manager#682):
  1. forest 이 PR 배포(code server·backend·관리 웹). 옛 schedule 둘은 사라지고 `realtime_collection_job_schedule`이 코드 기본값
     RUNNING으로 시작한다. **옛 schedule의 STOPPED 상태는 이어지지 않는다** — 점검으로 멈춰 둔 상태였다면 배포 직후 새 schedule을 다시 멈춘다.
  2. 바뀌는 순간 옛 job의 run이 진행 중이면 새 job의 첫 run은 같은 원천에서 `collector_busy`(DB lease)로 한 번 건너뛸 수 있다(정상, 다음
     tick에 회복). 옛 job 실행 이력은 새 job 아래로 이어지지 않는다(내부 시험 단계라 이관하지 않음).
  3. Manager #682 반영: plane-watchdog `analytics_refresh_lag`가 새 job을 본다. 1과 3 사이에는 그 규칙이 "해당 없음"이다(경보 누락,
     오경보 아님). 같은 PR이 더 쓰지 않는 `kortravelforest/run_group=highway` 상한을 지운다(순서 무관).
- 배포 뒤 확인: `realtime_collection_job` 하루 run 수(상한 288)·합쳐진 tick 비율, run 생성 → 끝 p50·p90, `collect_*` step 시간,
  odroid 부하 평균.
- run group 이름을 `realtime`으로 바꾸려면 Manager에 상한 1을 먼저 넣고 `REALTIME_RUN_GROUP`을 바꾼다.
- weather·geo: 같은 측정과 `in_process` executor 전환을 권한다. 공용 instance는 `DefaultRunLauncher`라 executor가 테넌트마다의 손잡이다.
