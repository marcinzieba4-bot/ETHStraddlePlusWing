"""Sell 20% OTM 28-day puts (4 weekly tranches) when the last week closed up OR weekly RSI < 35 (combined rule),
with half of the put's delta hedged with the perp from day 1. Also the earlier variants for comparison.
Risk stats + chart data (docs/eth_rsi35_put_ladder.html).
Usage: python3 rsi35_halfhedge.py [json_out]
"""
import datetime as dt
import json
import math
import statistics as st
import sys

import rsi_filter as rf
from combo_ladder import END
from ladder_hedge_extremes import simulate
from ladder_martingale import episodes, stats

SIZE = 3  # $300k of short puts per $100k base (all 4 tranches active)


def risk(series, trades):
    r = stats(series)
    me = {}
    for d, v in series:
        me[(d.year, d.month)] = v
    vals = [v for _, v in sorted(me.items())]
    chg = [y - x for x, y in zip([0.0] + vals[:-1], vals)]
    eps = episodes(series, 5_000)
    rec = [((e[2] or END) - e[0]).days for e in eps]
    sd = st.pstdev(chg)
    return dict(total=series[-1][1], pm=r["pm"], mdd=r["mdd"], wm=r["wm"], bm=max(chg), sd=sd,
                sharpe=(st.mean(chg) * 12) / (sd * math.sqrt(12)) if sd else 0, up=sum(c > 0 for c in chg) / len(chg),
                flat=sum(c == 0 for c in chg) / len(chg), longest=r["longest"], rec=st.median(rec) if rec else 0,
                n=len(trades), win=sum(t > 0 for t in trades) / len(trades) if trades else 0,
                wt=min(trades) if trades else 0, bt=max(trades) if trades else 0, monthly=chg, keys=sorted(me))


def main():
    dvol, px, allpx = rf.load_all()
    R = rf.rsi_maps(allpx)
    up = lambda d: (d - dt.timedelta(7)) in allpx and allpx[d] > allpx[d - dt.timedelta(7)]
    wk_min = lambda d: min((v for k, v in R["weekly"].items() if d - dt.timedelta(28) < k <= d), default=100)
    rsi35 = lambda d: up(d) and wk_min(d) <= 35
    rsi_now = lambda d: (rf.latest(R["weekly"], d) or 100) < 35
    combo = lambda d: up(d) or rsi_now(d)
    configs = [("Up week OR RSI<35, half hedge", combo, 0.5), ("Up week OR RSI<35, no hedge", combo, 0.0),
               ("Up week OR RSI<35, full hedge", combo, 1.0), ("Every up week, half hedge", up, 0.5),
               ("Every up week, no hedge", up, 0.0), ("RSI<35 only (any week), half hedge", rsi_now, 0.5),
               ("RSI<=35 (4 wks) AND up week, half hedge", rsi35, 0.5)]
    print("4 tranches, 20% OTM 28-day puts, $300k short per $100k base. Averages over 7 start days (worst start in brackets).\n")
    print(f"{'':>40s} {'trades':>6s} {'win%':>5s} {'avg/mo':>8s} {'total':>9s} {'max DD':>17s} {'worst mo':>9s} {'best mo':>8s}"
          f" {'mo sd':>7s} {'Sharpe':>6s} {'mo up':>6s} {'worst trade':>11s} {'med rec':>8s} {'longest under':>14s}")
    out = {}
    for name, pred, ratio in configs:
        rs = []
        for ph in range(7):
            s, tr = simulate(ph, pred, SIZE, "full" if ratio else None, px, dvol, ratio=ratio or 1.0)
            rs.append((risk(s, tr), s))
        R0 = [x[0] for x in rs]
        mean = lambda k: st.mean(r[k] for r in R0)
        print(f"{name:>40s} {mean('n'):>6.0f} {mean('win'):>5.0%} {mean('pm'):>+8,.0f} {mean('total'):>+9,.0f}"
              f" {mean('mdd'):>+8,.0f} ({min(r['mdd'] for r in R0):>+7,.0f}) {min(r['wm'] for r in R0):>+9,.0f} {max(r['bm'] for r in R0):>+8,.0f}"
              f" {mean('sd'):>7,.0f} {mean('sharpe'):>6.2f} {mean('up'):>6.0%} {min(r['wt'] for r in R0):>+11,.0f}"
              f" {mean('rec'):>7.0f}d {max(r['longest'] for r in R0):>12d}d")
        out[name] = dict(stats={k: (round(v, 4) if isinstance(v, float) else v) for k, v in R0[0].items() if k not in ("monthly", "keys")},
                         avg=dict(pm=round(mean("pm")), total=round(mean("total")), mdd=round(mean("mdd")), mddw=round(min(r["mdd"] for r in R0)),
                                  wm=round(min(r["wm"] for r in R0)), n=round(mean("n")), win=round(100 * mean("win")),
                                  sharpe=round(mean("sharpe"), 2), up=round(100 * mean("up")), wt=round(min(r["wt"] for r in R0)),
                                  rec=round(mean("rec")), longest=max(r["longest"] for r in R0), sd=round(mean("sd"))),
                         series=[round(v) for _, v in rs[0][1]], monthly=[round(x) for x in R0[0]["monthly"]],
                         months=[f"{y}-{m:02d}" for y, m in R0[0]["keys"]])
    today = max(allpx)
    print(f"\nToday {today}: weekly RSI {rf.latest(R['weekly'], today):.0f}, last 7 days {allpx[today]/allpx[today-dt.timedelta(7)]-1:+.1%}"
          f" -> combined rule: {'SELL' if combo(today) else 'no trade'}")
    if len(sys.argv) > 1:
        json.dump(dict(start=rs[0][1][0][0].isoformat(), configs=out), open(sys.argv[1], "w"), separators=(",", ":"))


if __name__ == "__main__":
    main()
