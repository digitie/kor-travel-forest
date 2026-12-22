"""외부 연결 없이 합성 게시 행의 키·서명·본문 크기를 합산한다."""

from pydantic_core import to_json

from app.services.forest_valkey import MAX_VALUE, Store

EV = 101_392
CHARGERS = 530_259
FUEL = 11_000


def measure():
    store = Store(None, b"synthetic")
    stamp = "2026-01-01T00:00:00.000000+00:00"
    codes = ("B027", "B034", "D047", "C004", "K015")
    sizes = {}

    def add(name, row, body):
        key = store.key(name, to_json([row, "generation"]))
        value = store.seal(key, to_json(body))
        assert len(value) <= MAX_VALUE
        sizes[name] = sizes.get(name, 0) + len(key) + len(value)

    per, extra = divmod(CHARGERS, EV)
    for i in range(EV):
        add("ev_stations", i, [[f"{j:02d}", "04", 100.0, "2", "20260101000000"]
                               for j in range(per + (i < extra))])
    for i in range(FUEL):
        name = f"가상 주유소 {i}"
        add("fuel_stations", i, [name, "BR", "상표", True, False, True, None, False])
        add("fuel_effective", i, [[c, 1700.0, stamp, stamp, stamp] for c in codes])
        for c in codes:
            add("fuel_points", [i, c], [name, "상표", 1700.0])
    total = sum(sizes.values())
    return {**sizes, "total": total, "double": total * 2, "keys": EV + FUEL * (2 + len(codes))}


if __name__ == "__main__":
    print(measure())
