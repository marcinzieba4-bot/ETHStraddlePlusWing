"""Best combined setup per $100k base: sell 20% OTM 28-day puts after an up week ($300k, half delta hedge) +
buy ATM 28-day puts in liquidity-DOWN regimes (26-week change of net liquidity) after a down week (WB x $100k).
4 weekly tranches each. Prints drawdown/recovery episodes, recovery stats over all start days, monthly USD table.
Usage: python3 best_combo_report.py [WB=1.0]
"""
import datetime as dt
import statistics as st
import sys

import liquidity_long_puts as ll
import liquidity_regime as lr
import rsi_filter as rf
from combo_ladder import END
from ladder_martingale import episodes, stats

WB = float(sys.argv[1]) if len(sys.argv) > 1 else 1.0


def combined(phase, px, dvol, allpx, R, wb):
    up = lambda d: (d - dt.timedelta(7)) in allpx and allpx[d] > allpx[d - dt.timedelta(7)]
    a = lr.simulate(phase, lambda d: "P" if up(d) else None, px, dvol)[0]
    c = ll.long_puts(phase, lambda d: lr.regime_at(R, d) is False and not up(d), px, dvol)[0]
    return [(d, x + wb * y) for (d, x), (_, y) in zip(a, c)], a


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
    print(f"Best combo per $100k base: short 20% puts after up week ($300k, half hedge) + {WB:g}x ATM puts bought in liquidity DOWN after a down week.\n")
    print("Recovery across the 7 possible start days (drawdowns deeper than $5k, daily marks):")
    print(f"{'setup':>34s} {'avg/mo':>8s} {'max DD':>9s} {'drawdowns':>10s} {'median rec.':>12s} {'slowest rec.':>13s} {'longest under water':>20s}")
    for label, wb in ((f"combo, {WB:g}x bought puts", WB), ("combo, 0.5x bought puts", 0.5), ("main strategy alone", 0.0)):
        recs, longs, pms, dds, neps = [], [], [], [], []
        for ph in range(7):
            s, _ = combined(ph, px, dvol, allpx, R, wb)
            r = stats(s)
            eps = episodes(s, 5_000)
            recs += [((e[2] or END) - e[0]).days for e in eps]
            longs.append(r["longest"])
            pms.append(r["pm"])
            dds.append(r["mdd"])
            neps.append(len(eps))
        longs.sort()
        print(f"{label:>34s} {st.mean(pms):>+8,.0f} {min(dds):>+9,.0f} {st.mean(neps):>10.1f} {st.median(recs):>11.0f}d {max(recs):>12d}d"
              f" {longs[3]:>9d}d med {longs[-1]:>4d}d max")

    s, _ = combined(0, px, dvol, allpx, R, WB)
    print(f"\nDrawdowns deeper than $5k, {WB:g}x bought puts, start 26-Mar-2021:")
    print(f"   {'previous high':>13s} {'bottom':>12s} {'back to high':>13s} {'depth':>9s} {'days down':>9s} {'days up':>8s} {'total':>7s}")
    for pk, tr, rc, depth in episodes(s, 5_000):
        print(f"   {pk:%d %b %Y} {tr:%d %b %Y} {(format(rc, '%d %b %Y') if rc else 'not yet'):>13s} {depth:>+9,.0f}"
              f" {(tr - pk).days:>9d} {((rc - tr).days if rc else 0):>8d} {((rc or END) - pk).days:>6d}d")

    m = monthly(s)
    months = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()
    print(f"\nMonthly P&L, US$ (start 26-Mar-2021, daily marks; per $100k base):")
    print(f"{'':>5s}" + "".join(f"{x:>8s}" for x in months) + f"{'YEAR':>10s}")
    for y in range(2021, 2027):
        cells = [m.get((y, i + 1)) for i in range(12)]
        tot = sum(c for c in cells if c is not None)
        print(f"{y:>5d}" + "".join(f"{(f'{c/1000:+.1f}k' if c is not None and abs(c) >= 50 else ('0' if c is not None else '')):>8s}" for c in cells)
              + f"{tot/1000:>+9.1f}k")
    vals = list(m.values())
    print(f"\n{len(vals)} months: {sum(v > 50 for v in vals)} up, {sum(v < -50 for v in vals)} down, {sum(abs(v) <= 50 for v in vals)} flat;"
          f" avg {st.mean(vals):+,.0f}, median {st.median(vals):+,.0f}, best {max(vals):+,.0f}, worst {min(vals):+,.0f}; total {sum(vals):+,.0f}")


if __name__ == "__main__":
    main()
