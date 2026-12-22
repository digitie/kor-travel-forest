"""관리자 설정 화면의 provider 키 런타임 덮어쓰기와 관리 화면 로그인 기록.

정본 규칙(소유자 결정 2026-12-17, kor-travel-concierge `settings_service`와 같은 모양):

- 실효 키 = `runtime_settings`에 값이 있으면 그 값, 없으면 env(`Settings`) 값이다. 허용 목록(`PROVIDER_KEYS`) 밖의 키는
  쓰지도 읽지도 않는다.
- 소비자(API 서비스·Dagster op·수집 서비스)는 모두 `Settings` 객체의 필드를 호출 시점에 읽는다. 그래서 덮어쓰기는 그
  `Settings` 객체의 provider 키 필드를 제자리에서 바꾸는 방식으로 적용한다 — 같은 객체를 잡은 모든 소비자가 재시작
  없이 새 값을 본다. env 원래 값은 처음 적용할 때 따로 보관해 DB 값이 지워지면 되돌린다.
- API는 기동 때와 `REFRESH_TTL_SECONDS`마다(그리고 설정 PATCH 직후 즉시) 다시 읽는다. Dagster op은 `refresh_sync`로
  op 시작 때 읽는다(같은 프로세스 안에서는 `REFRESH_TTL_SECONDS` 동안 다시 읽지 않는다).
- 읽기에 실패하면(표 없음·DB 일시 불가) 마지막으로 적용한 값을 그대로 둔다. 한 번도 읽지 못했으면 env로 넘어가지 않는다
  (AC-16 — 저장한 키가 있을 수 있으므로 env가 몰래 대신하지 않는다): API는 provider 키를 모두 비운 채 다음 확인을
  기다리고(`fail_closed`), Dagster op은 `ProviderKeysUnavailable`로 실패한다(다음 실행에서 다시 읽는다). 읽을 수 없어 빈 키는
  표본(fixture) client로도 대신하지 않는다(`sample_clients_allowed`).
- 응답·감사에는 비밀 원문을 내지 않는다: 상태는 `configured` + 짧은 `hint`(끝 4자, 12자 미만이면 null), 감사는 `[REDACTED]`(common 1.7.0 규칙).
- DB에는 암호문만 둔다(`runtime_settings.ciphertext`, 공용 `kortravelcommon.secrets.SecretCipher` — common AC-16).
  key는 env `FOREST_CREDENTIAL_ENCRYPTION_KEY`(`credential_key_env_name("FOREST_")`, `Settings`가 `.env`로도 받으므로
  `SecretCipher.from_value`)다. key가 없으면 쓰기는 503 `SECRET_KEY_MISSING`이고 상태 조회는 저장 때 남긴 힌트로 답한다.
  틀린 key 목록은 `Settings` 검증에서 기동을 막는다.
- 저장값을 읽지 못하면(key 없음·다른 key) 그 키는 env로 넘어가지 않고 비운다(AC-16 — 관리 화면 값을 env가 몰래 대신하지
  않는다). 상태 응답은 공용 `SecretStatus.unreadable`(`error` = `SECRET_KEY_MISSING`·`SECRET_DECRYPT_FAILED`)로 알린다
  (값·암호문은 싣지 않는다).
"""

from __future__ import annotations

import asyncio
import logging
import re
import time
import weakref
from collections.abc import Awaitable, Callable, Iterable, Mapping
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any, Literal

from kortravelcommon.secrets import (
    SECRET_DECRYPT_FAILED,
    SECRET_KEY_MISSING,
    SecretCipher,
    SecretDecryptError,
    SecretKeyMissing,
    credential_key_env_name,
)
from kortravelcommon.settings import REDACTED, SecretStatus, redact_secrets, secret_hint  # noqa: F401 — 시험 기준값
from pydantic import SecretStr
from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.core.time_utils import now_utc, serialize_utc
from app.models import AdminAuthEvent, RuntimeSetting, RuntimeSettingAudit

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class ProviderKey:
    name: str
    label: str
    env_var: str


