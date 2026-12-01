# Trade Bot — Full Status Report (2026-12-01)

> **Data source:** every number here was produced by
> `python -m experiments.audit_shadow`. The audit re-marks every paper (shadow)
> ledger row against real yfinance closes downloaded on 2026-12-01. Ledger span:
> 2026-06-18 → 2026-11-30. Raw outputs:
> [`docs/reports/data/2026-12-01/`](data/2026-12-01/). The 8-year backtest
> figures in §7 are quoted from `docs/V14_RESULTS.md` and were **not** re-run.
> Paper/shadow only, with zero real capital. Not investment advice.
>
> Previous report: [`FULL_REPORT_2026-11-20.md`](FULL_REPORT_2026-11-20.md).

---

## 1. Bottom line

1. **The ledger is still unreliable, and the data bug is still unfixed.** The
   main ledger has **281 of 925 sleeve-days (30%)** that logged 0.00% while the
   held positions really moved. The six runs since Nov 19 happened to have
   **no** new stale days, but `v12/data/loader.py` has not changed. The failure
   is intermittent and can return on any day.
2. **On real prices, nearly every trading book is still under water.** The
   reported "crypto-carried" wins are not real:

   | variant | ledger says | real prices say |
   |---|---|---|
   | crypto_full_goal | **+4.86%**, Sharpe 1.23 | **−1.84%**, Sharpe −0.17, max DD −15.9% |
   | full_system | +0.81%, Sharpe 0.23 | **−5.72%**, Sharpe −0.69, max DD −15.9% |
   | full_system_max | +3.12%, Sharpe 0.75 | **−3.48%**, Sharpe −0.39 |

3. **The VRP exposure timer strengthened, and it is the clear leader.** Over the
   same dates as SPY it returned **+3.22%** (Sharpe 0.70, max DD −5.2%), while
   SPY returned **−1.70%** (Sharpe −0.18, max DD −11.5%). That is SPY's return
   plus about 5 points, with under half the drawdown. It is observe-only and has
   91 days of history.
4. **The defensive equity strategy has sat in cash since Nov 6.** That avoided
   SPY's −3.64% on Nov 20 but missed the +4.71% rebound on Nov 23. Its real
   result is still **−7.08%**, worse than SPY on return, volatility and
   drawdown.
5. **Still Phase 0. No promotion decision is possible** until the data bug is
   fixed and the 90-day clock restarts on clean data.

---

## 2. What changed since the Nov 20 report

| | Nov 20 report | now |
|---|---|---|
| Ledger end | 2026-11-19 | 2026-11-30 (+6 trading days) |
| Main-ledger stale days | 281 / 871 | 281 / 925 (no new stale days) |
| SPY over the shared window (real) | −4.09%, max DD −8.1% | −1.81%, max DD −11.5% |
| VRP timer (real) | +0.34%, Sharpe 0.15 | **+3.22%, Sharpe 0.70** |
| Best trading book (real) | metals −0.26% | **full_system_v6 +0.40%** |
| Data-loader fix | not done | **still not done** |

**Market context:** SPY whipsawed: −3.64% on Nov 20, then +4.71% on Nov 23.
Most books were in cash for both moves. The VRP timer was partly invested and
caught much of the rebound.

**New-day integrity:** the 54 main-ledger sleeve-days since Nov 19 have 0 stale
days. Four show small differences of about 0.1 percentage point, all in crypto
books over the Thanksgiving gap. Crypto keeps trading on market holidays, so
the price used for the "close" depends on when the run fetched it. This is
minor, not the freezing bug.

---

## 3. Corrected standings: same window, real prices

Window **2026-07-22 → 2026-11-30** (90–91 trading days, the dates SPY was
tracked).

| variant | real cum | Sharpe | ann. vol | max DD | days invested | (ledger said) |
|---|---|---|---|---|---|---|
| **vrp_timer** (S2, observe-only) | **+3.22%** | **0.70** | — | **−5.2%** | — | — |
| full_system_v6 | +0.40% | 0.15 | 19.0% | −13.6% | 77% | +5.11% |
| bonds_full_goal | −0.23% | −1.08 | 0.6% | −0.5% | 92% | −0.18% |
| metals_full_goal | −0.26% | −0.14 | 4.4% | −3.2% | 89% | +0.51% |
| full_system_max | −1.44% | −0.13 | 18.3% | −15.9% | 74% | +5.30% |
| **market_spy (benchmark)** | **−1.81%** | **−0.20** | 18.0% | −11.5% | 100% | −3.01% |
| full_system | −2.52% | −0.30 | 18.2% | −15.9% | 70% | +4.14% |
| equity_full_goal | −2.64% | −0.45 | 14.5% | −8.1% | 79% | −5.20% |
| crypto_full_goal | −2.76% | −0.34 | 18.2% | −15.9% | 74% | +3.88% |
| regime_timer (S1) | −2.78% | −0.51 | — | −8.5% | — | — |
| equity_validated | −7.08% | −1.08 | 17.6% | −12.8% | 64% | −9.66% |

