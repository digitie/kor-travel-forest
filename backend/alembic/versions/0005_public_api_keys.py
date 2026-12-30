"""공개 지도 읽기 키와 사용량. 발급 원문은 저장하지 않는다."""

from alembic import context, op

revision = "0005_public_api_keys"
down_revision = "0004_place_list_ids"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE TABLE public_api_keys (
            public_api_key_id uuid PRIMARY KEY,
            key_hash text NOT NULL UNIQUE,
            key_hint text NOT NULL,
            label text NOT NULL,
            state text NOT NULL CHECK (state IN ('active', 'revoked')),
            created_at timestamptz NOT NULL,
            created_by text,
            revoked_at timestamptz,
            revoked_by text,
            scopes text[] NOT NULL DEFAULT ARRAY['public:read'] CHECK (scopes = ARRAY['public:read']),
            expires_at timestamptz,
            per_minute integer CHECK (per_minute > 0),
            per_day integer CHECK (per_day > 0),
            sites text[] NOT NULL DEFAULT '{}'
        )
    """)
    op.execute("""
        CREATE TABLE public_api_keys_counters (
            key_id uuid PRIMARY KEY REFERENCES public_api_keys,
            last_used_at timestamptz NOT NULL,
            day date NOT NULL,
            day_count bigint NOT NULL,
            minute timestamptz NOT NULL,
            minute_count integer NOT NULL
        ) WITH (fillfactor = 50)
    """)
    op.execute("""
        CREATE TABLE public_api_keys_usage (
            key_id uuid NOT NULL REFERENCES public_api_keys,
            day date NOT NULL,
            operation text NOT NULL,
            requests bigint NOT NULL,
            limited bigint NOT NULL,
            PRIMARY KEY (key_id, day, operation)
        ) WITH (fillfactor = 80)
    """)
    op.execute("CREATE INDEX public_api_keys_usage_day_idx ON public_api_keys_usage (day)")
    # 기본 배포에서는 앱 전용 역할이 소유한다. 소유자와 API 역할이 다른 구성만 별도로 지정한다.
    role = context.get_x_argument(as_dictionary=True).get("forest_api_role")
    tables = "public_api_keys, public_api_keys_counters, public_api_keys_usage"
    op.execute(f"REVOKE ALL ON {tables} FROM PUBLIC")
    if role:
        if not role.isidentifier() or role.lower() == "public":
            raise ValueError("전용 API 역할 이름이 필요합니다.")
        op.execute(f'GRANT SELECT, INSERT, UPDATE ON {tables} TO "{role}"')


def downgrade() -> None:
    # 폐기 이력과 키를 버린 뒤 재발급하는 사고를 막는다.
    op.execute("""DO $$ BEGIN
        IF EXISTS (SELECT 1 FROM public_api_keys) THEN
            RAISE EXCEPTION '발급 기록이 있어 외부 키 테이블을 지울 수 없습니다.';
        END IF;
    END $$""")
    op.drop_table("public_api_keys_usage")
    op.drop_table("public_api_keys_counters")
    op.drop_table("public_api_keys")