#: 관리 화면에서 상태를 보고 바꿀 수 있는 provider 키(허용 목록). 순서는 화면 순서다.
#: `PUBLIC_PARKING_SERVICE_KEY`는 어느 수집기도 읽지 않아(공영주차장 파일 API는 키 없이 받는다) 넣지 않는다.
#: `FOREST_FUEL_MCP_VWORLD_BROWSER_KEY`는 브라우저에 실리는 공개 키라 서버 비밀 키 설정과 섞지 않는다.
PROVIDER_KEYS: tuple[ProviderKey, ...] = (
    ProviderKey("data_go_kr_service_key",
                "공공데이터포털 공통 서비스 키 — 공항 주차·비행편·공휴일·TAGO 버스·철도·해운·휴게소 기준정보",
                "DATA_GO_KR_SERVICE_KEY"),
    ProviderKey("kex_ex_api_key", "한국도로공사 고속도로 공공데이터 키 — 소통·돌발·휴게소 먹거리·휴게소 유가", "KEX_EX_API_KEY"),
    ProviderKey("kric_service_key", "철도산업정보센터(KRIC) 키 — 도시철도 예정 시간표", "KRIC_SERVICE_KEY"),
    ProviderKey("vworld_api_key", "VWorld 키 — 항구·버스터미널 위치, 주소 보강", "VWORLD_API_KEY"),
    ProviderKey("kakao_rest_api_key", "카카오 로컬 REST 키 — 장소 위치·주소 보강", "KAKAO_REST_API_KEY"),
    ProviderKey("openai_api_key", "OpenAI 키 — 휴게소 추천 메뉴 월간 작업", "OPENAI_API_KEY"),
)
PROVIDER_KEY_NAMES = frozenset(key.name for key in PROVIDER_KEYS)
#: 저장할 수 있는 키 값: 공백·제어 문자 없는 출력 가능 ASCII 8~1024자(URL 인코딩된 data.go.kr 키 포함).
SECRET_VALUE = re.compile(r"[!-~]{8,1024}")
#: 같은 프로세스에서 DB 값을 다시 읽는 간격(초).
REFRESH_TTL_SECONDS = 30.0
#: Dagster op 시작 때 DB 값을 읽는 상한(초). 넘으면 마지막 값(처음이면 env)으로 진행한다.
SYNC_REFRESH_TIMEOUT_SECONDS = 5

Source = Literal["db", "env", "none"]
#: 관리 설정 env 접두 — 세션 역할(`FOREST_ADMIN_SESSION_ROLES` = `roles_env_name("FOREST_")`)과 같다.
ENV_PREFIX = "FOREST_"
#: provider 키 암호화 key env(`FOREST_CREDENTIAL_ENCRYPTION_KEY`). 값은 쉼표로 구분한 Fernet key 목록(첫 key로 암호화).
CREDENTIAL_KEY_ENV = credential_key_env_name(ENV_PREFIX)


class ProviderKeysUnavailable(RuntimeError):
    """provider 키 설정(DB)을 한 번도 읽지 못했다. env 키로 대신하지 않는다(AC-16). 원인 원문은 싣지 않는다."""


@dataclass(slots=True)
class _State:
    # 평문 키를 담는 필드는 repr에서 뺀다(오류 보고기가 지역 변수를 찍어도 값이 나가지 않게).
    env: dict[str, str | None] = field(repr=False)
    checked_at: float | None = None
    overrides: dict[str, str] = field(default_factory=dict, repr=False)
    #: 이 프로세스에서 한 번이라도 적용한 값(교체된 옛 키를 쥔 client가 남아 있어도 계속 가린다).
    seen: set[str] = field(default_factory=set, repr=False)
    #: DB 값을 한 번이라도 읽어 적용했는가. False면 env로 대신하지 않는다.
    loaded: bool = False
    #: `fail_closed`가 키를 비웠다(아직 한 번도 못 읽음).
    blanked: bool = False
    #: 같은 event loop의 주기 확인과 PATCH 직후 확인이 겹쳐 옛 스냅숏이 새 값을 덮지 않게 순서를 세운다. lock은 loop마다
    #: 따로 둔다 — Dagster 동기 경로는 호출마다 `asyncio.run`으로 새 loop를 만든다(다른 loop에 묶인 lock 오류 방지).
    locks: weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, asyncio.Lock] = field(
        default_factory=weakref.WeakKeyDictionary)
    #: 저장 key(`Settings.forest_credential_encryption_key`)로 만든 공용 cipher. None이면 쓰기 503·DB 값 무시.
    cipher: SecretCipher | None = None
    #: 마지막 확인에서 저장값을 읽지 못한 키와 사유. 이 키는 env로 넘어가지 않고 비어 있다.
    unreadable: dict[str, str] = field(default_factory=dict)


