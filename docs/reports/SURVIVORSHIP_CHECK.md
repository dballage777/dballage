# Phase 0 · Item B — Survivorship Reality Check (2026-12-01)

> **Data source:** real yfinance prices, 2015-01-01 → 2026-11-30. The OOS span is
> 2018-08-24 → 2026-09-02 (32 purged and embargoed walk-forward folds, all
> leakage checks passed). Produced by `experiments/run_experiment.py` with
> identical flags per universe, summarized by `experiments/survivorship_check.py`.
> Raw outputs: [`data/survivorship/`](data/survivorship/). Not investment advice.

## Question

Is the V14 "minimal model" (low-volatility + cross-sectional features) real
stock-selection skill, or **survivorship beta**? Survivorship beta is the result of
testing only on companies that are still in the index today. Losers that dropped
out are invisible, so any rule tilted toward "stocks like today's survivors" looks
good.

## Method

The **same model** was run on three universes. The model: ridge regression, the 9
pruned volatility + cross-sectional features, a 60-day horizon, 32 folds, and
the standard costs (1 bps commission + 5 bps slippage). The universes:

| run | universe | bias |
|---|---|---|
| A0 | the original 54-name "broad" list (V14) | survivorship-biased |
| A | **today's** S&P 500 constituents (503) | survivorship-biased |
| B | **point-in-time S&P 500**: every stock that was a member at the time (750 names since 2015), each counted only while it was a member | survivorship-controlled* |

Membership history was rebuilt from Wikipedia's dated change log (406 events)
by `scripts/build_sp500_pit.py`. The reconstruction gives about 500 members on
every check date (2015, 2018, 2022, 2026).

\* **Residual bias that free data cannot remove:** yfinance has prices for
**89.5%** of member-days overall, but only **45%** of member-days of names later
removed. 158 of 259 removed names (mostly acquired or failed companies) have no
data at all. These missing names skew toward losers, so **B is still
optimistic**: the true survivorship-free result is likely worse than B.

## Results

| | A0: 54 names | A: S&P 500 today | **B: S&P 500 point-in-time** |
|---|---|---|---|
| OOS rank-IC | 0.050 | 0.056 | **0.011** |
| Fold t-stat (32 folds) | 1.51 | **2.32** | **0.50** |
| **Long-short Sharpe after costs (§4b)** | 0.56 | 0.64 | **−0.05** |
| Long-short total return | +48% | +42% | **−5%** |
| Long-only strategy Sharpe / CAGR | 0.53 / 8.3% | 0.57 / 9.0% | 0.41 / 5.5% |
| SPY Sharpe / CAGR (same window) | 0.81 / 14.7% | 0.81 / 14.7% | 0.81 / 14.7% |

## Verdict: Phase 0 FAILS

The roadmap gate requires a long-short Sharpe clearly positive after costs **and**
an edge that survives a less-biased universe. On today's index members the signal
looks significant (t = 2.32). On the same index **as it actually was**, the IC
falls by about 80%, t falls to 0.5, and the long-short spread is **negative after
costs**.

The cross-sectional "edge" was survivorship beta. The real number is probably
worse still, because the missing delisted names are disproportionately losers.

## Related corrections found while reproducing V14

* The documented minimal-model **t = 2.04 does not reproduce.** The same scorecard
  (ridge, 9 features, original window ending 2026-06-20) gives IC **0.0556**,
  matching the documented 0.0554, but t = **1.80**. Through 2026-11-30 it gives
  IC 0.050, t = **1.51**. On its own 54-name universe the signal was never
  significant at the project's |t| > 2 bar.
* 2026 out-of-sample IC is negative (−0.048 on the 54-name scorecard). This is
  consistent with the paper-trading result.

## What this means for the roadmap

* Phases 1–5 stay **blocked** for the stock-selection model. Per the gate: go back
  to research, not forward to risk, execution or deployment.
* The regime gate's drawdown benefit was measured on top of a signal that is not
  real. An exposure overlay (vol-target, with optional VRP crisis-override; see
  [`VRP_TIMER_BACKTEST.md`](VRP_TIMER_BACKTEST.md)) can be studied **on SPY
  itself**. It needs no stock-picking signal, and the survivorship problem does
  not apply.
* Credible alpha paths remain: orthogonal data, or a structurally inefficient
  universe. Any future signal must be tested on `config/universe_sp500_pit.csv`
  from the start.

## Reproduce

```bash
python scripts/build_sp500_pit.py --archived <rev.html> --current <now.html> --out config
```

```bash
COMMON="--horizon 60 --families volatility,cross_sectional --prune-corr 0.9 --models ridge --no-stack --folds 32 --start 2015-01-01 --end 2026-11-30"
```

```bash
python -m experiments.run_experiment --broad $COMMON --name surv_broad54
```

```bash
python -m experiments.run_experiment --universe-file config/universe_sp500_current.txt $COMMON --name surv_static_sp500
```

```bash
python -m experiments.run_experiment --pit config/universe_sp500_pit.csv $COMMON --name surv_pit_sp500
```

```bash
python -m experiments.survivorship_check coverage
```

```bash
python -m experiments.survivorship_check summarize
```
