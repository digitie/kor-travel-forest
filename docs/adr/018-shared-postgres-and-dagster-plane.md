# ADR-018: 자료는 공용 PostgreSQL에, 수집은 공용 Dagster에서 실행한다

- **상태**: accepted
- **날짜**: 2026-11-28(사후 기록) / 2026-12-22(forest 기준으로 다시 씀)
- **결정자**: agent + human
- **보완**: [ADR-001](001-postgresql-as-primary-db.md)의 DB 위치와 버전 관리 주체를 정한다.
- **컨텍스트**: 같은 서버에서 여러 서비스가 돈다. 서비스마다 DB와 Dagster를 따로 띄우면 메모리와 관리할 것이 그만큼 늘어난다.
  `kor-travel-docker-manager`(Manager)가 공용 PostgreSQL과 공용 Dagster를 운영한다.
- **결정**:
  1. 자료는 공용 PostgreSQL의 전용 DB `kor_travel_forest`와 전용 역할에 둔다. DB와 역할은 Manager가 만들고 스키마는 이 저장소의 Alembic이 소유한다.
  2. 수집은 백엔드가 아니라 Dagster가 실행한다. 이 저장소는 코드 서버(location `kor-travel-forest`) 하나만 띄운다. 일정, 대기열, 화면, 실행 이력은
     Manager의 공용 Dagster가 맡는다.
  3. 코드 서버의 Dagster 버전은 공용 Dagster와 같게 고정하고 배포할 때 대조한다.
  4. 전용 Dagster로 되돌리는 길은 지원하지 않는다. compose의 `legacy-dagster` profile은 원본에서 온 잔재이며 띄우지 않는다.
  → 세부: [공용 DB와 Dagster](../architecture/shared-db-dagster.md)
- **근거**: 긴 수집을 웹 프로세스에서 떼어 내면 배포와 재시작이 수집을 끊지 않는다. 백업과 버전 관리를 한 곳에서 한다.
- **결과 (긍정)**: 수집 이력과 실패가 공용 화면과 관리 화면에 같이 보인다.
- **결과 (부정)**: Dagster 버전과 DB 접속 수를 다른 서비스와 나눠 쓴다. 공용 설정이 바뀌면 함께 영향을 받는다.
- **후속**: Manager가 상태 점검이나 Dagster 버전을 바꾸면 compose와 계약 시험을 맞춘다. 운영 호스트는 [ADR-021](021-n150-amd64-host.md)을 따른다.