def _plain(value: Any) -> str | None:
    if isinstance(value, SecretStr):
        value = value.get_secret_value()
    return value or None


def _state(settings: Settings) -> _State:
    state = settings._provider_key_state
    if state is None:
        # 처음 적용하기 전의 필드 값이 env(·생성자 인자) 값이다.
        state = _State(env={key.name: _plain(getattr(settings, key.name)) for key in PROVIDER_KEYS},
                       cipher=_cipher_from_settings(settings))
        settings._provider_key_state = state
    return state


def _cipher_from_settings(settings: Settings) -> SecretCipher | None:
    """key 해석은 공용 `SecretCipher.from_value`가 한다. 틀린 목록은 `Settings` 검증에서 이미 막혔다(여기서도 예외)."""
    return SecretCipher.from_value(_plain(settings.forest_credential_encryption_key), required=False,
                                   env_name=CREDENTIAL_KEY_ENV)


def cipher(settings: Settings) -> SecretCipher | None:
    """provider 키 저장용 cipher. None이면 key 없음·틀림이다(쓰기 503 `SECRET_KEY_MISSING`)."""
    return _state(settings).cipher if isinstance(settings, Settings) else None


def env_value(settings: Settings, name: str) -> str | None:
    return _state(settings).env[name]


def secret_values(settings: Settings) -> tuple[str, ...]:
    """가림 대상: env 원래 값과 지금 적용된 값(DB 덮어쓰기 포함) 모두. `Settings`가 아닌 대역은 빈 목록이다."""
    if not isinstance(settings, Settings):
        return ()
    state = _state(settings)
    values = {value for value in state.env.values() if value} | state.seen
    values.update(value for value in (_plain(getattr(settings, key.name)) for key in PROVIDER_KEYS) if value)
    return tuple(sorted(values))


def apply_overrides(
    settings: Settings, overrides: Mapping[str, str], unreadable: Mapping[str, str] | None = None,
) -> set[str]:
    """DB 값(없으면 env 값)을 `settings`의 provider 키 필드에 제자리 적용하고 실효 값이 바뀐 키 이름을 돌려준다.

    `unreadable`(저장값을 읽지 못한 키 → 사유)의 키는 env로 넘어가지 않고 비운다(AC-16).
    """
    state = _state(settings)
    state.overrides = {name: value for name, value in overrides.items() if name in PROVIDER_KEY_NAMES and value}
    state.unreadable = {name: code for name, code in (unreadable or {}).items() if name in PROVIDER_KEY_NAMES}
    state.seen.update(state.overrides.values())
    changed: set[str] = set()
    for key in PROVIDER_KEYS:
        value = None if key.name in state.unreadable else (state.overrides.get(key.name) or state.env[key.name])
        if _plain(getattr(settings, key.name)) == value:
            continue
        setattr(settings, key.name, SecretStr(value) if key.name == "openai_api_key" and value else value)
        changed.add(key.name)
    return changed


