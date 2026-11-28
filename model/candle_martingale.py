"""Candle-direction signal for monthly 10% OTM short options, with fixed vs martingale sizing.

Signal: last candle up -> sell the 10% OTM put; last candle down -> sell the 10% OTM call (held to expiry).
Candle = last day, last 7 days, or the previous monthly cycle. Pricing as backtest.py (DVOL x 0.955, today's
Derive smile), entry cost OPT_COST of spot, cash settlement at expiry, 68 cycles Mar-2021 -> Nov-2026.
Sizing (notional as a multiple of equity):
  fixed      - BASE x current equity every month
  double     - classic martingale: double the notional after each loss, reset to BASE after a win
  recover    - size the next trade so that keeping its premium repays all losses since the last peak + BASE's premium
Derive PM initial margin for a naked 10% OTM short option is ~10.5% of spot (live), so notional is capped at
equity / IM_FRAC; a trade the account cannot margin is cut to the cap. Ruin = equity <= 0.
Usage: python3 candle_martingale.py
"""
import datetime as dt
import math
import random
import statistics as st

import backtest as b
from pm_margin import black76

OTM = 0.10
OPT_COST = 0.001
IM_FRAC = 0.105
BASE = 1.0


def option_trade(S0, ST, atm, T, side):
    K = S0 * (1 - OTM) if side == "P" else S0 * (1 + OTM)
    iv = atm * b.smile_ratio(math.log(K / S0))
    credit = black76(S0, K, T, iv, 1, side)
    pay = max(K - ST, 0) if side == "P" else max(ST - K, 0)
    return (credit - pay) / S0 - OPT_COST, credit / S0


def build(lookback):
    dvol, px = b.load()
    dates = b.last_fridays(dt.date(2021, 3, 26), dt.date(2026, 11, 27))
    rows = []
    for d0, d1 in zip(dates, dates[1:]):
        if not (d0 in dvol and d0 in px and d1 in px):
            continue
        if lookback == "month":
            dp = next((a for a, c in zip(dates, dates[1:]) if c == d0), None)
        else:
            dp = d0 - dt.timedelta(days=1 if lookback == "day" else 7)
        if dp is None or dp not in px:
            continue
        up = px[d0] > px[dp]
        T, atm = (d1 - d0).days / 365, dvol[d0] / 100 * b.ATM_RATIO
        put = option_trade(px[d0], px[d1], atm, T, "P")
        call = option_trade(px[d0], px[d1], atm, T, "C")
        rows.append(dict(d0=d0, up=up, put=put, call=call, move=px[d1] / px[d0] - 1))
    return rows


def size_path(r, credit, scheme, base=BASE):
    """Apply a sizing scheme to a sequence of per-unit returns r (fraction of spot). Returns equity path."""
    eq, peak, path, mult, ruined = 1.0, 1.0, [1.0], 1.0, False
    for x, c in zip(r, credit):
        if scheme == "fixed":
            n = base * eq
        elif scheme == "double":
            n = base * mult
        else:  # recover: premium on n must repay (peak - eq) plus base premium
            n = base + max(peak - eq, 0) / max(c, 1e-6)
        n = min(n, max(eq, 0) / IM_FRAC)
        pnl = n * x
        eq += pnl
        if scheme == "double":
            mult = 1.0 if pnl > 0 else mult * 2
        peak = max(peak, eq)
        path.append(eq)
        if eq <= 0:
            ruined = True
            path += [0.0] * (len(r) - len(path) + 1)
            break
    return path, ruined


def stats(path):
    peak, mdd = path[0], 0.0
    for v in path:
        peak = max(peak, v)
        mdd = min(mdd, v / peak - 1 if peak > 0 else -1)
    return path[-1], mdd


def main():
    print("1) Does the candle signal work?  10% OTM short option, 1x notional, % of spot per month after costs\n")
    print(f"{'candle':>6s} {'strategy':>30s} {'avg':>7s} {'t':>5s} {'win%':>5s} {'worst':>8s} {'credit':>7s}")
    signal = {}
    for lb in ("day", "week", "month"):
        rows = build(lb)
        n = len(rows)
        variants = {
            "signal (up->put, down->call)": [(r["put"] if r["up"] else r["call"]) for r in rows],
            "reverse (up->call, down->put)": [(r["call"] if r["up"] else r["put"]) for r in rows],
            "always sell put": [r["put"] for r in rows],
            "always sell call": [r["call"] for r in rows],
        }
        for name, v in variants.items():
            p = [x[0] for x in v]
            se = st.pstdev(p) / math.sqrt(n)
            print(f"{lb:>6s} {name:>30s} {st.mean(p):>+7.2%} {st.mean(p)/se:>5.2f} {sum(x > 0 for x in p)/n:>5.0%}"
                  f" {min(p):>+8.2%} {st.mean(x[1] for x in v):>7.2%}")
        signal[lb] = ([x[0] for x in variants["signal (up->put, down->call)"]],
                      [x[1] for x in variants["signal (up->put, down->call)"]], rows)
        print()

    p, c, rows = signal["month"]
    print("2) Sizing on the actual 2021-26 sequence (monthly-candle signal), equity starts at 1.0, base = 1x notional\n")
    for scheme in ("fixed", "double", "recover"):
        path, ruined = size_path(p, c, scheme)
        end, mdd = stats(path)
        print(f"  {scheme:>8s}: final equity {end:6.2f}   max drawdown {mdd:+.0%}   {'RUINED' if ruined else ''}")
    streak = best = 0
    for x in p:
        streak = streak + 1 if x < 0 else 0
        best = max(best, streak)
    worst3 = sorted(zip(p, rows), key=lambda z: z[0])[:3]
    print(f"\n  longest losing streak: {best} months; worst single losses: "
          + ", ".join(f"{x:+.1%} ({r['d0']:%b-%Y}, ETH {r['move']:+.0%})" for x, r in worst3))

    print("\n3) 10,000 reshuffled 5-year histories (60 months drawn from the 68 real outcomes)\n")
    random.seed(7)
    idx = list(range(len(p)))
    print(f"  {'scheme':>8s} {'ruined':>7s} {'lost >50%':>9s} {'median end':>11s} {'5th pct end':>12s} {'95th pct end':>13s}")
    for scheme in ("fixed", "double", "recover"):
        ends, ruin, half = [], 0, 0
        for _ in range(10_000):
            s = [random.choice(idx) for _ in range(60)]
            path, ruined = size_path([p[i] for i in s], [c[i] for i in s], scheme)
            ends.append(path[-1])
            ruin += ruined
            half += min(path) < 0.5
        ends.sort()
        print(f"  {scheme:>8s} {ruin/100:>6.1f}% {half/100:>8.1f}% {ends[5000]:>11.2f} {ends[500]:>12.2f} {ends[9500]:>13.2f}")


if __name__ == "__main__":
    main()
