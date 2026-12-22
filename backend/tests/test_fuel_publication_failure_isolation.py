"""원본 성공 이후의 파생 통계 실패·취소를 원천 장애로 바꾸지 않는다."""
import asyncio
import importlib.util
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

from app.models import ForestCollectionState
from app.services import fuel_statistics as stats
from test_fuel_statistics import seed


def test_rebuild_cleanup_rollback_does_not_expire_the_printed_values(client, test_settings):
    script = next(root / "scripts/rebuild-fuel-statistics.py"
                  for root in (Path(__file__).parents[2], Path(__file__).parents[1])
                  if (root / "scripts/rebuild-fuel-statistics.py").is_file())
    spec = importlib.util.spec_from_file_location("fuel_rebuild", script)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    stamp = datetime.now(timezone.utc)

    async def exercise():
        async with client.app.state.session_factory() as session:
            await seed(session, stamp)
            session.add(ForestCollectionState(source=stats.OPINET, last_success_at=stamp, updated_at=stamp))
            await session.commit()
        with patch.object(module, "get_settings", return_value=test_settings), patch.object(
            stats, "prune_fuel_statistics", side_effect=RuntimeError("temporary cleanup failure")
        ), patch("builtins.print") as output:
            await module.rebuild()
            (message,), = [call.args for call in output.call_args_list]
            assert message.startswith(f"{stats.OPINET}: 공개 통계 ")
    asyncio.run(exercise())
