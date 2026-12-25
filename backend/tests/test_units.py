"""Miles: what the server writes and splits for an account in imperial units."""
import pytest
from sqlmodel import Session

from app import i18n, units
from app import services as S
from app.db import User, engine
from app.training import race_plan as RP


@pytest.fixture
def miles():
    def put(v):
        with Session(engine) as s:
            u = s.get(User, 1)
            u.units = v
            s.add(u)
            s.commit()
        i18n.forget_user(1)
    put("imperial")
    yield
    put(None)


def test_text(miles):
    assert units.text("8 km at 5:30/km") == "5 mi at 8:51/mi"
    assert units.text("5:30–5:50 /km, 12-14 km") == "8:51–9:23 /mi, 7.5-8.7 mi"
    assert units.text("8,5 km suaves") == "5,3 mi suaves"
    assert units.text("6 × 1 km, 400 m, 20 km/h") == "6 × 1 km, 400 m, 20 km/h"  # repeats as on a track
    assert "miles" in i18n.language_name()


def test_metric_untouched():
    assert units.text("8 km at 5:30/km") == "8 km at 5:30/km"
    assert units.split_m() == 1000 and "miles" not in i18n.language_name()


def test_activity_splits_by_mile(miles):
    st = {"d": [i * 10.0 for i in range(501)], "t": [i * 3.0 for i in range(501)]}
    sp = S.km_splits(st, units.split_m())
    assert [x["km"] for x in sp] == [1, 2, 3]  # 170 m left over
    assert all(1600 <= x["distance_m"] <= 1620 for x in sp[:3])
    assert abs(sp[0]["pace_s"] - 300) < 1  # paces stay per km


def test_strategy_by_mile():
    prof = [[x * 100.0, (x % 30) * 2.0] for x in range(101)]
    km, mi = RP.pace_plan(prof, 3000, {2: "a", 3: "b"}), RP.pace_plan(prof, 3000, {2: "a", 3: "b"}, units.MILE_M)
    assert len(km["kms"]) == 10 and len(mi["kms"]) == 7
    assert km["total_s"] == mi["total_s"] == 3000
    assert km["half_s"] == pytest.approx(mi["half_s"], abs=0.2) == pytest.approx(km["kms"][4]["cum_s"], abs=0.2)
    assert abs(sum(x["distance_m"] for x in mi["kms"]) - 10000) <= 4
    assert sum(x["gain_m"] for x in mi["kms"]) == pytest.approx(sum(x["gain_m"] for x in km["kms"]), abs=5)
    assert km["kms"][1]["note"] == "a" and mi["kms"][0]["note"] == "a" and mi["kms"][1]["note"] == "b"
