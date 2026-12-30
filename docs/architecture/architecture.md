# 구조

forest는 숲·산 원천 자료를 주기적으로 받아 PostgreSQL에 저장하고, 저장한 값을 Map과 관리 화면에 준다. 조회할 때 원천을 부르지 않는다.

```text
공공데이터포털·한국등산·트레킹지원센터
        │  (Dagster 작업만 부른다)
        ▼
dagster-code-server 12406 ──▶ PostgreSQL(kor_travel_forest) ◀── backend 12402 ◀─┬─ forest-api-gateway 12401 ◀─ Map
        ▲                                                                        └─ forest-admin-web 12405  ◀─ 운영자
공용 Dagster 제어 평면(kor-travel-docker-manager)
```

## 구성 요소

| 서비스 | 하는 일 | 하지 않는 일 |
|---|---|---|
| `backend` | 저장된 자료 조회, Map 내보내기, 관리 API, 운영 콘솔 API | 원천 호출, 수집 실행 |
| `migrate` | 배포 때 Alembic을 한 번 적용하고 끝난다 | |
| `dagster-code-server` | 수집 작업의 정의와 실행. 공용 Dagster의 location `kor-travel-forest`다 | 화면, 일정 발화 |
| `forest-api-gateway` | 밖에 여는 경로를 정해 백엔드로 넘긴다 | 인증 정보 저장 |
| `forest-admin-web` | 관리 화면과 로그인 세션 | DB·원천 직접 접속 |

공개 웹과 공개 API는 아직 없다. 숲·산 공개 지도를 만들 때 새로 만든다. 그때 쓸 포트와 도메인은 [배포 런북](../runbooks/deployment.md)에 예약해 두었다.

## 경로

| 경로 | 읽는 쪽 | 인증 |
|---|---|---|
| `/health` | gateway 점검, 배포 확인. 프로세스가 살아 있는지와 도는 커밋 | 없음 |
| `/readyz` | 백엔드 컨테이너 점검, 배포 확인. DB를 읽을 수 있는지 | 없음 |
| `/version` | 운영 도구. 도는 버전과 커밋 | 없음 |
| `/v1/forest/providers` | 관리 화면의 수집 상태와 출처 | 관리자 토큰과 조회 역할 |
| `/v1/public/*` | [허용한 지도 읽기 다섯 경로](../runbooks/external-keys.md) | 외부 읽기 키 또는 세션을 확인한 지도 게이트웨이 전용 자격 |
| `/v1/service/exports/source-features/{dataset}` | Map | 서비스 토큰과 접속 주소([계약](service-exports.md)) |
| `/v1/forest/source-features/{dataset}` | 관리 화면의 목록·지도 | 관리자 토큰 |
| `/v1/admin/*` | 관리 화면의 설정, 백업, 로그인 기록 | 관리자 토큰과 역할 |
| `/v1/ops/*` | 운영 콘솔 | 관리자 토큰과 역할, 실시간 채널은 1회용 표 |

gateway는 이 가운데 `/health`, `/readyz`, 외부 키 읽기, 내보내기, 실시간 채널 `/v1/ops/live`만 연다. 나머지는 404다. 관리 화면은 gateway를
거치지 않고 백엔드를 직접 부른다. API 계약의 정본은 [openapi.json](../openapi.json)이다.

## 코드 위치

| 주제 | 위치 |
|---|---|
| 데이터셋 등록과 수집 흐름 | `backend/app/services/source_features.py` |
| 데이터셋별 받기·고르기 | `backend/app/services/{recreation_forests,mountain_courses,trail_points}.py` |
| Map과 같은 식별자·해시 | `backend/app/services/source_feature_identity.py` |
| 내보내기 | `backend/app/service_exports.py` |
| Dagster 작업, 일정, 센서 | `backend/app/dagster/definitions.py` |
| 운영 콘솔 | `backend/app/core/ops_*.py` |
| 관리 화면 | `packages/kor-travel-forest-admin/frontend` |
| 공개 API와 목록 | `backend/app/public_api.py`, `backend/app/services/public_catalog.py` |
| 공개 지도 웹 | `packages/kor-travel-forest-web` |
| gateway 설정 | `deploy/forest-admin/api-gateway.conf.template`, `deploy/forest-public/nginx.conf.template` |

제공기관 호출과 응답 해석은 `python-datagokr-api`와 `python-krmount-api`가 맡는다([ADR-022](../adr/022-provider-library-boundary.md)).

## 지키는 것

- 수집은 데이터셋의 전체 집합을 한 transaction으로 바꾼다. 실패하면 직전 집합이 그대로 남는다.
- 일부만 받은 결과로 기존 항목을 지우지 않는다.
- 비밀값은 백엔드와 코드 서버의 환경 변수, 암호화한 DB 설정에만 둔다. 브라우저에는 지도 배경의 공개 키만 간다.
- 저장과 API의 시각은 UTC, 화면은 한국 시간이다.
