# ETH Straddle + Wings + Staked Carry on Derive

Snapshot: **28 Nov 2026**. ETH $1,651, wstETH $2,064 (1.25 ETH per wstETH), Derive v3 Prime universe.
All margin numbers come from Derive's own engine (`public/get_margin`). Stress tests use a replica of
that engine (`model/pm_margin.py`), which matches the live engine to within $0.30 per unit.

---

## 1. TL;DR: what to act on

| Question | Answer |
|---|---|
| Which margin mode? | **Portfolio Margin (PM2), Prime universe.** wstETH counts there as ETH-hedging ("risk-cancelling") collateral. Standard Margin allows only ~2.7x. |
| Max leverage Derive allows | **~7.8x notional/equity** (initial margin). **Liquidation at ~9.7x.** |
| What uses the margin | The **carry leg** (wstETH + short perp) uses **~90%**: $190 of the $211 per 1-ETH unit. The iron fly needs only ~$21 at entry (~$35 near expiry). |
| Max leverage that survives stress | A June-2022 wstETH depeg (-6.5%) liquidates you above **5.9x**. A crash combo liquidates above **6.0x**, a rally combo above **5.7x**. |
| **Recommended leverage** | **3–4x** (at 4x you keep a margin surplus of ~31–35% of equity after the worst combo tested). |
| Where the money comes from | **Carry**: funding ~8.3% (structural floor ~10.95% when the market is calm) + staking 2.3% − USDC borrow 4.1% on the borrowed part. That is **≈ +30% per year at 4x** at today's rates. |
| Does the ATM premium add money? | **Not historically.** Over 68 monthly cycles (2021–26), the ATM iron fly lost **−0.86% of spot per cycle** after costs (−10% per year per 1x). ETH's implied vol ≈ realized vol, and ETH trends, so month-end moves beat the straddle. |
| Recommended design | Run the carry at 3–4x. Options are optional and small. If used, the **unhedged long ±10% fly held to expiry** (≤ 0.5x of equity) did best of everything tested (section 8). |
| **Best options strategy found (section 8, 29-Nov-2026)** | Per $100k base: every Friday sell a 28-day 20% OTM put ($75k chunk), buy back if ETH closes ~8% below entry, re-sell only after an up week, hedge 0.75 of delta with the perp; plus in liquidity-DOWN regimes after a down week buy a 28-day ATM put ($12.5k chunk). Backtest 2021–26: **+$2,315 per month, worst drawdown −$10.1k, worst month −$4.5k, Sharpe 2.5**; recovery: median 94 days for drawdowns > $5k (31 days for > $2k), max 238 days; longest below a high 116–237 days by start day (`model/long_put_mgmt.py`, `model/best_setup_recovery.py`). |

---

## 2. Structure (per 1 ETH "unit")

| Leg | Instrument (Derive) | Qty | Purpose |
|---|---|---|---|
| Short ATM call | `ETH-20261225-1650-C` | −1 | premium |
| Short ATM put | `ETH-20261225-1650-P` | −1 | premium |
| Long OTM call | `ETH-20261225-1800-C` (+9%) | +1 | caps the upside loss |
| Long OTM put | `ETH-20261225-1500-P` (−9%) | +1 | caps the downside loss |
| Long wstETH | `WSTETH` collateral | 0.80 (= 1 ETH) | staking ~2.3% |
| Short perp | `ETH-PERP` | −1 | earns funding; cancels the wstETH delta |

Live Dec-25 monthly (27 days to expiry): ATM IV 62.6%. Strikes are 50 apart near ATM and 100 apart below 1600.

| Iron fly | Credit at mid | Credit at bid/ask | Max loss at expiry | Breakevens | PM initial margin per unit |
|---|---|---|---|---|---|
| 1600/1650/1700 | 45.9 | 41.6 | 4.1 | 1604 / 1696 | $10.5 |
| 1600/1650/1750 | 65.2 | 61.4 | 34.8 | 1585 / 1715 | $25.2 |
| 1500/1650/1750 | 99.3 | 95.4 | 50.7 | 1551 / 1749 | $29.6 |
| **1500/1650/1800** | **115.0** | **111.4** | **35.0** | **1535 / 1765** | **$21.4** |
| 1400/1650/1900 | 158.8 | 156.1 | 91.2 | 1491 / 1809 | $40.3 |