async def load_overrides(
    session: AsyncSession, secret_cipher: SecretCipher | None,
) -> tuple[dict[str, str], dict[str, str]]:
    """DB 암호문을 복호화한 provider 키와, 읽지 못한 키 → 사유(`SECRET_KEY_MISSING`·`SECRET_DECRYPT_FAILED`)."""
    rows = await session.execute(
        select(RuntimeSetting.key, RuntimeSetting.ciphertext).where(RuntimeSetting.key.in_(sorted(PROVIDER_KEY_NAMES)))
    )
    overrides: dict[str, str] = {}
    unreadable: dict[str, str] = {}
    for key, token in rows:
        if secret_cipher is None:
            unreadable[key] = SECRET_KEY_MISSING
            continue
        try:
            value = secret_cipher.decrypt(token)
        except SecretDecryptError:
            unreadable[key] = SECRET_DECRYPT_FAILED
            continue
        if SECRET_VALUE.fullmatch(value):
            overrides[key] = value
        else:
            unreadable[key] = SECRET_DECRYPT_FAILED
    if unreadable:
        # 이름과 사유만 남긴다(암호문·평문은 로그에 싣지 않는다).
        logger.warning("provider_key_unreadable %s",
                       " ".join(f"{key}={code}" for key, code in sorted(unreadable.items())))
    return overrides, unreadable


async def refresh(
    settings: Settings, session_factory: async_sessionmaker[AsyncSession], *, force: bool = False,
) -> set[str]:
    """TTL이 지났거나 `force`면 DB 값을 다시 읽어 적용한다. 읽기 실패는 호출자에게 올린다(마지막 값 유지)."""
    state = _state(settings)
    if not force and state.checked_at is not None and time.monotonic() - state.checked_at < REFRESH_TTL_SECONDS:
        return set()
    # 읽기와 적용을 한 단위로 묶는다: 먼저 시작한 읽기(커밋 전 스냅숏)가 나중 읽기의 결과를 덮지 못한다.
    loop = asyncio.get_running_loop()
    lock = state.locks.get(loop)
    if lock is None:
        lock = state.locks[loop] = asyncio.Lock()
    async with lock:
        async with session_factory() as session:
            overrides, unreadable = await load_overrides(session, state.cipher)
        state.checked_at = time.monotonic()
        changed = apply_overrides(settings, overrides, unreadable)
        state.loaded = True
        state.blanked = False
        return changed


def loaded(settings: Settings) -> bool:
    """DB 값을 한 번이라도 읽어 적용했는가(`Settings`가 아닌 대역은 True)."""
    return _state(settings).loaded if isinstance(settings, Settings) else True


def fail_closed(settings: Settings) -> None:
    """아직 DB 값을 읽지 못했으면 provider 키 필드를 모두 비운다(env로 대신하지 않는다, AC-16).

    다음 확인이 성공하면 `apply_overrides`가 실효 값(DB, 없으면 env)으로 다시 채운다. 이미 읽은 적이 있으면 마지막 값을 둔다.
    """
    if not isinstance(settings, Settings):
        return
    state = _state(settings)
    if state.loaded:
        return
    state.blanked = True
    for key in PROVIDER_KEYS:
        if getattr(settings, key.name) is not None:
            setattr(settings, key.name, None)


def withheld(settings: Settings) -> bool:
    """비어 있는 provider 키가 '설정 없음'이 아니라 '읽을 수 없음'인가(아직 못 읽어 비움, 저장값 복호화 불가).

    이때는 표본(fixture) client로도 대신하지 않는다 — 가짜 자료가 실자료 자리에 들어가지 않게(AC-16의 "몰래 바꾸지 않는다").
    어느 키 하나라도 읽을 수 없으면 True다(예: OpenAI 키만 읽을 수 없어도 공공데이터 표본을 막는다) — 일부러 안전한 쪽이다.
    """
    if not isinstance(settings, Settings):
        return False
    state = settings._provider_key_state
    if state is None:
        return False
    return (state.blanked and not state.loaded) or bool(state.unreadable)


def sample_clients_allowed(settings: Settings) -> bool:
    """키가 없을 때 표본 client를 써도 되는가(`use_sample_client_when_no_key` + 키를 읽을 수 없는 상태가 아님)."""
    return bool(settings.use_sample_client_when_no_key) and not withheld(settings)


