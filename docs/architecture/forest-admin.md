# 관리 화면

`packages/kor-travel-forest-admin/frontend`의 Next.js 앱이다. 수집한 자료와 운영 상태를 본다. DB나 원천에 직접 접속하지 않고 백엔드의 API만 부른다.

## 화면

| 경로 | 내용 |
|---|---|
| `/` | 데이터셋별 수집 상태와 최근 실행 |
| `/forests/*` | 자연휴양림, 숲길 코스, 숲길 지점의 목록과 지도. 고른 항목의 상세와 경로 |
| `/collections` | 데이터셋별 마지막 성공, 실패, 채움률 |
| `/ops` | 운영 콘솔 |
| `/ops/x/schedules` | 수집 일정과 부하. 월 1회 수집의 날짜와 시각을 바꾼다 |
| `/settings` | 제공자 키, 비밀번호, 로그인 기록 |
| `/api-test` | 연결 점검. 관리자만 쓴다 |

데이터셋의 이름과 순서는 `lib/source-features.ts`, 지도는 `components/source-feature-map.tsx`에 있다. 데이터셋을 더하는 방법은
[숲·산 원천 수집](forest-sources.md#데이터셋을-더할-때)에 있다.

## 요청이 지나는 길

```text
브라우저 ─TLS─▶ forest-admin-web(세션 확인) ─loopback─▶ backend
브라우저 ─TLS─▶ forest-api-gateway ─▶ backend /v1/ops/live   (실시간 채널만)
```

- 화면 서버는 허용한 경로만 백엔드로 넘긴다(`lib/forest.ts`). 관리자 토큰은 서버에서 붙이고 브라우저에 보내지 않는다.
- Dagster 화면은 새 창으로 `https://dagster.digitie.mywire.org`를 연다. 모든 서비스가 함께 쓰는 화면이다. 주소는 이미지 빌드 때
  `NEXT_PUBLIC_FOREST_DAGSTER_URL`로 바꿀 수 있다.

## 로그인

- 세션, 로그인, 로그아웃, 비밀번호 변경은 공용 `@kor-travel/ui/admin-auth`가 한다. 앱의 설정은 `lib/admin-auth.ts`와 `lib/session.ts`에 있다.
- 세션은 서명한 HttpOnly 쿠키다. `FOREST_UI_SESSION_SECRET`은 32자 이상이어야 한다. 비밀번호를 바꾸면 그 전에 만든 세션은 모두 끊기고, 바꾼 기기만 새 쿠키를 받는다.
- 계정과 비밀번호는 저장소 파일(`FOREST_UI_PASSWORD_DB`)에 있다. 파일이 없거나 손상되면 로그인을 막는다. 계정, 준비, 변경, 복구는
  [관리자 계정과 비밀번호](../admin-password-rotation.md)를 따른다.
- 로그인과 쓰기 요청은 `FOREST_UI_PUBLIC_ORIGIN`과 같은 출처만 받는다.
- 로그인 시도는 항상 제한한다. 앞단이 전달한 주소를 쓸지는 `FOREST_UI_TRUSTED_PROXY_HOPS`로 정하고, [앞단 설정을 확인한 뒤](../runbooks/deployment.md#로그인-제한을-주소별로-바꾸기) 바꾼다.
- 로그인 시도는 계정마다 센다. 계정 관리에서 묻는 비밀번호도 함께 센다.
- 화면 서버가 요청마다 로그인한 계정의 이름과 권한(`admin`, `operator`)을 저장소에서 읽어 백엔드로 보낸다. 백엔드는 경로와 동작마다 다시 확인한다.

## 지도

- 지도는 `vworld-map-web`으로 그리고 배경은 VWorld 타일이다. 브라우저용 키 `NEXT_PUBLIC_VWORLD_API_KEY`는 이미지 빌드 때 들어간다. 바꾸면 다시 빌드한다.
- 키가 없거나 WebGL을 쓸 수 없으면 지도 자리에 안내를 보이고 목록은 그대로 쓴다.
- 점이 많으면 묶음으로 그린다. 표식의 색은 공용 색표를, 그림은 Map과 같은 표(`lib/vendor/map-marker-react/`)를 쓴다.

## 운영 콘솔

공용 라이브러리 `kor-travel-common`의 운영 콘솔을 쓴다. 정본은 그 저장소의 `docs/architecture/ops-console.md`다. 이 저장소가 정한 것만 적는다.

- API는 `/v1/ops/*`다. 화면에는 Dagster 작업·실행·일정, 실패, 데이터셋 신선도, 호출 기록, 로그, 자원이 있다.
- 쓰는 동작은 `POST /v1/ops/actions` 하나다. 작업 실행, 일정과 센서 켜고 끄기가 있고 누가 했는지와 함께 기록으로 남는다. 관리자는 모든 계정의 기록을, 운영자는 자기 기록만 본다.
  함께 보는 상태에 붙은 이름은 예외다. 실패를 확인한 사람과 메모, 수집 주기를 바꾼 사람과 사유는 모두에게 보인다. 띄울 수 있는 작업은
  `backend/app/core/ops_dagster.py`의 `LAUNCHABLE`에 있다.
- 실시간 채널 `/v1/ops/live`는 브라우저가 gateway로 직접 붙는다. 화면 서버가 준 30초짜리 1회용 표와 허용한 출처(`KT_OPS_LIVE_ALLOWED_ORIGINS`)가
  있어야 열린다. 주소는 `FOREST_OPS_LIVE_URL`이다.
- 실시간 채널은 받는 사람의 권한을 가리지 않는다. 그래서 동작 기록(`action`)은 내지 않는다. 계정을 멈춰도 이미 열려 있던 채널은
  최대 15분 동안 로그를 더 받는다. 새 요청과 새 연결은 바로 막힌다.
- Dagster의 변화는 백엔드의 브리지(`OPS_BRIDGE_ENABLED`)가 읽어 알린다.
- 자원 화면은 백엔드, 코드 서버, gateway, 관리 웹, 공용 PostgreSQL, 공용 Dagster의 컨테이너를 보여 준다. 목록은 `backend/app/core/ops_resources.py`에 있다.
  지표는 `KT_OPS_PROMETHEUS_URL`에서 읽고, 비어 있으면 "확인 불가"로 보인다.
- 보존 기간은 이벤트 24시간, 로그 14일, 요청 7일, 외부 호출 30일, 관리 동작 400일이다.
- `OPS_TELEMETRY_ENABLED=false`면 기록하지 않는다. 첫 배포에서 스키마를 확인한 뒤 켠다.

## 수집 일정

공용 수집 화면을 쓴다. 붙이는 법과 규칙의 정본은 공용 저장소의 `docs/runbooks/dagster-adoption.md` §23이다. 이 저장소가 정한 것만 적는다.

- 수집마다의 설명, 추천 주기, 바꿀 수 있는 범위는 `backend/app/services/collection_catalog.py`에 있다. 이름, 출처, 기본 주기는 `DATASETS`에서 온다. 확인하지 못한 값은 `TO_CONFIRM`으로 적고 화면에 "확인 필요"로 보인다.
- 월 1회 수집은 날짜와 시각만 바꾼다. 더 자주 또는 더 드물게 받게 바꾸지 못한다. 산사태 예보는 주기를 바꾸지 못한다. 둘 다 서버가 막는다.
- 주기를 바꾸는 권한은 `admin`이다. 사유를 적어야 하고 관리 동작 기록에 남는다. 일정을 켜고 끄는 것은 운영 콘솔의 스케줄·센서 화면에서 한다.
- 바꾼 주기는 DB(`dagster_schedule_settings`)에 남아 배포와 재시작 뒤에도 유지되고, 코드의 기본값보다 먼저다. "기본값으로 되돌리기"를 누르면 코드의 값으로 돌아간다.
- 저장하면 코드 위치를 다시 읽어 반영한다. 실패하면 화면이 아직 반영되지 않았다고 알리고, 브리지(`OPS_BRIDGE_ENABLED`)가 1분마다 다시 시도한다.
- 부하는 수집이 도는 동안 코드 서버가 잰다. 메모리 경고에는 `KT_OPS_PROMETHEUS_URL`이 있어야 한다. 부하 기록은 90일 뒤 지운다.

## 시험

단위 시험은 `npm test`, 브라우저 시험은 `npm run test:e2e`(응답을 모의하는 격리 시험)와 `npm run test:e2e:live`(배포한 화면 확인)다.
[시험 런북](../runbooks/testing.md)을 따른다.