The 1500/1800 (±9%) fly is the best fit to the "5–10% wings" brief at today's strikes.

**What "hedged" really means here.** The wings cap the loss at width − credit ($35). They don't remove the
short-volatility exposure. Under fair pricing, the premium you collect equals the expected payout, so the only
edge is implied vol being higher than realized vol later. The wstETH + perp pair is delta-neutral with itself.
It doesn't hedge the options. It's a separate carry trade whose collateral also backs the options.

---

## 3. Derive margin mechanics that matter

**Portfolio Margin.** IM = MtM + worst loss over a scenario grid + contingencies. MM uses 0.8× the worst loss and
smaller contingencies. Liquidation happens when MM < 0. New trades need IM ≥ 0.
- ETH grid: spot ±4/8/12/16% × vol up/static/down. Tail scenarios run −66% to +500%, dampened.
- **wstETH is risk-cancelling in Prime.** It's shocked together with the ETH grid, so wstETH vs short perp nets to about zero. You pay only:
  - wstETH haircut: **10% IM / 8.6% MM** of its value
  - perp contingency: **1.5% IM / 0.75% MM** of notional
  - option contingency: 0.25% IM / 0.15% MM of spot per net-short strike
- Borrowing USDC (negative cash) is allowed in PM2. Live Prime borrow APY is **4.10%**. The rate model kinks at 80% utilization (4.8%) and rises to 104.8% at 100%.

**Per unit, live engine:**

| | Initial | Maintenance |
|---|---|---|
| Carry (0.8 wstETH + short 1 perp) | $189.7 (11.5%) | $154.3 (9.35%) |
| Iron fly 1500/1650/1800 (at entry) | $21.4 | $15.5 |
| **Total** | **$211.2** | **$169.8** |
| → leverage (notional / equity) | **7.82x max** | **9.73x = liquidation** |

**Standard Margin, for comparison:** $606 IM / $448 MM per unit, so 2.7x max and liquidation at 3.7x. Under SM the wstETH factor is only 0.72 and the perp needs 6.6%.

**Two non-obvious effects:**
1. **Rallies hurt margin more than crashes.** Every requirement is a % of ETH price. A +30% move raises the dollar requirement by 30%. A −30% move shrinks it.
2. **The fly's margin grows into expiry.** As time value decays, the scenario loss approaches the full $35 max loss. Size for the at-expiry max loss, not the entry margin.

---

## 4. Stress tests (`model/stress.py`)

Cells are the MM surplus after the stress, as % of starting equity. **A negative number means liquidated.**
"liq at" is the leverage at which that stress exactly liquidates. PnL columns are the equity change.

```
stress                                                    2x     3x     4x     5x     6x   7.8x  liq at  PnL@4x  PnL@6x
Base (no move)                                           79%    69%    59%    49%    38%    20%   9.71x   +0.0%   +0.0%
ETH -30% gap, IV +20                                     82%    74%    65%    56%    47%    31%  11.38x   -7.2%  -10.8%
ETH +30% gap, IV +10                                     71%    57%    42%    28%    13%   -13%   6.91x   -6.2%   -9.3%
ETH +50% gap, IV +20                                     67%    50%    34%    17%     1%   -29%   6.05x   -7.4%  -11.1%
Fly max loss at expiry, ETH -15%                         79%    69%    59%    48%    38%    19%   9.69x   -8.4%  -12.7%
Fly max loss at expiry, ETH +15%                         74%    60%    47%    34%    21%    -3%   7.56x   -8.5%  -12.7%
wstETH depeg -3%                                         73%    60%    46%    33%    19%    -5%   7.45x  -12.0%  -18.0%
wstETH depeg -6.5% (Jun-2022 low)                        66%    49%    32%    15%    -2%   -33%   5.86x  -26.0%  -39.0%
wstETH depeg -10%                                        59%    38%    17%    -4%   -24%   -62%   4.83x  -40.0%  -60.0%
Funding at -150% APR cap for 7d                          74%    60%    47%    34%    21%    -3%   7.59x  -11.5%  -17.3%
USDC borrow 50% APR for 30d                              76%    62%    48%    33%    19%    -6%   7.37x  -11.2%  -18.8%
CRASH: -40%, IV+30, depeg -6.5%, fund cap 7d, borrow 30% 69%    52%    35%    18%     1%   -30%   6.05x  -41.9%  -64.1%
RALLY: +40% into expiry (fly max loss), IV+15, borrow 30% 67%    49%    31%    13%    -5%   -37%   5.71x  -15.2%  -24.0%
```

