"""Guards against the 2026 stale-price bug: partial downloads must never be
silently forward-filled into flat (0.00%) prices."""
import os
import sys

import numpy as np
import pandas as pd
import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from v12.config import ExperimentConfig
from v12.data import loader
from v12.data.loader import assess_freshness, _bday_lag


def _fields(close):
    return {"open": close, "high": close, "low": close, "close": close,
            "volume": close.notna().astype(float) * 1e6}


def _panel():
    idx = pd.bdate_range("2026-09-01", "2026-09-30")
    rng = np.random.default_rng(0)
    px = pd.DataFrame(100 * np.exp(np.cumsum(rng.normal(0, .01, (len(idx), 4)), 0)),
                      index=idx, columns=["SPY", "AAA", "BBB", "CCC"])
    return px


def test_bday_lag_weekend_is_not_stale():
    assert _bday_lag(pd.Timestamp("2026-11-13"), pd.Timestamp("2026-11-15")) == 0  # Fri->Sun
    assert _bday_lag(pd.Timestamp("2026-11-13"), pd.Timestamp("2026-11-16")) == 1  # Fri->Mon


def test_assess_flags_missing_and_stale():
    px = _panel()
    px.loc[px.index[-3:], "BBB"] = np.nan       # last 3 bars missing -> stale
    px["CCC"] = np.nan                           # no data at all -> missing
    asof, missing, stale = assess_freshness(px, ["SPY", "AAA", "BBB", "CCC", "DDD"])
    assert asof == px.index[-1]
    assert set(missing) == {"CCC", "DDD"} and stale == ["BBB"]


def _cfg(tmp_path, universe):
    cfg = ExperimentConfig()
    cfg.data.universe = universe
    cfg.data.rs_refs = []
    cfg.data.benchmark = "SPY"
    cfg.data.start, cfg.data.end = "2026-09-01", "2026-10-01"
    cfg.data.cache_dir = str(tmp_path)
    cfg.data.extra_benchmarks = []
    return cfg.data


def test_stale_ticker_is_dropped_not_frozen(tmp_path, monkeypatch):
    px = _panel()
    px.loc[px.index[-5:], "BBB"] = np.nan        # the September failure mode
    monkeypatch.setattr(loader, "_download_yf", lambda t, s, e: _fields(px[[c for c in px.columns if c in t]]))
    data = loader.load_prices(_cfg(tmp_path, ["AAA", "BBB", "CCC"]))
    assert data.source == "yfinance"
    assert "BBB" not in data.close.columns and data.stale == ["BBB"]
    # no ticker may have a frozen tail
    assert (data.close.diff().iloc[-3:].abs() > 0).all().all()
    assert not any(f.endswith(".parquet") for f in os.listdir(tmp_path))  # degraded => not cached


def test_bad_benchmark_or_mostly_missing_falls_back_or_raises(tmp_path, monkeypatch):
    px = _panel()
    px.loc[px.index[-2:], "SPY"] = np.nan
    monkeypatch.setattr(loader, "_download_yf", lambda t, s, e: _fields(px[[c for c in px.columns if c in t]]))
    cfg = _cfg(tmp_path, ["AAA", "BBB"])
    assert loader.load_prices(cfg).source == "synthetic"        # research default
    cfg.allow_synthetic = False
    with pytest.raises(RuntimeError):
        loader.load_prices(cfg)
    cfg.allow_synthetic = True
    monkeypatch.setenv("V12_REQUIRE_LIVE", "1")                 # live/paper runs
    with pytest.raises(RuntimeError):
        loader.load_prices(cfg)


def test_retry_recovers_missing_names(tmp_path, monkeypatch):
    px = _panel()
    calls = []

    def fake(t, s, e):
        calls.append(list(t))
        cols = [c for c in px.columns if c in t and (len(calls) > 1 or c != "CCC")]
        return _fields(px[cols])
    monkeypatch.setattr(loader, "_download_yf", fake)
    data = loader.load_prices(_cfg(tmp_path, ["AAA", "BBB", "CCC"]))
    assert len(calls) == 2 and calls[1] == ["CCC"]
    assert "CCC" in data.close.columns and not data.missing and not data.stale


def test_ffill_is_limited(tmp_path, monkeypatch):
    px = _panel()
    px.iloc[5:15, px.columns.get_loc("AAA")] = np.nan          # 10-day interior hole
    monkeypatch.setattr(loader, "_download_yf", lambda t, s, e: _fields(px[[c for c in px.columns if c in t]]))
    data = loader.load_prices(_cfg(tmp_path, ["AAA", "BBB"]))
    hole = data.close["AAA"].iloc[5:15]
    assert hole.notna().sum() == loader.MAX_FFILL_DAYS


