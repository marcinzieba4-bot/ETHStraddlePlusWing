"""Short +/-10% OTM monthly strangle, delta-hedged with the perp under different rules (daily closes).

Same cycles/vol assumptions as backtest.py: ATM IV = DVOL x 0.955 each day, today's Derive smile by
log-moneyness, last-Friday monthly cycles Mar-2021 -> Nov-2026, held to expiry.
Hedge rules (re-hedged once a day at the close):
  none      - naked short strangle
  full      - hedge the full Black-76 delta of both legs every day
  band5/3   - hedge a leg's delta only while spot is within 5% / 3% of that strike (or beyond it)
  stop      - hold +1 perp while spot > call strike, -1 while spot < put strike (stop-loss hedge)
Costs: option spread OPT_COST of spot at entry; perp PERP_COST of traded notional; funding FUNDING/yr
paid on a long hedge (received on a short hedge).
Usage: python3 strangle_hedge.py [wing=0.10]
"""
import datetime as dt
import math
import statistics as st
import sys

import backtest as b
from pm_margin import black76, ncdf

WING = float(sys.argv[1]) if len(sys.argv) > 1 else 0.10
OPT_COST = 0.0015      # live: 1500P bid 1.9 under mark, 1800C 0.4 under mark, + fees  ~0.15% of spot
PERP_COST = 0.0005     # 0.03% taker + ~0.02% slippage per unit of traded notional
FUNDING = b.FUNDING


def iv_at(atm, K, S):
    return atm * b.smile_ratio(math.log(K / S))


def delta(S, K, T, iv, cp):
    if T <= 0:
        return (1.0 if S > K else 0.0) if cp == "C" else (-1.0 if S < K else 0.0)
    sd = iv * math.sqrt(T)
    d1 = (math.log(S / K) + 0.5 * sd * sd) / sd
    return ncdf(d1) if cp == "C" else ncdf(d1) - 1


def target(rule, S, Kc, Kp, dc, dp):
    """Perp position that hedges the SHORT strangle (short call delta = -dc, short put delta = -dp)."""
    if rule == "none":
        return 0.0
    if rule == "full":
        return dc + dp
    if rule.startswith("band"):
        bw = int(rule[4:]) / 100
        h = dc if S >= Kc * (1 - bw) else 0.0
        h += dp if S <= Kp * (1 + bw) else 0.0
        return h
    if rule == "stop":
        return (1.0 if S > Kc else 0.0) + (-1.0 if S < Kp else 0.0)
    raise ValueError(rule)


def run_cycle(d0, d1, px, dvol, rule, w=WING):
    S0, atm0 = px[d0], dvol[d0] / 100 * b.ATM_RATIO
    Kc, Kp = S0 * (1 + w), S0 * (1 - w)
    T0 = (d1 - d0).days / 365
    credit = black76(S0, Kc, T0, iv_at(atm0, Kc, S0), 1, "C") + black76(S0, Kp, T0, iv_at(atm0, Kp, S0), 1, "P")
    pnl = credit - OPT_COST * S0
    h_prev, atm, traded = 0.0, atm0, 0.0
    days = [d0 + dt.timedelta(i) for i in range((d1 - d0).days + 1)]
    days = [d for d in days if d in px]
    for t, t1 in zip(days, days[1:]):
        S = px[t]
        atm = dvol[t] / 100 * b.ATM_RATIO if t in dvol else atm
        T = (d1 - t).days / 365
        dc = delta(S, Kc, T, iv_at(atm, Kc, S), "C")
        dp = delta(S, Kp, T, iv_at(atm, Kp, S), "P")
        h = target(rule, S, Kc, Kp, dc, dp)
        pnl -= abs(h - h_prev) * S * PERP_COST
        traded += abs(h - h_prev)
        pnl += h * (px[t1] - S)                            # hedge P&L
        pnl -= h * S * FUNDING * (t1 - t).days / 365       # long perp pays funding, short receives
        h_prev = h
    ST = px[d1]
    pnl -= abs(h_prev) * ST * PERP_COST                    # close the hedge
    traded += abs(h_prev)
    pnl -= max(ST - Kc, 0) + max(Kp - ST, 0)               # option settlement
    return pnl / S0, credit / S0, traded


def main():
    dvol, px = b.load()
    dates = b.last_fridays(dt.date(2021, 3, 26), dt.date(2026, 11, 27))
    cyc = [(d0, d1) for d0, d1 in zip(dates, dates[1:]) if d0 in dvol and d0 in px and d1 in px]
    n = len(cyc)
    print(f"Short +/-{WING:.0%} strangle, {n} monthly cycles, daily re-hedge at the close. % of spot per cycle.\n")
    print(f"{'hedge rule':>10s} {'credit':>7s} {'avg P&L':>8s} {'t-stat':>7s} {'win%':>5s} {'worst':>8s} {'2nd worst':>9s} {'best':>7s} {'stdev':>6s} {'perp traded':>11s}")
    res = {}
    for rule in ("none", "full", "band5", "band3", "band0", "stop"):
        out = [run_cycle(d0, d1, px, dvol, rule) for d0, d1 in cyc]
        p = [o[0] for o in out]
        res[rule] = p
        srt = sorted(p)
        se = st.pstdev(p) / math.sqrt(n)
        print(f"{rule:>10s} {st.mean(o[1] for o in out):>7.2%} {st.mean(p):>+8.2%} {st.mean(p)/se:>7.2f} {sum(x > 0 for x in p)/n:>5.0%}"
              f" {srt[0]:>+8.2%} {srt[1]:>+9.2%} {srt[-1]:>+7.2%} {st.pstdev(p):>6.2%} {st.mean(o[2] for o in out):>9.2f} x")

    print("\nAverage P&L per cycle by year:")
    print(f"{'':>10s}" + "".join(f"{y:>8d}" for y in range(2021, 2027)))
    for rule, p in res.items():
        row = [st.mean(x for (d0, _), x in zip(cyc, p) if d0.year == y) for y in range(2021, 2027)]
        print(f"{rule:>10s}" + "".join(f"{x:>+8.2%}" for x in row))

    print("\nCumulative (sum, 1x notional) and max drawdown:")
    for rule, p in res.items():
        cum = peak = mdd = 0.0
        for x in p:
            cum += x
            peak = max(peak, cum)
            mdd = min(mdd, cum - peak)
        print(f"{rule:>10s}  total {cum:+7.1%}   max drawdown {mdd:+7.1%}")

    print("\nThe 5 worst cycles for the full daily hedge vs no hedge:")
    worst = sorted(range(n), key=lambda i: res["full"][i])[:5]
    for i in worst:
        d0, d1 = cyc[i]
        print(f"  {d0}: ETH {px[d1]/px[d0]-1:+.0%}  none {res['none'][i]:+.2%}  full {res['full'][i]:+.2%}"
              f"  band3 {res['band3'][i]:+.2%}  stop {res['stop'][i]:+.2%}")


if __name__ == "__main__":
    main()