async def _refresh_from_database(settings: Settings) -> set[str]:
    from app.db.session import create_engine_and_session_factory

    engine, factory = create_engine_and_session_factory(
        settings.database_url, collector=True, statement_timeout_seconds=SYNC_REFRESH_TIMEOUT_SECONDS,
    )
    try:
        async with asyncio.timeout(SYNC_REFRESH_TIMEOUT_SECONDS * 2):
            return await refresh(settings, factory, force=True)
    finally:
        await engine.dispose()


def refresh_sync(
    settings: Settings, *, loader: Callable[[Settings], Awaitable[set[str]]] | None = None,
) -> Settings:
    """Dagster op·sensor(동기 문맥)용. TTL 안이거나 이미 event loop 안이면 마지막 값 그대로 돌려준다.

    한 번도 읽지 못했는데 읽기가 실패했거나 읽을 수 없는 문맥(실행 중인 loop)이면 `ProviderKeysUnavailable`이다 — env 키로
    수집하지 않는다(AC-16). 그 op은 실패하고 다음 실행(또는 Dagster 재실행)에서 다시 읽는다. 한 번 읽은 뒤의 실패는 마지막 값을 유지한다.

    기본 loader는 PostgreSQL에서만 읽는다(운영 경로). SQLite 등 다른 URL은 env 값 그대로다. `Settings`가 아닌 대역(시험의
    간이 객체)은 그대로 돌려준다.
    """
    if not isinstance(settings, Settings):
        return settings
    state = _state(settings)
    if state.checked_at is not None and time.monotonic() - state.checked_at < REFRESH_TTL_SECONDS:
        return settings
    if loader is None:
        if not settings.database_url.startswith(("postgres://", "postgresql")):
            return settings
        loader = _refresh_from_database
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        pass
    else:
        # 실행 중인 loop를 막을 수 없다 — 다음 동기 호출에서 읽는다. 한 번도 읽지 못했으면 env로 진행하지 않는다.
        if not state.loaded:
            fail_closed(settings)
            raise ProviderKeysUnavailable("provider 키 설정을 아직 읽지 못했습니다(실행 중인 event loop).")
        return settings
    try:
        asyncio.run(loader(settings))
    except Exception as exc:  # noqa: BLE001 — 한 번 읽은 뒤의 실패는 마지막 값을 유지한다.
        state.checked_at = time.monotonic()
        logger.warning("provider_key_refresh_failed error=%s", type(exc).__name__)
        if not state.loaded:
            fail_closed(settings)
            state.checked_at = None  # 다음 op이 바로 다시 읽는다
            raise ProviderKeysUnavailable(
                f"provider 키 설정을 읽지 못했습니다({type(exc).__name__}). env 키로 대신하지 않습니다.") from None
    return settings


# --- 관리 화면 상태·쓰기 -----------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class ProviderKeyStatus:
    key: ProviderKey
    source: Source
    #: 공용 상태(설정 여부·힌트, 저장값을 읽지 못하면 `error`). 값·암호문은 담지 않는다.
    status: SecretStatus
    updated_at: datetime | None
    updated_by: str | None


async def provider_key_statuses(session: AsyncSession, settings: Settings) -> list[ProviderKeyStatus]:
    """DB 행을 바로 읽어(캐시 아님) 키마다 출처와 마스킹 상태를 만든다. 복호화하지 않는다(저장 때 남긴 힌트, AC-16).

    저장값이 있으면 출처는 db다. 읽지 못하면(key 없음·다른 key) `SecretStatus.unreadable`로 알린다 — 그 키는 env로 넘어가지
    않는다.
    """
    state = _state(settings)
    rows = {
        row.key: row for row in (await session.scalars(
            select(RuntimeSetting).where(RuntimeSetting.key.in_(sorted(PROVIDER_KEY_NAMES)))
        )).all()
    }
    statuses = []
    for key in PROVIDER_KEYS:
        row = rows.get(key.name)
        env = (env_value(settings, key.name) or "").strip() or None
        source: Source
        if row is not None:
            source = "db"
            error = SECRET_KEY_MISSING if state.cipher is None else state.unreadable.get(key.name)
            # 힌트는 저장 때 공용 규칙으로 만든 끝 4자다. 손으로 고친 값 등 형식이 틀리면 싣지 않는다(500 대신).
            hint = row.hint if row.hint and len(row.hint) <= 4 else None
            status = SecretStatus.unreadable(error, hint=hint) if error else SecretStatus(True, hint)
        elif env:
            source, status = "env", SecretStatus.from_value(env)
        else:
            source, status = "none", SecretStatus(False)
        statuses.append(ProviderKeyStatus(
            key=key, source=source, status=status,
            updated_at=serialize_utc(row.updated_at) if row is not None else None,
            updated_by=row.updated_by if row is not None else None,
        ))
    return statuses