def test_pit_universe_keeps_ended_names_and_tolerates_missing(tmp_path, monkeypatch):
    """Point-in-time research: a delisted name whose prices END early is legitimate
    history (not 'stale'), and names free data no longer serves must not fail the run."""
    px = _panel()
    px.loc[px.index[10]:, "BBB"] = np.nan                       # delisted mid-window
    monkeypatch.setattr(loader, "_download_yf", lambda t, s, e: _fields(px[[c for c in px.columns if c in t]]))
    pit = tmp_path / "pit.csv"
    pit.write_text("ticker,start,end\nAAA,2020-01-01,\nBBB,2020-01-01,2026-09-14\n"
                   "GONE1,2020-01-01,2026-09-10\nGONE2,2020-01-01,2026-09-10\nGONE3,2020-01-01,2026-09-10\n")
    cfg = _cfg(tmp_path, ["AAA", "BBB", "GONE1", "GONE2", "GONE3"])
    cfg.universe_source = str(pit)
    data = loader.load_prices(cfg)
    assert data.source == "yfinance"                            # 3/6 missing would fail a static run
    assert "BBB" in data.close.columns and data.stale == []
    assert set(data.missing) == {"GONE1", "GONE2", "GONE3"}


def test_resolve_universe_filters_membership_window(tmp_path):
    from v12.data.universe import resolve_universe
    pit = tmp_path / "pit.csv"
    pit.write_text("ticker,start,end\nOLD,1990-01-01,2005-01-01\nNEW,2016-01-01,\nMID,,2018-06-30\n")
    cfg = ExperimentConfig().data
    cfg.universe_source = str(pit)
    cfg.start, cfg.end = "2015-01-01", "2026-01-01"
    tickers, meta = resolve_universe(cfg)
    assert tickers == ["MID", "NEW"] and meta["survivorship_safe"]


def _crypto_panel(end):
    """Daily crypto bars every calendar day; SPY only on business days."""
    idx = pd.date_range("2026-11-01", end, freq="D")
    rng = np.random.default_rng(1)
    px = pd.DataFrame(100 * np.exp(np.cumsum(rng.normal(0, .01, (len(idx), 3)), 0)),
                      index=idx, columns=["SPY", "BTC-USD", "ETH-USD"])
    px.loc[px.index.dayofweek >= 5, "SPY"] = np.nan
    return px


def test_mixed_crypto_panel_measures_spy_in_business_days():
    # 2026-12-06 is a Sunday: crypto has Sunday bars, SPY's last close is Friday.
    px = _crypto_panel("2026-12-06")
    asof, missing, stale = assess_freshness(px, ["SPY", "BTC-USD", "ETH-USD"])
    assert asof == pd.Timestamp("2026-12-06") and missing == [] and stale == []
    # but a crypto pair that stopped a day early IS stale (calendar days)
    px.loc[px.index[-1], "ETH-USD"] = np.nan
    assert assess_freshness(px, ["SPY", "BTC-USD", "ETH-USD"])[2] == ["ETH-USD"]


def test_forming_bars_are_dropped():
    # Run at 06:53 UTC on Wed 2026-12-09 (the failing CI run): yfinance already
    # serves a partial Dec-9 crypto bar, SPY's last close is Dec 8.
    px = _crypto_panel("2026-12-09")
    px.loc["2026-12-09", "SPY"] = np.nan
    f = loader.drop_unclosed_bars(_fields(px), now=pd.Timestamp("2026-12-09 06:53", tz="UTC"))
    assert f["close"].index.max() == pd.Timestamp("2026-12-08")
    asof, missing, stale = assess_freshness(f["close"], ["SPY", "BTC-USD", "ETH-USD"])
    assert asof == pd.Timestamp("2026-12-08") and stale == []
    # an equity bar for today is partial until after the US close...
    px.loc["2026-12-09", "SPY"] = 600.0
    f = loader.drop_unclosed_bars(_fields(px), now=pd.Timestamp("2026-12-09 15:00", tz="UTC"))
    assert pd.Timestamp("2026-12-09") not in f["close"].index
    # ...and final after it; the crypto bar for today is still partial then
    f = loader.drop_unclosed_bars(_fields(px), now=pd.Timestamp("2026-12-09 22:30", tz="UTC"))
    assert f["close"].loc["2026-12-09", "SPY"] == 600.0
    assert np.isnan(f["close"].loc["2026-12-09", "BTC-USD"])


def test_crypto_load_survives_partial_today_bar(tmp_path, monkeypatch):
    px = _crypto_panel("2026-12-09")
    px.loc["2026-12-09", "SPY"] = np.nan
    px.loc["2026-12-09", "ETH-USD"] = np.nan      # only some pairs have today's bar
    monkeypatch.setattr(loader, "_download_yf",
                        lambda t, s, e: _fields(px[[c for c in px.columns if c in t]]))
    real = loader.drop_unclosed_bars
    monkeypatch.setattr(loader, "drop_unclosed_bars",
                        lambda f, now=None: real(f, now=pd.Timestamp("2026-12-09 06:53", tz="UTC")))
    monkeypatch.setenv("V12_REQUIRE_LIVE", "1")
    cfg = _cfg(tmp_path, ["BTC-USD", "ETH-USD"])
    cfg.start, cfg.end = "2026-11-01", "2026-12-10"
    data = loader.load_prices(cfg)
    assert data.source == "yfinance" and data.stale == [] and data.asof == "2026-12-08"
