"""Full-history validation of the S2 VRP exposure timer (Phase-0 candidate).

The timer has NO fitted parameters (thresholds/multipliers are fixed in
v12/signals/vrp.py), so "out of sample" here means: the rule is applied
unchanged to every day since 2000, signal at close t -> exposure for t+1.

Honest comparisons (the timer must beat ALL of these, after costs):
  * SPY buy & hold;
  * CONSTANT exposure at the timer's own average exposure (+ T-bills) — any
    timer that is ~70% invested will have smaller drawdowns; the question is
    whether the TIMING adds anything beyond holding less;
  * a plain 21-day volatility-target overlay (the standard cheap alternative).

Validation stack: yearly folds, block-bootstrap Monte-Carlo of the Sharpe and
drawdown differences, cost/slippage stress, parameter-sensitivity grid.

    python -m experiments.backtest_vrp_timer --out docs/reports
"""
from __future__ import annotations

import argparse
import itertools
import json
import os
import sys
import warnings

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
warnings.filterwarnings("ignore")

import numpy as np
import pandas as pd

from v12.config import ExperimentConfig
from v12.data import load_prices
from v12.signals.vrp import RV_WINDOW, LOOKBACK, MULT, VIX_TICKER

BASE_COST_BPS = 2.0                     # per unit of exposure traded (SPY, very liquid)
STRESS_BPS = [5.0, 10.0, 25.0]
N_BOOT, BLOCK = 2000, 21
SEED = 12


# ----------------------------------------------------------------------- data
def load(start: str, end: str) -> pd.DataFrame:
    cfg = ExperimentConfig(name="vrp_bt")
    cfg.data.universe = [VIX_TICKER, "SPY", "^IRX"]
    cfg.data.benchmark = "SPY"
    cfg.data.rs_refs = []
    cfg.data.extra_benchmarks = []
    cfg.data.start, cfg.data.end = start, end
    cfg.data.allow_synthetic = False
    d = load_prices(cfg.data)
    px = d.close[[VIX_TICKER, "SPY", "^IRX"]].dropna(subset=["SPY", VIX_TICKER])
    px.attrs["source"] = d.source
    return px


# --------------------------------------------------------------------- signal
def rolling_pct(x: pd.Series, n: int) -> pd.Series:
    """Percentile rank of the latest value within the trailing n values (inclusive),
    exactly as in vrp.py: mean(window <= window[-1])."""
    v = x.values
    out = np.full(len(v), np.nan)
    for i in range(n - 1, len(v)):
        w = v[i - n + 1:i + 1]
        if np.isnan(w).any():
            continue
        out[i] = (w <= w[-1]).mean()
    return pd.Series(out, index=x.index)


def timer_exposure(px: pd.DataFrame, hi=0.50, lo=0.25, mult=None, rv_win=RV_WINDOW,
                   lookback=LOOKBACK) -> pd.Series:
    mult = mult or MULT
    r = px["SPY"].pct_change()
    rv = r.rolling(rv_win).std() * np.sqrt(252) * 100.0
    vrp = (px[VIX_TICKER] - rv)
    pct = rolling_pct(vrp, lookback)
    m = np.where(pct >= hi, mult["risk_on"], np.where(pct >= lo, mult["neutral"], mult["risk_off"]))
    return pd.Series(m, index=px.index).where(pct.notna())


def voltarget_exposure(px: pd.DataFrame, target=None, win=21) -> pd.Series:
    r = px["SPY"].pct_change()
    rv = r.rolling(win).std() * np.sqrt(252)
    target = target if target is not None else float(rv.median())
    return (target / rv).clip(upper=1.0)


# ------------------------------------------------------------------- backtest
def run(px: pd.DataFrame, expo: pd.Series, cost_bps: float) -> pd.Series:
    """Daily returns: exposure decided at close t, earned over t->t+1; cash at T-bill."""
    r = px["SPY"].pct_change()
    cash = (px["^IRX"].ffill() / 100.0 / 252.0).reindex(r.index).fillna(0.0)
    e = expo.shift(1)                                   # no look-ahead
    turn = e.diff().abs().fillna(0.0)
    out = e * r + (1 - e) * cash - turn * cost_bps / 1e4
    return out.dropna()


def stats(ret: pd.Series, cash: pd.Series) -> dict:
    ret = ret.dropna()
    ex = ret - cash.reindex(ret.index).fillna(0.0)
    nav = (1 + ret).cumprod()
    yrs = len(ret) / 252
    sd = ex.std()
    dd = (nav / nav.cummax() - 1).min()
    cagr = nav.iloc[-1] ** (1 / yrs) - 1 if yrs > 0 else np.nan
    return {"cagr": float(cagr), "ann_vol": float(ret.std() * np.sqrt(252)),
            "sharpe": float(ex.mean() / sd * np.sqrt(252)) if sd > 0 else np.nan,
            "max_dd": float(dd), "calmar": float(cagr / abs(dd)) if dd < 0 else np.nan,
            "days": int(len(ret))}