class InvalidSettingsUpdate(ValueError):
    """허용 목록 밖의 키·형식이 틀린 값·같은 키의 저장과 지우기를 함께 요청함."""


def normalize_update(values: Mapping[str, str | None], clear: Iterable[str]) -> tuple[dict[str, str], list[str]]:
    """빈 값은 '유지'(건너뜀)다. 저장할 값과 지울 키를 검증해 돌려준다(검증 실패면 아무것도 쓰지 않는다)."""
    clear_keys = sorted(set(clear))
    unknown = sorted((set(values) | set(clear_keys)) - PROVIDER_KEY_NAMES)
    if unknown:
        raise InvalidSettingsUpdate(f"지원하지 않는 설정 키: {', '.join(unknown)}")
    writes: dict[str, str] = {}
    for name, raw in values.items():
        value = (raw or "").strip()
        if not value:
            continue  # 빈 비밀 값 = 기존 값 유지
        if not SECRET_VALUE.fullmatch(value):
            raise InvalidSettingsUpdate(f"{name}: 키는 공백 없는 출력 가능 ASCII 8~1024자여야 합니다.")
        writes[name] = value
    both = sorted(set(writes) & set(clear_keys))
    if both:
        raise InvalidSettingsUpdate(f"같은 키를 저장하면서 지울 수 없습니다: {', '.join(both)}")
    return writes, clear_keys


async def update_provider_keys(
    session: AsyncSession, *, secret_cipher: SecretCipher | None, writes: Mapping[str, str], clear: Iterable[str],
    actor: str | None,
) -> None:
    """검증된 저장·지우기를 한 transaction으로 쓰고 마스킹한 감사 한 줄을 남긴다(commit은 여기서 한다).

    값은 공용 `SecretCipher`로 암호화해 `ciphertext`에만 쓰고, 상태 표시용 힌트(`secret_hint`)를 함께 남긴다. key가 없으면
    값 저장을 `SecretKeyMissing`으로 거절한다(아무것도 쓰지 않는다 — 평문 대체 없음). 지우기는 env로 되돌리는 길이라 받는다.
    """
    if writes and secret_cipher is None:
        raise SecretKeyMissing(CREDENTIAL_KEY_ENV)
    clear_keys = sorted(clear)
    at = now_utc()
    if writes:
        assert secret_cipher is not None
        insert = pg_insert if session.get_bind().dialect.name == "postgresql" else sqlite_insert
        statement = insert(RuntimeSetting).values([
            # 상태 힌트는 공용 `SecretStatus.from_value`로 저장 때 만든다(조회는 복호화하지 않는다).
            {"key": name, "ciphertext": secret_cipher.encrypt(value), "hint": SecretStatus.from_value(value).hint,
             "updated_at": at, "updated_by": actor}
            for name, value in sorted(writes.items())
        ])
        await session.execute(statement.on_conflict_do_update(
            index_elements=[RuntimeSetting.key],
            set_={"ciphertext": statement.excluded.ciphertext, "hint": statement.excluded.hint,
                  "updated_at": statement.excluded.updated_at, "updated_by": statement.excluded.updated_by},
        ))
    if clear_keys:
        await session.execute(delete(RuntimeSetting).where(RuntimeSetting.key.in_(clear_keys)))
    if writes or clear_keys:
        session.add(RuntimeSettingAudit(
            at=at, actor=actor, action="settings.update",
            # 정본 가림 규칙(`redact_secrets`)에 허용 목록 키를 더해 값 자리를 `[REDACTED]`로 바꾼다.
            payload=redact_secrets({"provider_keys": dict(sorted(writes.items())), "cleared": clear_keys},
                                   sorted(PROVIDER_KEY_NAMES)),
        ))
    await session.commit()
    if writes or clear_keys:
        logger.info("runtime_settings_updated set=%s cleared=%s", ",".join(sorted(writes)) or "-",
                    ",".join(clear_keys) or "-")


