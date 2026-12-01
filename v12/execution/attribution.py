"""Realized-return attribution WITH a data-quality check.

The shadow runners attribute a book's paper return as: previous targets x each
asset's return between the previous row's date and today. Before 2026-12 that
silently produced 0.00% whenever an asset's price had not updated (partial
downloads + unlimited forward-fill). This helper refuses to score a book unless
every held asset has a REAL price bar at (or acceptably near) ``today``.

When a book cannot be priced the runner must NOT log a row: its positions carry
over, and the next run attributes the whole gap from the last good row.
"""
from __future__ import annotations

from typing import Dict, List, Optional, Tuple

import numpy as np
import pandas as pd


def _lag(last: pd.Timestamp, today: pd.Timestamp, calendar: bool) -> int:
    if last >= today:
        return 0
    if calendar:
        return int((today - last).days)
    a = (last + pd.Timedelta(days=1)).date()
    b = (today + pd.Timedelta(days=1)).date()
    return int(np.busday_count(a, b))


def realized_return_checked(prev_targets: Dict[str, float], prev_date, today,
                            close: pd.DataFrame, max_lag: int = 1
                            ) -> Tuple[Optional[float], List[str]]:
    """Return ``(return, problems)``. ``return`` is None when any held asset
    lacks a fresh real bar (``problems`` lists them as 'TICKER:reason').

    ``max_lag`` (business days; calendar days for 24/7 series) tolerates one
    exchange holiday inside a mixed stock+crypto book. Strict per-ticker
    freshness is enforced upstream by the loader, which drops stale names."""
    if not prev_targets:
        return 0.0, []
    try:
        d0 = pd.to_datetime(prev_date)
    except Exception:
        return None, ["prev_date:unparseable"]
    today = pd.Timestamp(today)
    if d0 >= today:
        return 0.0, []
    total, problems = 0.0, []
    for a, w in prev_targets.items():
        if w == 0:
            continue
        if a not in close.columns:
            problems.append(f"{a}:no_price_series")
            continue
        s = close[a].dropna()
        s = s[s.index <= today]
        if s.empty or s.index[0] > d0:
            problems.append(f"{a}:no_start_price")
            continue
        calendar = bool((pd.DatetimeIndex(s.index).dayofweek >= 5).any())
        lag = _lag(pd.Timestamp(s.index[-1]), today, calendar)
        if lag > max_lag:
            problems.append(f"{a}:stale_{lag}d")
            continue
        p0, p1 = s.asof(d0), s.iloc[-1]
        if not (p0 > 0):
            problems.append(f"{a}:bad_price")
            continue
        total += w * (p1 / p0 - 1.0)
    if problems:
        return None, problems
    return float(total), []


def series_return_checked(close: Optional[pd.Series], prev_date, today, max_lag: int = 1
                          ) -> Tuple[Optional[float], List[str]]:
    """Single-series variant (timers: market return over the gap)."""
    if close is None:
        return None, ["market:no_series"]
    name = close.name if close.name is not None else "MKT"
    return realized_return_checked({name: 1.0}, prev_date, today,
                                   close.to_frame(name), max_lag)
