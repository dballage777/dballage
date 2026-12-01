# Research Log

Structured history so every version builds on the last (never restart).

## V1–V11 summary (pre-framework)

| Version | Strategy | SPY | Sharpe | Verdict / cause |
|---|---|---|---|---|
| V1–V5 | huge | — | — | **Leakage / hindsight bias** — not real |
| V6 | ≈ bench | — | — | Collapsed toward benchmark |
| V7 | — | — | 2.24 (signal) | Corr 0.031, R² −0.044 → **weak features** |
| V8 | $24,140 | $28,976 | — | Lost to SPY |
| V9A | $108,258 | $39,525 | 2.49 | **Implementation artifact / hidden bias** |
| V9B | $12,055 | $10,684 | 2.90 | More realistic |
| V10 | — | — | — | MC mean 71.6%, stability 3.95 — some robustness |
| V10.1 | $1,446 | $1,582 | — | Failed |
| V10.2 | $1,701 | $1,582 | — | Slight improvement |
| V10.3 | $1,777 | $1,582 | — | Incremental |
| V11 | $8,235 | $21,455 | −0.25 | **Institutional validation exposed weakness** |

**Key lesson carried into V12:** the bottleneck is *feature quality* and
*validation integrity*, not model complexity. Several early "wins" were leakage.

## V12 — framework rebuild

**Changes**
- Rebuilt as a modular platform (`data/features/models/portfolio/risk/backtest/
  evaluation/agents/automation`).
- ~50-feature library across momentum / trend / volume / volatility (incl.
  Yang-Zhang, Parkinson) / mean-reversion / breadth / cross-sectional ranks.
- Target = cross-sectionally de-meaned forward return (relative selection, not
  market beta).
- **Purged + embargoed walk-forward** with an executable leakage gate.
- Model zoo (ridge/elasticnet/rf/xgb/lgbm/catboost) + OOF stacking, selected by
  out-of-sample rank-IC.
- Backtest with commission+slippage, DCA contribution model, and overlays
  (cash-regime, vol-targeting). SPY benchmark gets the same contributions.
- Monte-Carlo bootstrap + stress tests; agentic research loop with persistent
  memory.

**First synthetic smoke result** (pipeline validation only — network-restricted
sandbox, *not* real alpha):
- Leakage gate: **passed** (all folds disjoint, purge gap honoured).
- Best model: LightGBM, mean OOS rank-IC ≈ 0.029 (Ridge ≈ 0.00 → the planted
  faint signal is real but weak, as designed).
- MC stability ≈ 0.25 (< 1) and edge did **not** survive +5bps cost stress →
  RiskAgent verdict: **REJECT**. Correct, honest behaviour.

**Framework self-validation** (`experiments/validate_framework.py`, synthetic
ground truth, mean ± std over 3 seeds, 20-name universe)

| planted signal | OOS rank-IC | reading |
|---|---|---|
| none (0×) | −0.015 ± 0.056 | ≈ 0 → **no hallucinated alpha** |
| faint (1×) | +0.002 ± 0.038 | ≈ 0 → faint signal sits at the noise floor (realistic) |
| strong (4×) | **+0.333 ± 0.014** | cleanly recovered, tight variance |

Plus: the leakage gate **fires** on an injected contaminated feature. Together
these establish the antidote to the V1–V9A failures — the stack finds real
signal, does not invent fake signal, and aborts on leakage. Guarded in CI and by
`tests/test_signal_recovery.py`.

> Note: an earlier recovery test planted a *latent* quality drift that mapped to
> features only indirectly and was not recovered. Rather than tune the test to
> pass, the synthetic signal was changed to an **observable momentum factor** so
> the test genuinely exercises the learning path. This is logged as a methodology
> correction, not a silent fix.

## V12 real-data findings (yfinance)

**Run 1 — 25 mega-caps, 5-day horizon:** IC 0.058, long-short Sharpe 1.29. Looked
great — but on a curated winner universe, so suspect.

**Run 2 — broad 54-name universe (incl. laggards), 5-day horizon:** IC collapsed
to 0.008, long-short Sharpe 0.31. **The mega-cap edge did not generalize** — it
was largely universe-selection bias. Gate failed → did not proceed.

**Run 3 — horizon sweep on the broad universe** (hypothesis: the only non-zero
features are slow — mom_120, realized_vol_60, trend_r2 — but the target was 5-day,
a horizon mismatch):

| horizon | IC | long-short Sharpe (after costs) |
|---|---|---|
| 5d | 0.008 | 0.31 |
| 20d | 0.057 | 0.85 |
| 60d | **0.134** | **1.37** |

Clean monotonic dose-response on the *honest* (survivorship-diluted) universe —
the first signal that survives the broad-universe + long-short test.

**Validated recipe:** broad universe, **60-day** horizon, **linear models only**
(elasticnet/ridge — trees went *negative*: lgbm −0.074, xgb −0.056). The signal
is a slow, linear cross-sectional **low-volatility + momentum** factor.

**Caveats (do not over-claim again):**
- Reported **ICIR ≈ 11.5 is inflated** — 60-day labels overlap, so per-date ICs
  are autocorrelated and the ×√252 annualization is invalid. Real annualized
  ICIR ≈ **1.5**. *(Metric needs a horizon-aware fix.)*
