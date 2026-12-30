"""관리자 계정이 여럿일 때 백엔드가 나누는 것: 쓰기 권한, 동작 기록의 이름, 기록을 볼 수 있는 범위."""

from __future__ import annotations

import asyncio
from pathlib import Path
from uuid import uuid4

from fastapi.routing import iter_route_contexts
from fastapi.testclient import TestClient
from kortravelcommon.ops.live import SCOPE_AUDIT
from sqlalchemy import text

from app.core import admin_roles, ops_console, ops_live
from app.core.config import Settings
from app.core.ops_actions import ADMIN_ACTIONS
from app.main import create_app
from test_ops_rest import PG_URL, TOKEN, needs_pg, settings

#: 쓰기 API와 최소 역할. 새 쓰기 API는 누가 쓸 수 있는지 정해 여기에 더한다.
WRITES = {
    ("POST", "/v1/admin/api-checks/{check_id}"): "admin",
    ("PATCH", "/v1/admin/settings"): "admin",
    ("POST", "/v1/admin/public-api-keys"): "admin",
    ("PATCH", "/v1/admin/public-api-keys/{key_id}"): "admin",
    ("DELETE", "/v1/admin/public-api-keys/{key_id}"): "admin",
    ("POST", "/v1/admin/backups"): "admin",
    ("POST", "/v1/admin/backups/restore"): "admin",
    ("POST", "/v1/admin/auth-events"): None,  # 로그인하기 전의 기록이라 토큰만 본다.
    ("POST", "/v1/ops/actions"): "operator",
    ("POST", "/v1/ops/actions/{action_id}/recover"): "operator",
}
OPERATOR_ACTIONS = {
    "job.launch", "run.cancel", "run.reexecute", "schedule.start", "schedule.stop", "sensor.start", "sensor.stop",
    "failure.ack", "failure.mute", "failure.unmute",
}


def test_every_write_api_has_a_role(tmp_path: Path) -> None:
    app = create_app(Settings(_env_file=None, database_url=f"sqlite+aiosqlite:///{tmp_path / 'a.db'}"))
    found = {
        (method, route.path)
        for route in iter_route_contexts(app.routes)
        for method in (route.methods or set()) - {"GET", "HEAD", "OPTIONS"}
    }
    assert found == set(WRITES)
    for (method, path), role in WRITES.items():
        assert admin_roles.required_role(method, path.replace("{check_id}", "database").replace(
            "{action_id}", str(uuid4()))) == role, (method, path)


def test_operator_actions_are_listed() -> None:
    operator = {name for name in ADMIN_ACTIONS if admin_roles.OPS_ACTION_ROLES.get(name, "admin") == "operator"}
    assert operator == OPERATOR_ACTIONS


def account(name: str, roles: str, token: str = TOKEN) -> dict[str, str]:
    """관리 화면 서버가 로그인한 계정마다 싣는 헤더."""
    return {"X-Forest-Admin-Token": token, "X-Forest-Admin-Actor": name.encode().hex(),
            "X-Forest-Admin-Actor-Name": name, "X-Forest-Admin-Roles": roles}


def test_rejected_admin_headers_do_not_fall_back_to_the_service_key(tmp_path: Path) -> None:
    key = uuid4().hex + uuid4().hex
    app = create_app(Settings(_env_file=None, database_url=f"sqlite+aiosqlite:///{tmp_path / 'b.db'}",
                              forest_admin_write_token=TOKEN, forest_service_export_token=key))
    service = {"Authorization": f"Bearer {key}"}
    with TestClient(app) as client:
        for path in ("/v1/admin/me", "/v1/admin/settings", "/v1/ops/capabilities"):
            assert client.get(path, headers=service).status_code == 404
            assert client.get(path, headers={**service, **account("first", "admin", "w" * 40)}).status_code == 404


