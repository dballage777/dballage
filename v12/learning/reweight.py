"""Learning loop — tilt sleeve exposure by realized (paper) performance.

Consumes ``ShadowLedger.rolling_performance`` per sleeve.

2026-12 fixes (see docs/reports/LEARNING_LOOP_REPORT_2026-11-20.md):
  * all-negative fallback — previously, when every sleeve had Sharpe <= 0 the
    weights fell back to EQUAL and the multipliers to 1.0 (full exposure to
    everything while everything was losing). Losing sleeves now get LESS.
  * noise floor — a 63-day paper Sharpe has a standard error of ~2. Tilts now
    scale with the evidence (Sharpe / its standard error), not the raw Sharpe,
    so noise cannot move 100% of the tilt.
  * no winner-take-all — each sleeve's multiplier is set from its own evidence
    and bounded in [MIN_MULT, 1]; one lucky sleeve can no longer zero the rest.
  * clean data only — callers pass performance computed on freshness-stamped
    ledger rows (``rolling_performance(..., clean_only=True)``).
"""
from __future__ import annotations

import math
from typing import Dict, Iterable, Tuple

MIN_DAYS = 20          # below this a sleeve has no opinion yet
NEUTRAL_MULT = 0.5     # active loop, zero evidence either way
SLOPE = 0.25           # multiplier change per unit of Sharpe t-stat
MIN_MULT = 0.15        # evidence of losing shrinks a sleeve to this floor, not 0
MAX_MULT = 1.0


def sharpe_tstat(sharpe_ann: float, n_days: int) -> float:
    """Annualized Sharpe divided by its standard error (Lo 2002 approximation)."""
    if n_days is None or n_days < 2 or sharpe_ann is None or sharpe_ann != sharpe_ann:
        return 0.0
    s = sharpe_ann / math.sqrt(252.0)                 # per-period Sharpe
    se = math.sqrt((1.0 + 0.5 * s * s) / n_days)
    return float(s / se) if se > 0 else 0.0


def reweight_sleeves(perf_by_sleeve: Dict[str, dict], prior: Dict[str, float] = None,
                     blend: float = 0.5) -> Dict[str, float]:
    """Allocation shares from rolling performance (positive Sharpe only).

    Sleeves with too little history or non-positive Sharpe get 0. If NO sleeve
    has a positive Sharpe the result is all zeros (nothing has earned
    allocation) — it no longer falls back to equal weights.
    ``blend`` mixes with ``prior`` (damping): new = blend*perf + (1-blend)*prior.
    """
    names = list(perf_by_sleeve.keys())
    if not names:
        return {}
    score = {}
    for n, p in perf_by_sleeve.items():
        s = p.get("sharpe", 0.0) or 0.0
        if p.get("n_days", 0) < MIN_DAYS or s != s:
            s = 0.0
        score[n] = max(s, 0.0)
    tot = sum(score.values())
    perf_w = {n: (score[n] / tot if tot > 0 else 0.0) for n in names}
    if prior is None:
        return perf_w
    out = {n: blend * perf_w[n] + (1 - blend) * prior.get(n, 0.0) for n in names}
    s = sum(out.values())
    return {n: (v / s if s > 0 else 0.0) for n, v in out.items()}


def learning_multipliers(perf_by_sleeve: Dict[str, dict], names: Iterable[str]
                         ) -> Tuple[Dict[str, float], Dict[str, float], bool]:
    """Per-sleeve exposure multipliers in [MIN_MULT, 1].

    Cold start (no sleeve has MIN_DAYS of clean history) -> all 1.0, inactive:
    the books run as independent capped sleeves until the loop has evidence.
    Active -> mult = clip(NEUTRAL + SLOPE * t, MIN_MULT, MAX_MULT), where t is the
    sleeve's Sharpe t-stat (t=0 -> 0.5, t=+2 -> 1.0, t<=-1.4 -> floor).
    Returns (normalized weights for display, multipliers, active).
    """
    names = list(names)
    perf = {n: perf_by_sleeve.get(n, {}) or {} for n in names}
    active = any(p.get("n_days", 0) >= MIN_DAYS and p.get("sharpe") == p.get("sharpe")
                 and p.get("sharpe") is not None for p in perf.values())
    if not names or not active:
        return ({n: 1.0 / max(len(names), 1) for n in names}, {n: 1.0 for n in names}, False)
    mult = {}
    for n in names:
        p = perf[n]
        if p.get("n_days", 0) < MIN_DAYS:
            t = 0.0
        else:
            t = sharpe_tstat(p.get("sharpe"), p.get("n_days", 0))
        mult[n] = float(min(max(NEUTRAL_MULT + SLOPE * t, MIN_MULT), MAX_MULT))
    tot = sum(mult.values())
    weights = {n: mult[n] / tot for n in names}
    return weights, mult, True
