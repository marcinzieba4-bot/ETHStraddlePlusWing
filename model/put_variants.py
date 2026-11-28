"""Put-selling variants in USD: candle filter, martingale sizing, monthly vs weekly expiries.

Monthly: last-Friday cycles, ATM IV = DVOL x 0.955, monthly Derive smile (backtest.SMILE).
Weekly : every Friday -> next Friday, ATM IV = DVOL x 0.98, weekly Derive smile (live Dec-4-2026 chain, 6 DTE).
Both Mar-2021 -> Nov-2026, held to expiry, cash settled. Per-contract cost = min(0.03% spot, 12.5% premium)
taker fee + 3% of premium half-spread, plus $0.50 base fee per order.
Filter: sell only if the last candle closed up (day = 1d, week = 7d, month = 30d look-back), else stay flat.
Sizing: fixed = $BASE notional per trade; double = BASE x 2^(losing trades in a row), reset after a win;
recover = BASE + losses since the last equity high / this trade's premium rate (one expiring trade repays them).
Drawdowns are on settled trades (intramonth marks are deeper; see sell_puts.py).
Usage: python3 put_variants.py
"""
import datetime as dt
import math
import random
import statistics as st

import backtest as b
from pm_margin import black76

BASE = 100_000
MONTHLY_SMILE = b.SMILE
WEEKLY_ATM_RATIO = 0.98
WEEKLY_SMILE = [(-0.319, 1.942), (-0.239, 1.679), (-0.201, 1.552), (-0.165, 1.430), (-0.130, 1.315),
                (-0.096, 1.210), (-0.063, 1.120), (-0.031, 1.049), (-0.016, 1.021), (0.0, 1.0)]


def ratio(smile, k):
    if k <= smile[0][0]:
        return smile[0][1]
    if k >= smile[-1][0]:
        return smile[-1][1]
    for (k0, v0), (k1, v1) in zip(smile, smile[1:]):
        if k0 <= k <= k1:
            return v0 + (v1 - v0) * (k - k0) / (k1 - k0)


def cycles(kind, px, dvol):
    if kind == "monthly":
        dates = b.last_fridays(dt.date(2021, 3, 26), dt.date(2026, 11, 27))
    else:
        d, dates = dt.date(2021, 3, 26), []
        while d <= dt.date(2026, 11, 27):
            dates.append(d)
            d += dt.timedelta(7)
    return [(d0, d1) for d0, d1 in zip(dates, dates[1:]) if d0 in px and d1 in px and d0 in dvol]


def trades(kind, otm, flt, px, dvol):
    """Per-period result per $1 of notional (None if the filter skips the period)."""
    smile, aratio = (MONTHLY_SMILE, b.ATM_RATIO) if kind == "monthly" else (WEEKLY_SMILE, WEEKLY_ATM_RATIO)
    out = []
    for d0, d1 in cycles(kind, px, dvol):
        if flt != "none":
            lb = d0 - dt.timedelta({"day": 1, "week": 7, "month": 30}[flt])
            if lb not in px or px[d0] <= px[lb]:
                out.append((d0, None, None))
                continue
        S0, T = px[d0], (d1 - d0).days / 365
        K = S0 * (1 - otm)
        prem = black76(S0, K, T, dvol[d0] / 100 * aratio * ratio(smile, math.log(K / S0)), 1, "P")
        cost = min(0.0003 * S0, 0.125 * prem) + 0.03 * prem
        r = (prem - cost - max(K - px[d1], 0)) / S0
        out.append((d0, r, (prem - cost) / S0))
    return out


def size(seq, scheme):
    """USD P&L per period, peak notional, under a sizing scheme. seq = [(d0, r, prem_rate)]."""
    eq = peak = 0.0
    streak, pnl, peak_n = 0, [], 0.0
    for _, r, c in seq:
        if r is None:
            pnl.append(0.0)
            continue
        if scheme == "fixed":
            n = BASE
        elif scheme == "double":
            n = BASE * 2 ** streak
        else:
            n = BASE + max(peak - eq, 0.0) / max(c, 1e-6)
        x = n * r - 0.5
        pnl.append(x)
        eq += x
        peak = max(peak, eq)
        streak = 0 if x > 0 else streak + 1
        peak_n = max(peak_n, n)
    return pnl, peak_n