@needs_pg
def test_actions_keep_the_name_of_each_account() -> None:
    first, second = f"first-{uuid4().hex[:8]}", f"second-{uuid4().hex[:8]}"
    signatures = {first: f"sig-{uuid4()}", second: f"sig-{uuid4()}"}

    async def seed() -> None:
        engine = ops_console.telemetry_engine(PG_URL)
        try:
            async with engine.begin() as conn:
                await conn.execute(text(
                    "INSERT INTO ops_console.ops_failure_signature (signature, components, job_keys, first_seen_at, "
                    "last_seen_at, count_total, last_run_id, state) "
                    "VALUES (:s, '{}', '{}', now(), now(), 1, 'run', 'open')"), [{"s": s} for s in signatures.values()])
        finally:
            await engine.dispose()

    asyncio.run(seed())
    owner, operator = account(first, "admin,operator"), account(second, "operator")
    with TestClient(create_app(settings(PG_URL))) as client:
        ids = {}
        for name, headers in ((first, owner), (second, operator)):
            ids[name] = str(uuid4())
            done = client.post("/v1/ops/actions", headers={**headers, "Idempotency-Key": ids[name]}, json={
                "action": "failure.ack", "target": {"kind": "signature", "id": signatures[name]}})
            assert done.json()["data"]["effect"] is None, done.text  # 이름만 있으면 싣지 않는다.
            seen = client.get(f"/v1/ops/failures/{signatures[name]}", headers=headers).json()["data"]["signature"]
            assert seen["ack"]["by"] == name

        def audit(headers: dict[str, str], query: str) -> str:
            rows = client.get("/v1/ops/logs/console", params={"source": "audit", "q": query}, headers=headers)
            listed = client.get("/v1/ops/logs", params={"source": "audit", "q": query}, headers=headers)
            assert rows.status_code == listed.status_code == 200
            assert len(rows.json()["data"]["items"]) == len(listed.json()["data"]["items"])
            return rows.text + listed.text

        # 관리자는 두 계정의 기록을, 운영자는 자기 기록만 본다.
        assert first in audit(owner, signatures[first]) and second in audit(owner, signatures[second])
        assert second in audit(operator, signatures[second])
        assert first not in audit(operator, signatures[first])
        # 관리자는 남의 동작을 읽기만 하고 이어받지 못한다. 운영자에게는 남의 동작이 없는 것과 같다.
        shown = client.get(f"/v1/ops/actions/{ids[second]}", headers=owner)
        assert shown.status_code == 200, shown.text
        assert (shown.json()["data"]["read_only"], shown.json()["data"]["actor_name"]) == (True, second)
        assert client.post(f"/v1/ops/actions/{ids[second]}/recover", headers=owner, json={}).status_code == 404
        assert client.get(f"/v1/ops/actions/{ids[first]}", headers=operator).status_code == 404


@needs_pg
def test_operator_cannot_widen_an_action_through_the_body() -> None:
    """경로와 동작 이름이 허용돼도 본문으로 강제 옵션, 실행 설정, 태그, 작업자 이름을 넣을 수 없다."""
    name = f"operator-{uuid4().hex[:8]}"
    headers = account(name, "operator")
    launch = {"action": "job.launch", "target": {"kind": "job", "id": "arboretum_collection_job"}, "reason": "본문 권한 시험"}
    run = {"kind": "run", "id": str(uuid4())}
    schedule = {"kind": "schedule", "id": "arboretum_collection_schedule"}
    with TestClient(create_app(settings(PG_URL))) as client:
        def send(body: dict) -> tuple[int, str]:
            answer = client.post("/v1/ops/actions", headers={**headers, "Idempotency-Key": str(uuid4())}, json=body)
            return answer.status_code, answer.json().get("code", "")

        for params in ({"force": True}, {"run_config": {"ops": {}}}, {"tags": {"dagster/priority": "9"}},
                       {"actor": "admin"}):
            assert send({**launch, "params": params}) == (422, "BAD_PARAMS"), params
            assert send({"action": "run.reexecute", "target": run, "params": params}) == (422, "BAD_PARAMS"), params
        assert send({**launch, "dry_run": True}) == (422, "DRY_RUN_UNSUPPORTED")
        for field, value in (("actor", "admin"), ("actor_name", "admin"), ("run_config", {}), ("tags", {}), ("force", True)):
            assert send({**launch, field: value})[0] == 422, field
        # 강제 종료와 수집 주기는 확인 문구나 사유를 맞게 보내도 관리자만 한다.
        assert send({"action": "run.force_terminate", "target": run, "reason": "본문 권한 시험",
                     "confirm_text": run["id"][:8]}) == (403, "FORBIDDEN")
        for action, params in (("schedule.set_cron", {"cron": "0 3 1 * *"}), ("schedule.clear_cron", {})):
            assert send({"action": action, "target": schedule, "reason": "본문 권한 시험", "params": params}) == (403, "FORBIDDEN")
        restore = client.post("/v1/admin/backups/restore", headers=headers, files={"file": ("a.dump", b"PGDMP")})
        assert restore.status_code == 403
        assert name not in client.get("/v1/ops/logs/console", params={"source": "audit", "q": name}, headers=headers).text


def test_only_admins_read_every_account_and_nobody_gets_live_audit(tmp_path: Path) -> None:
    config = Settings(_env_file=None, database_url=f"sqlite+aiosqlite:///{tmp_path / 'a.db'}")

    def access(roles: set[str]):
        caller = ops_live.AdminPrincipal(sub="me", scopes=ops_live.ADMIN_SCOPES, roles=frozenset(roles), name="이름")
        return ops_live.action_access(config, caller)

    assert access({"admin"}).audit_actor is None
    assert access({"admin", "operator"}).audit_actor is None
    assert access({"operator"}).audit_actor == "me"
    assert access(set()).audit_actor == "me"
    # 동작 기록의 실시간 알림을 받는 권한은 관리자의 ticket에도 넣지 않는다. 구독하는 화면이 없다.
    assert SCOPE_AUDIT not in ops_live.ADMIN_SCOPES
