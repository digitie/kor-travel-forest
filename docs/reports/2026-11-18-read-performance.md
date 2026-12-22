# Forest 읽기 성능 개선 — 2026-11-18

Map [PR1505](https://github.com/digitie/kor-travel-map/pull/1505)의 §8 `T-READ-TRN-01`~`04`를
Forest main `6f9a947e496b49522bb12a3c4166e0e37af5e922` 위에서 구현·측정했다.
현재 범위는 draft PR이다. 운영 변경·이미지 빌드·배포·DB 스키마 변경은 없다.
Weather 선행 배포 뒤 부모 작업이 Forest 병합·배포 순서를 결정한다.

## 변경

### T-READ-TRN-01 — 요청 비용 관측

- ASGI 미들웨어가 route template·status·`duration_ms`·`sql_count`·`sql_ms`·`cpu_ms`를
  1초 이상 요청의 한 줄 로그로 남긴다. 기본 로그 수준에서도 기록되도록 warning을 쓴다.
- query string·실제 ID·좌표·SQL 본문·bind·인증값은 기록하지 않는다. 미매칭 경로는 `unmatched`다.
- `Server-Timing`은 응답 header를 보내기까지의 app/SQL/CPU 시간과 SQL 수다.
  느린 요청 로그는 streaming 본문 전송 종료까지 포함한다.
- CPU는 `process_time()`의 요청 시작/끝 차이다. 병행 요청·background 작업의 CPU도 섞일 수 있으므로
  단독 A/B 표본에서 비교했다. 요청에 배타적으로 귀속한 CPU 지표로 해석하지 않는다.
- ContextVar로 동시 요청의 SQL 계수를 분리한다. `/metrics` 경로나 gateway allowlist는 추가하지 않는다.

### T-READ-TRN-02 — 다중 종류 장소 조회

PostgreSQL 다중 종류 요청은 7종류의 정확한 COUNT와 제한된 행 투영을 한 UNION ALL 문장으로 받는다.
공항은 검증된 krairport 좌표 번들과 기존 Python 필터를 유지한다. 유가 가격·신선도와 출처 목록도
현재 DB에서 읽는다. 출처 DISTINCT는 선택한 종류의 UNION으로 한 번만 조회한다.

전체 `raw_item_json`을 전송하지 않는다. 철도 시설 5개 원문 키와 항구·터미널의
`_manual_location.revision`만 SQL에서 뽑는다. 현재 pin된 provider parser로 시설을 해석하며,
최종 DTO는 부모 응답에서 한 번 검증한다. 이름·정렬·균등 배분·검색·좌표 범위·출처 필터·정확한
`kind_totals`·`total`·`truncated` 계약을 유지한다. 단일 유가 JSON 경로·저배율 집계는 유지한다.
SQLite 개발 경로는 기존 행 조회를 사용한다.

| 같은 합성 표본, 4회 교대 중앙값 | 기준 main.py | 후보 |
| --- | ---: | ---: |
| SQL 문장 수 | 26 | 6 |
| 요청부터 본문 수신 완료 | 966.5ms | 253.6ms |
| 프로세스 CPU | 697.4ms | 165.9ms |

반환 4,379개 장소와 모든 응답 필드가 동일했다(`generated_at` 제외).
CPU는 76.2%, 응답 시간은 73.8% 감소했다. WSL Python 3.13.14·잠금 의존성,
로컬 PostgreSQL18 Docker(CPU 2개·메모리 1GiB)에서 측정했다. 종류별 800개 합성 기준정보와
유가 5종·큰 미사용 원문이 있는 표본이다. 원시 8표본은
[측정 JSON](../audits/2026-11-18-read-performance.json)에 있다.
기준은 `git show origin/main:backend/app/main.py`를 동일 런타임에서 로드했다.
운영 ARM 지연·실제 이용자 분포·다른 호스트 부하까지 증명하는 수치가 아니다.

재현: 격리 loopback `*_bench` DB를 Alembic head로 준비한 뒤 비공개 환경으로
`TEST_DATABASE_URL`과 `KOR_TRAVEL_FOREST_TEST_DATABASE=1`을 주고 실행한다.

```bash
backend/.venv/bin/python scripts/benchmark-read-performance.py \
  --baseline-ref 6f9a947e496b49522bb12a3c4166e0e37af5e922 \
  --output /tmp/forest-read-performance.json
```

### T-READ-TRN-03 — 싼 조건부 참조 export

불변 본문 digest와 snapshot ID·만료·페이지 offset/limit·최신 상태로 ETag를 계산한다.
artifact/handle 일치·cursor 범위·만료·현재 상태를 확인한 뒤 **페이지 payload SELECT와 DTO 구성 전**
304를 반환한다. 상태 변경·다른 페이지·TTL epoch·새 집합은 무효화한다. 기존 소비자는 첫 요청에서
새 ETag를 받고 이후 동일 규칙으로 조건부 요청할 수 있다. OpenAPI DTO는 바뀌지 않는다.

입력 fingerprint는 engine별 최대64개를 재사용한다. 최초 MVCC snapshot 키는 공용 PG의 무관한
commit에도 무효화됐다. 부모 운영22:28UTC의6개조회가6개서로다른키였으므로 그 구현을 폐기했다.
**현재 키는 head·release·kind와 실제 입력별 `(component, epoch, revision)`만 포함한다.**

Alembic `0043_reference_input_revisions`는9개 component행과7개실제입력표의36개statement trigger를
추가한다.4종source,철도codes/registry,provider·target-prefix별주소3종을분리한다.
INSERT/UPDATE/DELETE/TRUNCATE와원본변경이같은transaction에서commit/rollback된다.
UPDATE는transition table의동일export투영값을비교해무변경UPDATE·미사용raw·주소checked_at/failures
변경을제외한다.주소JSON은JSONB로비교하고좌표는float8send로-0/+0까지구분한다.
TRUNCATE는보수적으로해당component를무효화한다.혼합UPSERT는INSERT/UPDATE별로증가할수있지만
다음reader는완료된최종revision만읽는다.같은component의다른행변경은보수적으로재계산할수있다.

자기transaction의XID가발급됐거나ORM미반영변경이있으면메모를사용/저장하지않는다.
RR/serializable에서만재사용하며,입력revision행이누락되면503으로닫는다.
MVCC·TTL fallback으로조건을완화하지않는다.epoch는migration재설치뒤counter숫자가재사용돼도
이전메모키와충돌하지않게한다.새컬럼/provider변경이동결된trigger투영과어긋나면계약시험이실패한다.
미만료handle은기존FK가보호하므로재사용시불필요한key-share잠금과XID발급을생략한다.

현재pin Common c289b462의패키지에는범용PG입력revision유틸이없어Forest스키마소유migration으로
구현했다. PostgreSQL의[statement trigger·transition table 규칙](https://www.postgresql.org/docs/18/sql-createtrigger.html)을
따라event별AFTER trigger를분리하며full table scan대신현재statement의변경행만비교한다.

800개합성참조에서매표본직전다른DB transaction을실제로commit한5회304는중앙값**42.5ms**,
SQL7개·fingerprint계산0회·페이지읽기0회였다.
[현재원시표본](../audits/2026-11-18-reference-304-precise-revision.json).
export microbenchmark는관계없는주차재구성background task를명시적으로제외했다.
이결과도운영ARM의300ms수용을뜻하지않는다.초기MVCC정적표본은이력으로만
[보존](../audits/2026-11-18-reference-304-local.json)한다.

실제PG시험은다른DB commit3회뒤fingerprint0,head변경/동일head의source변경뒤각1회·다음0,
bulk statement한번증가·rollback복구·주소/매핑/코드/수동위치/signed-zero·자기TX미메모·
삭제/TRUNCATE의오래된본문차단·revision누락503을확인했다.새DDL과실제트리거는로컬전용DB에서만
적용했다.운영migration·이미지배포는부모가Weather다음순서로수행한다.

### T-READ-TRN-04 — 주차 캐시 재구성 채택 판정 대기

실제 `ParkingHistoryReadCache.refresh_once()`를 로컬 합성 520,000행에서 실행하면서
`/health`와 `/v1/airports`를 같은 API event loop로 조회했다.

| p95 | 재구성 없음 | 재구성 중 | 배율 |
| --- | ---: | ---: | ---: |
| `/health` | 28.1ms | 291.3ms | 10.37배 |
| `/v1/airports` | 31.1ms | 283.9ms | 9.13배 |

[원시 관측](../audits/2026-11-18-parking-rebuild-local.json).
이 표본은 운영 간섭이 존재한다고 확정하지 않는다. **운영 구간의 p95 2배 조건을 확인하기 전에는
캐시 소유 프로세스·신선도 30초·512MB 한도·Dagster 구조를 변경하지 않았다.**
부모가 정상 재구성 시각의 bounded read-only 관측을 조정한다.

```bash
python3 scripts/observe-read-baseline.py \
  --base-url http://127.0.0.1:<Forest_API_포트> \
  --seconds 60 --output /비공개경로/forest-read-baseline.json
```

loopback의 `/health`·`/v1/airports` GET만 0.5초 간격으로 호출한다. 관측창 최대 60초,
마지막 진행 요청의 socket timeout은 5초다. 선택적 `--large-map-samples`는 기본 0이며
명시할 때만 최대 3회 추가한다. 자동 수집/재구성을 강제로 실행하거나 설정·DB를 바꾸지 않는다.
재구성 시작/끝의 별도 운영 로그와 대조해야 한다. 시크릿·본문·query string을 결과에 남기지 않는다.

## 검증과 남은 수용

- 초기 SQLite 회귀: 45 PASS / PG 전용 20 SKIP.
- PostgreSQL 넓은 회귀: 135 PASS / fingerprint 메모 재사용 시험 1 FAIL.
  기존 key-share 잠금이 read-only 요청에 XID를 계속 발급하는 원인을 수정했다.
- 수정 뒤 WSL PostgreSQL 집중 38 PASS, Docker 격리 동일 집중 38 PASS.
  Docker는 기존 `python:3.13` 이미지와 이 작업의 잠금 의존성 venv를 read-only 재사용했다.
  새 제품 이미지 빌드나 GDAL 재컴파일을 뜻하지 않는다.
- 후속 자기 transaction 쓰기·일반 유가 이력 ETag 회귀 44 PASS, OpenAPI 정본 일치.
  입력 지문 메모는 RR/serializable에서만 사용하고 READ COMMITTED에서는 비활성이다.
  이 guard 뒤 메모·자기 쓰기 delta는 WSL/Docker 각각 2 PASS.
- 전체 CI·운영 300ms·운영 p95 재구성 판정·배포 후 관측은 부모 순차 작업의 미완 항목이다.
- Map/N150·운영 DB·관리자 계정·기존 GDAL/BuildKit 캐시는 변경하지 않았다.

## 후속 — 실제 재구성 구간 계측

부모가 운영4681dfb에서 전달한 baseline은2026-11-17 22:05:11~22:06:11 UTC다.
`/health`86건 p95 138.4ms, `/v1/airports`86건 p95 217.1ms, 모두200이었다.
이때 재구성 시작 marker가 없어 재구성 중/밖 판정에는 사용하지 않는다.

PR208 후속은 실제 rebuild가 필요한 경우에만 JSON 한 줄씩 `phase=start`와 `phase=finish`를 남긴다.
공통 `event=parking_history_rebuild`, `rebuild_id`로 짝을 맞추며 `at`은 UTC aware ISO 시각,
`duration_ms`는 monotonic 경과, `row_count`는 load 완료 뒤 확정한다(이전은null).
종료 `outcome`은 `published`·`source_changed`·`failed`·`cancelled`다.
무변경5초 폴링은 기록하지 않으며 본문·SQL·bind·지문·비밀값·예외 원문을 넣지 않는다.
기본 로그 수준에서도 보이도록 warning을 사용한다. 프로세스 강제 종료라면 start만 남을 수 있으므로
짝 없는 구간은 종료 시각을 추정해 정상 완료로 취급하지 않는다.

관측 JSON의 `samples[].at`~`at+seconds`와 rebuild의 start~finish를 UTC로 대조한다.
완전히 포함되는200표본과 전혀 겹치지 않는200표본의 p95를 구분하고,
경계 표본·실패·timeout은 따로 집계한다. 스크립트의 전체 summary만으로 2배 조건을 판정하지 않는다.
01~03 첫Forest배포 뒤 정상 재구성 구간을 관측해TRN04의 채택 여부를 결정한다.

집중 검증은 기존 주차 캐시 회귀와 시작/끝 짝·성공/변경폐기/실패/취소·무변경 무로그·비밀 비포함을
WSL/Docker에서 각각18 PASS / PostgreSQL전용1 SKIP로 확인했다. 전체 시험은 반복하지 않았다.

## 후속 — CI 계측 test double 경계

부모가전달한9dfea9b의공식CI44187315131은backend1988PASS/2SKIP/4FAIL이었다.
4개모두`test_postgres_engines_set_server_statement_timeout`의`sync_engine=None`테스트더블에
SQLAlchemy이벤트를등록한오류다.실제동기엔진이없는경계에서만계측등록을건너뛰고,
실엔진의before/after listener는보존했다.그4개와실제SQL수/안전로그2개를집중6PASS로확인했다.
새source의최종CI로이전전체결과를소급하지않는다.

## 최종 입력 revision 집중 검증

0043 적용 뒤 WSL PostgreSQL과 Docker PostgreSQL에서 각각 **83 PASS**다.
실제 입력 변경·주소/코드/registry·버스/항구/주차 export·migration 왕복·lifespan guard를 포함한다.
CI에서 실패한 fake-engine 4개와 실제 SQL 계수/안전 로그 2개도 WSL/Docker 각각 **6 PASS**로 확인했다.
Ruff·문법·diff 검사와 OpenAPI 정본 일치를 확인했다. 전체 backend는 반복하지 않고 새 HEAD의 공식 CI로 확인한다.
0043은 revision 표와 trigger만 추가하며 기존 원본·snapshot·artifact 본문을 갱신하지 않는다.
운영에서 사용할 이미지의 Alembic head도 0043으로 올렸으므로 부모 배포 때 정식 migration을 함께 실행해야 한다.
