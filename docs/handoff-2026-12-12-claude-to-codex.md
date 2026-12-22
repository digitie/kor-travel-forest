# Claude → Codex 인계 가이드 (2026-12-12)

## 12월 13일 인수 결과와 운영 확인

아래 §0~5는 **12월 12일 당시 기록**이다. §3의 마이그레이션과 배포 절차를 다시 실행하지 않는다.
새 배포에는 각 서비스의 현재 등록 이미지, DB 버전, 최신 런북을 사용한다.

| 서비스 | 확인한 운영 기준 | 남은 확인 |
|---|---|---|
| Forest | `8d2e0964`, DB 0067. #383 돌발 ID와 #387 급감 보호가 적용됐다. | #385의 잘림 조사와 #387의 수용 조건을 대조한다. #384는 토요일에만 적용할 대체 시간표의 조건을 검사한다. |
| Forest 메모리 | #377에서 7개 역할의 스왑 한도를 각 1MiB로 고정한다. | 관리자 웹·게이트웨이 외에 공개 웹도 확인한다. Fuel 두 역할은 실행값이 맞아도 등록된 Compose가 이전 값이다. |
| Weather | `2f358c04`, DB 0061. #369·#370에서 UI 0.2.14, Tokens 0.1.15, Python dev12를 채택했다. | #358의 구버전 핀을 다시 적용하지 않는다. #359는 일부 격자의 실패와 전체 실패를 구분해 검증한다. |

### Weather 수집 공백 재조사

Odroid의 Dagster 메타데이터를 읽기 전용으로 확인했다. 아래 시각은 KST다.

- KMA 실행 생성 시각 사이의 가장 긴 간격은 12월 11일 18:20:39부터 12일 08:20:04까지 약 14시간이다.
- 18:21~18:38에 이름이 `weather_`로 시작하는 스케줄과 센서의 실패 기록 33건이 남았다.
  26건은 `DagsterUserCodeUnreachableError`, 7건은 `SensorExecutionError`이며 후자의 원인은 `DeadlineExceeded`다.
- 18:38부터 다음 날 08:18까지 `weather_` 또는 `kma_` 접두사의 tick이 없다.
  08:18:48에 Weather 센서 4개가 다시 평가됐다. 같은 장애 구간에도 Forest와 Geo 실행 기록은 이어졌다.
- 공용 데몬 전체 중단으로 단정할 근거가 없다. Weather 코드 서버 통신 실패가 먼저 관측됐다.
  당시 코드 서버 내부 지연 원인은 이 기록만으로 확정할 수 없다.
- 경보 후속 검증 시 실행 생성과 센서 평가를 구분한다. 실패한 센서 재시도로 수집 중단 경보가 해제되지 않아야 한다.
  계획된 배포 정지와 수집 복구 이후 경보 해제도 함께 시험한다.

---

Claude 세션의 사용량 한도가 가까워 남은 작업을 Codex가 이어받는다. 이 문서 하나로 이어갈 수 있게 썼다.
각 PR 본문에도 개별 인계 메모가 있다. 원칙: `main` 직접 push 금지, Draft PR → CI → 적대적 리뷰 2명 → 머지.
PinVi main은 squash만 허용, 필수 검사 "Aggregate CI gate"는 Draft가 아닐 때만 돈다.

## 0. 운영 원칙 (변경 없음)

- odroid(`digitie@192.168.1.13`) 앱 배포·마이그레이션 = Codex. 호스트 설정 튜닝은 Claude도 했다(아래 기록).
- n150(`digitie@192.168.1.14`) 배포 = 지금까지 Claude가 했다. 이제 Codex가 이어받는다.
  검증된 절차는 n150 `/var/lib/kor-travel-docker-manager/deploy-evidence/` 아래 오늘 날짜 폴더들(스크립트·결과 포함).
- n150 `~/install-mgr.sh`는 기본 wheelhouse가 오래됐다. 설치 때 항상
  `WH=/…/manager627-offline-db78d1a869c6-n150/wheelhouse`를 명시한다.
