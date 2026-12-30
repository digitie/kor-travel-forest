# 연동 경로

다른 서비스와 만나는 곳과, 바꿀 때 함께 확인할 곳을 모았다.

| 상대 | 만나는 곳 | 바꿀 때 확인할 것 |
|---|---|---|
| 자체 지도·외부 사용자 | [외부 키와 지도 인증](runbooks/external-keys.md) | 지도 세션 확인, 외부 허용 경로, 로그와 키 교체 절차 |
| Map | [내부 내보내기](architecture/service-exports.md), [openapi.json](openapi.json) | 원천 식별자, 제공자·데이터셋 이름, 종류, 분류, 좌표가 그대로인가. 바뀌면 Map의 `feature_id`가 바뀐다 |
| Manager | [배포 런북](runbooks/deployment.md), [공용 DB와 Dagster](architecture/shared-db-dagster.md) | 포트, 컨테이너와 볼륨 이름, 코드 서버 이름, 비밀번호 저장소 경로, Dagster 버전 |
| common | [kor-travel-common.lock.json](../kor-travel-common.lock.json) | 패키지 버전, 공용 복사본, CI 규칙 |
| provider 라이브러리 | [backend/pyproject.toml](../backend/pyproject.toml), [uv.lock](../backend/uv.lock) | 고정한 커밋과 실제로 설치된 커밋 |

## common 갱신

1. 관리 화면의 공용 패키지는 common의 `tools/update_frontend_artifacts.py`로 갱신 계획을 먼저 본다. 대상은
   `--frontend packages/kor-travel-forest-admin/frontend`다. 공개 지도(`packages/kor-travel-forest-web`)의 `vendor/`와 `common-artifacts.json`도 같은 파일로 함께
   바꾼다.
2. 압축 파일의 해시를 [common-artifacts.json](../packages/kor-travel-forest-admin/frontend/common-artifacts.json)과,
   `package-lock.json`의 무결성 값을 따로 대조한다.
3. Python 패키지는 `backend/pyproject.toml`의 커밋을 바꾸고 `uv.lock`을 다시 만든다. 공용 복사본은 고치지 않는다. 고칠 것이 있으면 common에
   PR을 올린다.
4. [채택 검사](../.github/workflows/common-adoption.yml)와 [화면 정책 검사](../.github/workflows/common-frontend-policy.yml)의 고정 커밋이
   [채택 명세](../kor-travel-common.lock.json)와 맞는지 본다.

## CI에서 확인하는 것

| 검사 | 파일 |
|---|---|
| 백엔드 시험, 스키마, `openapi.json` | [ci.yml](../.github/workflows/ci.yml) |
| 경보 규칙 | [prometheus-rules.yml](../.github/workflows/prometheus-rules.yml) |
| 문서 링크, 운영 주소 가림, 공용 코드 채택 | [common-adoption.yml](../.github/workflows/common-adoption.yml) |
| 작업 기록 규칙 | [journal.yml](../.github/workflows/journal.yml) |

## 관리 화면의 권한

제공자 키, 비밀번호, 연결 점검은 관리자만 쓴다. 화면이 버튼을 감추는 것과 별개로 백엔드가 요청마다 역할을 다시 확인한다. 역할 응답이 이상하면
화면은 쓰기를 잠근다. 조회를 다시 시도해도 저장이나 삭제를 다시 실행하지 않는다.
