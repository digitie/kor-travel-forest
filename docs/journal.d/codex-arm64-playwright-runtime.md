## 2026-12-21 — ARM64 수집기 브라우저 실행 환경

- #427 병합 뒤 WSL의 linux/arm64 릴리스 빌드에서 Playwright가 Chromium 설치를 시작하기 전에 내장 Node가 libatomic.so.1을 찾지 못해 종료 코드 127을 반환했다.
- runtime의 기존 apt 설치에 libatomic1을 포함했다. Chromium 설치 이전 의존성 회귀 시험을 추가해 수정 전 실패를 재현하고 변경한 RUN 지문만 갱신했다.
- 고정된 Common 1.9.0으로 컨테이너·CPU·캐시 계약 시험 42건과 하위 시험 10건 통과.
- 다음: ARM64 이미지로 Chromium을 확인하고 Odroid 배포 후 상태를 대조한다.