- n150 map 준비 확인은 `/health`·`/health-deep`이다(`/v1/readyz`는 없음).
- pg_stat_statements: odroid는 db `kor_travel_geo` schema `x_extension`, n150은 db `postgres`.

## 1. 마무리 단계였던 PR (리뷰 통과 또는 CI 대기 — 이어서 머지)

| 저장소 | PR | 내용 | 상태 | 남은 일 |
|---|---|---|---|---|
| forest | #379 `c8454d69` | Common ui 0.2.10 / tokens 0.1.11 / py dev8, guard ref `02d08af` | 적대적 리뷰 통과(P0/P1 없음), main 반영 후 CI 대기 | CI 녹색 → 머지. #380(ops-console)과 `backend/pyproject.toml`·`uv.lock`·`ci.yml:109` 충돌 → #379 먼저 |
| forest | #377 `49cbe2aa` | memswap = mem + 1m (compose 3개, gateway-probe, 전체 sweep 테스트) | 리뷰 통과, main 반영 후 CI 대기 | CI 녹색 → 머지. 머지 후 odroid 호스트 compose(`docker-compose.shared.yml`, `forest-admin`)를 main과 맞추고 admin 그룹 재생성(`MEMSWAP-HOST-SYNC`) — admin 2개는 지금 메모리 상한 없음 |
| weather | #359 `08740fac` | 단기예보 격자 1개 실패로 run 전체가 partial → 약 300격자 export 폐기 → 288지점 24h 초과. run은 success + `KMA_GRID_DEFERRED`, 단기 slot 경계를 KMA 발표 시각 기준으로 | 리뷰 안 함, python CI 대기 | CI 확인 → 적대적 리뷰 2명 → 머지 → code server 이미지만 배포(마이그레이션 없음). 격자 (59,125)는 KMA가 간헐 무응답 — 자체는 여전히 stale 가능 |
| weather | #358 `c61ab03f` | ui 0.2.10 / tokens 0.1.11 / py dev8, guard ref `02d08af` | 리뷰 안 함, CI 재실행 대기(vendor 파일 수 272→306 테스트 수정) | CI 확인 → 리뷰 → 머지 → `COMMON-UI-0210-DEV8`을 tasks-done으로 |
| map | #1653 `f1b2772d` | 예보 축소 방지 후속: `recent_fulls_below_ratio` 신호, 런북 `docs/runbooks/weather-forecast-guard.md`, coverage `ceil` | 9/10 녹색, PostGIS 통합 대기 | CI 확인 → 리뷰 → 머지 |
| common | #124 `ca2a59ac` | T-320a 닫기(ui 0.2.10 릴리스됨), 문서만 | CI 10/10 녹색 | 리뷰 → 머지 |
| pinvi | #878 `db5d0d43` | 프론트엔드 검사 기준 최신화(apps/api Python pin은 #873 몫) | CI 녹색 | 리뷰 → squash 머지 |
| docker-manager | #696 `d57a08a7` | Common 최신 반영, dagster-host 이미지 `d2f470c5a010ccd9` | CI 5/5 녹색 | 리뷰 → 머지. 배포 전 새 dagster-host 이미지 빌드·호스트 적재 필요 |
| pinvi | #879 `6dc55f9e` | live E2E `npm ci`를 lockfile 해시 일치 시 건너뜀(197s·PSI 69% → 12s·0.4%) | CI 녹색 | 리뷰 → squash 머지 |
| concierge | #305 `5172406` | 같은 내용(33s·PSI 56% → 3s·1%), T-222 | CI 대기 | CI → 리뷰 → 머지 |
| map | #1655 `0a62af7f` | commit build-arg를 `npm ci` 뒤로 → 설치 레이어 캐시(342s·PSI 52% → 3~16s) | CI 대기 | CI → 리뷰 → 머지. lockfile이 바뀌는 첫 설치는 여전히 무거움 — 후속: 설치 단계 cgroup 쓰기 상한 |
| map | #1656 `c12eef62` | SRCH-020(캠핑장)·SRCH-022(카페)·NEAR-030(주차장): 저장 분류는 맞음, 카테고리 단어 검색 순위 문제 수정 | CI 4/9 녹색 대기 | CI → 리뷰 → 머지 → 배포 후 PinVi의 expected-fail 표시 제거 |
| map | #1657 `bad9a59d` (문서) | SRCH-019 롯데호텔: 12-01 MOIS 적재의 공연장 인허가(상호 "(주)롯데호텔")가 1위 — 별칭 롯데호텔→호텔롯데 마이그레이션 필요(미구현). 8개 사례 n150 근거 포함 | Codex 인계 | PR 본문대로 구현 |
| pinvi | #881 `c7a684c7` | SRCH-043은 테스트 경합(수정), SRCH-049·057은 재현 안 됨(진단만 추가) | CI 녹색(7 통과, 2 skip). n150 실행은 아직 | 리뷰 → squash 머지 → n150 live에서 SRCH-043 확인 |
| forest | #384 `8343a8be` | SRCH-058: KRIC에 토요일 시간표 없는 노선(서울역 5개 전부) → 토요일엔 휴일 시간표 제공+표시 | CI 대기, 전체 테스트 미실행 | CI → 리뷰 → 머지. PinVi에 "토요일은 휴일 시간표" 안내 후속 |

