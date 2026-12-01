"""Attribution must refuse to score a book on stale/missing prices (never a fake 0.00%)."""
import os
import sys

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from v12.execution.attribution import realized_return_checked, series_return_checked


def _close():
    idx = pd.bdate_range("2026-09-01", "2026-09-10")
    return pd.DataFrame({"AAA": np.linspace(100, 109, len(idx)),
                         "BBB": np.linspace(50, 59, len(idx))}, index=idx)


def test_fresh_book_is_priced():
    c = _close()
    r, prob = realized_return_checked({"AAA": .5, "BBB": .5}, "2026-09-01", "2026-09-10", c)
    assert prob == [] and abs(r - (.5 * (109 / 100 - 1) + .5 * (59 / 50 - 1))) < 1e-12


def test_frozen_asset_is_refused_not_zero():
    c = _close()
    c.loc["2026-09-08":, "BBB"] = np.nan                 # stopped updating 3 bdays ago
    r, prob = realized_return_checked({"BBB": 1.0}, "2026-09-07", "2026-09-10", c)
    assert r is None and prob and prob[0].startswith("BBB:stale")


def test_missing_asset_is_refused():
    r, prob = realized_return_checked({"ZZZ": 1.0}, "2026-09-01", "2026-09-10", _close())
    assert r is None and prob == ["ZZZ:no_price_series"]


def test_one_holiday_is_tolerated_and_cash_is_zero():
    c = _close()
    c.loc["2026-09-10", "AAA"] = np.nan                  # 1-day gap (exchange holiday)
    r, prob = realized_return_checked({"AAA": 1.0}, "2026-09-01", "2026-09-10", c)
    assert prob == [] and r is not None
    assert realized_return_checked({}, "2026-09-01", "2026-09-10", c) == (0.0, [])


def test_series_variant():
    s = _close()["AAA"]
    r, prob = series_return_checked(s, "2026-09-01", "2026-09-10")
    assert prob == [] and r > 0
    assert series_return_checked(None, "2026-09-01", "2026-09-10")[0] is None
