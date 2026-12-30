"""공용 키 저장소에 Forest의 신규 발급 조건과 참조 무결성을 더한다.

기존 키를 옮기는 앱과 달리 이름·사이트 구분에 NULL이 없다. PostgreSQL 전용 배열은
SQLite 시험용 Base와 분리하되 Alembic에는 두 메타데이터를 모두 제공한다.
"""

from kortravelcommon.external_keys.store import public_api_key_tables
from sqlalchemy import CheckConstraint, ForeignKey, Index, MetaData

metadata = MetaData()
TABLES = public_api_key_tables(metadata)
TABLES.keys.c.label.nullable = False
TABLES.keys.c.sites.nullable = False
for rule in ("state IN ('active', 'revoked')", "scopes = ARRAY['public:read']", "per_minute > 0", "per_day > 0"):
    TABLES.keys.append_constraint(CheckConstraint(rule))
for table in (TABLES.counters, TABLES.usage):
    table.c.key_id.append_foreign_key(ForeignKey(TABLES.id))
Index("public_api_keys_usage_day_idx", TABLES.usage.c.day)
