"""Martingale sizing on the sell leg of the best setup (sell leg: every week, 15% stop, re-sell after up week,
hedge 0.75, $300k; + 0.5x long ATM puts in liquidity DOWN after a down week). Each tranche sizes its next 20% put
from its own P&L: double after a loss, or recover the deficit over R wins (premium of the next put repays 1/R of
it), optionally capped. Per $100k base, 7 start days, daily marks.
Usage: python3 best_setup_martingale.py
"""
import math
import statistics as st

import liquidity_regime as lr
import long_put_mgmt as lp
import roll_theta as rt
import rsi_filter as rf
from combo_ladder import BASE, END
from ladder_martingale import episodes, stats
from roll_theta import DAY

BASE_TRANCHE = 3 * BASE / 4


def sizers():
    yield "fixed (current best)", None
    yield "double after loss", lambda s, r: 2.0 ** s["streak"]
    yield "double after loss, cap 2x", lambda s, r: min(2.0, 2.0 ** s["streak"])
    for R in (3, 5):
        yield f"recover over {R} wins", (lambda R: lambda s, r: 1 + max(s["peak"] - s["eq"], 0) / R / max(r, 1e-6) / BASE_TRANCHE)(R)
        yield f"recover over {R} wins, cap 2x", (lambda R: lambda s, r: min(2.0, 1 + max(s["peak"] - s["eq"], 0) / R / max(r, 1e-6) / BASE_TRANCHE))(R)


def main():
    dvol, px, allpx = rf.load_all()
    R = lr.regimes(lr.net_liquidity()[1])["chg26"]
    up = lambda d: (d - 7 * DAY) in allpx and allpx[d] > allpx[d - 7 * DAY]
    longs = [lp.long_series(ph, 0.10, 0.0, 0.0, BASE, lambda d: lr.regime_at(R, d) is False and not up(d), px, dvol)[0] for ph in range(7)]
    rt.ENTRY_FILTER, rt.RESELL_FILTER, rt.ROLL_THR = False, True, 1.15
    print("Best setup with martingale sizing on the 20% put sell leg. Per $100k base, Apr 2021 - Nov 2026, 7 start days.\n")
    print(f"{'sell-leg sizing':>32s} {'avg/mo':>8s} {'max DD avg':>11s} {'worst st':>9s} {'worst mo':>9s} {'Sharpe':>6s} {'med rec':>8s} {'max rec':>8s} {'longest':>8s} {'peak size':>10s}")
    for name, f in sizers():
        rt.SIZER, rt.MAX_MULT[0] = f, 1.0
        rs, recs = [], []
        for ph in range(7):
            a = rt.simulate(ph, "rolldown", 0.75, px, dvol, allpx)[0]
            s = [(d, x + 0.5 * y) for (d, x), (_, y) in zip(a, longs[ph])]
            r = stats(s)
            me = {}
            for d, v in s:
                me[(d.year, d.month)] = v
            vals = [v for _, v in sorted(me.items())]
            chg = [y - x for x, y in zip([0.0] + vals[:-1], vals)]
            sd = st.pstdev(chg)
            recs += [((e[2] or END) - e[0]).days for e in episodes(s, 5_000)]
            rs.append(dict(pm=r["pm"], mdd=r["mdd"], wm=r["wm"], longest=r["longest"], sh=st.mean(chg) * 12 / (sd * math.sqrt(12))))
        m = lambda k: st.mean(x[k] for x in rs)
        print(f"{name:>32s} {m('pm'):>+8,.0f} {m('mdd'):>+11,.0f} {min(x['mdd'] for x in rs):>+9,.0f} {min(x['wm'] for x in rs):>+9,.0f}"
              f" {m('sh'):>6.2f} {(st.median(recs) if recs else 0):>7.0f}d {(max(recs) if recs else 0):>7d}d {max(x['longest'] for x in rs):>7d}d"
              f" {rt.MAX_MULT[0] * 300:>8,.0f}k")
    rt.SIZER = None
    rt.ENTRY_FILTER, rt.RESELL_FILTER, rt.ROLL_THR = True, True, 1.10


if __name__ == "__main__":
    main()
