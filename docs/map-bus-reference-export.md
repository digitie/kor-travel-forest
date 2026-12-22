# Map T3 버스 터미널 참조 export

`GET /v1/service/exports/bus-terminals`에 기존 service 인증·peer 검사를 그대로 사용한다.
현재 core 참조의 소유 범위는 TAGO express/intercity 각각이다. 두 source 모두 새 완결
성공이 있어야 초도 snapshot을 만든다. 전역 CollectionRun 성공을 다른 source의 신선도로
대체하지 않는다. `forest_map_current_enabled` 기본OFF 유지, migration0032이며 backfill 없음.

source별 총건수·page순서·page크기·각page 실제행수·고유코드를 provider public typed page
API에서 확인한다. SDK의 `OpenApiPage.total_count`가 없으면fail-closed한다.
`page_no/num_of_rows`는SDK가원문누락시요청값으로기본화하므로, 이증거는원문pageecho자체의
receipt를증명하지않는다. HTTP/원문파싱·다음page호출루프는SDK가소유하고, Forest는
소비한typed page수량/고유identity를검증한다. 잘못된/빈 응답은 최대1회 재확인하고 실패하면 이전 성공집합을 유지한다.
이전 성공25% 미만은 두 번의 완결 metadata와 동일 identity 집합이 확인된 nonempty만 승인한다.
이름/코드 누락·중복은 성공으로 내보내지 않는다. 이 엄격 identity 검사(버스 `_terminal_identity`,
철도 `_rail_keys`, 항구 `_port_keys`)는 Map membership용이라 `FOREST_MAP_CURRENT_ENABLED=true`일 때만
건다. 플래그 OFF(현재 운영)는 #115~#117 이전처럼 id 없는 항목만 저장에서 건너뛰고 이름 없는 행·중복
id(마지막 값이 이긴다)를 저장한다. 그래서 provider의 한 행이 하루치 기준정보 갱신을 막지 않는다. 철도의
XLSX 보관 receipt 검증과 세 종류의 급감 guard는 플래그와 무관하게 유지한다. 고속/시외 전체 fetch와 보조기준정보 fetch를
마친 뒤 reference rows+source head/memberIDs+native success를 하나의 transaction에 확정한다.
외부 fetch 동안 저장 session의 DB 연결을 반환한다. PostgreSQL의 기존 전용 session advisory lease 연결1개는 소유권을 위해 유지한다. 후기 저장 실패는 rollback하고 scalar native run ID로
실패를 기록한다. 만료 ORM run.id 재접근을 하지 않는다.

작은 `reference_export_states`는 source별 generation/run순서/실제확인시각/최대10,000개
memberPK/완결 receipt/최근실패를 보존한다. generic kind/scope 키이며 원천 row 정본은 유지한다.
원천 실패는 마지막 성공 generation/memberIDs/확인시각을 전진시키지 않고 last_error만 남긴다.
기존 좌표보존·이름/도시 변경 시 무효화·관리자 수동좌표 우선 정책을 유지한다.

첫 HTTP snapshot은 성공 memberIDs만400개씩 읽고 exact좌표 T1 admin을 일괄 조회한다.
raw 전체를 Python에 싣지 않고 manual revision만 SQL projection으로 읽는다. 수동좌표/주소
변경도 다음 첫 snapshot에 즉시 반영하도록 DTO content digest를 계산한다. 재사용 판단을
source last_seen만으로 하지 않는다. 동일 RR에서 두 번째 bounded pass로 item을 저장하므로
전체 DTO 목록을 메모리에 유지하지 않는다. 최대20,000개/16MiB,15분TTL이다.
partition 경계에서15초 경과를 검사하며, 마지막 INSERT/commit을 포함한 요청전체의
15초 hard deadline을 보장하는 것은 아니다. 개별 statement_timeout은10초다.

응답은 공통 meta와 snapshot_id/expires/total_count/items/next_cursor/has_more다.
identity는 source+service_type+terminal_id로 고속/시외 같은코드가 충돌하지 않는다.
null 좌표를0,0으로 바꾸지 않는다. 실제좌표와 reverse coordinate_key가 같은 경우에만 admin을
붙인다. source실패 또는9일 초과는 이전집합+stale이며 이전 HTTP 페이지의 DTO는 유지한다.
limit1~5000·HMAC cursor·410/422·gzip/ETag·DB 반환 후 압축은 traffic과 같은 계약이다.
source/DTO revision+TTL epoch의DB unique admission과새RR최대1회재시도역시공유한다.

PR115의 두 리뷰·정확 CI·PG/Compose·실제 TCP와 후속 ferry/rail/parking 구현은
[수용 정산](reports/2026-10-23-map-t2-t3-acceptance.md)에 기록했다. 운영 미배포/defaultOFF이며
실제 source bootstrap·Map consumer UI·ARM 비용 수용은 남았다.


## 선행 적대리뷰 반영

오래된 실패는 Python에서 읽었던 run 순서로 ORM 전체PK UPDATE를 하지 않는다.
DB 조건부 UPDATE의 `attempt_order <= failed_run_id`로 최신 성공 뒤의 실패 덮어쓰기를 막는다.
첫 freeze는 memberPK와 각 source row.last_seen_at==head.confirmed_at을 함께 검증한다.
flagOFF legacy 수집이 source 참조를 갱신한 뒤 옛 head를 재사용하려 하면503이다.
관리자 좌표/파생주소 수정은 source last_seen_at을 바꾸지 않으므로 새DTO에 계속 반영된다.