async def rotate_provider_keys(session: AsyncSession, secret_cipher: SecretCipher) -> int:
    """저장된 암호문을 첫 key로 다시 암호화한다(AC-16 key 교체 ③단계).

    순서: ① 새 key를 맨 뒤에 더해 모든 프로세스(API·Dagster)에 배포 → ② 새 key를 맨 앞으로 옮겨 배포 → ③ 이 함수
    (`python -m app.services.runtime_settings rotate`) → ④ 옛 key 제거.

    어느 key로도 풀리지 않는 행이 있으면 아무것도 바꾸지 않고 `SecretDecryptError`다. 바꾼 행 수를 돌려준다.
    """
    rows = list((await session.scalars(select(RuntimeSetting).with_for_update())).all())
    rotated = [(row, secret_cipher.rotate(row.ciphertext)) for row in rows]
    for row, token in rotated:
        row.ciphertext = token
    await session.commit()
    if rotated:
        logger.info("provider_keys_rotated count=%d", len(rotated))
    return len(rotated)


async def _rotate_main() -> int:
    from app.core.config import get_settings
    from app.db.session import create_engine_and_session_factory

    settings = get_settings()
    secret_cipher = cipher(settings)
    if secret_cipher is None:
        raise SecretKeyMissing(CREDENTIAL_KEY_ENV)
    engine, factory = create_engine_and_session_factory(settings.database_url, collector=True)
    try:
        async with factory() as session:
            return await rotate_provider_keys(session, secret_cipher)
    finally:
        await engine.dispose()


# --- 관리 화면 로그인 기록 ---------------------------------------------------------------------

AUTH_EVENT_PAGE_MAX = 200


async def record_auth_event(
    session: AsyncSession, *, event_type: str, outcome: str, username: str | None, reason: str | None,
    client: str | None, retention_days: int | None = None,
) -> AdminAuthEvent:
    at = now_utc()
    event = AdminAuthEvent(at=at, event_type=event_type, outcome=outcome, username=username or None,
                           reason=reason or None, client=client or None)
    session.add(event)
    if retention_days:
        # 보존 기간이 지난 기록은 쓰는 김에 지운다(`ix_admin_auth_events_at`). 별도 job 없이도 표가 끝없이 자라지 않는다.
        await session.execute(delete(AdminAuthEvent).where(AdminAuthEvent.at < at - timedelta(days=retention_days)))
    await session.commit()
    return event


async def list_auth_events(
    session: AsyncSession, *, limit: int, before_id: int | None,
) -> tuple[list[AdminAuthEvent], int | None]:
    """최신순(id 역순) 한 쪽과 다음 쪽 커서(`before_id`). 더 없으면 커서는 None이다."""
    query = select(AdminAuthEvent).order_by(AdminAuthEvent.id.desc()).limit(limit + 1)
    if before_id is not None:
        query = query.where(AdminAuthEvent.id < before_id)
    rows = list((await session.scalars(query)).all())
    more = len(rows) > limit
    rows = rows[:limit]
    return rows, (rows[-1].id if more and rows else None)


if __name__ == "__main__":  # `python -m app.services.runtime_settings rotate` — key 교체 뒤 저장값 재암호화
    import sys

    if sys.argv[1:] != ["rotate"]:
        raise SystemExit("usage: python -m app.services.runtime_settings rotate")
    print(f"rotated={asyncio.run(_rotate_main())}")
