# 데이터 모델

정본은 `backend/app/models.py`와 `backend/alembic/versions/`의 파일이다. PostgreSQL 18을 쓴다.

## 표

| 표 | 내용 | 쓰는 쪽 |
|---|---|---|
| `source_features` | 숲·산 항목. 유일 키는 `(source, source_entity_id)` | 수집 |
| `address_positions` | 좌표가 없는 장소를 주소로 찾은 결과와 지도에 올리지 않은 이유. 찾을 때의 주소를 함께 둔다 | 수집 |
| `source_feature_supplements` | 보강 자료와 붙인 장소의 짝, 붙인 근거. 항목을 지우면 함께 지워진다 | 수집 |
| `place_ids` | 밖에 알리는 장소 번호. 항목 하나에 여럿일 수 있고 대표는 하나다 | 수집, 장소 조회 |
| `place_lists`, `place_list_items` | 추천 명단과 거기 든 장소 | 명단·사진 넣는 명령, 장소 조회, 관리 화면 |
| `place_photos` | 장소의 관광사진 주소와 출처 | 같음 |
| `place_map_twins` | 같은 곳인 kor-travel-map 장소의 번호 | 같음 |
| `source_fetch_pages` | 끝나지 않은 수집이 받아 둔 응답 페이지. 모두 받으면 지운다 | 수집 |
| `forest_collection_states` | 데이터셋마다 마지막 시작, 성공, 오류 | 수집 |
| `collection_runs` | 수집 실행 한 번 | 수집, 회수 센서 |
| `raw_api_responses` | 성공한 수집의 요약 | 수집 |
| `runtime_settings` | 관리 화면에서 바꾼 제공자 키(암호문) | 관리 API |
| `runtime_setting_audits` | 제공자 키를 저장하거나 지운 기록. 값은 남기지 않고 키의 이름만 남긴다 | 관리 API |
| `public_api_keys` | 외부 읽기 키의 지문·힌트·권한·한도·허용 사이트·발급과 폐기 시각 | 관리 API |
| `public_api_keys_counters`, `public_api_keys_usage` | 키별 분·일 합계와 한국 날짜·경로별 허용 및 제한 횟수 | 공용 키 런타임 |
| `admin_auth_events` | 관리 화면 로그인·로그아웃 기록 | 관리 API |

`source_features`의 열과 식별자 규칙은 [숲·산 원천 수집](forest-sources.md)에 있다.

- 좌표는 WGS84다. `latitude`와 `longitude`는 둘 다 있거나 둘 다 없다(CHECK).
- 경로와 경계는 `geometry_wkb`에 2차원 WKB로 둔다. PostGIS 확장은 쓰지 않는다.
- 사라진 항목은 `retired_at`을 적고 남긴다. 부분 인덱스 `ix_source_features_active`가 남은 항목만 찾는다.
- 한 번 알린 번호는 지우지 않는다. 끝난 지 7일이 지나 항목째 지우는 산사태 예보만 예외다. 이름이 바뀐 장소는 사람이 확인하고 옛 번호를 새 항목으로 옮긴다
  ([이름이 바뀐 장소](../runbooks/deployment.md#이름이-바뀐-장소)). 그 밖에는 번호가 가리키는 항목을 바꾸지 않는다. 항목마다 대표가 하나인 것은 부분 유일 인덱스가 지킨다([ADR-023](../adr/023-forest-owns-place-identity.md)).
- `runtime_settings.ciphertext`는 암호문만 받는다(CHECK).

## 운영 콘솔 스키마 `ops_console`

공용 라이브러리 `kor-travel-common`이 정한 표와 함수다. 요청·호출·로그 기록, 관리 동작, 이벤트 원장이 들어간다. 직접 쓰지 않고 함수
`ops_console.emit_event`와 공용 코드로만 쓴다. 보존 기간은 [관리 화면](forest-admin.md#운영-콘솔)에 있다.

## 스키마 버전

- `0001_initial`은 2026-12-23에 배포했다. 이 파일은 고치지 않는다. `0002_place_ids`가 장소 번호와 위치 인덱스를, `0003_place_extras`가
  추천 명단, 관광사진, 같은 곳의 Map 번호, 일부만 읽은 수집의 시각(`forest_collection_states.last_partial_at`)을 더한다. `0004_place_list_ids`는
  Map과 같은 명단·항목 번호와 수집 화면의 표 세 개(`dagster_schedule_settings`, `collection_run_load`, `collection_run_load_watch`)를 더한다. `0006_source_feature_supplements`는
  보강 자료의 짝을, `0007_address_positions`는 주소로 찾은 위치를 더한다. 스키마를 바꾸면 새 파일을 만든다.
  배포한 파일은 `backend/alembic/deployed.sha256`에 적고 CI가 수정을 막는다([배포 런북](../runbooks/deployment.md#스키마)).
- 적용은 한 transaction이다. 실패하면 아무것도 남지 않는다.
- 모델과 버전 파일이 같은지는 CI의 `alembic check`가 확인한다.
- `backend/app/db/session.py`의 `ALEMBIC_HEAD`와 DB의 버전이 다르면 백엔드가 뜨지 않는다.
- `alembic downgrade base`는 모든 자료를 지운다. 운영에서 쓰지 않는다.
- 복원은 같은 버전의 백업만 받는다([백업과 복원](backup-restore.md)).
