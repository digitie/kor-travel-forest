## 2026-12-25 — 공용 UI 1.14.0과 Python 1.16.0

- 공용 묶음과 상관없는 일을 먼저 한다. 버전은 묶음이 나온 뒤 올린다.
- API 계약을 규약(M8)과 대조해 맞췄다. 명세에 인증 방식을 적고 `/readyz`와 `/version`을 더했다. 모든 오류 본문에 `request_id`와 `errors`가 있다.
  다른 출처의 화면도 응답 헤더 `ETag`, `Retry-After`, `X-Request-ID`를 읽을 수 있다(S5). `code`는 전처럼 정한 오류에만 있다. PinVi가 `code` 없는 5xx만 장애로 세므로 기본값을 넣지 않는다.
- 관리 화면과 백엔드를 함께 바꾸는 배포의 순서와 되돌리는 순서를 [배포 문서](runbooks/deployment.md)에 적었다.
- 아직 결과를 모르는 동작은 감사 기록, 콘솔, 타임라인에서도 `unknown`이다. 외부 일을 기다리는 실행(`SUSPENDED`)도 도는 것으로 본다.
- `dagster-forest-quiesce.py`의 `pause-long`도 `pause`처럼 늦게 끝난 평가를 기다린 뒤 센서가 멈췄는지 확인한다.
- 운영 서버에서 이미지를 만들던 배포 모드를 지웠다. Manager가 `deploy-prod-remote.sh`의 잠금 파일 경로를 읽으므로 그 줄은 남긴다.
- 공개 지도의 작은 단추를 손가락 화면에서 44px로 넓히고, 내 위치를 찾는 동안 기다린다고 알린다.
