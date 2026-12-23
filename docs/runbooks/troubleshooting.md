# 증상별 확인 순서

운영 서버에서는 먼저 읽기만 한다. 명령은 [원격 명령 안전성](remote-command-safety.md)을 따른다.

## Map이 503을 받는다

응답의 `code`를 본다. 뜻은 [내부 내보내기](../architecture/service-exports.md#503-응답)에 있다.

- `EXPORT_NO_HISTORY`, `EXPORT_SOURCE_NOT_CURRENT`: 수집이 성공한 적이 없거나 오래됐다. 데이터셋의 일정이 켜져 있는지, 마지막 실행이 왜 실패했는지 본다.
- `EXPORT_BUSY`, `EXPORT_PREPARE_TIMEOUT`: 잠시 뒤 다시 부르면 된다. 이어지면 [요청 시간 로그](request-timing-logs.md)를 본다.
- `TRANSIENT_DB`: 공용 PostgreSQL의 상태와 접속 수를 본다.

## Map이 404를 받는다

토큰이 다르거나 접속 주소가 허용 범위 밖이다. 숨기는 응답이므로 경로가 없는 것과 구분되지 않는다. 백엔드의 `FOREST_SERVICE_EXPORT_TOKEN`이 32자 이상이고
Map의 값과 같은지, `SERVICE_EXPORT_ALLOWED_CLIENTS_CSV`에 접속 주소가 들었는지 본다. 403이면 gateway의 `FOREST_EXPORT_CONSUMER_CIDR`이다.

## 수집이 실패한다

| 오류 | 뜻과 할 일 |
|---|---|
| 504가 이어짐(숲길 지점) | 제공자 서버가 느린 시간대다. 몇 시간 뒤 다시 실행한다. 받아 둔 페이지부터 이어 받는다 |
| `SOURCE_SCHEMA_DRIFT` | 원천 형식이 바뀌었다. provider 라이브러리를 고치고 고정 커밋을 올린다 |
| "이유 없이 사라졌습니다" | 받은 집합이 직전보다 많이 줄었다. 원천을 직접 확인한다. 정말 줄었으면 `SOURCE_FEATURE_MAX_ABSENT_RATIO`를 잠시 올려 한 번 실행하고 되돌린다 |
| "다른 장소를 가리킵니다" | 원천이 번호를 다시 매겼다. 설정으로 넘기지 않는다. 문구에 적힌 식별자의 이름과 위치를 직전 값과 견준다. 식별자 규칙을 고치고 이미 알린 장소 번호를 새 식별자에 잇는 변경을 만든다 |
| "값이 모두 비었습니다" | 원천이나 라이브러리가 좌표를 읽지 못했다. 원천의 열 이름을 확인한다. 설정으로 넘기지 않는다 |
| "건이 비었습니다" | 위치나 도형이 있던 항목 가운데 일부가 비었다. 문구에 적힌 식별자로 원천을 확인한다. 원천이 정말 값을 비웠으면 `SOURCE_FEATURE_MAX_ABSENT_RATIO`를 (빈 건수 ÷ 값이 있던 건수) 이상으로 잠시 올려 한 번 실행하고 되돌린다. 올린 동안은 사라진 항목의 상한도 함께 느슨해진다 |
| "저장할 항목이 없습니다" | 원천이 빈 파일을 줬거나 형식이 바뀌었다 |
| 키 오류 | 관리 화면의 설정에서 키 상태를 본다. "풀지 못함"이면 암호화 키가 바뀐 것이다 |

어느 경우에도 직전 집합은 그대로 남아 있다.

## 데이터셋이 45일 넘게 갱신되지 않았다는 경보가 왔다

`KorTravelForestSourceStale`이다. 산사태 예보를 뺀 원천은 한 달에 한 번 받으므로 정기 수집을 한 번 놓치고 2주가 지났다는 뜻이다. 내보내기는 93일에 멈춘다.

1. 그 데이터셋의 일정과 센서 `forest_collection_rerun`이 켜져 있는지 본다.
2. 마지막 실행이 실패했으면 [실패 종류](../architecture/collection.md#실패-종류)대로 원인을 고치고 손으로 한 번 실행한다. 성공하면 15분쯤 뒤 경보가 풀린다.
3. `KorTravelForestSourceStateUnknown`은 데이터 나이가 하나도 나오지 않는다는 뜻이다. 성공한 수집이 하나도 없으면(새로 만든 DB) 첫 수집 뒤 풀린다. 수집한 적이
   있으면 지표를 읽지 못하는 것이다. `forest_metrics_errors_total`의 `source_freshness`와 DB 연결을 본다.

## 산사태 예보가 오래됐다는 경보가 왔다

`KorTravelForestLandslideForecastStale`이다. 5~10월에는 2시간, 나머지 달에는 9시간 동안 받지 못했다는 뜻이다. 내보내기는 5~10월 3시간, 나머지 달 12시간에 멈춘다. 일정이 켜져 있는지 보고, 마지막
실행의 실패 이유를 고친 뒤 손으로 한 번 실행한다. 일정을 일부러 끈 동안에는 Alertmanager에서 이 경보를 잠시 막는다.

## 수집은 성공인데 채움률 경보가 있다

어떤 필드가 갑자기 비었다. 관리 화면의 수집 상태에서 필드 이름을 보고 원천 값을 확인한다. 정상적인 변화면 세 번 이어진 뒤 기준이 바뀐다. 규칙은
[수집 실행의 공통 규칙](../architecture/collection.md#필드-채움률-검사)에 있다.

## 로그인이 503이다

비밀번호 저장소가 없거나 손상됐다. 자동으로 만들지 않는다. [관리자 비밀번호](../admin-password-rotation.md)의 준비와 복구 절차를 따른다.

## 로그인이 안 된다

- `FOREST_UI_PASSWORD`를 작은따옴표로 감싸지 않으면 compose가 `$` 뒤를 지운다.
- 브라우저 주소가 `FOREST_UI_PUBLIC_ORIGIN`과 다르면 요청을 거절한다.
- 틀린 시도가 쌓이면 429다. 응답의 `Retry-After`만큼 기다린다.

## 관리 화면이 403이다

세션의 역할이 모자란다. `FOREST_ADMIN_SESSION_ROLES`에 모르는 값이 섞여도 403이다.

## 지도가 비어 있다

- 지도 자리에 안내가 있으면 브라우저 키 없이 빌드한 이미지다. `NEXT_PUBLIC_VWORLD_API_KEY`를 넣어 다시 빌드한다.
- 배경만 비면 VWorld 타일 응답을 본다. 표식은 배경과 관계없이 보인다.

## 배포가 "staging 효과 검증 실패"로 멈춘다

소스를 옮기기 전에 멈춘 것이라 서버는 그대로다. 끝의 `reason`을 본다.

| `reason` | 할 일 |
|---|---|
| `parent directory writable by group or others` | 앱 폴더와 배포 임시 폴더의 상위 폴더를 차례로 `stat -c '%a %n'`으로 보고, 걸린 폴더에 `chmod go-w <폴더>`를 한다. 그룹으로 쓰는 다른 계정이 있는지 먼저 본다 |
| `deploy lock writable by group or others` | 도는 배포가 없을 때 잠금 파일에 `chmod go-w <파일>`을 한다. 지우지 않는다 |
| `symlinked staging path` | 배포 임시 폴더나 그 상위 폴더가 링크다. 실제 폴더로 바꾼다 |

## 백엔드가 뜨지 않는다

- DB의 스키마 버전이 코드와 다르다. `migrate`가 성공했는지 본다.
- 암호화 키 목록의 형식이 틀리면 기동을 멈춘다.
