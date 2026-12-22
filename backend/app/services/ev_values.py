"""충전소 게시와 조회에서 공유하는 충전기 집계·시각 검증."""

from datetime import datetime

STATION_ID = r"^[A-Za-z0-9_-]{1,64}$"
CHARGER_KIND = r"^[0-9]{1,3}$"
CHARGER_STATUS = r"^[0-9]{1,2}$"


def summary(station):
    chargers = station["chargers"]
    station.update(
        total=len(chargers),
        available=sum(c["status"] == "2" for c in chargers),
        max_kw=max((c["kw"] for c in chargers if c["kw"] is not None), default=None),
    )
    return station


def valid_stamp(value):
    if value and len(value) == 14 and value.isascii() and value.isdigit():
        try:
            datetime.strptime(value, "%Y%m%d%H%M%S")
            return value
        except ValueError:
            pass
    return ""
