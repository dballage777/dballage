# VRP Exposure Timer — Full-History Validation (2026-12-01)

> **Data source:** real yfinance (^VIX, SPY total return, ^IRX T-bills), 2000-03-03 →
> 2026-11-30, 6,729 trading days. Produced by
> `python -m experiments.backtest_vrp_timer`. Raw outputs:
> [`data/vrp_timer/`](data/vrp_timer/). Not investment advice.

## Why this test

The paper-trading audit showed the observe-only VRP timer (S2) as the only component
beating SPY on real prices (+3.2% vs −1.7%, max DD −5.2% vs −11.5%, 91 days). Ninety
days proves nothing, so it was run through the full validation stack.

**The rule is fixed and was not tuned here:** it uses the exact thresholds and
multipliers from `v12/signals/vrp.py`.
- **Signal:** VRP = VIX − 21-day realized vol. Its percentile within the trailing
  252 days sets the state: ≥ 50% risk-on (1.0), ≥ 25% neutral (0.6), else
  risk-off (0.3).
- **Execution:** the signal at close t sets the exposure for t→t+1, with no look-ahead.
- **Cash** earns T-bills. **Costs:** 2 bps per unit of exposure traded.

## Results

| | VRP timer | SPY | same avg exposure (72%) | 21-day vol target |
|---|---|---|---|---|
| CAGR | 8.1% | **8.3%** | 6.9% | 7.5% |
| Sharpe (excess) | 0.47 | 0.41 | 0.41 | **0.48** |
| Ann. volatility | 14.7% | 19.2% | 13.9% | **12.6%** |
| Max drawdown | −46.0% | −55.2% | −42.5% | **−40.7%** |
| Calmar | 0.18 | 0.15 | 0.16 | **0.18** |

The timer averages 72% exposure: risk-on 51% of days, neutral 23%, risk-off 26%.
It turns its exposure over about 18× a year.

### Validation stack

| test | result | pass? |
|---|---|---|
| Yearly folds (27): Sharpe beats SPY | 10 / 27 years; fold t = −1.05 | ❌ |
| Yearly folds: shallower drawdown than SPY | 25 / 27 years | ✅ |
| Block bootstrap (2,000 × 21-day blocks): P(Sharpe > SPY) | 76%; 90% CI of difference [−0.07, +0.18] | ❌ not significant |
| Bootstrap: P(drawdown shallower than SPY) | 98% | ✅ |
| Bootstrap vs **same average exposure**: P(drawdown shallower) | 59% | ❌ mostly explained by holding less |
| Cost stress (Sharpe at 2 / 5 / 10 / 25 bps) | 0.47 / 0.43 / **0.37** / **0.19** | ❌ below SPY from ~10 bps |
| Parameter sensitivity (81 nearby rule variants) | Sharpe 0.32–0.52, median 0.45; 54/81 beat the same-exposure benchmark | ➖ not knife-edge, not strong |

### Where it helps: crises

| window | timer | SPY | same avg exposure |
|---|---|---|---|
| GFC 2008–09 | **−16.0%** (DD −39.6%) | −37.2% (DD −55.2%) | −26.3% |
| 2011 downgrade | **−0.3%** | −6.5% | −4.3% |
| 2018 (Volmageddon/Q4) | **−3.6%** | −8.4% | −5.4% |
| COVID 2020 | **+5.2%** | −7.7% | −4.7% |
| 2022 bear | **−3.5%** | −18.2% | −12.5% |
| 2026 paper period | **+3.5%** | −1.8% | −0.8% |

In every sharp, volatility-driven sell-off, the timer beat **both** SPY and a book
holding the same average amount of stock. In those episodes the timing adds value
beyond simply owning less. It fails in **slow grinding bears** (2000–02: −18% vs −12%
in 2001), and it lags in **calm bull years** (2013, 2014, 2019, 2021: 11–13 points
behind SPY).

## Verdict

**Does not pass the project's hard rule.**
- Over 26 years it does not beat SPY after costs with statistical confidence (76%
  bootstrap probability, not significant).
- It is no better than a plain volatility-target overlay (Sharpe 0.47 vs 0.48).
- It is cost-sensitive (18× turnover a year).

The 2026 paper result is consistent with its known crisis behaviour, but it is one
episode, not evidence of a general edge.

**What it is:** a real **crisis hedge with a bull-market cost**. It belongs in the same
family as volatility targeting, which matches it more cheaply.

**Decision:**
- Keep it **observe-only**.
- If an exposure overlay is wanted later (Phase 3), test **vol-target + VRP
  crisis-override** as one pre-registered candidate against vol-target alone. Do
  not promote the timer on its own.
- Any implementation must keep trading costs at or below ~5 bps.
