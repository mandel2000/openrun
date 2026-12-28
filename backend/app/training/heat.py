"""Forecast heat stress (temperature + dew point at the usual training hour).

Shown with each workout for information only: training paces are not changed (an easy run
already runs by feel, and hard sessions are better judged by effort on the day). The Hadley
table below is still used to slow the race-day target in the race strategy.

Evidence: running performance falls as heat stress rises above ~10-15 °C, mostly through
cardiovascular strain and thermoregulation; the effect grows with humidity (Ely et al. 2007,
marathon times vs WBGT; El Helou et al. 2012, 1.8 M marathon results, optimum ~4-10 °C;
Mantzios et al. 2022 meta-analysis). For training, the practical rule used by coaches is the
temperature + dew point sum in °F (Hadley), which tracks heat stress better than temperature
alone. """

from __future__ import annotations

import time

from ..upstream import Upstream, prune

# (upper bound of T+Td in °F, % pace slowdown) — midpoints of the Hadley ranges
HADLEY = [(100, 0.0), (110, 0.5), (120, 1.5), (130, 2.5), (140, 3.8), (150, 5.3), (160, 7.0), (170, 9.0), (180, 11.0)]
TOO_HOT = 180  # above this, hard running is not advised: swap quality for easy/indoor


def c_to_f(c: float) -> float:
    return c * 9 / 5 + 32


def slowdown_pct(temp_c: float, dew_c: float) -> tuple[float, float]:
    """Returns (% slowdown, T+Td in °F)."""
    s = c_to_f(temp_c) + c_to_f(dew_c)
    for bound, pct in HADLEY:
        if s <= bound:
            return pct, round(s)
    return 12.0, round(s)


_cache: dict[tuple, tuple[float, dict]] = {}
_METEO = Upstream("Open-Meteo")


def forecast(lat: float, lon: float) -> dict:
    """Hourly temperature and dew point for 3 days from Open-Meteo (free, no key). Cached 1 h."""
    key = (round(lat, 2), round(lon, 2))
    hit = _cache.get(key)
    if hit and time.time() - hit[0] < 3600:
        return hit[1]
    r = _METEO.get("https://api.open-meteo.com/v1/forecast", params={
        "latitude": key[0], "longitude": key[1], "hourly": "temperature_2m,dew_point_2m,relative_humidity_2m",
        "timezone": "auto", "forecast_days": 3})
    h = r.json()["hourly"]
    data = {t: {"temp": tc, "dew": td, "rh": rh} for t, tc, td, rh in zip(h["time"], h["temperature_2m"], h["dew_point_2m"], h["relative_humidity_2m"])}
    _cache[key] = (time.time(), data)
    prune(_cache)
    return data


def at(fc: dict, date: str, hour: int) -> dict | None:
    return fc.get(f"{date}T{hour:02d}:00")
