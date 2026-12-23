"""장소에 덧붙이는 것: 추천 명단, 관광사진, 같은 곳의 kor-travel-map 번호.

kor-travel-map에서 숲·산을 지우기 전에 옮겨 온 것이다(2026-12-23 소유자). 정본은 저장소의 `app/services/place_extras.json`이고 DB는 그 사본이다. 갱신하는
수집은 없다. 고칠 때는 파일을 고치고 `python -m app.deploy.place_extras --apply`를 다시 실행한다.

장소는 번호로 가리킨다. 이름이 바뀐 장소로 번호를 옮기면(`move_place_ids`) 여기 적은 것도 따라간다.

**명단은 Map과 나누어 갖는다.** 같은 명단의 나머지 장소는 Map에 있다. PinVi가 둘을 한 명단으로 합칠 수 있게 명단 번호, 항목 번호, 원래 순서를 Map과 같게 적는다.

**같은 곳의 Map 번호**는 이름, 시군구, 주소(없으면 읍면동)가 맞는 것과 하나씩 확인한 것만 적는다. 관광공사나 고캠핑처럼 Map에 남는 자료의 장소다. 큰
산, 섬, 국립공원처럼 한 점으로 나타내기 어려운 곳은 적지 않는다. PinVi가 한 곳을 두 번 보여 주지 않는 데 쓴다. 비어 있어도 된다.
"""

from __future__ import annotations

import json
from collections import defaultdict
from collections.abc import Collection
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from uuid import UUID

from sqlalchemy import delete, insert, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.time_utils import now_utc
from app.models import PlaceId, PlaceList, PlaceListItem, PlaceMapTwin, PlacePhoto, SourceFeature

PATH = Path(__file__).parents[1] / "services" / "place_extras.json"
#: 사진은 모두 한국관광공사 관광사진이고 공공누리 제1유형이다.
PHOTO_OWNER = "한국관광공사"
PHOTO_LICENSE = "공공누리 제1유형"


class PlaceExtrasError(RuntimeError):
    """파일이 잘못됐거나 가리키는 장소가 없다."""


@dataclass(slots=True)
class Extras:
    lists: list[dict[str, str]] = field(default_factory=list)
    photos: list[dict[str, Any]] = field(default_factory=list)
    map_place_ids: list[UUID] = field(default_factory=list)


def read_file(path: Path = PATH) -> dict[type, list[dict[str, Any]]]:
    data = json.loads(path.read_text(encoding="utf-8"))
    photos: dict[UUID, int] = defaultdict(int)
    rows: dict[type, list[dict[str, Any]]] = {PlaceList: [], PlaceListItem: [], PlacePhoto: [], PlaceMapTwin: []}
    for entry in data["lists"]:
        rows[PlaceList].append({"list_key": entry["key"], "list_id": UUID(entry["id"]), **{
            name: entry[name] for name in ("title", "provider", "source_name", "source_url", "item_summary")}})
        rows[PlaceListItem] += [{"list_key": entry["key"], "place_id": UUID(number), "position": position, "name": name, "item_id": UUID(item)}
                                for number, name, position, item in entry["places"]]
    for entry in data["photos"]:
        number = UUID(entry["place_id"])
        rows[PlacePhoto].append({**entry, "place_id": number, "position": photos[number]})
        photos[number] += 1
    rows[PlaceMapTwin] = [{"map_place_id": UUID(twin), "place_id": UUID(number)}
                          for number, twins in data["map_twins"].items() for twin in twins]
    return rows


