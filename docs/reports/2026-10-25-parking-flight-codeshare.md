# 공항 주차 분석용 항공편의 공동운항 조회 복구

## 2026-10-26 최종 코드 정산

정확 소스 `dd6b39a2ca238ad2c1bee868370ecc4648d7cd99`는 PR/push CI의 backend/frontend/관리자 SUCCESS와
James/Popper 최종 코드 PASS 뒤 [PR136](https://github.com/digitie/kor-travel-transport/pull/136)으로
main `1e50dbc93a86818285a9de22a983d9fb5aa7fb9d`에 머지됐다. 예상 통합 tree `60c7a5213ee25a5d21a578271fc146f66eb8173b`와 전체 diff0이다.

WSL 전체1168통과/22건 건너뜀·3645.54초·exit0, PG 전체1182통과/2실패/6건 건너뜀·3102.83초·exit1을 회수했다.
PG의 독립 container wait도1이다. 두 실패는 공유 pytest `.pyc`의 WSL 절대 `co_filename` 때문에 Docker `/repo`에서
오류 위치가 basename으로 표시된 기존 assertion이다. 같은 소스·SDK·106개 의존성·원래 assertion/rewrite에서
`PYTHONPYCACHEPREFIX`만 격리한 동일 두 사례는 2통과/0.45초·exit0이었다. 전체 PG 성공으로 바꾸지 않는다.
두 리뷰는 이 환경 원인을 독립 확인했으며, 검증 종료/소유 PG 정리·잔여0과 원본 로그를 보존했다.

정본은 `/var/tmp/codex-flight-consumer-final-v2.kUWMro/verification-final.json`과
`pg/{full.log,pycache-path-inspection.json,path-isolated-focused.log,path-isolated-focused.exit}`다.
실제6GET·473행과 최종 SDK/API 재생, 캐시와의 합성21개·25소스파일(`.py`24+`py.typed`1)/106버전 대조는
[통합 소스·검증·운영 인계](https://github.com/digitie/kor-travel-transport/blob/bc721730a8fed32053fe32f21ac202d7f5503222/docs/reports/2026-10-26-parking-admin-integration-acceptance.md)를 따른다.

## 문제와 책임 경계

공항 주차장의 하루 흐름·출도착 조회가 김포 정상 공동운항을 중복 오류로 거부했다.
원인은 Forest UI나 저장 캐시가 아니라 고정한 `python-krairport-api`의 GW 전체 조회에서
`fid` 하나만으로 중복을 판정하던 로직이었다. 제공기관의 같은 `fid`를 공유하는 서로 다른
편명을 SDK가 먼저 거부해 기존 `/v1/flights/status`가 `upstream_error`를 반환했다.

필드 의미와 페이지 검증은 [ADR-004](../adr/004-krairport-provider-library.md)에 따라
형제 SDK에서 수정했다. Forest에는 provider 우회·파서·새 DTO·API를 추가하지 않는다.
`backend/pyproject.toml`과 `backend/uv.lock`은 SDK만
`6c9aa9ae2ad77cbef3fb538d23f5da1f362e0482`에서
`d6a1285111883f6942ba2cedafd2efcdcbef037b`로 갱신한다.
[SDK PR12](https://github.com/digitie/python-krairport-api/pull/12)는 merge commit
`fd523eff3e14e666182fefca41aa478e42d55d2e`로 해당 SHA를 main에 포함했다.
소비자는 같은 SHA를 고정하며 다른 provider·전이 의존성 버전은 바꾸지 않는다.

## 공식 명세와 실제 응답

[공식 15158625 Swagger](https://www.data.go.kr/data/15158625/openapi.do)의 편명별 유일
코드 설명과 달리, 김포 2026-10-25 출발 첫 페이지 100행은 공동운항 21그룹 47행에서
`fid`를 공유했다. 완전 중복은 없었고 모두 명시적 공동운항·같은 대표 편명·날짜·방향·
노선·예정시각을 가졌다. `fgenTime`만 2초 차이인 정상 그룹도 있었다.

SDK는 방향별 `(fid, flight_id)`로 식별한다. 같은 `fid`의 다른 편명에는 명시적 공동운항,
같은 비어 있지 않은 대표 편명·출도착 공항 코드·예정시각과 주어진 원본 날짜/방향의 일치를
요구한다. 개별 편명·대표 편명·원본·KST는 보존하며, 중복 편명/예정시각 변경 재등장,
겹친 페이지·메타데이터 변경·잘림·중간 빈 페이지·예산 소진 검증은 유지한다.
`fid`가 없을 때의 기존 대체 식별자도 유지한다. 생성 시각은 일치 조건에서 제외한다.
Popper가 두 공동운항 행끼리만 같은 타 공항/역방향 노선이 새로 허용되는 P2를 찾았다.
WSL 실제 SDK/XML의 4반례를 RED로 확인한 뒤 shared validator에 요청 공항 코드를 전달해
출발 조회의 출발 공항/도착 조회의 도착 공항과도 대조한다. 기존 단일 행 정책은 넓히지 않는다.

## 재현과 수용

- SDK 공개 100행 XML 재생에서 기존 pin의 중복 오류를 먼저 재현했다.
  최종 SDK는 오프라인 304개·커버리지 92.55%, compileall·Ruff·mypy 24파일과 SKILL 검증을 통과했다.
- 소비자 새 회귀는 실제 공개 7행의 SDK XML 파싱→기존 `FlightStatusService`→기존 API를
  통과시킨다. 구 SDK로 정상 3사례, 최초 후보 `0a764845`로 요청 공항/방향 오류 3사례가
  각각 실패하는 RED를 확인했다. 최종 pin으로 새 API 회귀 9개와 기존 항공편 회귀까지 21개를 통과했다.
  모순된 공동운항/실제 중복/잘못된 요청 노선은 `upstream_error`이며 빈 성공으로 숨기지 않는다.
- 기본 테스트와 분리한 최초 SDK 후보 `0a764845`의 실제 수용은 김포 2026-10-25 한 공항/하루에 한정했다.
  재시도 0·redirect 0·1 RPS·두 방향 합산 상한 20페이지 중 GET 6회로 출발 235편·도착 238편,
  총 473편을 읽었다. 공유 `fid`는 97그룹 217행이며 개별 편명이 보존됐다.
- 최종 `d6a1285`로 실제 473행을 추가 외부 호출 없이 XML 6페이지로 재생해 모든 정규화 모델과
  원본이 같은지도 확인했다. 같은 최종 SDK를 소비하는 기존 API까지 재생했다.
  API는 기존 공동운항 마커 묶음 계약대로 353마커와 편명 구성원 473개를 제공했다.
  방향·예정 UTC 시각·개별 편명의 다중집합이 원본 473편과 일치했고 같은 API 재조회는
  추가 SDK 페이지 없이 캐시를 사용했다. 공개 원본의 API 재생은 실제 외부 GET 6회의 결과와 구분한다.
- `backend/tests/fixtures/kac_codeshare_public_20261025.json`은 실제 응답에서 선택한 공개 7행이다.
  부분 집합 재생용 총건수를 사용하므로 하루 전체 완결성 증거로 세지 않는다.

## 미완료와 운영 경계

위 수용은 해당 공항/날짜의 제공 범위이며 전국 완전성·동일 시점 스냅샷을 보장하지 않는다.
인증키·인증 URL·헤더는 argv·stdout·fixture·증빙에 기록하지 않았다.
운영 DB·원본 수집 job·Dagster 스케줄·이미지 빌드·배포는 변경하지 않았다.
공항 주차장 관리자 뷰와 분석 캐시 갱신은 PR135/PR134로 반영됐으며 운영 원본/run/cache/API와 성공 항공편 마커는 별도 수용이다.
최초 SDK 전제의 소비자 `234b670` 전체 WSL/PG 실행은 소유 검증 후 중단하고 원본·부분 로그·
종료코드·대체 사유를 보존했다. 중단 중 pytest 정리 예외를 제품 실패나 전체 통과로 세지 않는다.
최종 CI·리뷰와 전체/집중 검증의 차이는 이 보고서 첫 절과 통합 원장을 따른다.