def metrics(pnl, months):
    cum = peak = mdd = 0.0
    for x in pnl:
        cum += x
        peak = max(peak, cum)
        mdd = min(mdd, cum - peak)
    traded = [x for x in pnl if x != 0.0]
    return dict(per_month=cum / months, total=cum, mdd=mdd, worst=min(traded) if traded else 0.0,
                win=sum(x > 0 for x in traded) / len(traded) if traded else 0.0, n=len(traded))


def main():
    dvol, px = b.load()
    months = len(cycles("monthly", px, dvol))
    print(f"USD results, ${BASE:,.0f} notional per trade, {months} months (Apr 2021 - Nov 2026). "
          f"Avg/month = total / {months} (skipped periods count as 0).\n")

    for kind, otms in (("monthly", (0.10, 0.15, 0.20)), ("weekly", (0.05, 0.075, 0.10, 0.15))):
        print(f"{kind.upper()} puts, fixed size")
        print(f"{'strike':>8s} {'filter':>12s} {'trades':>7s} {'win%':>5s} {'avg/month':>10s} {'worst trade':>12s} {'total':>10s} {'max DD':>10s}")
        for otm in otms:
            for flt in ("none", "day", "week", "month"):
                pnl, _ = size(trades(kind, otm, flt, px, dvol), "fixed")
                m = metrics(pnl, months)
                name = "always" if flt == "none" else f"{flt} up"
                print(f"{otm:>7.1%} {name:>12s} {m['n']:>7d} {m['win']:>5.0%} {m['per_month']:>+10,.0f} {m['worst']:>+12,.0f}"
                      f" {m['total']:>+10,.0f} {m['mdd']:>+10,.0f}")
            print()

    print("MARTINGALE vs fixed (actual 2021-26 sequence)")
    print(f"{'setup':>34s} {'sizing':>8s} {'avg/month':>10s} {'worst trade':>12s} {'total':>11s} {'max DD':>11s} {'peak notional':>14s}")
    setups = [("monthly", 0.20, "none"), ("monthly", 0.20, "month"), ("monthly", 0.10, "none"),
              ("weekly", 0.10, "none"), ("weekly", 0.10, "week"), ("weekly", 0.05, "none")]
    seqs = {}
    for kind, otm, flt in setups:
        seq = trades(kind, otm, flt, px, dvol)
        seqs[(kind, otm, flt)] = seq
        label = f"{kind} {otm:.0%} OTM, {'always' if flt == 'none' else flt + ' up'}"
        for scheme in ("fixed", "double", "recover"):
            pnl, pk = size(seq, scheme)
            m = metrics(pnl, months)
            print(f"{label if scheme == 'fixed' else '':>34s} {scheme:>8s} {m['per_month']:>+10,.0f} {m['worst']:>+12,.0f}"
                  f" {m['total']:>+11,.0f} {m['mdd']:>+11,.0f} {pk:>14,.0f}")

    print("\nMARTINGALE tail risk: 5,000 reshuffled histories of the same trades (95th-percentile worst case)")
    print(f"{'setup':>34s} {'sizing':>8s} {'median maxDD':>13s} {'95% maxDD':>12s} {'95% peak notional':>18s}")
    random.seed(11)
    for key in (("monthly", 0.20, "none"), ("weekly", 0.10, "none")):
        seq = [s for s in seqs[key] if s[1] is not None]
        label = f"{key[0]} {key[1]:.0%} OTM, always"
        for scheme in ("fixed", "double", "recover"):
            dds, pks = [], []
            for _ in range(5000):
                path = [random.choice(seq) for _ in seq]
                pnl, pk = size(path, scheme)
                dds.append(metrics(pnl, months)["mdd"])
                pks.append(pk)
            dds.sort()
            pks.sort()
            print(f"{label if scheme == 'fixed' else '':>34s} {scheme:>8s} {dds[2500]:>+13,.0f} {dds[250]:>+12,.0f} {pks[4750]:>18,.0f}")


if __name__ == "__main__":
    main()
