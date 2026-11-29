"""Recovery times of the best setup: sell leg (every week, 15% stop, re-sell after up week, hedge 0.75, $300k)
+ 0.5x long ATM puts (liquidity DOWN + down week, stop ETH +10%, no hedge). Per $100k base, 7 start days.
Usage: python3 best_setup_recovery.py
"""
import statistics as st

import liquidity_regime as lr
import long_put_mgmt as lp
import roll_theta as rt
import rsi_filter as rf
from combo_ladder import BASE, END
from ladder_martingale import episodes, stats
from roll_theta import DAY


def best_series(phase, px, dvol, allpx, R):
    up = lambda d: (d - 7 * DAY) in allpx and allpx[d] > allpx[d - 7 * DAY]
    rt.ENTRY_FILTER, rt.RESELL_FILTER, rt.ROLL_THR = False, True, 1.15
    a = rt.simulate(phase, "rolldown", 0.75, px, dvol, allpx)[0]
    c = lp.long_series(phase, 0.10, 0.0, 0.0, BASE, lambda d: lr.regime_at(R, d) is False and not up(d), px, dvol)[0]
    rt.ENTRY_FILTER, rt.RESELL_FILTER, rt.ROLL_THR = True, True, 1.10
    return [(d, x + 0.5 * y) for (d, x), (_, y) in zip(a, c)]


def main():
    dvol, px, allpx = rf.load_all()
    R = lr.regimes(lr.net_liquidity()[1])["chg26"]
    S = [best_series(ph, px, dvol, allpx, R) for ph in range(7)]
    print("Best setup, per $100k base, Apr 2021 - Nov 2026, daily marks, 7 start days.\n")
    longest = sorted(stats(s)["longest"] for s in S)
    print(f"Longest time below a previous high (any depth): median {longest[3]} days, max {longest[-1]} days "
          f"(by start day: {', '.join(map(str, longest))})")
    for thr in (2_000, 5_000):
        rec = [((e[2] or END) - e[0]).days for s in S for e in episodes(s, thr)]
        deep = [e for s in S for e in episodes(s, thr)]
        print(f"Drawdowns deeper than ${thr/1000:.0f}k: {len(deep)/7:.1f} per start day; peak-to-recovery median {st.median(rec):.0f} days, "
              f"max {max(rec)} days; trough-to-recovery median {st.median([((e[2] or END) - e[1]).days for e in deep]):.0f} days")
    print("\nDrawdowns deeper than $2k, start 26-Mar-2021:")
    print(f"   {'previous high':>13s} {'bottom':>12s} {'back to high':>13s} {'depth':>8s} {'total':>7s}")
    for pk, tr, rc, depth in episodes(S[0], 2_000):
        print(f"   {pk:%d %b %Y} {tr:%d %b %Y} {(format(rc, '%d %b %Y') if rc else 'not yet'):>13s} {depth:>+8,.0f} {((rc or END) - pk).days:>6d}d")


if __name__ == "__main__":
    main()
