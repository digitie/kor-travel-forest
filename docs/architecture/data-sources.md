# 데이터 소스

## 1. 한국천문연구원 특일 정보

- 출처: [https://www.data.go.kr/data/15012690/openapi.do](https://www.data.go.kr/data/15012690/openapi.do)
- 호출 URL: [http://apis.data.go.kr/B090041/openapi/service/SpcdeInfoService/getRestDeInfo](http://apis.data.go.kr/B090041/openapi/service/SpcdeInfoService/getRestDeInfo)
- 용도:
  - 지난주/이번주/다음주 공휴일 조회(`/v1/holidays/summary`)
- 현재 호출 방식:
  - `solYear=YYYY`
  - `solMonth=MM`
  - `numOfRows=50`
- 파싱 필드:
  - `dateName`
  - `isHoliday`
  - `locdate`
- 운영 주의:
  - 백엔드는 월 단위로 조회하고 `HOLIDAY_CACHE_SECONDS` 동안 캐시한다.
  - 호출·파싱은 `python-kasi-api`의 `holiday_month()`(https)만 쓴다. 총건수를 확인할 수 없거나 형식이 어긋난
    행이 있는 달은 빈 달이 아니라 `upstream_error`다.
  - 같은 날짜에 공휴일명이 여러 개 있으면 날짜별 표시에서는 이름을 묶어서 보여준다.

## 수집 전략

- 공휴일 API는 주기 수집 대상이 아니라 조회 시 월 단위로 호출하고 기본 1일 캐시를 사용한다.
- 원본 응답은 필요 시 추적할 수 있도록 저장한다.
- 인증키가 없는 개발 모드에서는 샘플 클라이언트가 동작할 수 있으므로, 실데이터 여부는 `client_mode`로 반드시 확인한다.

## 접근 상태 확인 메모

최종 수동 확인 기준:

- `2026-05-09`

운영 메모:

- 승인 직후에는 data.go.kr 활용신청 반영이 지연될 수 있다.
- 따라서 "승인됨"과 "즉시 호출 가능"을 같은 뜻으로 보면 안 된다.
- 수집원을 바꾸거나 플래그를 켜기 전에는 실제 호출 결과를 다시 확인한다.

당시 기준 판단:

- `15012690`
  - 한국천문연구원 특일 정보
  - `2026-05-09` 기준 현재 서비스 키로 `2026년 5월` 조회 시 `resultCode=00`을 반환했다.
  - 응답에는 `20260501 노동절`, `20260505 어린이날`, `20260524 부처님오신날`, `20260525 대체공휴일(부처님오신날)`이 포함되어 있었다.

관련 문서:

- [current-state.md](../current-state.md)
- [collection.md](collection.md)