async def apply_file(session: AsyncSession, path: Path = PATH) -> dict[str, Any]:
    """네 표를 파일의 내용으로 바꾼다. 모르는 장소가 하나라도 있으면 아무것도 바꾸지 않는다. 부른 쪽이 commit한다.

    은퇴한 장소에 붙은 것은 `retired_places`로 알린다. 지도에 나오지 않으므로 사람이 보고 파일을 고친다.

    밖에 주는 값이 달라진 장소는 `revision`과 `changed_at`도 올린다. 저장본과 견주는 소비자가 놓치지 않게 한다.
    """
    rows = read_file(path)
    wanted = {row["place_id"] for table in rows for row in rows[table] if "place_id" in row}
    known = set((await session.scalars(select(PlaceId.place_id).where(PlaceId.place_id.in_(wanted)))).all())
    if missing := sorted(str(number) for number in wanted - known):
        raise PlaceExtrasError(f"모르는 장소 번호 {len(missing)}개: {', '.join(missing[:20])}")
    twins = {row["map_place_id"] for row in rows[PlaceMapTwin]}
    if own := (await session.scalars(select(PlaceId.place_id).where(PlaceId.place_id.in_(twins)))).all():
        raise PlaceExtrasError(f"forest 장소를 Map에 남는 장소로 적었습니다: {', '.join(map(str, own[:20]))}")
    before = await read_extras(session, await _linked(session))
    for table in reversed(rows):
        await session.execute(delete(table))
    for table, values in rows.items():
        if values:
            await session.execute(insert(table), values)
    after = await read_extras(session, await _linked(session))
    changed = [number for number in before.keys() | after.keys() if before.get(number) != after.get(number)]
    if changed:
        await session.execute(update(SourceFeature).where(SourceFeature.id.in_(changed)).values(
            revision=SourceFeature.revision + 1, changed_at=now_utc()).execution_options(synchronize_session=False))
    retired = (await session.scalars(select(PlaceId.place_id).join(SourceFeature, SourceFeature.id == PlaceId.source_feature_id).where(
        PlaceId.place_id.in_(wanted), SourceFeature.retired_at.is_not(None)).order_by(PlaceId.place_id))).all()
    return {**{table.__tablename__: len(values) for table, values in rows.items()}, "changed_places": len(changed),
            "retired_places": [str(number) for number in retired]}


async def _linked(session: AsyncSession) -> set[int]:
    """덧붙인 것이 있는 항목."""
    return {number for table in (PlaceListItem, PlacePhoto, PlaceMapTwin) for number in await session.scalars(
        select(PlaceId.source_feature_id).join(table, table.place_id == PlaceId.place_id).distinct())}


async def read_extras(session: AsyncSession, feature_ids: Collection[int]) -> dict[int, Extras]:
    """항목 번호 → 덧붙이는 것. 없는 항목은 넣지 않는다."""
    found: dict[int, Extras] = defaultdict(Extras)
    if not feature_ids:
        return found
    ids = select(PlaceId.place_id, PlaceId.source_feature_id).where(PlaceId.source_feature_id.in_(feature_ids)).subquery()
    for row in (await session.execute(select(ids.c.source_feature_id, PlaceList)
            .join(PlaceListItem, PlaceListItem.place_id == ids.c.place_id)
            .join(PlaceList, PlaceList.list_key == PlaceListItem.list_key).order_by(PlaceList.list_key))).all():
        found_list: PlaceList = row.PlaceList
        entry = {"key": found_list.list_key, "title": found_list.title, "provider": found_list.provider,
                 "source_name": found_list.source_name, "source_url": found_list.source_url}
        if entry not in found[row.source_feature_id].lists:
            found[row.source_feature_id].lists.append(entry)
    for photo, feature_id in (await session.execute(select(PlacePhoto, ids.c.source_feature_id)
            .join(ids, ids.c.place_id == PlacePhoto.place_id).order_by(PlacePhoto.place_id, PlacePhoto.position))).all():
        found[feature_id].photos.append({
            "url": photo.url, "title": photo.title, "attribution": photo_attribution(photo.photographer), "license": PHOTO_LICENSE,
            "month": photo.month, "location": photo.location})
    for row in (await session.execute(select(ids.c.source_feature_id, PlaceMapTwin.map_place_id)
            .join(PlaceMapTwin, PlaceMapTwin.place_id == ids.c.place_id).order_by(PlaceMapTwin.map_place_id))).all():
        found[row.source_feature_id].map_place_ids.append(row.map_place_id)
    return found


def photo_attribution(photographer: str | None) -> str:
    """`한국관광공사 (촬영자)`. 촬영자 앞에 이미 붙은 기관 이름은 겹쳐 쓰지 않는다."""
    name = (photographer or "").removeprefix(PHOTO_OWNER).strip()
    return f"{PHOTO_OWNER} ({name})" if name else PHOTO_OWNER
