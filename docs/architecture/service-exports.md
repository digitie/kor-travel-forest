# 내부 내보내기

Map이 숲·산 자료를 읽는 API다. 결정의 이유는 [ADR-013](../adr/013-internal-service-exports-for-map.md), 데이터셋별 내용과 식별자는
[숲·산 원천 수집](forest-sources.md)에 있다. 필드의 정본은 [openapi.json](../openapi.json)이고 코드의 정본은 `backend/app/service_exports.py`다.

`GET /v1/service/exports/source-features/{dataset}?limit=&cursor=`

## 인증

| 확인 | 설정 | 어긋나면 |
|---|---|---|
| 헤더 `X-Kor-Travel-Forest-Service-Token` | `FOREST_SERVICE_EXPORT_TOKEN`(32자 이상) | 404 |
| 백엔드에 접속한 주소 | `SERVICE_EXPORT_ALLOWED_CLIENTS_CSV`(기본 loopback) | 404 |
| gateway에 접속한 주소 | `FOREST_EXPORT_CONSUMER_CIDR`(비우면 모두 거절) | 403 |

토큰이 없거나 짧으면 이 경로는 없는 것처럼 404다. gateway는 GET만 넘긴다.

## 응답

- 데이터셋의 현재 집합을 `id` 순서로 준다. `limit`은 1~1000이고 기본은 500이다. 다음 페이지는 응답의 cursor를 그대로 넣어 부른다.
- `collection`에 마지막 성공 시각과 `last_attempt_failed`가 있다. 뒤의 값이 참이어도 집합은 마지막 성공 수집 그대로다.
- `dataset`에는 제공자, 종류, 분류, 출처가 있다. 항목에는 원천 식별자, 좌표, 속성, 원본 dict와 해시가 있다.
- 한 응답의 상태와 항목은 같은 snapshot에서 읽는다. 페이지마다 따로 판정하므로 중간에 503이 나오면 처음부터 다시 읽는다.
- `Accept-Encoding: gzip`이면 512바이트 이상인 본문을 압축한다.
- 범위를 벗어난 `limit`이나 cursor는 422다.

## 503 응답

200은 "마지막 성공 수집의 현재 집합"이라는 뜻이다. 이를 증명할 수 없으면 503과 `code`, `Retry-After`를 준다. 소비자는 503을 받으면 아무것도 지우지 않는다.

| `code` | 뜻 | `Retry-After`(초) |
|---|---|---|
| `EXPORT_NO_HISTORY` | 성공한 수집이 한 번도 없다 | 수집 상태로 계산, 60~3600 |
| `EXPORT_SOURCE_NOT_CURRENT` | 마지막 성공이 수집 주기의 3배를 넘었다(월간 자료 93일) | 수집 상태로 계산, 60~3600 |
| `EXPORT_BUSY` | DB 잠금이나 본문 만들기 자리를 기다리다 상한을 넘었다 | 10 |
| `EXPORT_PREPARE_TIMEOUT` | 조회나 요청 전체가 시간 상한을 넘었다 | 60 |
| `TRANSIENT_DB` | DB에 잠시 접속할 수 없다 | 15 |

`code`의 뜻이 계약이고 `Retry-After`는 참고값이다.

## 시간과 자원

| 항목 | 값 |
|---|---|
| 조회 문장 | 20초 |
| 잠금 대기 | 3초 |
| 요청 전체 | 25초 |
| 본문 만들기 | 동시에 2개, 자리를 기다리는 시간 5초 |

본문은 마지막 조회가 끝나 DB 연결을 돌려준 뒤 별도 thread에서 만든다. 큰 본문을 만드는 동안 다른 요청과 DB 연결을 막지 않는다.

## 배포 뒤 확인

`scripts/post-deploy-warm.sh`가 백엔드 컨테이너 안에서 데이터셋마다 `limit=1`로 한 번씩 부른다. 결과 읽는 법은
[배포 런북](../runbooks/deployment.md#배포-뒤-확인)에 있다.
