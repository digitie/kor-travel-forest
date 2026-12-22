"""인증 이벤트와 설정 API의 기존 입력·응답 경계를 유지한다."""

import pytest
from app.core.ops_models import OpsTimelineItem
from app.schemas import AuthEventCreate, AuthEventRecord, SecretStatus
from kortravelcommon.settings import AuthEventOutcome, AuthEventType
from pydantic import ValidationError


def test_auth_event_contract() -> None:
    for model in (AuthEventRecord, AuthEventCreate):
        assert model.model_fields["type"].annotation == AuthEventType
        assert model.model_fields["outcome"].annotation == AuthEventOutcome
    assert AuthEventCreate(type="logout", outcome="failure").client is None
    for bad in ({"outcome": "denied"}, {"type": "refresh"}, {"password": "x"}):
        with pytest.raises(ValidationError):
            AuthEventCreate.model_validate(
                {"type": "login", "outcome": "success", **bad}
            )


def test_wire_id_and_status_errors() -> None:
    props = AuthEventRecord.model_json_schema()["properties"]
    assert props["id"]["type"] == "string"
    assert SecretStatus(configured=True, error="SECRET_KEY_MISSING").hint is None
    with pytest.raises(ValidationError):
        SecretStatus.model_validate({"configured": True, "error": "UNKNOWN"})
    props = OpsTimelineItem.model_json_schema()["properties"]
    assert props["kind"]["enum"] == ["request", "call", "log", "action", "run_event"]
    assert props["level"]["anyOf"][0] == {"type": "string"}
