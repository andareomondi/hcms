"""NEWS2 (National Early Warning Score 2), scale 1, breathing air.

Consciousness and supplemental oxygen are not recorded in this system, so they are not scored.
A score is marked incomplete when a scored vital is missing, so nobody reads it as a full score.
"""
from decimal import Decimal


def _rr(v):
    if v is None: return None
    if v <= 8: return 3
    if v <= 11: return 1
    if v <= 20: return 0
    if v <= 24: return 2
    return 3


def _spo2(v):
    if v is None: return None
    if v <= 91: return 3
    if v <= 93: return 2
    if v <= 95: return 1
    return 0


def _sbp(v):
    if v is None: return None
    if v <= 90: return 3
    if v <= 100: return 2
    if v <= 110: return 1
    if v <= 219: return 0
    return 3


def _pulse(v):
    if v is None: return None
    if v <= 40: return 3
    if v <= 50: return 1
    if v <= 90: return 0
    if v <= 110: return 1
    if v <= 130: return 2
    return 3


def _temp(v):
    if v is None: return None
    v = Decimal(v)
    if v <= Decimal("35.0"): return 3
    if v <= Decimal("36.0"): return 1
    if v <= Decimal("38.0"): return 0
    if v <= Decimal("39.0"): return 1
    return 2


def news2(obs):
    items = {
        "respiratory_rate": _rr(obs.respiratory_rate),
        "spo2_percent": _spo2(obs.spo2_percent),
        "systolic_mmhg": _sbp(obs.systolic_mmhg),
        "pulse_bpm": _pulse(obs.pulse_bpm),
        "temperature_c": _temp(obs.temperature_c),
    }
    scored = {k: v for k, v in items.items() if v is not None}
    missing = [k for k, v in items.items() if v is None]
    total = sum(scored.values())
    if total >= 7:
        band = "High"
    elif total >= 5:
        band = "Medium"
    elif 3 in scored.values():
        band = "Low-medium"
    else:
        band = "Low"
    return {"score": total, "band": band, "complete": not missing, "missing": missing}
