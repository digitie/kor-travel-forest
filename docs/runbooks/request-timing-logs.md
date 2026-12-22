# 요청 시간 로그 읽기

느린 요청을 gateway, 백엔드, DB로 나눠 볼 때 쓴다. 세 기록 모두 query string, 본문, 토큰을 남기지 않는다.

| 기록 | 위치 | 남는 요청 |
|---|---|---|
| gateway 접속 로그 | `docker logs kor-travel-forest-forest-api-gateway-1` | `/health`를 뺀 전부 |
| 백엔드 요청 로그 | `docker logs kor-travel-forest-backend-1`에서 `slow_request`, `export_request` | 내보내기 전부, 그 밖은 기준보다 느린 요청 |
| 응답 헤더 `Server-Timing` | 백엔드 응답 | 전부. gateway는 `/health`와 `/v1/forest/providers`에서 뺀다 |

## gateway 로그

| 필드 | 뜻(초) |
|---|---|
| `rt` | 요청을 받고 마지막 바이트를 보낼 때까지. 받는 쪽이 느리면 길어진다 |
| `uct` | 백엔드 연결. `-`면 백엔드를 부르지 않고 gateway가 답했다 |
| `uht` | 백엔드의 첫 응답까지. 백엔드 처리 시간에 가장 가깝다 |
| `urt` | 백엔드 응답을 다 받을 때까지 |
| `ust` | 백엔드의 상태 코드 |

- `uht`가 크면 백엔드가 느리다. `rt`만 크면 받는 쪽이 느리다.
- 내보내기가 503이고 `uct=-`면 gateway의 동시 요청 상한(6)에 걸린 것이다.

## 백엔드 로그

| 설정 | 기본 | 뜻 |
|---|---:|---|
| `SLOW_REQUEST_THRESHOLD_MS` | 1000 | 이보다 느린 요청을 `slow_request`로 남긴다 |
| `SLOW_EXPORT_THRESHOLD_MS` | 5000 | 내보내기의 기준. 그보다 빠르면 `export_request`로 남는다 |

| 필드 | 뜻 |
|---|---|
| `route` | 경로의 틀. 실제 id는 없다 |
| `duration_ms` | 전체 시간. 응답 전송을 포함한다 |
| `pool_ms`, `pool_checkedout` | DB 연결을 기다린 시간, 그때 쓰던 연결 수(최대 5) |
| `sql_ms`, `sql_count` | DB 왕복 시간과 횟수 |
| `loop_cpu_ms` | 이벤트 루프가 쓴 CPU |
| `cpu_ms` | 프로세스 전체의 CPU. 함께 돈 다른 요청이 섞인다 |
| `error` | 예외 종류. 문장은 남기지 않는다 |

## 원인 나누기

1. `pool_ms`가 크다: 연결이 모자란다. 오래 연결을 쥔 다른 요청을 찾는다.
2. `sql_ms`가 크다: 쿼리가 느리다. 운영과 같은 PostgreSQL에서 `EXPLAIN`을 본다.
3. 남은 시간이 크고 `loop_cpu_ms`도 크다: 파이썬 계산이 이벤트 루프를 막는다. 별도 thread로 옮긴다.
4. 남은 시간이 크고 `loop_cpu_ms`는 작다: 별도 thread의 본문 만들기이거나 그 자리를 기다린 시간이다.

값을 바꾸려면 `.env.prod`를 고치고 백엔드를 다시 배포한다. `SLOW_REQUEST_THRESHOLD_MS=0`은 모든 요청을 남기므로 짧은 확인에만 쓴다.
