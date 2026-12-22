# 고속도로 돌발 응답 잘림 조사와 배포 후 확인

[조사 #385](https://github.com/digitie/kor-travel-transport/pull/385)에서 제안한 급감 보류와 페이지 정보 기록은
[사건 식별자 변경 #383](https://github.com/digitie/kor-travel-transport/pull/383)에 이어
[#387](https://github.com/digitie/kor-travel-transport/pull/387)로 main에 병합됐다.
판정 기준과 승인 절차는 [수집 명세](architecture/collection.md#고속도로-돌발-응답-급감-보류incident-response-truncation)를 따른다.
12월 13일 09:39:06~14:08 KST의 배포 후 첫 표본은 승인 35회, 응답당 104~142건이었다.
보류·실패·재조회가 없었으므로 이 구간만으로 급감 시 복구 효과를 판단할 수 없다.
아래 변경 전 14일과 비교할 때는 최소 3~7일의 후속 표본을 사용한다.

## 변경 전 관측과 원인 추정

2026-11-28~12-12 KST에 조사한 14일간 KREX `realTimeSms`의 성공 응답 2,202건 중 79건(3.6%)이
앞뒤 각 6회 응답의 중앙값 대비 60% 미만이었다. 이 비교는 사후 분석에만 썼다.
당시 수집기는 직전 성공 건수의 25% 미만일 때 재조회했다. 최대 385건에서 97건으로 줄어도
이 기준을 통과해 활성 export에서 약 120~260건이 한 주기 동안 사라질 수 있었다.

| 관측 항목 | 조사 결과 |
| --- | --- |
| 성공 응답 크기 | 최소 92건, 중앙값 245건, 최대 385건 |
| 급감 응답 크기별 횟수 | 97건 34회, 98건 3회, 99건 6회, 100건 33회, 197건 1회, 200건 2회 |
| 연속 길이 | 한 주기 69회, 두 주기 연속 5회 |
| 같은 기간 실패 | 102회 중 페이지 사이 총건수 변경 53회, 재조회까지 빈 집합 23회 |

표본 8건에서 대부분의 사건은 앞뒤 응답에도 있었다. 같은 순서에 있던 사건은 응답당 0~16건이고
`seriesNM`은 1부터 다시 매겨졌다. 제공기관이 일부 사건만 담은 목록을 완결 응답으로 보냈을 가능성이 있다.
당시에는 제공기관의 `count`를 저장하지 않아 원인을 확정할 수 없다.
[ADR-020](adr/020-highway-incident-identity.md)은 순번 변경으로 생기던 이력 문제를 다룬다.

## 배포 후 3~7일 확인

PostgreSQL에서 아래 조회를 읽기 전용으로 실행한다. 배포 후 자료만 보려면 조회 시작 시각을
실제 배포 시각 이후로 맞춘다. `status_code = 200`에는 보류도 포함되므로 승인 건수는 반드시
`parse_status = 'received'`와 함께 집계한다. 100건 안팎은 새벽이나 주말의 정상 규모일 수도 있다.

```sql
WITH receipts AS (
  SELECT (received_at AT TIME ZONE 'Asia/Seoul')::date AS day_kst,
         status_code, parse_status,
         (request_params_json #>> '{incident_guard,item_count}')::int AS n
  FROM raw_api_responses
  WHERE source = 'krex_traffic_incident'
    AND received_at >= now() - interval '7 days'
)
SELECT day_kst,
       count(*) FILTER (WHERE status_code = 200 AND parse_status = 'received') AS accepted,
       count(*) FILTER (WHERE status_code = 200 AND parse_status = 'received'
                        AND (n BETWEEN 97 AND 100 OR n BETWEEN 197 AND 200)) AS to_review,
       count(*) FILTER (WHERE parse_status = 'held') AS held,
       count(*) FILTER (WHERE parse_status = 'failed') AS failed
FROM receipts
GROUP BY day_kst
ORDER BY day_kst;
```

확인할 날짜의 전후 응답을 시간순으로 대조한다. 아래 예시는 최근 하루를 조회한다.
`n`은 마지막 조회의 행 수다. `envelopes`의 첫 원소는 최초 조회, 두 번째 원소는 재조회다.
각 조회의 `pages`에서 `provider_count`와 전체 페이지의 `parsed_rows` 합계를 비교한다.
과거 자료에 `incident_guard`가 없으면 건수와 페이지 정보는 NULL이다.

```sql
SELECT id, collection_run_id, received_at, status_code, parse_status,
       (request_params_json #>> '{incident_guard,item_count}')::int AS n,
       (request_params_json #>> '{incident_guard,confirmations}')::int AS confirmations,
       request_params_json #> '{incident_guard,envelopes}' AS envelopes
FROM raw_api_responses
WHERE source = 'krex_traffic_incident'
  AND received_at >= now() - interval '1 day'
ORDER BY received_at, id;
```

- `to_review`는 승인된 응답 중 조사 후보 수다. 앞뒤 승인 집합을 [사건 키](adr/020-highway-incident-identity.md)로 비교해
  한두 주기 만에 같은 사건이 대량으로 재등장하는지 확인한다. `confirmations = 3`이면 실제 감소로 승인한 경우다.
- 보류 시 수집 로그의 `kept last incident set`과 기존 활성 집합 유지를 확인한다. 실패 빈도와
  `/v1/service/exports/highway-incidents/active`의 503 빈도, Map의 해소 후 재등장 건수를 배포 전과 비교한다.
  보류 중에도 마지막 승인 후 30분이 지나면 기존 신선도 제한으로 503이 발생할 수 있다.
- 로컬 재현은 [급감 회귀 시험](../backend/tests/test_incident_truncation_guard.py)으로 확인한다.
  빈 응답과 소통 경로는 [수집 시험](../backend/tests/test_forest_collection.py)과
  [export 시험](../backend/tests/test_service_exports.py)에서 함께 확인한다.