def max_dd(ret: np.ndarray) -> float:
    nav = np.cumprod(1 + ret)
    return float((nav / np.maximum.accumulate(nav) - 1).min())


def bootstrap(a: pd.Series, b: pd.Series, cash: pd.Series, n=N_BOOT, block=BLOCK, seed=SEED):
    """Stationary-ish moving-block bootstrap on aligned daily pairs.
    Returns P(Sharpe_a > Sharpe_b) and P(MaxDD_a shallower than MaxDD_b)."""
    idx = a.index.intersection(b.index)
    A, B = a.loc[idx].values, b.loc[idx].values
    C = cash.reindex(idx).fillna(0.0).values
    T = len(idx)
    rng = np.random.default_rng(seed)
    nb = int(np.ceil(T / block))
    ds, dd = [], []
    for _ in range(n):
        starts = rng.integers(0, T - block, nb)
        ii = (starts[:, None] + np.arange(block)).ravel()[:T]
        ea, eb = A[ii] - C[ii], B[ii] - C[ii]
        sa = ea.mean() / ea.std() * np.sqrt(252)
        sb = eb.mean() / eb.std() * np.sqrt(252)
        ds.append(sa - sb)
        dd.append(max_dd(A[ii]) - max_dd(B[ii]))
    ds, dd = np.array(ds), np.array(dd)
    return {"p_sharpe_better": float((ds > 0).mean()),
            "sharpe_diff_ci90": [float(np.quantile(ds, .05)), float(np.quantile(ds, .95))],
            "p_dd_shallower": float((dd > 0).mean()),
            "dd_diff_ci90": [float(np.quantile(dd, .05)), float(np.quantile(dd, .95))]}


