"""Does the defensive stop make the up-week filter unnecessary? Sell the 20% put on every candle with the stop.
Uses roll_theta.py (main ladder slots, rolldown = close when ETH is within ROLL_THR of the strike).
Usage: python3 all_candles_stop.py
"""
import math
import statistics as st

import roll_theta as rt
import rsi_filter as rf
from combo_ladder import END
from ladder_martingale import episodes, stats


def summarize(rule, hr, px, dvol, allpx):
    rs = []
    for ph in range(7):
        s, log = rt.simulate(ph, rule, hr, px, dvol, allpx)
        r = stats(s)
        me = {}
        for d, v in s:
            me[(d.year, d.month)] = v
        vals = [v for _, v in sorted(me.items())]
        chg = [y - x for x, y in zip([0.0] + vals[:-1], vals)]
        sd = st.pstdev(chg)
        rec = [((e[2] or END) - e[0]).days for e in episodes(s, 5_000)]
        rs.append(dict(pm=r["pm"], mdd=r["mdd"], wm=r["wm"], longest=r["longest"], n=len(log), win=sum(x > 0 for x in log) / max(len(log), 1),
                       sh=st.mean(chg) * 12 / (sd * math.sqrt(12)), rec=st.median(rec) if rec else 0))
    m = lambda k: st.mean(r[k] for r in rs)
    return dict(n=m("n"), win=m("win"), pm=m("pm"), mdd=m("mdd"), mddw=min(r["mdd"] for r in rs), wm=min(r["wm"] for r in rs),
                sh=m("sh"), rec=m("rec"), longest=max(r["longest"] for r in rs))


def main():
    dvol, px, allpx = rf.load_all()
    print("20% OTM 28-day puts, 4 weekly tranches, $300k per $100k base, 7 start days, daily marks.\n")
    print(f"{'setup':>58s} {'trades':>6s} {'win%':>5s} {'avg/mo':>8s} {'max DD':>9s} {'worst st':>9s} {'worst mo':>9s} {'Sharpe':>6s} {'med rec':>8s} {'longest':>8s} {'@ -22.1k DD':>12s}")
    for hr in (0.5, 0.0):
        for thr in (None, 1.15, 1.10):
            for entry, resell, label in ((True, True, "up week only (current)"), (False, True, "every week; re-sell after stop on up week"),
                                         (False, False, "every week, no filter anywhere")):
                if thr is None and not resell:
                    continue
                rt.ENTRY_FILTER, rt.RESELL_FILTER = entry, resell
                rt.ROLL_THR = thr or 1.10
                r = summarize("hold" if thr is None else "rolldown", hr, px, dvol, allpx)
                stop = "no stop" if thr is None else f"stop within {round((thr - 1) * 100)}%"
                name = f"{label}, {stop}, {'half hedge' if hr else 'no hedge'}"
                print(f"{name:>58s} {r['n']:>6.0f} {r['win']:>5.0%} {r['pm']:>+8,.0f} {r['mdd']:>+9,.0f} {r['mddw']:>+9,.0f} {r['wm']:>+9,.0f}"
                      f" {r['sh']:>6.2f} {r['rec']:>7.0f}d {r['longest']:>7d}d {r['pm'] * -22102 / r['mddw']:>+12,.0f}")
        print()
    rt.ENTRY_FILTER, rt.RESELL_FILTER, rt.ROLL_THR = True, True, 1.10


if __name__ == "__main__":
    main()
