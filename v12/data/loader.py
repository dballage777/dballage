"""Price data loading.

Primary source: yfinance (works in Codespaces/Colab/Digital Ocean).
Cache: on-disk parquet/csv keyed by (ticker, start, end) so repeated runs are
fast and reproducible.
Fallback: a regime-switching synthetic generator used only when the network is
unavailable. Synthetic data carries a *known faint* cross-sectional signal so
the validation machinery has something honest to (fail to) find — it must NOT
be interpreted as real alpha.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import Dict, List, Optional

import numpy as np
import pandas as pd

from ..utils import get_logger

log = get_logger("data")


@dataclass
class PriceData:
    """A tidy OHLCV panel.

    Each field is a DataFrame indexed by date, columns = tickers.
    """
    open: pd.DataFrame
    high: pd.DataFrame
    low: pd.DataFrame
    close: pd.DataFrame
    volume: pd.DataFrame
    source: str = "unknown"
    # data-quality stamp (live downloads): tickers dropped because they had no
    # data at all (missing) or whose last real bar lagged the panel (stale).
    missing: List[str] = field(default_factory=list)
    stale: List[str] = field(default_factory=list)
    asof: Optional[str] = None            # last real bar date in the panel

    @property
    def quality(self) -> dict:
        return {"source": self.source, "asof": self.asof,
                "missing": list(self.missing), "stale": list(self.stale)}

    @property
    def tickers(self) -> List[str]:
        return list(self.close.columns)

    @property
    def dates(self) -> pd.DatetimeIndex:
        return self.close.index

    def slice(self, tickers: List[str]) -> "PriceData":
        keep = [t for t in tickers if t in self.close.columns]
        return PriceData(
            self.open[keep], self.high[keep], self.low[keep],
            self.close[keep], self.volume[keep], self.source,
            list(self.missing), list(self.stale), self.asof,
        )


# ----------------------------------------------------------------- freshness
# Root cause of the 2026 paper-ledger corruption: partial yfinance downloads
# (rate-limits) left some tickers without recent bars, and an UNLIMITED
# forward-fill silently froze them at their last price -> 0.00% "returns" and
# decisions made on stale prices. These helpers make that impossible.
MAX_FFILL_DAYS = 3          # interior gaps (halts/holidays) only
MAX_BAD_FRACTION = 0.5      # more bad tickers than this => treat download as failed


def _bday_lag(last: pd.Timestamp, ref: pd.Timestamp) -> int:
    """Business days strictly after ``last`` up to and including ``ref``.
    Fri -> Sun = 0 (weekend), Fri -> Mon = 1."""
    if pd.isna(last):
        return 10 ** 6
    a = (pd.Timestamp(last) + pd.Timedelta(days=1)).date()
    b = (pd.Timestamp(ref) + pd.Timedelta(days=1)).date()
    return int(np.busday_count(a, b)) if b > a else 0


def _is_24_7(ticker: str) -> bool:
    """Crypto pairs (yfinance ``XXX-USD``) trade every day, around the clock."""
    return str(ticker).upper().endswith("-USD")


# US cash close is 16:00 New York = 21:00 UTC in winter / 20:00 in summer; daily
# bars are only treated as final after this UTC time (conservative for both).
EQUITY_CLOSE_UTC = (21, 15)


def drop_unclosed_bars(fields: Dict[str, pd.DataFrame], now: Optional[pd.Timestamp] = None):
    """Blank out daily bars that are still forming at download time.

    yfinance serves a bar for *today* while the session is open (crypto: the
    UTC day closes at 24:00, so today's crypto bar is ALWAYS partial). Deciding
    on a partial bar is trading on an intraday price, and mixing it with
    yesterday's equity closes made the freshness gate call the benchmark stale.
    """
    now = pd.Timestamp.now(tz="UTC") if now is None else pd.Timestamp(now)
    if now.tzinfo is None:
        now = now.tz_localize("UTC")
    today = pd.Timestamp(now.date())
    equity_closed = (now.hour, now.minute) >= EQUITY_CLOSE_UTC
    out = {}
    for k, v in fields.items():
        v = v.copy()
        idx = pd.DatetimeIndex(v.index)
        if idx.tz is not None:
            idx = idx.tz_convert(None)
        forming = idx.normalize() >= today
        if forming.any():
            for t in v.columns:
                if _is_24_7(t) or not equity_closed:
                    v.loc[forming, t] = np.nan
            v = v.dropna(how="all")
        out[k] = v
    return out


def assess_freshness(close: pd.DataFrame, tickers: List[str], max_lag_bdays: int = 0):
    """Return (asof, missing, stale): ``asof`` = latest real bar in the panel;
    ``missing`` = tickers with no data; ``stale`` = tickers whose last REAL bar
    lags ``asof`` by more than ``max_lag_bdays``.

    The lag is measured per ticker on that ticker's own calendar: calendar days
    for 24/7 crypto, business days for everything else. (A mixed crypto+SPY
    panel used to measure SPY in calendar days, so on Sunday SPY's Friday close
    looked 2 days stale and the whole run aborted.)"""
    present = [t for t in tickers if t in close.columns and close[t].notna().any()]
    missing = [t for t in tickers if t not in present]
    if not present:
        return None, missing, []
    last = {t: close[t].last_valid_index() for t in present}
    asof = max(last.values())

    def lag(t):
        if _is_24_7(t):
            return (pd.Timestamp(asof) - pd.Timestamp(last[t])).days
        return _bday_lag(last[t], asof)

    stale = [t for t in present if lag(t) > max_lag_bdays]
    return asof, missing, stale


def _merge_fields(base: Dict[str, pd.DataFrame], extra: Dict[str, pd.DataFrame], tickers):
    out = {}
    for k, v in base.items():
        e = extra.get(k)
        if e is None:
            out[k] = v
            continue
        keep = [t for t in tickers if t in e.columns and e[t].notna().any()]
        if not keep:
            out[k] = v
            continue
        v = v.drop(columns=[t for t in keep if t in v.columns])
        out[k] = pd.concat([v, e[keep]], axis=1).sort_index()
    return out


def _live_only() -> bool:
    """Live/paper runs set V12_REQUIRE_LIVE=1: never substitute synthetic data."""
    return os.environ.get("V12_REQUIRE_LIVE") == "1"


def _cache_path(cache_dir: str, key: str) -> str:
    os.makedirs(cache_dir, exist_ok=True)
    return os.path.join(cache_dir, f"{key}.parquet")


def _download_yf(tickers: List[str], start: str, end: str) -> Optional[Dict[str, pd.DataFrame]]:
    try:
        import yfinance as yf  # noqa
    except Exception:
        log.warning("yfinance not installed; cannot fetch live data.")
        return None
    try:
        raw = yf.download(tickers, start=start, end=end, progress=False,
                          auto_adjust=True, group_by="column", threads=True)
    except Exception as e:  # pragma: no cover - network dependent
        log.warning("yfinance download failed: %s", e)
        return None
    if raw is None or len(raw) == 0:
        return None
    fields = {}
    # yfinance returns a column MultiIndex (field, ticker) when group_by="column"
    for field in ["Open", "High", "Low", "Close", "Volume"]:
        try:
            sub = raw[field]
        except Exception:
            return None
        if isinstance(sub, pd.Series):
            sub = sub.to_frame(tickers[0])
        fields[field.lower()] = sub.dropna(how="all")
    return fields


def _synthetic(tickers: List[str], start: str, end: str, seed: int,
               signal_strength: float = 1.0) -> Dict[str, pd.DataFrame]:
    """Regime-switching GBM with a faint, *causal* cross-sectional signal.

    Construction (so we know exactly what a model *could* learn):
      - A latent market factor with two volatility regimes (calm/stressed).
      - Each name loads on the market factor (beta) + idiosyncratic noise.
      - A small, persistent "quality" tilt: names with higher latent quality
        earn a tiny positive drift premium. This is the only learnable edge,
        and it is intentionally weak (signal-to-noise is realistic).
    """
    rng = np.random.default_rng(seed)
    dates = pd.bdate_range(start=start, end=end)
    n, m = len(dates), len(tickers)

    # Regime process: Markov switch between calm (low vol) and stress (high vol)
    p_stay = np.array([0.985, 0.95])  # calm sticky, stress less so
    regime = np.zeros(n, dtype=int)
    for t in range(1, n):
        stay = rng.random() < p_stay[regime[t - 1]]
        regime[t] = regime[t - 1] if stay else 1 - regime[t - 1]
    mkt_vol = np.where(regime == 0, 0.008, 0.022)
    mkt_drift = np.where(regime == 0, 0.0004, -0.0006)
    mkt_ret = rng.normal(mkt_drift, mkt_vol)

    beta = rng.uniform(0.6, 1.4, size=m)
    quality = rng.normal(0, 1, size=m)              # latent persistent quality
    idio_vol = rng.uniform(0.010, 0.025, size=m)
    quality_premium = 0.00020 * signal_strength      # ~5bp/wk at strength 1.0

    # Base daily returns: market factor + idiosyncratic noise + faint quality drift.
    base = (
        np.outer(mkt_ret, beta)
        + rng.normal(0, 1, size=(n, m)) * idio_vol
        + quality * quality_premium
    )

    # Observable, learnable momentum factor: part of day-t return is proportional
    # to the cross-sectionally z-scored trailing 20-day return *known at t-1*. This
    # is a genuine, point-in-time-predictable signal that the mom_* / csrank_mom
    # features can capture — so the recovery test actually exercises the ML path.
    # It vanishes at signal_strength=0 (pure noise -> no learnable edge).
    mom_coef = 0.0009 * signal_strength
    logp0 = np.log(100.0)
    log_prices = np.empty((n, m))
    cum = np.full(m, logp0)
    for t in range(n):
        r_t = base[t].copy()
        if mom_coef > 0 and t >= 21:
            trailing = log_prices[t - 1] - log_prices[t - 21]
            sd = trailing.std()
            if sd > 0:
                z = (trailing - trailing.mean()) / sd
                r_t = r_t + mom_coef * z          # momentum predictability
        cum = cum + r_t
        log_prices[t] = cum
    close = pd.DataFrame(np.exp(log_prices), index=dates, columns=tickers)

    # Realized daily returns (for volume's activity proxy)
    rets = np.vstack([np.zeros((1, m)), np.diff(log_prices, axis=0)])

    # Build plausible OHLCV around close
    intraday = np.abs(rng.normal(0, 0.006, size=(n, m)))
    high = close * (1 + intraday)
    low = close * (1 - intraday)
    open_ = close.shift(1).fillna(close.iloc[0])
    base_vol = rng.uniform(2e6, 2e7, size=m)
    volume = pd.DataFrame(
        base_vol * (1 + np.abs(rets) * 30) * rng.uniform(0.7, 1.3, size=(n, m)),
        index=dates, columns=tickers,
    ).round()

    return {
        "open": open_, "high": pd.DataFrame(high, index=dates, columns=tickers),
        "low": pd.DataFrame(low, index=dates, columns=tickers),
        "close": close, "volume": volume,
    }


def load_prices(cfg) -> PriceData:
    """Load OHLCV for universe + benchmark + RS refs.

    ``cfg`` is a DataConfig (see v12.config).
    """
    all_tickers = sorted(set(cfg.universe) | {cfg.benchmark} | set(cfg.rs_refs)
                         | set(getattr(cfg, "extra_benchmarks", [])))
    key = f"prices_{hash((tuple(all_tickers), cfg.start, cfg.end, getattr(cfg, 'signal_strength', 1.0), cfg.synthetic_seed)) & 0xFFFFFFFF:x}"
    path = _cache_path(cfg.cache_dir, key)

    src_path = path + ".source"
    cached_src = open(src_path).read().strip() if os.path.exists(src_path) else "cache"
    # live/paper runs only reuse caches known to hold real downloads
    cache_ok = cached_src == "yfinance" or (cfg.allow_synthetic and not _live_only())
    if os.path.exists(path) and cache_ok:
        log.info("Loading cached prices from %s (%s)", path, cached_src)
        panel = pd.read_parquet(path)
        fields = {f: panel[f].unstack("ticker") for f in
                  ["open", "high", "low", "close", "volume"]}
        close = fields["close"]
        asof = close.apply(lambda c: c.last_valid_index()).max() if close.notna().any().any() else None
        return PriceData(**{k: fields[k] for k in
                            ["open", "high", "low", "close", "volume"]}, source=cached_src,
                         asof=None if asof is None else f"{pd.Timestamp(asof):%Y-%m-%d}")

    fields = _download_yf(all_tickers, cfg.start, cfg.end)
    if fields is not None:
        fields = drop_unclosed_bars(fields)
    source = "yfinance"
    missing: List[str] = []
    stale: List[str] = []
    asof = None
    # point-in-time research universes legitimately contain names that STOPPED
    # trading (delisted/acquired) and names yfinance no longer serves: keep the
    # former (not "stale"), drop the latter, and never fail the download for them.
    pit = getattr(cfg, "universe_source", "static") not in (None, "", "static")
    if fields is not None:
        asof, missing, stale = assess_freshness(fields["close"], all_tickers)
        if pit:
            stale = []
        bad = missing + stale
        if bad:
            # retry the bad names once on their own (partial/rate-limited batch)
            log.warning("Data freshness: %d missing, %d stale -> retrying %s",
                        len(missing), len(stale), bad[:10])
            retry = _download_yf(bad, cfg.start, cfg.end)
            if retry is not None:
                retry = drop_unclosed_bars(retry)
                fields = _merge_fields(fields, retry, bad)
                asof, missing, stale = assess_freshness(fields["close"], all_tickers)
                if pit:
                    stale = []
        bad = missing + stale
        must_have = {cfg.benchmark}
        frac_bad = 0.0 if pit else len(bad) / len(all_tickers)
        if bad and (frac_bad > MAX_BAD_FRACTION or must_have & set(bad)):
            log.warning("Live download unusable (%d/%d bad incl. benchmark=%s).",
                        len(bad), len(all_tickers), cfg.benchmark in bad)
            fields = None
        elif bad:
            log.warning("DROPPING %d ticker(s) without fresh data (asof %s): missing=%s stale=%s",
                        len(bad), None if asof is None else f"{asof:%Y-%m-%d}", missing, stale)
            fields = {k: v.drop(columns=[t for t in bad if t in v.columns])
                      for k, v in fields.items()}
    if fields is None:
        if not cfg.allow_synthetic or _live_only():
            raise RuntimeError("Live data unavailable or stale and synthetic disabled "
                               "(refusing to trade on frozen/synthetic prices).")
        log.warning("Falling back to SYNTHETIC data (pipeline validation only, NOT alpha).")
        fields = _synthetic(all_tickers, cfg.start, cfg.end, cfg.synthetic_seed,
                            getattr(cfg, "signal_strength", 1.0))
        source = "synthetic"
        missing, stale, asof = [], [], None

    # align on a common index; LIMITED forward-fill bridges short interior gaps
    # (halts/holidays) only — never freezes a series that stopped updating
    common = None
    for f in fields.values():
        common = f.index if common is None else common.union(f.index)
    fields = {k: v.reindex(common).ffill(limit=MAX_FFILL_DAYS).dropna(how="all")
              for k, v in fields.items()}

    data = PriceData(
        open=fields["open"], high=fields["high"], low=fields["low"],
        close=fields["close"], volume=fields["volume"], source=source,
        missing=missing, stale=stale,
        asof=None if asof is None else f"{pd.Timestamp(asof):%Y-%m-%d}",
    )
    if missing or stale:
        return data          # never cache a degraded panel (next run must re-fetch)

    # persist cache (tidy/long form so it round-trips cleanly)
    try:
        long = pd.concat(
            {f: getattr(data, f).stack() for f in ["open", "high", "low", "close", "volume"]},
            axis=1,
        )
        long.index.names = ["date", "ticker"]
        long.to_parquet(path)
        with open(src_path, "w") as f:
            f.write(source)
        log.info("Cached prices -> %s (%s)", path, source)
    except Exception as e:  # parquet engine optional
        log.warning("Could not cache prices (%s); continuing.", e)

    return data
