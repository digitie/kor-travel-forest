"""서비스 교통 목록의 불변 세대. 사용자 위치·검색 조건은 보관하지 않는다."""

import base64
import math
from bisect import bisect_right
from hashlib import sha256
from heapq import nsmallest
from itertools import product
from time import monotonic
from typing import Annotated

from fastapi import HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field
from pydantic_core import to_json

from app.core.time_utils import now_utc

LAT = 85.05112878
RADIUS = 6_372_797.560856
Lon = Annotated[float, Field(ge=-180, le=180)]
Lat = Annotated[float, Field(ge=-LAT, le=LAT)]


class Point(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    lon: Lon
    lat: Lat


class NearBatch(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    points: list[Point] = Field(min_length=1, max_length=60)
    radius_m: float = Field(gt=0, le=50000)
    limit: int = Field(default=100, ge=1, le=500)


def distance(x, y, lon, lat):
    a = math.sin(math.radians(lat - y) / 2) ** 2
    a += math.cos(math.radians(y)) * math.cos(math.radians(lat)) * math.sin(math.radians(lon - x) / 2) ** 2
    return 2 * RADIUS * math.asin(min(1, math.sqrt(a)))


def query(
    limit: int = Query(100, ge=1, le=500),
    cursor: str | None = Query(None, min_length=1, max_length=256),
    lon: Lon | None = None,
    lat: Lat | None = None,
    radius_m: float | None = Query(None, gt=0, le=50000),
    min_lon: Lon | None = None,
    min_lat: Lat | None = None,
    max_lon: Lon | None = None,
    max_lat: Lat | None = None,
):
    near = (lon, lat, radius_m)
    box = (min_lon, min_lat, max_lon, max_lat)
    has_near = any(v is not None for v in near)
    has_box = any(v is not None for v in box)
    invalid = HTTPException(422, "근처·영역·목록 중 한 가지 조건을 완전하게 지정하세요.")
    if sum((has_near, has_box, cursor is not None)) > 1:
        raise invalid
    if has_near:
        if None in near:
            raise invalid
        return NearBatch(points=[Point(lon=lon, lat=lat)], radius_m=radius_m, limit=limit)
    if has_box:
        if None in box or min_lon > max_lon or min_lat > max_lat:
            raise invalid
        widest = 0 if min_lat <= 0 <= max_lat else min(abs(min_lat), abs(max_lat))
        if (
            max_lon - min_lon > 180
            or distance(min_lon, widest, max_lon, widest) > 1_000_000
            or distance(min_lon, min_lat, min_lon, max_lat) > 1_000_000
        ):
            raise invalid
    return limit, cursor, box if has_box else None


class Index:
    """한 데이터셋당 현재 세대와 정렬 키·0.1도 격자만 둔다."""

    def __init__(self, dataset, stamp, rows, extra=None):
        self.dataset = "forest." + dataset
        self.stamp = stamp
        self.loaded = now_utc()
        self.created = monotonic()
        self.extra = extra or {}
        self.by_id = {}
        self.grid = {}
        digest = sha256(to_json([dataset, stamp]))
        for row in rows:
            key = row["feature_id"]
            if key in self.by_id:
                raise ValueError("교통 상태 식별자 중복")
            self.by_id[key] = row
            digest.update(to_json(row))
            if point := row.get("coord"):
                cell = math.floor(point["lon"] * 10), math.floor(point["lat"] * 10)
                self.grid.setdefault(cell, []).append(key)
        self.keys = sorted(self.by_id)
        # 같은 수집 시각에도 메뉴 추천·소속이 바뀐다. 조회 시점인 join.measured_at은 제외한다.
        for relation in ("aliases", "food"):
            if relation in self.extra:
                digest.update(to_json([relation, sorted(self.extra[relation].items())]))
        self.generation = digest.hexdigest()

    def candidates(self, bounds):
        west, south, east, north = bounds
        xs = range(math.floor(west * 10), math.floor(east * 10) + 1)
        ys = range(math.floor(south * 10), math.floor(north * 10) + 1)
        for cell in product(xs, ys):
            for key in self.grid.get(cell, ()):
                point = self.by_id[key]["coord"]
                if west <= point["lon"] <= east and south <= point["lat"] <= north:
                    yield key, point["lon"], point["lat"]

    def listing(self, selection):
        if isinstance(selection, NearBatch):
            limit = selection.limit
            nearest = {}
            # 국내 좌표(30~45도)의 50 km 반경을 덮는 보수적 후보, 최종 판정은 구면 거리다.
            for lon, lat in {(p.lon, p.lat) for p in selection.points}:
                bounds = lon - 0.7, lat - 0.5, lon + 0.7, lat + 0.5
                for key, x, y in self.candidates(bounds):
                    d = distance(x, y, lon, lat)
                    if d <= selection.radius_m and d < nearest.get(key, math.inf):
                        nearest[key] = d
            keys = nsmallest(limit, nearest, key=lambda k: (nearest[k], k))
            return [(k, round(nearest[k], 1)) for k in keys], len(nearest) > limit, None
        limit, cursor, box = selection
        if box:
            w, s, e, n = box
            hits = nsmallest(
                limit + 1, ((distance(x, y, (w + e) / 2, (s + n) / 2), k) for k, x, y in self.candidates(box))
            )
            return [(k, None) for _, k in hits[:limit]], len(hits) > limit, None
        start = 0
        if cursor:
            try:
                raw = base64.b64decode(
                    (cursor + "=" * (-len(cursor) % 4)).encode("ascii"), altchars=b"-_", validate=True
                )
                dataset, generation, key = raw.decode().split("|")
                if dataset != self.dataset or not key or not generation:
                    raise ValueError
            except ValueError:
                raise HTTPException(422, "목록 커서가 올바르지 않습니다.") from None
            if generation != self.generation:
                raise HTTPException(409, "교통 자료가 바뀌었습니다.")
            if key not in self.by_id:
                raise HTTPException(422, "목록 커서가 올바르지 않습니다.")
            start = bisect_right(self.keys, key)
        page = self.keys[start : start + limit]
        following = None
        if start + limit < len(self.keys):
            payload = f"{self.dataset}|{self.generation}|{page[-1]}".encode()
            following = base64.urlsafe_b64encode(payload).decode().rstrip("=")
        return [(k, None) for k in page], False, following
