"""Export the backend's OpenAPI schema to a committed file (ADR-005).

Usage (from repo root, backend deps installed):

    uv run --project backend python scripts/export_openapi.py
    uv run --project backend python scripts/export_openapi.py --check   # CI: 커밋본이 최신인지만 확인

The output (`docs/openapi.json`) is the machine-readable source of truth for
kor-travel-forest's public `/v1` API contract. Regenerate it whenever a route,
request/response model, or the error envelope changes, and commit the
result in the same PR -- this mirrors kor-travel-map's
`packages/kor-travel-map-api/scripts/export_openapi.py` convention.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

from kortravelcommon.openapi import check_openapi, render_openapi, write_openapi

BACKEND_ROOT = Path(__file__).resolve().parent.parent / "backend"
sys.path.insert(0, str(BACKEND_ROOT))

OUTPUT_PATH = Path(__file__).resolve().parent.parent / "docs" / "openapi.json"


def render() -> str:
    from app.core.config import Settings
    from app.main import create_app

    # Use a throwaway settings instance so exporting the schema never needs a
    # real database or DATA_GO_KR_SERVICE_KEY -- the OpenAPI schema is static
    # route/model metadata, not something the running app state affects.
    settings = Settings(
        database_url="sqlite+aiosqlite:///:memory:",
        data_go_kr_service_key=None,
        use_sample_client_when_no_key=True,
        enable_api_docs=True,
    )
    return render_openapi(create_app(settings).openapi())


def main(argv: list[str]) -> int:
    if "--check" in argv:
        stale = f"{OUTPUT_PATH} is stale: run scripts/export_openapi.py and commit the result"
        result = check_openapi(OUTPUT_PATH, render, missing_message=stale, stale_message=stale)
        if not result:
            print(f"{OUTPUT_PATH} is up to date")
        return result
    rendered = render()
    write_openapi(OUTPUT_PATH, rendered)
    print(f"wrote {OUTPUT_PATH} ({len(json.loads(rendered).get('paths', {}))} paths)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
