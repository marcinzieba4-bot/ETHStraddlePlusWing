"""Inverse idea: BUY the monthly ATM straddle, SELL the OTM wings (long iron fly), plus the plain long straddle.

Same data/assumptions as backtest.py (DVOL x 0.955 ATM IV, today's Derive smile, 0.3% of spot round-trip cost,
held to expiry, last-Friday cycles Mar-2021 -> Nov-2026). Positive P&L = good for the BUYER here.
Usage: python3 inverse.py
"""
import datetime as dt
import math
import statistics as st

import backtest as b
from backtest import FUNDING, STAKING, BORROW


def long_fly(S0, ST, iv, T, w):
    """Long iron fly (w=None -> plain long straddle). Returns P&L, debit, max profit (all % of spot)."""
    if w is None:
        debit = (b.black76(S0, S0, T, iv, 1, "C") + b.black76(S0, S0, T, iv, 1, "P")) / S0
        return abs(ST / S0 - 1) - debit - b.COST, debit, math.inf
    pnl_short, credit, _ = b.fly_cycle(S0, ST, iv, T, w, w)      # short fly P&L already net of COST
    debit = credit / S0
    pnl = -(pnl_short / S0 + b.COST) - b.COST                     # flip sign, pay the cost on our side
    return pnl, debit, w - debit - b.COST


def cycles():
    dvol, px = b.load()
    dates = b.last_fridays(dt.date(2021, 3, 26), dt.date(2026, 11, 27))
    return [(d0, d1, px[d0], px[d1], dvol[d0] / 100 * b.ATM_RATIO)
            for d0, d1 in zip(dates, dates[1:]) if d0 in dvol and d0 in px and d1 in px]


def equity(cy, w, h, L_carry):
    """Carry at L_carry x equity + long fly on h x equity notional. Returns CAGR, maxDD, worst month."""
    eq = peak = 1.0
    mdd, rets = 0.0, []
    for d0, d1, S0, ST, iv in cy:
        T = (d1 - d0).days / 365
        r = h * long_fly(S0, ST, iv, T, w)[0]
        r += L_carry * (FUNDING + STAKING) * T - max(L_carry - 1, 0) * BORROW * T
        rets.append(r)
        eq *= 1 + r
        peak = max(peak, eq)
        mdd = min(mdd, eq / peak - 1)
    yrs = (cy[-1][1] - cy[0][0]).days / 365
    return eq ** (1 / yrs) - 1, mdd, min(rets), rets


def main():
    cy = cycles()
    n = len(cy)
    print(f"{n} monthly cycles {cy[0][0]} -> {cy[-1][1]}; buyer pays 0.3% of spot per cycle in spread+fees\n")
    print("Per cycle, % of spot (BUYER's view):")
    print(f"{'structure':>16s} {'debit':>7s} {'max win':>8s} {'avg P&L':>8s} {'t-stat':>7s} {'win%':>5s} {'worst':>7s} {'best':>7s} {'longest losing run':>19s}")
    for w in (0.05, 0.075, 0.10, 0.15, 0.20, None):
        res = [long_fly(S0, ST, iv, (d1 - d0).days / 365, w) for d0, d1, S0, ST, iv in cy]
        p = [r[0] for r in res]
        se = st.pstdev(p) / math.sqrt(n)
        run = best_run = 0
        for x in p:
            run = run + 1 if x < 0 else 0
            best_run = max(best_run, run)
        name = "long straddle" if w is None else f"long fly +/-{w:.1%}"
        mw = "unlim." if w is None else f"{st.mean(r[2] for r in res):+.2%}"
        print(f"{name:>16s} {st.mean(r[1] for r in res):>7.2%} {mw:>8s} {st.mean(p):>+8.2%} {st.mean(p)/se:>7.2f}"
              f" {sum(x > 0 for x in p)/n:>5.0%} {min(p):>+7.2%} {max(p):>+7.2%} {best_run:>12d} months")

    print("\nBuyer's average P&L per cycle by year:")
    hdr = "".join(f"{y:>8d}" for y in range(2021, 2027))
    print(f"{'':>16s}{hdr}")
    for w in (0.05, 0.10, 0.15, None):
        row = []
        for y in range(2021, 2027):
            g = [long_fly(S0, ST, iv, (d1 - d0).days / 365, w)[0] for d0, d1, S0, ST, iv in cy if d0.year == y]
            row.append(st.mean(g))
        name = "long straddle" if w is None else f"long fly +/-{w:.0%}"
        print(f"{name:>16s}" + "".join(f"{x:>+8.2%}" for x in row))

    print("\nSensitivity: ATM IV ratio to DVOL (higher = options were dearer = worse for the buyer):")
    for ratio in (0.90, 0.955, 1.00, 1.05):
        b.ATM_RATIO = ratio
        cz = cycles()
        out = []
        for w in (0.05, 0.10, 0.15, None):
            out.append(st.mean(long_fly(S0, ST, iv, (d1 - d0).days / 365, w)[0] for d0, d1, S0, ST, iv in cz))
        print(f"  ATM/DVOL {ratio:.3f}:  +/-5% {out[0]:+.2%}   +/-10% {out[1]:+.2%}   +/-15% {out[2]:+.2%}   straddle {out[3]:+.2%}")
    b.ATM_RATIO = 0.955

    print("\nWith the carry (wstETH + short perp at 3x), long options on h x equity notional:")
    print(f"{'structure':>16s} {'h':>5s} {'CAGR':>8s} {'maxDD':>8s} {'worst m':>8s}")
    c0 = equity(cy, 0.10, 0.0, 3)
    print(f"{'carry only':>16s} {'-':>5s} {c0[0]:>+8.1%} {'(n/a)':>8s} {'(n/a)':>8s}")
    for w in (0.05, 0.10, 0.15, None):
        for h in (0.5, 1.0, 2.0):
            cg, mdd, worst, _ = equity(cy, w, h, 3)
            name = "long straddle" if w is None else f"long fly +/-{w:.0%}"
            print(f"{name:>16s} {h:>5.1f} {cg:>+8.1%} {mdd:>+8.1%} {worst:>+8.1%}")


if __name__ == "__main__":
    main()
