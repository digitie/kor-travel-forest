## 2026-12-21 — T-509 H-T Forest 지표와 경보

- 기본값은 PROMETHEUS_METRICS_ENABLED=false다. backend에서만 켜고 FOREST_METRICS_TOKEN에 공백 없는 인쇄 가능 ASCII 32자 이상의 전용 값을 넣는다. 관리자·내보내기·내부 갱신 토큰과 분리한다. 관리자 경로는 기존 역할과 범위를 검사한다.
- Manager는 kor-travel-forest-metrics-token을 credentials_file로 사용해 n150에서 Odroid backend 12302의 GET /v1/ops/metrics에 Bearer만 보낸다. 수집 대상 호스트를 TRUSTED_HOSTS_CSV에 포함하고 사설 경로 접근을 제한한다. 공개 게이트웨이는 열지 않는다.
- 수집할 때마다 DB에서 유가 성공 나이와 기존 센서 기준을 다시 구한다. 성공 이력 없는 원천은 제외한다. 공급자 키 상태는 저장 행과 기존 복호화 판정을 사용하므로 판정 갱신 주기만큼 늦을 수 있다. 조회 실패 시 해당 묶음을 생략하고 forest_metrics_errors_total을 올린다.
- [경보 8개](../deploy/prometheus/alerts.yml)는 수집 단절, HTTP 5xx, 유가 신선도와 키 판독 오류를 감시한다. 수집에 성공해도 상태 묶음이 30분간 없으면 각각 경고한다. WSL SQLite에서 인증·유가·키 판독·Compose·실제 출력과 선택자 대응을 시험했다. Common 검사와 Prometheus 2.53.1 promtool check rules 및 test rules 13개 시나리오가 통과했다. PostgreSQL 전용 시험과 운영 수집은 미확인이다.
- 다음: 별도 승인 후 backend를 배포하고 kor-travel-forest-backend 작업에서 host=odroid와 up=1, 두 상태 묶음을 확인한 뒤 배포 커밋의 규칙을 Manager에 반영한다. 수집을 끌 때는 Manager 규칙과 작업부터 해제한다.
