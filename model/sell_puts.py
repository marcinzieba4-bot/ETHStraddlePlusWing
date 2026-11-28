"""Sell one monthly ETH put at a fixed USD notional, held to expiry. Reports USD P&L and USD drawdowns.

Pricing as backtest.py: ATM IV = DVOL x 0.955, today's Derive smile by log-moneyness, last-Friday monthly cycles
Mar-2021 -> Nov-2026. Contracts per month = NOTIONAL / spot at entry. Entry cost per contract =
min(0.03% x spot, 12.5% x premium) taker fee + 3% of premium half-spread + $0.50 base fee per order.
Drawdown is measured on settled months and on a daily mark-to-market of the open put (Black-76 at that day's
DVOL-implied smile), i.e. what the account shows intramonth.
Usage: python3 sell_puts.py [notional=100000]
"""
import datetime as dt
import math
import statistics as st
import sys

import backtest as b
from pm_margin import black76

NOTIONAL = float(sys.argv[1]) if len(sys.argv) > 1 else 100_000


def put_iv(atm, K, S):
    return atm * b.smile_ratio(math.log(K / S))


def run(otm, cyc, px, dvol):
    months, daily_eq = [], []
    realized = 0.0
    for d0, d1 in cyc:
        S0 = px[d0]
        atm0 = dvol[d0] / 100 * b.ATM_RATIO
        K = S0 * (1 - otm)
        T0 = (d1 - d0).days / 365
        prem = black76(S0, K, T0, put_iv(atm0, K, S0), 1, "P")
        n = NOTIONAL / S0
        cost = n * (min(0.0003 * S0, 0.125 * prem) + 0.03 * prem) + 0.5
        atm = atm0
        for i in range(1, (d1 - d0).days):
            t = d0 + dt.timedelta(i)
            if t not in px:
                continue
            atm = dvol[t] / 100 * b.ATM_RATIO if t in dvol else atm
            T = (d1 - t).days / 365
            val = black76(px[t], K, T, put_iv(atm, K, px[t]), 1, "P")
            daily_eq.append(realized + n * (prem - val) - cost)
        pnl = n * (prem - max(K - px[d1], 0)) - cost
        realized += pnl
        daily_eq.append(realized)
        months.append(dict(d0=d0, pnl=pnl, prem=n * prem, move=px[d1] / S0 - 1, K=K, S0=S0))
    return months, daily_eq


def drawdown(series):
    peak, pk, mdd, start, end = 0.0, -1, 0.0, -1, -1
    for i, v in enumerate(series):
        if v > peak:
            peak, pk = v, i
        if v - peak < mdd:
            mdd, start, end = v - peak, pk, i
    return mdd, start, end


def main():
    dvol, px = b.load()
    dates = b.last_fridays(dt.date(2021, 3, 26), dt.date(2026, 11, 27))
    cyc = [(d0, d1) for d0, d1 in zip(dates, dates[1:]) if d0 in dvol and d0 in px and d1 in px]
    print(f"Sell 1 monthly ETH put, ${NOTIONAL:,.0f} notional per month, {len(cyc)} months "
          f"({cyc[0][1]:%b %Y} - {cyc[-1][1]:%b %Y}). USD, after fees and spread.\n")
    print(f"{'strike':>9s} {'premium':>8s} {'avg/mo':>8s} {'median':>8s} {'win%':>5s} {'best':>8s} {'worst':>9s}"
          f" {'total':>9s} {'maxDD settled':>14s} {'maxDD daily MtM':>16s} {'longest under water':>20s}")
    keep = {}
    for otm in (0.0, 0.05, 0.10, 0.15, 0.20):
        months, deq = run(otm, cyc, px, dvol)
        p = [m["pnl"] for m in months]
        cum, c = [], 0.0
        for x in p:
            c += x
            cum.append(c)
        mdd, s, e = drawdown(cum)
        mdd_d, _, _ = drawdown(deq)
        # longest stretch below a previous high (months)
        peak, under, longest = 0.0, 0, 0
        for v in cum:
            if v >= peak:
                peak, under = v, 0
            else:
                under += 1
                longest = max(longest, under)
        keep[otm] = (months, cum, s, e)
        label = "ATM" if otm == 0 else f"{otm:.0%} OTM"
        print(f"{label:>9s} {st.mean(m['prem'] for m in months):>8,.0f} {st.mean(p):>+8,.0f} {st.median(p):>+8,.0f}"
              f" {sum(x > 0 for x in p)/len(p):>5.0%} {max(p):>+8,.0f} {min(p):>+9,.0f} {cum[-1]:>+9,.0f}"
              f" {mdd:>+14,.0f} {mdd_d:>+16,.0f} {longest:>13d} months")

    for otm in (0.10, 0.15):
        months, cum, s, e = keep[otm]
        print(f"\n{otm:.0%} OTM put - USD P&L by calendar year (entry month):")
        for y in range(2021, 2027):
            ys = [m["pnl"] for m in months if m["d0"].year == y]
            print(f"  {y}: {sum(ys):>+9,.0f}  ({len(ys)} months, {sum(x > 0 for x in ys)} winners, worst {min(ys):+,.0f})")
        print(f"  worst drawdown on settled months: {months[s+1]['d0']:%b %Y} - {months[e]['d0']:%b %Y}" if s >= 0 else "")
        print("  5 worst months:")
        for m in sorted(months, key=lambda m: m["pnl"])[:5]:
            print(f"    {m['d0']:%b %Y}: ETH {m['move']:+.0%} (from {m['S0']:,.0f}, strike {m['K']:,.0f})  P&L {m['pnl']:+,.0f}")


if __name__ == "__main__":
    main()