## 2. Codex에 이미 넘긴 Draft PR (가이드는 PR 본문)

| 저장소 | PR | 내용 |
|---|---|---|
| forest | #383 `9754218c` | 돌발 identity 재설계(`acc:{date hour}|{route}|{dir}|{type}`), `highway_incidents` 테이블, 마이그레이션 0064(끝에 TRUNCATE — 수집 중지 필수). 테스트 약 14파일·ADR-020·문서 남음. 쓰기 −79% |
| forest | #385 `d0d78648` | 돌발 응답이 4% 확률로 97~100/197~200행만 옴(제공처 쪽 추정). 수정안·근거 SQL 포함. #383과 같은 코드 경로 — 순서 맞출 것 |
| geo | #668 | memswap 문서 정정 — main과 docs 충돌만 정리 후 머지 |
| geo | #675 `a2d71d09` | 프론트엔드 검사 기준 최신화 — CI 녹색, 리뷰·머지 |
| map | #1658 `85544e5e` | 관리 화면 느린 조회(시도 클러스터 1.7s, 이름순 목록 4.7s). 마이그레이션 478 — ops-console 475~477과 번호 재연결 필요 |

## 3. 배포 대기 (Codex)

### odroid (순서 중요)
1. **weather main 최신** (#347·#348·#351·#355·#356·#357, + #358·#359 머지되면 포함)
   - 남은 단기예보 실행(`bd76…`) 정리 → weather API·code server 수동 정지 → migrate 0056(있으면)~0058.
     0057은 `weather_export_attempts` 재작성으로 ACCESS EXCLUSIVE 약 1.5~3분 — 끊지 말 것. 0058은 열 추가.
   - 첫 4~5일 밤: 끝난 시도 약 151만 건을 나눠 정리(하룻밤 최대 40만, 약 1GB WAL). 그 시간대 map 내보내기 조회는 느린 경로.
2. **forest main 최신** (#372·#373·#377·#378·#379): 마이그레이션 없음.
3. **geo main 최신** (#663~#666 + 위 geo PR)
4. 위 이미지가 모두 바뀐 뒤 **Manager main 재설치**(≥ `1f8e2d74`; #683 WAL·#685 curl/H1 점검·#686 보관·#687 하트비트·#695 설치기 수정 포함).
   순서가 바뀌면 H1 점검이 재생성을 막는다(실패 안전). 이전 Manager의 설치기는 `\1`이 0x01로 깨져 있었다(#695로 수정).
5. **WAL(#683)**: 호스트 `/opt/kor-travel-odroid/compose.yml` 공용 PG `max_wal_size=8GB`, `wal_compression=lz4` → PG 재생성(약 30초 단절), 별도 시간대.
6. 호스트 compose 헬스체크(H1, Manager 쪽 아님): geo-api curl + `init: true`; geo-ui·weather-api는 curl 이미지 배포 후; shared-postgres·rustfs·weather-valkey 주기 10s→30s.
7. 정리: 남은 buildx 빌더 컨테이너 2개.

### odroid에 Claude가 직접 한 호스트 튜닝 (기록)
- cAdvisor 라벨 저장 끔(CPU −76%), memswap = mem + 1m을 컨테이너 13개에 `docker update`로 즉시 적용 + 호스트 compose 백업(`.bak-i1-memswap-20261212T034343Z`) 후 수정.

### n150
- Manager `1f8e2d74` 설치 완료, map `54eeb378` / pinvi `ccd42851` / concierge `791f7d23` 배포 완료(헬스체크·하트비트 전부 적용).
- 남은 것: map #1652·#1653 등 새 main 배포. 이미지에 curl 필요(H1 점검). Manager가 #685 이후라 **이전 이미지로 롤백 불가** — 롤백하려면 Manager `bc569771` 재설치 먼저.
- concierge ops-console `ops-monitor provision` 미실행, live 채널 꺼짐(ticket secret 비어 있음).
- n150 디스크 88%(사전 점검은 90%에서 실패).

## 4. 후속 아이템 (아직 PR 없음)

| 우선 | 저장소 | 항목 | 근거·메모 |
|---|---|---|---|
| P1 | weather | 12-11 약 13시간 weather Dagster tick 0건 원인 + 경보("weather tick 30분 없음", "KMA generation/h < 150") | 원인 로그는 재시작으로 소실. map 예보 59시간 정지의 시작점 |
| P1 | map | 내일(12-13) 11:48/11:50 KST 예보 full sync 통과 확인, #1652 배포 후 run metadata(`served_valid_count`, `effective_floor`) 확인 | |
| P2 | weather | 내보내기 발행 대기 적체, 트랜잭션 열린 채 대기 연결, 5분 특보 작업 묶기, Dagster 대기 하한 30~50초 | 12-12 측정 기준 후순위 |
| P2 | forest | 넓은 화면 주유 통계 약 370ms, 주간 패턴 캐시 갱신 | |
| P2 | Manager | 저장소 `docker-compose.yml`에 geo API·UI 메모리 상한 없음 — 호스트 compose를 저장소 판으로 다시 쓰면 상한 사라짐 | |
| P2 | Manager | n150 cAdvisor `/var/lib/docker` 마운트·로그 잡음 | |
| P2 | 전체 | 운영 서버 비밀번호 교체 검토 — 리뷰 중 Dagster 공용 DB URL(비밀번호 포함)이 에이전트 출력에 한 번 노출됨 | 공유 계획이 있으면 교체 |
| P3 | forest | 공공주차장 1월 4일 월간 수집 성공 확인 | 12-03 이후 성공 없음 |
| P2 | map | MCST 테마 목록 전환(ADR-121 R4)이 n150에서 한 번도 안 돎 — 반려동물 업소 20,398행이 아직 공개 상태, 소유자 시간대 필요 | #1657 본문 |
| P2 | map | live E2E 첫 설치(lockfile 변경 시) IO 부하 — 설치 단계 cgroup 쓰기 상한 | #1655 |
| P3 | map | ops-console #1649가 같은 Common/UI 변경을 포함 — 그쪽 작업 흐름에서 머지 | |

## 5. 오늘 측정된 효과 (배포 후 비교 기준)

- odroid 부하 평균 278~466 → 7~16(weather 메트릭 파일 누적 해소 #342).
- 단기예보 133분 → 46분, 값 1개당 저장 24.1ms → 7.75ms, 현재값 갱신 HOT 100%.
- 5분 수집 실제 주기 7.6~8.6분 → 5분. 고속도로 통행 API 시간 초과 → 0.2~0.5s. 돌발 조회 20~34s → 13ms.
- n150 concierge 새 DB 연결 524/h → 5/h. pinvi 센서·예약 tick 약 11,500/일 → 2,300/일. map code server CPU 16.9% → 7.7~9.3%.
