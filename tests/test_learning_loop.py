"""2026-12 learning-loop + drift-monitor fixes (see docs/reports/LEARNING_LOOP_REPORT_2026-11-20.md)."""
import json
import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from v12.learning import reweight_sleeves, learning_multipliers, sharpe_tstat
from v12.learning.reweight import MIN_MULT, NEUTRAL_MULT
from v12.execution.ledger import ShadowLedger
from v12.monitoring import scan_ledger, assess_sleeve_relative

NAMES = ["stock", "crypto"]


def test_all_negative_shrinks_instead_of_full_exposure():
    # the Nov-16 real-price case: both sleeves losing
    perf = {"stock": {"n_days": 63, "sharpe": -1.44}, "crypto": {"n_days": 63, "sharpe": -0.08}}
    _, mult, active = learning_multipliers(perf, NAMES)
    assert active
    assert all(m < NEUTRAL_MULT for m in mult.values())         # was 1.0 / 1.0
    assert reweight_sleeves(perf) == {"stock": 0.0, "crypto": 0.0}   # no equal-weight fallback


def test_no_winner_take_all_and_noise_floor():
    perf = {"stock": {"n_days": 63, "sharpe": -3.4}, "crypto": {"n_days": 63, "sharpe": 3.0}}
    _, mult, _ = learning_multipliers(perf, NAMES)
    assert mult["stock"] == MIN_MULT                            # floor, not 0
    assert mult["crypto"] < 1.0                                 # 63 days of Sharpe 3 is not proof
    # tiny, noisy Sharpe differences barely move the multipliers
    perf = {"stock": {"n_days": 63, "sharpe": 0.3}, "crypto": {"n_days": 63, "sharpe": -0.3}}
    _, mult, _ = learning_multipliers(perf, NAMES)
    assert abs(mult["stock"] - mult["crypto"]) < 0.1


def test_cold_start_and_tstat():
    _, mult, active = learning_multipliers({"stock": {"n_days": 5, "sharpe": 2.0}}, NAMES)
    assert not active and mult == {"stock": 1.0, "crypto": 1.0}
    assert sharpe_tstat(0.0, 63) == 0.0 and sharpe_tstat(2.0, 252) > sharpe_tstat(2.0, 63) > 0


def _write(path, rows):
    with open(path, "w") as f:
        for r in rows:
            f.write(json.dumps(r) + "\n")


def test_rolling_performance_clean_only(tmp_path):
    p = tmp_path / "l.jsonl"
    stamp = {"source": "yfinance", "asof": "2026-12-02", "dropped": []}
    _write(p, [{"date": f"2026-11-{d:02d}", "sleeve": "s", "day_return": 0.0, "decisions": []}
               for d in range(2, 20)] +
              [{"date": f"2026-12-{d:02d}", "sleeve": "s", "day_return": 0.01, "decisions": [],
                "data": stamp} for d in range(2, 5)])
    led = ShadowLedger(str(p))
    assert led.rolling_performance("s")["n_days"] == 21
    assert led.rolling_performance("s", clean_only=True)["n_days"] == 3


def test_drift_is_relative_to_benchmark(tmp_path):
    rng = np.random.default_rng(1)
    mkt = rng.normal(-0.002, 0.01, 60)            # falling market
    stamp = {"source": "yfinance", "asof": "x", "dropped": []}
    rows = []
    for i, m in enumerate(mkt):
        d = f"2027-{1 + i // 28:02d}-{1 + i % 28:02d}"
        rows.append({"date": d, "sleeve": "market_spy", "day_return": m, "data": stamp})
        rows.append({"date": d, "sleeve": "tracker", "day_return": m + rng.normal(0, 1e-4), "data": stamp})
        rows.append({"date": d, "sleeve": "loser", "day_return": m - 0.004, "data": stamp})
        rows.append({"date": d, "sleeve": "stale_era", "day_return": 0.0})   # unstamped
    p = tmp_path / "l.jsonl"
    _write(p, rows)
    h = {x.sleeve: x for x in scan_ledger(str(p))}
    assert h["market_spy"].decay_flag is False                # benchmark never flags itself
    assert h["tracker"].decay_flag is False                   # losing WITH the market is not decay
    assert h["loser"].decay_flag is True                      # clearly worse than SPY
    assert "stale_era" not in h                               # unstamped rows ignored


def test_relative_warmup():
    h = assess_sleeve_relative("x", [0.01] * 5, [0.0] * 5)
    assert "warming up" in h.note and not h.decay_flag
