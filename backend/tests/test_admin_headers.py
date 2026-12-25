"""관리 헤더의 새 이름과 옛 이름(규약 M8.1), 오류의 공통 `code`(M3)."""

import pytest
from fastapi.testclient import TestClient

from app.core.admin_headers import ACTOR_HEADER, LEGACY_NAMES, ROLES_HEADER, SECRET_HEADER, canonical_headers
from app.core.problems import DEFAULT_CODES, forest_problem
from app.main import create_app

TOKEN = "t" * 40
PATH = "/v1/admin/me"
OLD = {canonical: legacy for legacy, canonical in LEGACY_NAMES.items()}
VALUES = {SECRET_HEADER: TOKEN, ACTOR_HEADER: "someone", ROLES_HEADER: "viewer"}


@pytest.fixture
def client(test_settings):
    settings = test_settings.model_copy(update={"forest_admin_write_token": TOKEN, "forest_admin_roles_required": True})
    with TestClient(create_app(settings)) as value:
        yield value


def test_either_name_or_both_open_the_admin_api(client):
    old = {OLD[name]: value for name, value in VALUES.items()}
    answers = [client.get(PATH, headers=headers) for headers in (VALUES, old, {**VALUES, **old})]
    assert [answer.status_code for answer in answers] == [200, 200, 200]
    assert answers[0].json() == answers[1].json() == answers[2].json()


@pytest.mark.parametrize("name", list(VALUES))
def test_different_values_look_like_a_missing_token(client, name):
    def seen(headers):
        body = client.get(PATH, headers=headers).json()
        body.pop("request_id")
        return body

    missing = seen({})
    assert missing["status"] == 404
    assert seen({**VALUES, OLD[name]: "admin"}) == missing
    assert seen([*VALUES.items(), (name, "admin")]) == missing


def test_a_request_id_is_trusted_only_with_one_token(client):
    number = "0190a5c4-7c1a-7d3e-9a4b-2f1c0e5d8a77"
    for headers, kept in ((VALUES, True), ({OLD[SECRET_HEADER]: TOKEN}, True), ({**VALUES, OLD[SECRET_HEADER]: "x" * 40}, False)):
        response = client.get("/health", headers={**headers, "x-request-id": number})
        assert (response.headers["x-request-id"] == number) is kept


def test_other_headers_are_untouched():
    headers = [(b"accept", b"a"), (b"accept", b"b")]
    assert canonical_headers(headers) is headers
    assert canonical_headers([*headers, (b"X-Forest-Admin-Token", b"t")]) == [*headers, (SECRET_HEADER.encode(), b"t")]


def test_a_missing_route_and_a_refused_one_look_the_same(client):
    def seen(path):
        body = client.get(path).json()
        return {key: value for key, value in body.items() if key not in {"instance", "request_id", "detail"}}

    assert seen("/v1/nowhere") == seen(PATH) and seen(PATH)["code"] == "ROUTE_NOT_FOUND"


def test_every_error_has_a_code():
    for status, code in {**DEFAULT_CODES, 400: "HTTP_ERROR", 418: "HTTP_ERROR"}.items():
        assert forest_problem(status=status, detail="", instance="/")["code"] == code
    assert forest_problem(status=404, detail="", instance="/", code="PLACE_LIST_NOT_FOUND")["code"] == "PLACE_LIST_NOT_FOUND"
