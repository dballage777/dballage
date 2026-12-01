"""Regression (CI run 2026-12-01): when the loader drops a ticker without fresh data
(delisted/renamed, e.g. MATIC-USD, SQ), sleeve builders must use the names that
loaded instead of raising KeyError on the configured universe."""
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from v12.data import loader


@pytest.fixture
def drop_one(monkeypatch):
    real = loader.load_prices

    def fake(cfg):
        cfg.allow_synthetic = True
        d = real(cfg)                                   # synthetic in tests
        victim = [t for t in cfg.universe if t in d.close.columns and t != cfg.benchmark][-1]
        keep = [c for c in d.close.columns if c != victim]
        out = d.slice(keep)
        out.missing = [victim]
        return out
    monkeypatch.setenv("V12_REQUIRE_LIVE", "0")
    monkeypatch.setattr(loader, "_download_yf", lambda *a, **k: None)
    return fake


def test_crypto_sleeve_survives_dropped_ticker(drop_one, monkeypatch, tmp_path):
    from v12.strategies import crypto_sleeve
    monkeypatch.setattr(crypto_sleeve, "load_prices", drop_one)
    res = crypto_sleeve.build_crypto_sleeve(end="2024-06-01",
                                            universe=["BTC-USD", "ETH-USD", "SOL-USD", "XRP-USD"])
    assert res is not None


def test_stock_sleeve_survives_dropped_ticker(drop_one, monkeypatch):
    from v12.strategies import stock_sleeve
    monkeypatch.setattr(stock_sleeve, "load_prices", drop_one)
    res = stock_sleeve.build_stock_sleeve(end="2024-06-01",
                                          universe=["AAPL", "MSFT", "NVDA", "JPM", "XOM", "JNJ"])
    assert res is not None