**The dominant tail risk is a wstETH discount to ETH.** Each 1% of discount costs (leverage)% of equity.
The options and ETH direction are second-order, because the fly's loss is capped.

---

## 5. Backtest, Mar 2021 → Nov 2026 (`model/backtest.py`)

68 monthly cycles, entering and expiring on the last Friday of each month. Inputs:
- **Volatility:** Deribit ETH DVOL × 0.955 (today's ratio of Derive ATM IV to DVOL), with today's Derive smile applied to the wings.
- **Costs:** 0.3% of spot per cycle (the live mid vs bid/ask gap of 0.2%, plus fees).
- **Carry:** held constant at today's rates. There's no long Derive funding history: v3 launched in Oct 2026.

**Implied vs realized:** mean ATM IV 68.6% vs realized 67.8%. The ATM straddle cost 15.8% of spot on average,
but the average month-end move was 17.7%. ETH trends, so terminal moves come out larger than daily vol implies.

| Iron fly alone (per cycle, % of spot) | Credit | Avg PnL | Win % | Worst | Hit max loss |
|---|---|---|---|---|---|
| ±5% wings | 4.37% | −0.49% | 16% | −1.41% | 79% |
| ±7.5% wings | 6.10% | −0.69% | 22% | −2.71% | 74% |
| ±9% wings | 7.01% | −0.86% | 24% | −3.67% | 68% |
| ±10% wings | 7.55% | −0.98% | 24% | −4.39% | 62% |
| ±15% wings | 9.78% | −1.32% | 34% | −7.32% | 46% |

The result holds when the inputs change. With an ATM/DVOL ratio of 0.955–1.05 and costs of 0.15–0.30%, the fly still averages **−0.58% to −0.86% per cycle**,
with a standard error of 0.30%. Splitting entries into quartiles by IV / trailing-30d RV, **every quartile is negative**. The best quartile (IV/RV > 1.23) is −0.24%, about breakeven before costs.

**Strategy on equity (carry at 4x, ±9% wings):**

| Options size vs carry notional | Entry rule | CAGR | Max DD | Worst month |
|---|---|---|---|---|
| 0 (carry only) | — | +35.0%* | n/a* | n/a* |
| 0.25 | IV/RV > 1.15 | +32.2% | −0.5% | −0.5% |
| 0.5 | IV/RV > 1.15 | +29.1% | −5.2% | −3.4% |
| 1.0 (as specified) | always | **−14.9%** | **−60.1%** | −12.4% |
| 1.0 | IV/RV > 1.15 | +22.4% | −16.9% | −9.1% |

\* Carry-only has no drawdown here only because carry was modelled at constant rates. Real risk comes from depeg,
negative funding and borrow spikes (section 4). Treat about **+30% per year simple at 4x** as the expectation at today's rates.

By year (4x, ±9%, fly at 1x): 2021 −28%, 2022 −32%, **2023 +95%** (IV fell from high levels in calm markets), 2024 −19%, 2025 +6%, 2026 −51%.

---

## 6. Recommended playbook

**Setup**
1. Open a **PM2 subaccount in Prime**.
2. Deposit USDC or wstETH as equity E. For leverage L, buy `L·E/S` ETH-equivalent of wstETH (wstETH qty = that / 1.25), funding the rest with borrowed USDC.
3. Short the same ETH-equivalent of `ETH-PERP`. Use a maker order: 0.01% fee vs 0.03% taker.

**Options leg (if kept)**
4. Before each monthly expiry, check IV/RV. Compare Derive ATM IV with the trailing 30-day realized vol. Sell only if IV/RV > 1.15.
5. If selling, trade it as **one 4-leg RFQ** (fee discounts apply to the cheaper legs). Use 1650 ATM, 1500/1800 wings (±9%), size ≤ 0.5x of the carry notional.
6. Let it settle in cash at expiry (Fri 08:00 UTC), then repeat.

**Monthly maintenance**
7. Re-hedge the perp to the wstETH ETH-equivalent. wstETH accrues about +0.2%/month vs ETH.
8. Perp PnL settles to cash. Rallies increase the USDC borrow, so re-check leverage after big moves.

**Monitoring and de-risk triggers**
- **MM surplus < 25% of equity:** cut to 3x.
- **wstETH/ETH discount > 1%:** cut leverage.
- **Funding negative for more than 24h:** reduce the perp/wstETH size.
- **USDC borrow > 10% APR:** the carry spread is gone, so deleverage.
- **Carry spread check:** below about L × 10.7% − (L−1) × borrow, the carry is not worth the depeg risk.

**Capacity (live).** Prime wstETH supply cap is 8,432 / 18,020 used. ETH perp OI is 14,970 / 750,000. Option OI cap is 6M.

---

## 7. Open questions and caveats

- **How does Derive build the wstETH price feed?** Is it the market price (Curve/DEX stETH/ETH) or Lido's exchange rate × ETH? This decides whether a market depeg hits your margin. The feed is signed but its source isn't documented. **Ask Derive before going above 3x.** Section 4 assumes the market price (the conservative case).
- Derive can change haircuts, grid sizes and caps by governance. The 7.8x figure is today's number.
- Funding history on Derive v3 is only 53 days: mean 8.35% APR, 9% of hours negative. The formula pins funding at 10.95% APR while the perp premium stays inside a band, the same design as Binance's interest component.
- The backtest uses Deribit DVOL as a proxy for Derive IV, daily closes rather than 08:00 UTC fixings, and today's smile for all history. With only 68 cycles, statistical power is modest, but the result is about 2 standard errors from zero.
- Not modelled: liquidation fees (5% penalty plus a 10% liquidator fee on liquidated value), early assignment (Derive options are European and cash-settled, so there is none), and wstETH withdrawal-queue liquidity if you need to unwind on-chain.

---

## 8. Options overlay experiments (68 monthly cycles, 2021–26, % of spot per month, after costs)

| Structure / management | Avg / month | Worst month | Total | Max DD | Script |
|---|---|---|---|---|---|
| Short ±10% iron fly (original idea) | −0.98% | −4.4% | — | — | `backtest.py` |
| Short ±5% iron fly | −0.49% | −1.4% | — | — | `backtest.py` |
| **Long ±10% iron fly, hold to expiry** | **+0.38%** | −7.1% | +25.9% | −24.8% | `inverse.py` |
| Long ±5% iron fly | −0.11% | −4.0% | — | — | `inverse.py` |
| Long straddle (no wings) | +1.67% | −18.6% | — | — | `inverse.py` |
| Short ±10% strangle, no hedge | −1.44% | −46% | −98% | −98% | `strangle_hedge.py` |
| Short ±10% strangle, full daily delta hedge | +0.30% | −9.4% | +20.5% | −28.7% | `strangle_hedge.py` |
| Short strangle, hedge only near strikes | +0.09% to +0.19% | ~−9% | — | — | `strangle_hedge.py` |
| Long fly + perp hedge near the wings | +0.10% to +0.23% | −5.7% to −7.1% | — | — | `long_fly_hedge.py` |
| Long fly, close early at wing / profit target | −0.17% to +0.08% | −7.1% | — | — | `fly_management.py` |
| Long fly, re-centre at wing / 7.5% / profit | −0.65% to −2.37% | up to −11.8% | — | — | `fly_management.py` |
| Candle signal: up → sell 10% OTM put, down → sell 10% OTM call | −0.11% to −0.92% | −41% to −53% | — | — | `candle_martingale.py` |
| Same + martingale (double / recover losses) | ruin in 43% / 62% of reshuffled 5-yr paths | — | — | — | `candle_martingale.py` |
| Sell monthly put, fixed $100k notional: 10% / 15% / 20% OTM | +$692 / +$764 / +$871 per month (t 0.8 / 1.2 / 1.9) | −$24.5k / −$20.5k / −$16.2k | +$47k / +$52k / +$59k | −$41k / −$33k / −$23k settled; −$58k / −$50k / −$41k daily MtM | `sell_puts.py` |
| Same, only if ETH up over last 7d/30d: 10% / 15% / 20% OTM | +$1,200 / +$1,045 / +$825 per month (30 trades) | −$9.3k / −$5.5k / −$1.4k | +$82k / +$71k / +$56k | −$9.3k / −$5.5k / −$1.4k settled; −$19k / −$15k / −$11k daily MtM | `put_variants.py` |
| Weekly 10% OTM put, always, $100k | +$2,021 per month (−$581 to +$2,021 depending on weekly IV/skew assumption) | −$28.8k | +$137k | −$32k settled | `put_variants.py` |
| Put selling + martingale (double / recover) | raises max DD; 95th pct reshuffled: −$67k (double) / −$276k and $45M notional (recover) | — | — | — | `put_variants.py` |
| RSI filters for puts (monthly 20% / weekly 10% OTM): sell only when RSI oversold | monthly: +$134 to +$268 per month, DD −$9.4k; weekly: +$82 per month, DD −$27.8k (vs last-candle-up +$825, DD −$1.4k monthly) | — | — | — | `rsi_filter.py` |
| Buy 5% OTM put: monthly after down week / down month / RSI oversold | +$717 (t 0.8) / +$348 / ≈ −$75 to +$339 per month; DD −$40k / −$66k / −$12k to −$51k | — | — | — | `buy_puts.py` |
| Buy weekly 5% OTM put (any filter except RSI<40 + down week) | negative (−$148 to −$2,597 per month) | — | — | — | `buy_puts.py` |
| Regime switch: sell 20% put after up week, buy 5% put after down week | +$1,572 per month (t 1.7) | −$12k | +$107k | −$26.5k | `buy_puts.py` |
| Buy monthly put after down week by strike: ATM / 5% / 10% OTM | +$1,027 (t 1.0) / +$717 / +$373 per month; DD ≈ −$40k each. Switch with ATM buy leg: +$1,882 per month, DD −$29.5k | — | — | — | `buy_puts.py 0.0` |
| **Laddered switch, 4 weekly tranches of 28-day puts: sell 20% after up week (3x) : buy ATM after down week (1x)** | **+$1,870 per month (worst start day +$1,356)** | −$18.8k | — | −$28k avg, −$36.7k worst start (daily MtM) | `combo_ladder.py` |
| Same idea, single position, averaged over all 28 start days | sell leg alone +$617 per month (−$146 to +$1,106 by start day), DD −$21k avg / −$37k worst; buy-ATM leg alone +$19 per month (−$1,084 to +$1,118) | — | — | — | `combo_ladder.py` |
| Ladder recovery times (fixed, 3:1): drawdowns > $10k took 48–607 days to recover; longest time below a high 427–1,337 days by start day (single position: 386–1,661) | — | — | — | — | `ladder_martingale.py` |
| Ladder + martingale on the sell leg (recover losses over 1 / 3 / 5 wins, or double) | +$1,861 to +$4,757 per month, but max DD −$151k to −$1.35M and peak short notional $11M–$52M; doubling only after sell-leg losses: +$2,077, DD −$43k worst, 2x notional | — | — | — | `ladder_martingale.py` |
| Ladder, $300k short 20% puts: no ATM put / + 0.5 / + 1 ATM put | +$1,852 / +$1,860 / +$1,870 per month; max DD worst start −$39.8k / −$36.9k / −$36.7k; median recovery 80 / 102 / 151 days; longest under water 391 / 414 / 1,337 days | −$21.2k / −$20.0k / −$18.8k | — | — | `recovery_compare.py` |
| Ladder 20% put (3x) + delta hedge once ETH reaches strike / strike+5% / strike+10% / full from day 1 | +$1,288 / +$1,209 / +$1,098 / +$1,155 per month vs +$1,852 unhedged; worst DD −$36.9k / −$34.8k / −$27.4k / −$16.9k vs −$39.8k; longest under water 850–990 / 664 days vs 391 | — | — | — | `ladder_hedge_extremes.py` |
| Ladder 20% put only after extremes + up week: weekly RSI ≤ 30 (8 wks) / ≤ 35 / ≤ 40 (4 wks) / 30% below 90d high | +$409 (12 trades, all won) / +$339 / +$676 / +$741 per month; worst DD −$5.1k / −$23.9k / −$23.9k / −$23.9k | — | — | — | `ladder_hedge_extremes.py` |
| Base 3x on up weeks + extra 3x / 6x when weekly RSI ≤ 30 in last 8 weeks | +$2,261 / +$2,670 per month, worst DD unchanged −$39.8k (only ~12 extreme trades, two clusters: mid-2022, Apr-2025) | — | — | — | `ladder_hedge_extremes.py` |
| Ladder 20% put (3x) when weekly RSI ≤ 35 in last 4 wks + up week: half hedge / no hedge / full hedge | +$221 / +$339 / +$103 per month (20 trades); worst DD −$13.0k / −$23.9k / −$8.3k; Sharpe 0.62 / 0.63 / 0.42 | −$10.7k / −$20.6k / −$6.3k | +$15k / +$23k / +$7k | chart `docs/eth_rsi35_put_ladder.html` | `rsi35_halfhedge.py` |
| **Ladder 20% put (3x) every up week, half delta hedge from day 1** | **+$1,503 per month, Sharpe 1.54 (best risk-adjusted tested)** | −$11.6k | +$104k | −$18.7k avg, −$22.1k worst start | `rsi35_halfhedge.py` |
| Ladder 20% put (3x), combined rule: up week OR weekly RSI < 35; half / no / full hedge | +$1,425 / +$1,744 / +$1,105 per month; worst DD −$46.5k / −$85.4k / −$26.5k; Sharpe 1.07 / 0.80 / 1.28 (worse than up-week only: the extra oversold-down-week trades lose −$24 per month alone) | −$31.8k / −$58.6k / −$11.8k | — | chart `docs/eth_rsi35_put_ladder.html` | `rsi35_halfhedge.py` |
| Far-OTM, longer tenor (up week, half hedge, $300k laddered weekly): 20% 1-mo / 30% 2-mo / 30% 3-mo / 25% 2-mo | +$1,571 / +$727 / +$609 / +$688 per month; worst DD −$22.1k / −$17.6k / −$23.3k / −$24.5k; Sharpe 1.59 / 1.08 / 0.73 / 0.79; at equal drawdown 30% 2-mo earns +$915 vs +$1,571 | −$11.6k / −$7.8k / −$13.6k / −$11.1k | — | — | `long_tenor_puts.py` |
| Net-liquidity regime (Fed BS − TGA − RRP; 26-wk change of 4-wk avg, runs ~26 wks): 20% puts after up week, half hedge, UP only / DOWN only / all | +$1,086 / +$417 / +$1,503 per month; per trade ~$880 UP vs ~$420 DOWN; Sharpe 1.63 / 0.55 / 1.54; worst DD −$21.2k / −$27.6k / −$22.1k (worst DD = May 2021, an UP regime) | −$7.6k / −$11.6k / −$11.6k | — | — | `liquidity_regime.py` |
| Same, sized by regime UP 1.5x / DOWN 0.5x | +$1,838 per month, Sharpe 1.76, worst DD −$31.8k (at equal DD: +$1,278 vs +$1,503 untilted) | −$11.4k | — | — | `liquidity_regime.py` |
| 20% OTM calls, half hedge: liquidity DOWN any week / DOWN + down week / no filter | +$348 / +$44 / −$1,886 per month; worst DD −$55.8k / −$39.3k / −$174k | −$38.5k / −$30.0k / −$54k | — | — | `liquidity_regime.py` |
| Buy ATM 28-day puts ($100k, 4 weekly tranches): liquidity DOWN any week / DOWN + down week / UP (contrast) / after down week, no regime | +$624 / +$544 / −$1,604 / +$18 per month; worst DD −$94k / −$65k / −$132k / −$83k (26-wk regime; other definitions same sign) | — | — | — | `liquidity_long_puts.py` |
| **Main strategy + ATM puts bought in liquidity DOWN after a down week: 0.5x / 1x** | **+$1,775 / +$2,048 per month (main alone +$1,503); worst DD −$21.2k both (main −$22.1k); Sharpe 1.96 / 1.51; longest under water 423 / 655 days** | −$10.4k / −$9.4k | — | — | `liquidity_long_puts.py` |
| Bought-put strike (liquidity DOWN + down week), added to main at 1x: ATM / 5% OTM / 10% OTM | +$2,048 / +$1,932 / +$1,778 per month, worst DD −$21.2k for all; max size at main's −$22.1k DD: 1.16x / 1.26x / 1.35x → +$2,132 / +$2,044 / +$1,874. Alone 1x: +$544 / +$429 / +$274 | −$9.4k / −$9.6k / −$9.9k | — | — | `liquidity_long_puts.py strikes` |
| Main sell leg (half hedge) managed with its time decay: take profit 50% / 75% + re-sell, roll up at +5%, theta-funded 30% / 25% OTM long puts | +$1,311 / +$1,540 / +$1,455 / +$1,088 / +$938 per month vs hold +$1,522; worst DD −$35.9k / −$31.2k / −$33.7k / −$21.9k / −$17.0k vs −$22.1k (no improvement per unit of drawdown) | — | — | — | `roll_theta.py` |
| **Defensive roll-down: close the short put once ETH is within 15% / 10% / 5% of the strike (≈ ETH −8% / −12% / −16% from entry), re-sell only after an up week; half hedge** | **+$1,162 / +$1,143 / +$1,121 per month; worst DD −$8.8k / −$12.7k / −$18.0k (hold: −$22.1k); Sharpe 1.97 / 1.66 / 1.31; at hold's −$22.1k DD: +$2,918 / +$1,989 / +$1,379** | −$6.8k / −$7.9k / −$14.2k | — | — | `roll_theta.py` |
| **Every candle + 15% stop (sell at every slot; after a stop re-sell only after an up week), half hedge** | **+$2,128 per month, worst DD −$17.1k, Sharpe 2.05, median recovery 71 days, longest under water 229 days** (up-week-only + stop: +$1,162, −$8.8k, 1.97; no filter anywhere + stop: +$2,114, −$34.9k, 1.51; every candle, no stop: +$2,463, −$64.1k) | −$10.8k | — | — | `all_candles_stop.py` |
| Hedge ratio with the 15% stop (every candle, re-sell after up week): 0 / 0.25 / 0.5 / 0.75 / 1.0 | +$2,305 / +$2,217 / +$2,128 / +$2,040 / +$1,951 per month; worst DD −$30.7k / −$23.4k / −$17.1k / −$14.9k / −$14.5k; Sharpe 1.66 / 1.86 / 2.05 / 2.17 / 2.12 | −$21.6k / −$16.2k / −$10.8k / −$6.8k / −$7.0k | — | — | `all_candles_stop.py` |
| Long ATM puts alone (liquidity DOWN + down week): no stop / stop ETH +5% / +10%; hedge 0 / 0.5 | +$544 / +$475 / +$550 per month unhedged (hedge 0.5: +$150 / +$126 / +$171); worst DD −$65k / −$58k / −$63k unhedged. Stop barely matters; hedging a long put removes its edge | — | — | — | `long_put_mgmt.py` |
| **BEST SO FAR: sell leg (every week, 15% stop, re-sell after up week, hedge 0.75, $300k) + 0.5x long ATM puts (liquidity DOWN + down week, stop ETH +10%, hedge 0 / 0.25)** | **+$2,315 / +$2,220 per month; worst DD −$10.1k / −$9.0k; Sharpe 2.50 / 2.57; longest under water 237 / 250 days** (sell leg alone +$2,040, −$14.9k; with 1x puts +$2,589, −$17.0k) | −$4.5k / −$4.9k | — | — | `long_put_mgmt.py` |
| Best setup + martingale on the sell leg: double after loss / double cap 2x / recover over 3 wins cap 2x / recover over 5 wins cap 2x | +$3,158 / +$2,857 / +$2,528 / +$2,462 per month vs fixed +$2,315; worst DD −$23.6k / −$14.0k / −$11.2k / −$10.3k vs −$10.1k; peak short notional $9.6M / $0.6M / $0.6M / $0.6M. At equal drawdown, plain larger fixed size earns the same or more (−$353 / −$19 / +$100 per month vs fixed); uncapped recovery needs $27–36M | −$12.4k / −$8.4k / −$5.4k / −$5.0k | — | — | `best_setup_martingale.py` |
| Stop-out anatomy (sell leg, hedge 0.75, per $75k tranche): 40% of trades stopped after ~8 days at ETH −10.9% | option −$378, costs −$162, hedge +$601 → net **+$62** per stop (unhedged −$539; worst −$4.4k hedged vs −$6.4k). Held-to-expiry trades: +$1,087 unhedged, +$600 hedged. Stopped puts held to expiry instead: avg −$143, worst −$21.4k. Per month (per $100k base): option +$2,877, costs −$538, hedge −$282, funding +$68, hedge fees −$55 = +$2,070 (unhedged +$2,339) | — | — | — | `stop_breakdown.py` |
| Rally months (best setup): ETH +15–30% / above +30% months | hedge effect −$1,645 / −$3,778, sell leg still +$3,741 / +$2,572, best setup +$2,991 / +$1,868 per month; 100% / 83% of months positive, worst −$697 (Nov 2024). Crash months (ETH < −15%): hedge +$2,674, best setup +$3,876 | — | — | — | `rally_months.py` |

Lessons:
- ETH monthly implied vol ≈ realized vol, so no option structure has a statistically reliable edge (best t-stat ≈ 1.1). Costs decide.
- ETH **trends** within the month. Structures that need it to stay put or reverse lose (short premium, hedging near the wings, closing or re-centring early). Holding the long fly to expiry lets the trend pay.
- The delta-hedged short strangle depends entirely on the vol level sold: +0.30%/month at 0.955×DVOL, +1.70% at 1.05×DVOL. Only worth it as a maker selling rich vol. It needs ~$175 IM per unit on Derive (carry + strangle: 4.5x max, 5.6x liquidation).
- The long straddle, unlike the capped fly, is a real hedge for the carry's crash risks (+9% to +23% in −30% months).
- Martingale sizing never fixes a negative-expectancy trade. With naked short options a single month can lose 20–50% of notional, so doubling after it quickly hits Derive's margin cap (~9–10x for a naked 10% OTM option) or ruins the account.
- Trend filter for put selling: selling only after ETH rose over the last 7–60 days skipped 11 of 13 crash months (ETH < −15%); selling only after declines lost money. Few crash events, so treat as promising, not proven. It does not help weeklies.
- **Start-day luck correction:** the monthly tests above use one schedule (last Friday of each month). Re-run over all 28 start days, the filtered put-selling leg drops from +$855 to +$617 per month and its drawdown from −$1.4k to −$21k (avg); the ATM put-buying leg drops from +$1,027 to about +$19 per month, so it has no robust edge on its own and works only as a crash hedge.
- **Laddering fixes start-day luck:** 4 tranches (a new 28-day put every Friday, 1/4 size each) keep the same average profit but cut the worst-start drawdown about 4x (3:1 weighting: −$159k → −$37k) and the worst month from −$79k to −$19k. Live chart: `docs/eth_put_switch_ladder.html`.

## 9. Reproduce

```bash
cd model
python3 live_check.py 20261225 1500 1800 10000   # live chain, credit, API margin vs replica, max leverage
python3 stress.py 20261225 1500 1800             # stress table
python3 backtest.py                              # 2021-2026 backtest from data/eth_dvol_px_daily.json
python3 inverse.py; python3 strangle_hedge.py; python3 long_fly_hedge.py; python3 fly_management.py   # section 8
```
No dependencies beyond Python 3 and `curl`. The live scripts call Derive's public API at `https://api.derive.xyz/v3`.
