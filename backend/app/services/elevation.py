"""GPX 고도 → 화면에 그릴 단면과 오르막.

기록 간격이 들쭉날쭉하고 GPS 고도가 흔들려서 그대로 더하면 오르막이 몇 배로 나온다. 100m마다 한 점을 고르고 앞뒤 점과 평균한 뒤 더한다.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from app.services.source_feature_identity import haversine_meters

STEP_METERS = 100.0
MIN_SAMPLES, MAX_POINTS = 8, 64
#: (경도, 위도, 고도). 고도가 없는 점도 있다.
Point = tuple[float, float, float | None]


def _smooth(values: Sequence[float]) -> list[float]:
    return [sum(part) / len(part) for i in range(len(values)) if (part := values[max(0, i - 1):i + 2])]


def elevation_profile(segments: Sequence[Sequence[Point]]) -> dict[str, Any]:
    """단면(같은 간격, 최대 64점, m)과 오르막·내리막의 합. 고도가 없는 기록은 모두 비어 있다. 끊긴 구간 사이의 거리는 넣지 않는다."""
    travelled, samples = 0.0, []
    for segment in segments:
        previous: Point | None = None
        for point in segment:
            if previous:
                travelled += haversine_meters((previous[1], previous[0]), (point[1], point[0]))
            if point[2] is not None:
                samples.append((travelled, point[2]))
            previous = point
    if len(samples) < 2 or not travelled:
        return {"elevation_profile": None, "ascent_meters": None, "descent_meters": None}
    count = max(MIN_SAMPLES, int(travelled / STEP_METERS))
    picked, cursor = [], 0
    for index in range(count + 1):
        while cursor < len(samples) - 1 and samples[cursor][0] < travelled * index / count:
            cursor += 1
        picked.append(samples[cursor][1])
    heights = _smooth(picked)
    steps = [after - before for before, after in zip(heights, heights[1:], strict=False)]
    last = min(len(heights), MAX_POINTS) - 1
    return {
        "elevation_profile": [round(heights[round(i * (len(heights) - 1) / last)]) for i in range(last + 1)],
        "ascent_meters": round(sum(step for step in steps if step > 0)),
        "descent_meters": round(-sum(step for step in steps if step < 0)),
    }
