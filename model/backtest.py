"""Monthly backtest (Mar-2021 -> Nov-2026) of: short ATM iron fly + wstETH/short-perp carry, at fixed leverage.

Data: Deribit ETH DVOL (30d implied vol index) and ETH-PERPETUAL daily closes (data/eth_dvol_px_daily.json).
Assumptions (stated, not historical Derive data -- Derive v3 only launched Oct-2026):
  * Cycle = last Friday of month -> next last Friday (Derive/Deribit monthly expiry), held to expiry.
  * ATM IV = DVOL x ATM_RATIO (0.955 = live Derive Dec-26 ATM 62.6% / DVOL 65.5%).
  * Wing IVs follow today's Derive smile as a ratio to ATM, in log-moneyness (sticky moneyness).
  * Execution cost COST of spot per fly (live mid-vs-bid/ask on the 1500/1650/1800 fly = 0.20%, + fees).
  * Carry: perp funding FUNDING, staking STAKING on the notional; USDC borrow BORROW on (L-1) x equity.
  * No wstETH depeg, no intramonth liquidation (see stress.py for that), leverage reset each cycle.
Usage: python3 backtest.py
"""
import datetime as dt
import json
import math
import os
import statistics as st

from pm_margin import black76

HERE = os.path.dirname(os.path.abspath(__file__))
ATM_RATIO = 0.955
COST = 0.003
FUNDING, STAKING, BORROW = 0.0835, 0.0234, 0.041
# today's Derive Dec-26 smile, IV / ATM IV, keyed by log(K/F)  (from live chain, 28-Nov-2026)
SMILE = [(-0.320, 83.8 / 62.6), (-0.239, 77.0 / 62.6), (-0.165, 71.4 / 62.6), (-0.097, 67.0 / 62.6),
         (-0.032, 63.7 / 62.6), (0.0, 1.0), (0.029, 61.7 / 62.6), (0.058, 61.1 / 62.6),
         (0.086, 60.8 / 62.6), (0.113, 60.8 / 62.6), (0.140, 60.9 / 62.6), (0.191, 61.9 / 62.6),
         (0.240, 63.4 / 62.6), (0.286, 65.5 / 62.6)]


def smile_ratio(k):
    if k <= SMILE[0][0]:
        return SMILE[0][1]
    if k >= SMILE[-1][0]:
        return SMILE[-1][1]
    for (k0, v0), (k1, v1) in zip(SMILE, SMILE[1:]):
        if k0 <= k <= k1:
            return v0 + (v1 - v0) * (k - k0) / (k1 - k0)


def last_fridays(start, end):
    out, y, m = [], start.year, start.month
    while dt.date(y, m, 1) <= end:
        nxt = dt.date(y + (m == 12), m % 12 + 1, 1)
        d = nxt - dt.timedelta(days=1)
        while d.weekday() != 4:
            d -= dt.timedelta(days=1)
        if start <= d <= end:
            out.append(d)
        y, m = nxt.year, nxt.month
    return out


def load():
    d = json.load(open(os.path.join(HERE, "..", "data", "eth_dvol_px_daily.json")))
    day = lambda ms: dt.datetime.fromtimestamp(int(ms) / 1000, dt.timezone.utc).date()
    return {day(k): v for k, v in d["dvol"].items()}, {day(k): v for k, v in d["px"].items()}


def fly_cycle(S0, ST, iv_atm, T, wp, wc):
    """P&L per 1 ETH of a short ATM iron fly with put wing at S0(1-wp), call wing at S0(1+wc)."""
    K, Kp, Kc = S0, S0 * (1 - wp), S0 * (1 + wc)
    iv = lambda k: iv_atm * smile_ratio(math.log(k / S0))
    credit = (black76(S0, K, T, iv_atm, 1, "C") + black76(S0, K, T, iv_atm, 1, "P")
              - black76(S0, Kc, T, iv(Kc), 1, "C") - black76(S0, Kp, T, iv(Kp), 1, "P"))
    payout = min(max(ST - K, 0), Kc - K) + min(max(K - ST, 0), K - Kp)
    return credit - payout - COST * S0, credit, payout


def run(L, wp, wc, cycles, funding=FUNDING, staking=STAKING, borrow=BORROW, verbose=False):
    eq, peak, mdd, rets, fly_r, carry_r = 1.0, 1.0, 0.0, [], [], []
    for d0, d1, S0, ST, iv in cycles:
        T = (d1 - d0).days / 365
        pnl, credit, _ = fly_cycle(S0, ST, iv, T, wp, wc)
        fr = L * pnl / S0
        cr = L * (funding + staking) * T - max(L - 1, 0) * borrow * T
        r = fr + cr
        rets.append(r); fly_r.append(fr); carry_r.append(cr)
        eq *= 1 + r
        peak = max(peak, eq)
        mdd = min(mdd, eq / peak - 1)
    years = (cycles[-1][1] - cycles[0][0]).days / 365
    m = st.mean(rets)
    return dict(L=L, cagr=eq ** (1 / years) - 1, mean_m=m, vol_a=st.pstdev(rets) * math.sqrt(12),
                sharpe=(m * 12) / (st.pstdev(rets) * math.sqrt(12)) if st.pstdev(rets) else 0,
                worst=min(rets), best=max(rets), mdd=mdd, win=sum(r > 0 for r in rets) / len(rets),
                fly_a=st.mean(fly_r) * 12, carry_a=st.mean(carry_r) * 12, n=len(rets))


