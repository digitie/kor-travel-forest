"""6개월 주소 갱신과 수동 배치 재개."""
from kortravelcommon.address_dagster import address_refresh_definitions

from app.core.config import get_settings
from app.services import runtime_settings
from app.services.address_refresh import address_source, configured, run_address_refresh

def _run(force):
    # 관리자 설정에서 바꾼 VWorld·카카오 키(DB 값이 env보다 우선)를 적용한다.
    settings = runtime_settings.refresh_sync(get_settings())
    return run_address_refresh(settings, force=force)


def _pending():
    # 관리자 설정에서 바꾼 VWorld·카카오 키(DB 값이 env보다 우선)를 적용한다.
    settings = runtime_settings.refresh_sync(get_settings())
    if not configured(settings):
        return False
    with address_source(settings) as source:
        return source.has_work(automatic=settings.address_refresh_auto_enabled)


address_refresh_job, address_refresh_sensor = address_refresh_definitions(
    project="forest", location_name="kor-travel-forest", run=_run, pending=_pending,
)