# ----------------------------------------------------------------------- main
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--start", default="1999-01-01")
    ap.add_argument("--end", default=None)
    ap.add_argument("--out", default="results/vrp_timer")
    a = ap.parse_args()
    end = a.end or pd.Timestamp.today().strftime("%Y-%m-%d")
    os.makedirs(a.out, exist_ok=True)

    px = load(a.start, end)
    cash = (px["^IRX"].ffill() / 100.0 / 252.0).fillna(0.0)
    expo = timer_exposure(px)
    first = expo.first_valid_index()
    px_e = px.loc[first:]

    timer = run(px_e, expo.loc[first:], BASE_COST_BPS)
    spy = run(px_e, pd.Series(1.0, index=px_e.index), 0.0)
    avg_e = float(expo.loc[first:].mean())
    const = run(px_e, pd.Series(avg_e, index=px_e.index), 0.0)
    vt = run(px_e, voltarget_exposure(px_e).loc[first:], BASE_COST_BPS)
    idx = timer.index.intersection(spy.index).intersection(vt.index)
    timer, spy, const, vt = timer.loc[idx], spy.loc[idx], const.loc[idx], vt.loc[idx]

    res = {"data_source": px.attrs.get("source"), "span": [str(idx.min().date()), str(idx.max().date())],
           "rule": {"thresholds_pct": [0.25, 0.50], "mult": MULT, "rv_window": RV_WINDOW,
                    "lookback": LOOKBACK, "execution": "signal at close t, exposure over t->t+1",
                    "cash": "13-week T-bill (^IRX)", "base_cost_bps": BASE_COST_BPS},
           "avg_exposure": avg_e,
           "time_in_state": {k: float(v) for k, v in
                             expo.loc[idx].map({MULT['risk_on']: 'risk_on', MULT['neutral']: 'neutral',
                                                MULT['risk_off']: 'risk_off'}).value_counts(normalize=True).items()},
           "annual_turnover": float(expo.loc[idx].diff().abs().sum() / (len(idx) / 252)),
           "full": {"vrp_timer": stats(timer, cash), "spy": stats(spy, cash),
                    "constant_avg_exposure": stats(const, cash), "vol_target": stats(vt, cash)}}

    # cost / slippage stress
    res["cost_stress"] = {f"{c:g}bps": stats(run(px_e, expo.loc[first:], c).loc[idx], cash)
                          for c in [BASE_COST_BPS] + STRESS_BPS}

    # yearly folds
    yr = []
    for y, g in timer.groupby(timer.index.year):
        if len(g) < 120:
            continue
        s_t, s_s, s_c = (stats(x.loc[g.index], cash) for x in (timer, spy, const))
        yr.append({"year": int(y), "timer_ret": (1 + g).prod() - 1,
                   "spy_ret": float((1 + spy.loc[g.index]).prod() - 1),
                   "timer_sharpe": s_t["sharpe"], "spy_sharpe": s_s["sharpe"],
                   "const_sharpe": s_c["sharpe"], "timer_dd": s_t["max_dd"], "spy_dd": s_s["max_dd"],
                   "avg_expo": float(expo.loc[g.index].mean())})
    yr = pd.DataFrame(yr)
    d_spy = yr["timer_sharpe"] - yr["spy_sharpe"]
    d_const = yr["timer_sharpe"] - yr["const_sharpe"]
    res["folds"] = {"n": int(len(yr)),
                    "beat_spy_sharpe": int((d_spy > 0).sum()),
                    "beat_const_sharpe": int((d_const > 0).sum()),
                    "shallower_dd_than_spy": int((yr["timer_dd"] > yr["spy_dd"]).sum()),
                    "t_sharpe_vs_spy": float(d_spy.mean() / d_spy.std(ddof=1) * np.sqrt(len(d_spy))),
                    "t_sharpe_vs_const": float(d_const.mean() / d_const.std(ddof=1) * np.sqrt(len(d_const)))}
    yr.to_csv(f"{a.out}/vrp_timer_yearly.csv", index=False)

    # Monte-Carlo (block bootstrap)
    res["bootstrap_vs_spy"] = bootstrap(timer, spy, cash)
    res["bootstrap_vs_const"] = bootstrap(timer, const, cash)

    # crisis windows
    crises = {"GFC 2008-09": ("2007-10-01", "2009-06-30"), "Euro/US downgrade 2011": ("2011-05-01", "2011-12-31"),
              "Volmageddon/Q4 2018": ("2018-01-15", "2018-12-31"), "COVID 2020": ("2020-02-15", "2020-06-30"),
              "Bear 2022": ("2022-01-01", "2022-12-31"), "Paper period 2026": ("2026-07-22", "2026-11-30")}
    res["crises"] = {}
    for k, (s, e) in crises.items():
        sl = idx[(idx >= s) & (idx <= e)]
        if len(sl) < 20:
            continue
        res["crises"][k] = {"timer_ret": float((1 + timer.loc[sl]).prod() - 1),
                            "spy_ret": float((1 + spy.loc[sl]).prod() - 1),
                            "const_ret": float((1 + const.loc[sl]).prod() - 1),
                            "timer_dd": max_dd(timer.loc[sl].values), "spy_dd": max_dd(spy.loc[sl].values)}

    # parameter sensitivity (robustness, NOT selection: the reported rule is fixed)
    grid = []
    for (lo, hi), (n_mult, off_mult), rvw, lb in itertools.product(
            [(0.20, 0.45), (0.25, 0.50), (0.30, 0.55)], [(0.6, 0.3), (0.5, 0.0), (0.7, 0.4)],
            [10, 21, 42], [126, 252, 504]):
        e = timer_exposure(px, hi=hi, lo=lo, mult={"risk_on": 1.0, "neutral": n_mult, "risk_off": off_mult},
                           rv_win=rvw, lookback=lb)
        t = run(px, e, BASE_COST_BPS).reindex(idx).dropna()
        c = run(px, pd.Series(float(e.loc[t.index].mean()), index=px.index), 0.0).loc[t.index]
        st, sc = stats(t, cash), stats(c, cash)
        grid.append({"lo": lo, "hi": hi, "neutral": n_mult, "off": off_mult, "rv_win": rvw, "lookback": lb,
                     "sharpe": st["sharpe"], "max_dd": st["max_dd"], "const_sharpe": sc["sharpe"],
                     "beats_const": st["sharpe"] > sc["sharpe"]})
    grid = pd.DataFrame(grid)
    grid.to_csv(f"{a.out}/vrp_timer_sensitivity.csv", index=False)
    res["sensitivity"] = {"n": int(len(grid)), "beats_const": int(grid["beats_const"].sum()),
                          "sharpe_min": float(grid["sharpe"].min()), "sharpe_median": float(grid["sharpe"].median()),
                          "sharpe_max": float(grid["sharpe"].max()),
                          "spy_sharpe": res["full"]["spy"]["sharpe"]}

    pd.DataFrame({"vrp_timer": timer, "spy": spy, "constant": const, "vol_target": vt,
                  "exposure": expo.loc[idx]}).to_csv(f"{a.out}/vrp_timer_daily.csv")
    with open(f"{a.out}/vrp_timer_summary.json", "w") as f:
        json.dump(res, f, indent=2, default=float)
    print(json.dumps({k: res[k] for k in ("data_source", "span", "avg_exposure", "full", "folds",
                                          "bootstrap_vs_spy", "bootstrap_vs_const", "sensitivity")},
                     indent=1, default=float))


if __name__ == "__main__":
    main()