def main():
    dvol, px = load()
    dates = last_fridays(dt.date(2021, 3, 26), dt.date(2026, 11, 27))
    cycles = []
    for d0, d1 in zip(dates, dates[1:]):
        if d0 in dvol and d0 in px and d1 in px:
            cycles.append((d0, d1, px[d0], px[d1], dvol[d0] / 100 * ATM_RATIO))
    print(f"{len(cycles)} monthly cycles {cycles[0][0]} -> {cycles[-1][1]}\n")

    print("Iron fly alone, per cycle (% of spot, after 0.3% costs):")
    print(f"{'wings':>14s} {'credit':>7s} {'avg PnL':>8s} {'win%':>6s} {'worst':>7s} {'max loss':>9s} {'hit max':>8s}")
    for wp, wc in ((0.05, 0.05), (0.075, 0.075), (0.10, 0.10), (0.09, 0.09), (0.15, 0.15)):
        res = [fly_cycle(S0, ST, iv, (d1 - d0).days / 365, wp, wc) + (S0,) for d0, d1, S0, ST, iv in cycles]
        pnl = [r[0] / r[3] for r in res]
        cred = [r[1] / r[3] for r in res]
        maxl = [(max(wp, wc) * r[3] - r[1] + COST * r[3]) / r[3] for r in res]
        hit = sum(1 for p, ml in zip(pnl, maxl) if p <= -ml + 1e-9)
        print(f"  -{wp:.1%}/+{wc:.1%} {st.mean(cred):>6.2%} {st.mean(pnl):>+8.2%} {sum(p > 0 for p in pnl)/len(pnl):>6.0%}"
              f" {min(pnl):>+7.2%} {-st.mean(maxl):>+9.2%} {hit/len(pnl):>8.0%}")

    for wp, wc, tag in ((0.09, 0.09, "+/-9% wings (1500/1800 today)"), (0.05, 0.05, "+/-5% wings")):
        print(f"\nStrategy on equity, {tag}; carry: funding {FUNDING:.2%} + staking {STAKING:.2%}, USDC borrow {BORROW:.1%}")
        print(f"{'lev':>5s} {'CAGR':>8s} {'vol':>7s} {'Sharpe':>7s} {'fly/yr':>8s} {'carry/yr':>9s} {'worst m':>8s} {'maxDD':>7s} {'win%':>5s}")
        for L in (1, 2, 3, 4, 5, 6, 7):
            r = run(L, wp, wc, cycles)
            print(f"{L:>4}x {r['cagr']:>+8.1%} {r['vol_a']:>7.1%} {r['sharpe']:>7.2f} {r['fly_a']:>+8.1%} {r['carry_a']:>+9.1%}"
                  f" {r['worst']:>+8.1%} {r['mdd']:>+7.1%} {r['win']:>5.0%}")

    print("\nCarry sensitivity at 4x, +/-9% wings (funding, staking, borrow):")
    for f, s_, b in ((0.0835, 0.0234, 0.041), (0.05, 0.025, 0.06), (0.0, 0.025, 0.06), (0.11, 0.03, 0.041)):
        r = run(4, 0.09, 0.09, cycles, f, s_, b)
        print(f"  funding {f:>5.1%} staking {s_:.1%} borrow {b:.1%}:  CAGR {r['cagr']:+.1%}  maxDD {r['mdd']:+.1%}  Sharpe {r['sharpe']:.2f}")

    print("\nBy calendar year at 4x, +/-9% wings:")
    for y in range(2021, 2027):
        cy = [c for c in cycles if c[0].year == y]
        if len(cy) >= 2:
            r = run(4, 0.09, 0.09, cy)
            fly = [fly_cycle(S0, ST, iv, (d1 - d0).days / 365, 0.09, 0.09)[0] / S0 for d0, d1, S0, ST, iv in cy]
            print(f"  {y}: {len(cy):2d} cycles  return {math.prod(1 + x for x in [run(4, .09, .09, [c])['mean_m'] for c in cy]) - 1:+.1%}"
                  f"  fly avg/cycle {st.mean(fly):+.2%}  avg ATM IV {st.mean(c[4] for c in cy):.0%}")


if __name__ == "__main__":
    main()
