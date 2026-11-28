"""Recovery times and drawdowns: does the ATM-put leg help the laddered 20% put sale?

All variants: 4 tranches of 28-day puts (a new one every Friday), $300k of 20% OTM short puts per $100k base when
the last week was up; the ATM put leg (bought after a down week) at 0 / 0.5 / 1 x $100k; plus the unfiltered
"always sell" ladder. Every start day is simulated. Uses combo_ladder.simulate (daily mark-to-market).
Usage: python3 recovery_compare.py
"""
import statistics as st

import combo_ladder as cl
import rsi_filter as rf
from ladder_martingale import episodes, stats

VARIANTS = [
    ("sell 3 : buy 0 (no ATM put)", 3, 0, "buy"),
    ("sell 3 : buy 0.5", 3, 0.5, "buy"),
    ("sell 3 : buy 1", 3, 1, "buy"),
    ("always sell 20%, 3x, no filter", 3, 0, "sell"),
]


def main():
    dvol, px, allpx = rf.load_all()
    print("4 tranches, $300k of short 20% puts per $100k base, Apr 2021 - Nov 2026, daily marks. 7 start days.\n")
    print(f"{'variant':>32s} {'avg/mo':>8s} {'max DD avg':>11s} {'worst':>9s} {'worst mo':>9s} {'longest under water':>20s}"
          f" {'DDs>$10k':>9s} {'median recovery':>16s} {'slowest recovery':>17s}")
    for name, ws, wb, mode in VARIANTS:
        rs, lg, eps = [], [], []
        for ph in range(7):
            s = cl.simulate(4, ws, wb, ph, px, dvol, allpx, mode)
            r = stats(s)
            rs.append(r)
            lg.append(r["longest"])
            eps.append(episodes(s, 10_000))
        rec = [((e[2] or cl.END) - e[0]).days for ep in eps for e in ep]
        n_ep = st.mean(len(ep) for ep in eps)
        lg.sort()
        print(f"{name:>32s} {st.mean(r['pm'] for r in rs):>+8,.0f} {st.mean(r['mdd'] for r in rs):>+11,.0f} {min(r['mdd'] for r in rs):>+9,.0f}"
              f" {min(r['wm'] for r in rs):>+9,.0f} {lg[3]:>8d}d med {lg[-1]:>5d}d max {n_ep:>9.1f}"
              f" {(st.median(rec) if rec else 0):>15.0f}d {(max(rec) if rec else 0):>16d}d")

    for name, ws, wb, mode in VARIANTS[:1] + VARIANTS[2:3]:
        s = cl.simulate(4, ws, wb, 0, px, dvol, allpx, mode)
        print(f"\nDrawdowns deeper than $10k, {name}, start 26-Mar-2021:")
        for pk, tr, rc, depth in episodes(s, 10_000):
            tot = ((rc or cl.END) - pk).days
            print(f"   {pk:%d %b %Y} -> bottom {tr:%d %b %Y} -> {('back ' + format(rc, '%d %b %Y')) if rc else 'not yet recovered'}"
                  f"   {depth:+,.0f}   {tot} days")


if __name__ == "__main__":
    main()
