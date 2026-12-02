"""Rally months: is the best setup still profitable when the 0.75 delta hedge (short perp) loses?
Monthly P&L of the sell leg with hedge 0.75 vs no hedge (option trades are identical, so the difference is the
hedge's contribution), plus the full best setup (+0.5x long ATM puts), bucketed by ETH's calendar-month move.
Per $100k base, averaged over 7 start days.
Usage: python3 rally_months.py
"""
import statistics as st
from collections import defaultdict

import liquidity_regime as lr
import long_put_mgmt as lp
import roll_theta as rt
import rsi_filter as rf
from combo_ladder import BASE
from roll_theta import DAY


def monthly(series):
    me = {}
    for d, v in series:
        me[(d.year, d.month)] = v
    keys = sorted(me)
    vals = [me[k] for k in keys]
    return dict(zip(keys, [y - x for x, y in zip([0.0] + vals[:-1], vals)]))


def main():
    dvol, px, allpx = rf.load_all()
    R = lr.regimes(lr.net_liquidity()[1])["chg26"]
    up = lambda d: (d - 7 * DAY) in allpx and allpx[d] > allpx[d - 7 * DAY]
    rt.ENTRY_FILTER, rt.RESELL_FILTER, rt.ROLL_THR = False, True, 1.15
    acc = defaultdict(lambda: defaultdict(list))
    for ph in range(7):
        h = monthly(rt.simulate(ph, "rolldown", 0.75, px, dvol, allpx)[0])
        u = monthly(rt.simulate(ph, "rolldown", 0.0, px, dvol, allpx)[0])
        l = monthly(lp.long_series(ph, 0.10, 0.0, 0.0, BASE, lambda d: lr.regime_at(R, d) is False and not up(d), px, dvol)[0])
        for k in h:
            acc[k]["hedged"].append(h[k])
            acc[k]["unhedged"].append(u[k])
            acc[k]["best"].append(h[k] + 0.5 * l.get(k, 0.0))
    rt.ENTRY_FILTER, rt.RESELL_FILTER, rt.ROLL_THR = True, True, 1.10
    # ETH calendar-month move (last close of month vs last close of previous month)
    me = {}
    for d in sorted(px):
        me[(d.year, d.month)] = px[d]
    keys = sorted(me)
    move = {k: me[k] / me[p] - 1 for p, k in zip(keys, keys[1:])}
    rows = []
    for k, v in acc.items():
        if k in move:
            rows.append(dict(k=k, eth=move[k], unh=st.mean(v["unhedged"]), hed=st.mean(v["hedged"]), best=st.mean(v["best"])))
    buckets = [(-1, -0.15), (-0.15, -0.05), (-0.05, 0.05), (0.05, 0.15), (0.15, 0.30), (0.30, 9)]
    print("Monthly P&L per $100k base by ETH's month move (avg over 7 start days). Sell leg = 20% puts every week, 15% stop.\n")
    print(f"{'ETH month':>14s} {'months':>6s} {'avg ETH':>8s} {'no hedge':>9s} {'hedge':>8s} {'sell leg':>9s} {'best setup':>11s} {'best setup':>11s} {'worst month':>12s}")
    print(f"{'':>14s} {'':>6s} {'':>8s} {'':>9s} {'effect':>8s} {'hedged':>9s} {'(+ATM puts)':>11s} {'% positive':>11s} {'best setup':>12s}")
    for lo, hi in buckets:
        g = [r for r in rows if lo <= r["eth"] < hi]
        if not g:
            continue
        lab = f"{'<' if lo == -1 else f'{lo:+.0%}'} .. {'' if hi == 9 else f'{hi:+.0%}'}".replace("< .. ", "below ").replace(" .. ", " to ")
        if hi == 9:
            lab = f"above {lo:+.0%}"
        print(f"{lab:>14s} {len(g):>6d} {st.mean(r['eth'] for r in g):>+8.1%} {st.mean(r['unh'] for r in g):>+9,.0f}"
              f" {st.mean(r['hed'] - r['unh'] for r in g):>+8,.0f} {st.mean(r['hed'] for r in g):>+9,.0f} {st.mean(r['best'] for r in g):>+11,.0f}"
              f" {sum(r['best'] > 0 for r in g) / len(g):>11.0%} {min(r['best'] for r in g):>+12,.0f}")
    print("\nBiggest rally months (ETH +20% or more):")
    print(f"{'month':>9s} {'ETH':>6s} {'no hedge':>9s} {'hedge effect':>13s} {'sell leg hedged':>16s} {'best setup':>11s}")
    for r in sorted([r for r in rows if r["eth"] >= 0.20], key=lambda r: -r["eth"]):
        print(f"{r['k'][0]}-{r['k'][1]:02d} {r['eth']:>+6.0%} {r['unh']:>+9,.0f} {r['hed'] - r['unh']:>+13,.0f} {r['hed']:>+16,.0f} {r['best']:>+11,.0f}")


if __name__ == "__main__":
    main()
