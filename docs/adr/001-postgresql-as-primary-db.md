# ADR-001: PostgreSQL을 운영 DB로 쓴다

- **상태**: accepted (운영 DB의 위치와 버전은 ADR-018이 정한다)
- **날짜**: 2026-08-22
- **결정자**: agent + human
- **컨텍스트**: 처음에는 SQLite를 썼다. 수집과 조회, 백업이 동시에 쓰고 스키마 변경 이력을 관리해야 하게 됐다.
- **결정**: 운영 DB는 PostgreSQL이고 스키마는 SQLAlchemy와 Alembic으로 관리한다. SQLite는 빠른 단위 시험에만 쓴다.
- **근거**: 동시 쓰기와 transaction 격리가 필요하고, CI에서 운영과 같은 DB로 스키마를 확인할 수 있다.
- **결과 (긍정)**: 빈 DB에서 언제든 같은 스키마를 만들 수 있다. CI가 모델과 버전 파일의 차이를 잡는다.
- **결과 (부정)**: SQLite로만 돌린 시험은 PostgreSQL 전용 동작을 확인하지 못한다. 전체 시험은 PostgreSQL에서도 돌려야 한다.
- **후속**: 스키마를 바꾸면 버전 파일, 시험, [데이터 모델](../architecture/data-model.md)을 함께 고친다.