Timer rows are re-marked as (previous day's suggested exposure) × real SPY
return. On the timers' own run dates SPY returned −1.70%.

**Aggressive (high-risk) ledger, full span:** `aggressive_system` **−18.91%**
(max DD **−30.5%**), `aggr_stock_mom` −15.14%, `aggr_crypto_mom` +0.99% (max DD
−14.8%), against SPY (that ledger's own reference) −0.57%.

**How to read this:** the leader table is now ordered by risk-adjusted outcome,
and only the VRP timer is clearly ahead of SPY on **both** return and drawdown.
`full_system_v6` edged positive, but it took a bigger drawdown than SPY to get
there. Bonds and metals barely took any risk.

---

## 4. Strategy-by-strategy read

* **VRP timer (S2):** risk-on 42 days, neutral 22, risk-off 28 (average exposure
  0.69). It is the only component whose paper results match the research thesis:
  the edge comes from **cutting exposure when volatility is expensive**, not from
  stock picking. Its lead grew this period. 91 days is still short, but this is
  the strongest candidate the project has.
* **Regime timer (S1):** risk-on 70 of 92 days (average 0.88). It tracks SPY
  closely and adds little.
* **equity_validated** (the backtest's product candidate): held 0% from Nov 6
  onward. Its gate exited **after** the Nov 5 crash (−5.31% that day) and has
  not re-entered, so it missed the rebound. On paper, so far, the gate reacts
  late on the way down and is slow to come back.
* **full_system_v6** (adds metals): best of the trading books (+0.40%). It
  re-entered with 15–25% exposure in time for the Nov 23 rebound. Its drawdown
  is still larger than SPY's.
* **crypto_full_goal / full_system:** the reported edge was mostly stale data.
  Both took a −15.9% drawdown, deeper than SPY's −11.5%.
* **Aggressive sleeve:** lost about 19% with a −30.5% drawdown. Its "HIGH-RISK,
  quarantined" label is warranted.

---

## 5. Learning loops (short status; see the learning-loop report for detail)

* **Sleeve reweighting:** unchanged behaviour. Stocks have been zeroed in
  `full_system` on 84 of 111 runs, and `full_system` logged the same return as
  the crypto sleeve on 88 of 110 days. The all-negative fallback bug (it restores
  full exposure when every sleeve is losing) is **unfixed**.
* **Drift monitor:** still flags **all 9** sleeves as decaying, including the
  passive SPY benchmark. It cannot tell sleeves apart yet.
* **Research cycle:** still not scheduled, and its memory still isn't saved in
  the repo.

---

## 6. Live operations

* The daily Action is running; the latest commit is the shadow run on
  2026-12-01, on `claude/gallant-planck-p0wd97`. `main` has had no shadow run
  since 2026-07-24.
* **Current state (Nov 30 report):** stocks regime **high_vol**, crypto **bear**.
  Allocation 15% stocks / 10% crypto / **75% cash**.
* Source coverage is still **35%** (price/volume only).

---

## 7. Research position (unchanged; not re-run)

From `docs/V14_RESULTS.md`, 8-year walk-forward OOS 2018–2026, after costs:
regime-gated low-vol equity. Sharpe 0.74 vs SPY 0.74 (a tie), max DD −19.0% vs
−33.7%, CAGR 9.0% vs 13.2%. OOS rank-IC 0.055, t = 2.04. Universe is still
**current constituents** (survivorship-biased).

**Roadmap: Phase 0.** Paper evidence so far:
* **Against** the stock-picking equity strategy (it lags SPY in every measure).
* **Against** the crypto sleeve once real prices are used.
* **For** the exposure-gating thesis, but only through the VRP timer, which is a
  simpler mechanism than the validated model.

Phases 1–5 remain gated.

---

## 8. Recommended next steps (in order)

1. **Fix the data loader now.** It is unchanged since the last report.
   * Cap forward-fill.
   * Check each ticker's last-bar date against the expected trading session.
   * Retry, then **fail the run** instead of logging 0.00% from frozen prices.
   * Record source and freshness on every ledger row.

   The quiet stretch since Nov 19 was luck, not a fix.
2. **Restart the 90-day promotion clock** from the fix date, and keep running
   `experiments.audit_shadow` weekly as an independent check.
3. **Make the VRP timer a tracked candidate.** Back-test it with the full
   purged walk-forward + cost + Monte-Carlo stack on 2018–2026. It is the
   cheapest way to test whether "the gate is the edge." If it holds up, it is
   a simpler product than the equity model.
4. **Fix the learning-loop flaws:** the all-negative fallback, a noise floor,
   excluding stale rows, and measuring drift relative to the benchmark.
5. **Then resume Phase 0 item B:** the survivorship / point-in-time universe
   check. Live yfinance works in this environment, so it can run here.

---
*Reproduce: `python -m experiments.audit_shadow --out docs/reports/data/2026-12-01`
(needs network for yfinance). Paper/shadow only. Not investment advice.*
