## 2026-12-23 — 배포할 때 Dagster 버전을 공용 host 이하로 받는다

- `scripts/deploy-prod-remote.sh`는 앱과 공용 host의 Dagster 버전이 정확히 같아야 통과했다. host를 앱보다 먼저 올리면 그 사이 배포와 되돌리기가 모두 막힌다. 이제 같은 minor이고 host보다 높지 않으면 통과한다.
- host보다 높은 버전, 다른 minor, 읽지 못한 버전, 사전 배포 버전은 거부한다. Manager의 전환 스크립트와 같은 함수와 같은 시험을 쓴다.
- 이 앱의 Dagster 버전은 바꾸지 않았다.
