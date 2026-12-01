"""Phase-0 item B: survivorship reality check (as far as free data allows).

Compares the SAME validated minimal model on:
  A. STATIC  — today's S&P 500 constituents (classic survivorship bias);
  B. PIT     — every name that was an S&P 500 member at the time, masked to its
               membership window (config/universe_sp500_pit.csv, rebuilt from
               Wikipedia by scripts/build_sp500_pit.py).
The A-B gap is the survivorship effect. B is still optimistic: names that free
data (yfinance) no longer serves cannot be included — this script measures that
coverage gap so it is reported, not hidden.

    python -m experiments.survivorship_check coverage      # price coverage of PIT names
    python -m experiments.survivorship_check summarize     # compare finished runs

The runs themselves use experiments.run_experiment with identical flags plus
--universe-file (A) or --pit (B); see docs/reports/SURVIVORSHIP_CHECK.md.
"""
from __future__ import annotations

import json
import os
import sys
import warnings

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
warnings.filterwarnings("ignore")

import numpy as np
import pandas as pd

PIT = "config/universe_sp500_pit.csv"
START, END = "2015-01-01", "2026-11-30"
OUT = "docs/reports/data/survivorship"


def coverage():
    from v12.config import ExperimentConfig
    from v12.data import load_prices
    from v12.data.universe import resolve_universe
    cfg = ExperimentConfig()
    cfg.data.universe_source = PIT
    cfg.data.start, cfg.data.end = START, END
    tickers, meta = resolve_universe(cfg.data)
    cfg.data.universe = tickers
    data = load_prices(cfg.data)
    m = pd.read_csv(PIT, comment="#", parse_dates=["start", "end"])
    close = data.close
    s0, s1 = pd.Timestamp(START), close.index.max()
    rows = []
    for _, r in m.iterrows():
        a = max(r["start"] if pd.notna(r["start"]) else s0, s0)
        b = min(r["end"] if pd.notna(r["end"]) else s1, s1)
        if a > b:
            continue
        days = close.index[(close.index >= a) & (close.index <= b)]
        have = (close[r["ticker"]].reindex(days).notna().mean()
                if r["ticker"] in close.columns and len(days) else 0.0)
        rows.append({"ticker": r["ticker"], "start": a.date(), "end": b.date(),
                     "removed": pd.notna(r["end"]) and r["end"] < s1, "days": len(days),
                     "coverage": float(have)})
    cov = pd.DataFrame(rows)
    os.makedirs(OUT, exist_ok=True)
    cov.to_csv(f"{OUT}/pit_price_coverage.csv", index=False)
    w = lambda g: float((g["coverage"] * g["days"]).sum() / g["days"].sum()) if g["days"].sum() else np.nan
    summ = {"source": data.source, "n_pit_names": int(cov["ticker"].nunique()),
            "member_day_coverage_all": w(cov),
            "member_day_coverage_current": w(cov[~cov["removed"]]),
            "member_day_coverage_removed": w(cov[cov["removed"]]),
            "removed_names": int(cov[cov["removed"]]["ticker"].nunique()),
            "removed_names_no_data": int(cov[cov["removed"] & (cov["coverage"] == 0)]["ticker"].nunique()),
            "removed_names_partial": int(cov[cov["removed"] & (cov["coverage"] > 0)
                                             & (cov["coverage"] < 0.9)]["ticker"].nunique()),
            "missing_from_download": list(data.missing)}
    with open(f"{OUT}/pit_coverage_summary.json", "w") as f:
        json.dump(summ, f, indent=2, default=str)
    print(json.dumps({k: v for k, v in summ.items() if k != "missing_from_download"}, indent=1))


def summarize(names=("surv_broad54", "surv_static_sp500", "surv_pit_sp500")):
    out = {}
    for n in names:
        p = f"results/{n}_metrics.json"
        if not os.path.exists(p):
            continue
        m = json.load(open(p))
        out[n] = {"data_source": m["data_source"], "survivorship_safe": m["survivorship_safe"],
                  "n_tickers": m.get("n_tickers_loaded"), "oos_span": m.get("oos_span"),
                  "ic_mean": m["ic"]["ic_mean"], "fold_t": m["ic"].get("fold_t"),
                  "fold_n": m["ic"].get("fold_n"),
                  "ls_sharpe": m["long_short"]["sharpe"], "ls_total": m["long_short"]["total_return"],
                  "ls_cagr": m["long_short"].get("cagr"), "ls_max_dd": m["long_short"].get("max_drawdown"),
                  "strat_sharpe": m["strategy"]["sharpe"], "strat_cagr": m["strategy"].get("cagr"),
                  "strat_max_dd": m["strategy"].get("max_drawdown"),
                  "spy_sharpe": m["spy"]["sharpe"], "spy_cagr": m["spy"].get("cagr"),
                  "spy_max_dd": m["spy"].get("max_drawdown")}
    os.makedirs(OUT, exist_ok=True)
    with open(f"{OUT}/survivorship_summary.json", "w") as f:
        json.dump(out, f, indent=2, default=float)
    print(json.dumps(out, indent=1, default=float))


if __name__ == "__main__":
    {"coverage": coverage, "summarize": summarize}[sys.argv[1] if len(sys.argv) > 1 else "summarize"]()
