"""Long +/-10% iron fly (buy ATM straddle, sell OTM wings) with a perp delta hedge switched on near the wings.

Same assumptions as backtest.py / strangle_hedge.py (DVOL x ATM_RATIO, today's smile, daily close re-hedge,
last-Friday cycles Mar-2021 -> Nov-2026). Option round-trip cost 0.3% of spot; perp PERP_COST per traded notional;
funding received on a short hedge, paid on a long hedge.
Hedge rules:
  none    - plain long fly
  full    - neutralise the fly's Black-76 delta every day
  wingN   - neutralise delta only while spot is within N% of a wing strike (or beyond it)
  outN    - neutralise delta only while spot is more than N% away from the ATM strike
Usage: python3 long_fly_hedge.py [wing=0.10]
"""
import datetime as dt
import math
import statistics as st
import sys

import backtest as b
import strangle_hedge as sh
from pm_margin import black76

WING = float(sys.argv[1]) if len(sys.argv) > 1 else 0.10
OPT_COST = 0.003


def fly_delta(S, K, Kc, Kp, T, atm):
    d = sh.delta(S, K, T, sh.iv_at(atm, K, S), "C") + sh.delta(S, K, T, sh.iv_at(atm, K, S), "P")
    d -= sh.delta(S, Kc, T, sh.iv_at(atm, Kc, S), "C") + sh.delta(S, Kp, T, sh.iv_at(atm, Kp, S), "P")
    return d


def active(rule, S, K, Kc, Kp):
    if rule == "none":
        return False
    if rule == "full":
        return True
    if rule.startswith("wing"):
        n = int(rule[4:]) / 100
        return S >= Kc * (1 - n) or S <= Kp * (1 + n)
    if rule.startswith("out"):
        n = int(rule[3:]) / 100
        return abs(S / K - 1) >= n
    raise ValueError(rule)


def run_cycle(d0, d1, px, dvol, rule, w=WING):
    S0, atm0 = px[d0], dvol[d0] / 100 * b.ATM_RATIO
    K, Kc, Kp = S0, S0 * (1 + w), S0 * (1 - w)
    T0 = (d1 - d0).days / 365
    iv = lambda k: sh.iv_at(atm0, k, S0)
    debit = (black76(S0, K, T0, atm0, 1, "C") + black76(S0, K, T0, atm0, 1, "P")
             - black76(S0, Kc, T0, iv(Kc), 1, "C") - black76(S0, Kp, T0, iv(Kp), 1, "P"))
    pnl = -debit - OPT_COST * S0
    h_prev, atm, traded = 0.0, atm0, 0.0
    days = [d for d in (d0 + dt.timedelta(i) for i in range((d1 - d0).days + 1)) if d in px]
    for t, t1 in zip(days, days[1:]):
        S = px[t]
        atm = dvol[t] / 100 * b.ATM_RATIO if t in dvol else atm
        T = (d1 - t).days / 365
        h = -fly_delta(S, K, Kc, Kp, T, atm) if active(rule, S, K, Kc, Kp) else 0.0
        pnl -= abs(h - h_prev) * S * sh.PERP_COST
        traded += abs(h - h_prev)
        pnl += h * (px[t1] - S) - h * S * sh.FUNDING * (t1 - t).days / 365
        h_prev = h
    ST = px[d1]
    pnl -= abs(h_prev) * ST * sh.PERP_COST
    traded += abs(h_prev)
    pnl += min(max(ST - K, 0), Kc - K) + min(max(K - ST, 0), K - Kp)
    return pnl / S0, debit / S0, traded


def main():
    dvol, px = b.load()
    dates = b.last_fridays(dt.date(2021, 3, 26), dt.date(2026, 11, 27))
    cyc = [(d0, d1) for d0, d1 in zip(dates, dates[1:]) if d0 in dvol and d0 in px and d1 in px]
    n = len(cyc)
    rules = ("none", "wing5", "wing3", "wing0", "out5", "full")
    print(f"Long +/-{WING:.0%} iron fly, {n} cycles, daily re-hedge. % of spot per cycle (buyer's view).\n")
    print(f"{'rule':>6s} {'debit':>6s} {'avg':>7s} {'t':>5s} {'win%':>5s} {'worst':>7s} {'best':>7s} {'stdev':>6s} {'total':>7s} {'maxDD':>7s} {'perp':>6s}")
    res = {}
    for rule in rules:
        out = [run_cycle(d0, d1, px, dvol, rule) for d0, d1 in cyc]
        p = [o[0] for o in out]
        res[rule] = p
        cum = peak = mdd = 0.0
        for x in p:
            cum += x
            peak = max(peak, cum)
            mdd = min(mdd, cum - peak)
        se = st.pstdev(p) / math.sqrt(n)
        print(f"{rule:>6s} {st.mean(o[1] for o in out):>6.2%} {st.mean(p):>+7.2%} {st.mean(p)/se:>5.2f} {sum(x > 0 for x in p)/n:>5.0%}"
              f" {min(p):>+7.2%} {max(p):>+7.2%} {st.pstdev(p):>6.2%} {cum:>+7.1%} {mdd:>+7.1%} {st.mean(o[2] for o in out):>5.2f}x")

    print("\nAverage per cycle by year:")
    print(f"{'':>6s}" + "".join(f"{y:>8d}" for y in range(2021, 2027)))
    for rule, p in res.items():
        print(f"{rule:>6s}" + "".join(f"{st.mean(x for (d0, _), x in zip(cyc, p) if d0.year == y):>+8.2%}" for y in range(2021, 2027)))

    print("\nSensitivity to the vol level paid (higher = dearer options = worse for the buyer):")
    for ratio in (0.90, 0.955, 1.0, 1.05):
        b.ATM_RATIO = ratio
        row = [st.mean(run_cycle(d0, d1, px, dvol, r)[0] for d0, d1 in cyc) for r in ("none", "wing5", "wing3", "full")]
        print(f"  ATM/DVOL {ratio:.3f}:  none {row[0]:+.2%}  wing5 {row[1]:+.2%}  wing3 {row[2]:+.2%}  full {row[3]:+.2%}")
    b.ATM_RATIO = 0.955

    print("\nMonths where the near-wing hedge helped / hurt most vs no hedge (wing5 - none):")
    diff = sorted(range(n), key=lambda i: res["wing5"][i] - res["none"][i])
    for i in diff[:3] + diff[-3:]:
        d0, d1 = cyc[i]
        lo = min(px[d] for d in (d0 + dt.timedelta(k) for k in range((d1 - d0).days + 1)) if d in px) / px[d0] - 1
        hi = max(px[d] for d in (d0 + dt.timedelta(k) for k in range((d1 - d0).days + 1)) if d in px) / px[d0] - 1
        print(f"  {d0}: ETH end {px[d1]/px[d0]-1:+.0%} (range {lo:+.0%}..{hi:+.0%})  none {res['none'][i]:+.2%}  wing5 {res['wing5'][i]:+.2%}")


if __name__ == "__main__":
    main()