- It is **market-neutral**: it will not out-*return* a leveraged bull-market SPY
  and must not be judged on §4. Its metric is the long-short Sharpe.
- Still a current-constituents universe; point-in-time membership still owed.

**Run 4 — broad universe, 60d, full 2018–2026 OOS (32 folds, ~8y):** the signal
**faded**. IC 0.134 → **0.048**; long-short Sharpe 1.37 → **0.51**; strategy ties
SPY (0.73 vs 0.74). The strong 60d result was itself a recent-period (2023–24)
artifact.

### Verdict: technical-only edge is marginal, NOT deployable

Across the full honesty gradient:

| test (more honest →) | IC | long-short Sharpe |
|---|---|---|
| 25 mega-caps, 1.5y OOS | 0.058 | 1.29 |
| broad 54, 1.5y OOS | 0.134 | 1.37 |
| broad 54, 8y OOS | 0.048 | 0.51 |

Every honesty improvement shrank the edge toward noise. Final honest estimate: a
~0.4–0.5 Sharpe market-neutral low-vol/momentum factor on a still-biased
universe — real but marginal, and not SPY-beating. **Consistent with all of
V1–V11.** Conclusion: **daily technical/price features on liquid large-caps do
not contain a robust, deployable edge.** Per the roadmap gate, we do NOT proceed
to risk/regime/crypto/execution on this. The credible paths are (a) orthogonal
data (fundamentals/alt-data), (b) a structurally different/inefficient universe,
or (c) accept the negative result. This is a *real, valuable negative finding* —
the framework did its job.

**Next experiments** (auto-proposed by the framework)
1. Feature ablation — keep only top-importance features and re-test.
2. Add fundamentals / alt-data to raise the technical-only IC ceiling.
3. Regime-conditional ensemble weighting.
4. Evaluate IC separately in calm vs stressed regimes.
5. **Live-data rerun** (Codespaces/Colab, 10y, full universe) before any Alpaca
   paper trading.

---

## 2026-11-20 — Paper-ledger integrity audit (stale prices) + learning-loop review

New tool: `python -m experiments.audit_shadow` re-marks every shadow-ledger row
against real yfinance closes using the runner's own attribution rule (it reproduces
the ledger exactly on fresh days).

* **~30% of paper sleeve-days were stale** (360 / 1,198; 281 / 871 in the main
  ledger): logged 0.00% while the held book moved. Cause: `v12/data/loader.py`
  forward-fills without limit and without a per-ticker freshness check, so partial
  yfinance downloads froze prices (affects decisions too, not just P&L).
* **On real prices no variant made money** (Jul 22 – Nov 19, SPY −4.09%):
  `crypto_full_goal` +4.63% logged → −2.16% real; `full_system` +0.38% → −6.22%.
  `equity_validated` −7.08% with higher vol and deeper DD than SPY: paper has
  not (yet) confirmed the backtest drawdown edge.
* **VRP exposure timer (S2)** is the only component consistent with the thesis:
  +0.34% vs SPY −3.98%, max DD −4.1% vs −8.1% (84 days, observe-only).
* **Learning loop** zeroed the stock sleeve on 84/105 runs on the strength of a
  stale-inflated crypto Sharpe; it also has an all-negative fallback that restores
  full exposure. Drift monitor flags every sleeve incl. the SPY benchmark.

Verdict: promotion clock reset until the data-freshness fix lands. Still Phase 0.
Reports: `docs/reports/FULL_REPORT_2026-11-20.md`,
`docs/reports/LEARNING_LOOP_REPORT_2026-11-20.md`.

---

## 2026-12-01 — Fixes applied; VRP timer validated; Phase 0 survivorship check FAILED

**Fixes (code):** data loader freshness gate (limited ffill, per-ticker staleness,
retry, fail loudly in live mode via `V12_REQUIRE_LIVE=1`); runners never log a
0.00% they cannot price (`v12/execution/attribution.py`); ledger rows carry a data
stamp; standings run a clean-data promotion clock (restarted at 0/90); learning
loop scaled by Sharpe t-stat, bounded [0.15, 1], all-negative no longer restores
full exposure, clean rows only; drift monitor judged vs SPY. Daily Action: live
mode, steps run even if the main run fails, weekly real-price audit.

**VRP timer (S2), 2000–2026, real data:** Sharpe 0.47 vs SPY 0.41 (bootstrap
P=76%, not significant), = vol-target 0.48; beats SPY Sharpe in 10/27 years;
strong in every sharp crisis (2008, 2020, 2022) but lags calm bulls; 18x turnover,
below SPY from ~10 bps. Stays observe-only. `docs/reports/VRP_TIMER_BACKTEST.md`.

**Survivorship (Phase 0 B):** PIT S&P 500 rebuilt from Wikipedia (750 names since
2015; 89.5% member-day price coverage, removed names only 45%). Same minimal model:
today's S&P 500 IC 0.056 / t 2.32 / L-S Sharpe 0.64 → **PIT IC 0.011 / t 0.50 /
L-S Sharpe −0.05**. The stock-selection edge was survivorship beta. Also: the
documented t = 2.04 does not reproduce (1.80 original window, 1.51 to 2026-11).

**Verdict: Phase 0 FAILED for stock selection.** Phases 1–5 stay blocked for it.
Only SPY exposure overlays remain as an unaffected research line.
`docs/reports/SURVIVORSHIP_CHECK.md`.
