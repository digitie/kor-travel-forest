# 의존성 기준

버전의 정본은 `backend/pyproject.toml`과 `backend/uv.lock`, `packages/kor-travel-forest-admin/frontend/package.json`과 `package-lock.json`이다. 이 문서에는 버전 숫자를 옮겨 적지 않는다.

## 백엔드

| 의존성 | 쓰는 곳 |
|---|---|
| `kor-travel-common[dagster,ops,secrets,service-login,web]` | 재시도, 오류 분류, Dagster 작업·센서, 운영 콘솔, 암호화, 공용 미들웨어, 숲·산 지도 로그인 |
| `python-datagokr-api` | 자연휴양림 표준데이터 |
| `python-krmount-api` | 숲길 GPX 코스와 숲길 지점 |
| `python-vworld-api` | 주소로 위치 찾기 |
| `dagster`, `dagster-postgres`, `dagster-webserver` | 수집 실행. **공용 Dagster 호스트와 같은 버전으로 고정한다** |

- 공용 Dagster보다 높은 버전을 쓰면 모든 서비스의 Dagster 화면이 영향을 받는다. 올릴 때는 Manager와 함께 올린다.
- 제공자 라이브러리는 커밋으로 고정한다. 라이브러리가 할 일을 백엔드에 다시 만들지 않는다([ADR-022](../adr/022-provider-library-boundary.md)).
- 이미지는 `uv sync --locked`로 만든다. GDAL, Chromium, Playwright는 백엔드 이미지에 없다.
- `shapely`와 `pyproj`는 탐방로와 경계를 수집할 때만 쓴다. 수집 함수 안에서 불러 백엔드가 평소에 올리지 않는다.

## 관리 화면

- 공용 패키지(`@kor-travel/ui`, `tokens`, `toast`)와 지도 라이브러리(`vworld-map-web`, `vworld-map-core`)는 `frontend/vendor/`의 압축 파일로 설치한다. 출처와 해시는 `common-artifacts.json`과 [vendor/README.md](../../packages/kor-travel-forest-admin/frontend/vendor/README.md)에 있다.
- Playwright는 화면 시험에만 쓰는 개발 의존성이다.
- 갱신 절차는 [연동 경로](../integration-map.md)에 있다.

## 자동 갱신

`.github/dependabot.yml`이 갱신 PR을 연다. 공용 Dagster와 맞춰야 하는 패키지처럼 혼자 올리면 안 되는 것은 그 파일에서 막는다.
