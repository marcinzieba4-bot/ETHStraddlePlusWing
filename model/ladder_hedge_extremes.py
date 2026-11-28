"""Laddered 20% OTM put sale (4 tranches, new 28-day put every Friday): delta hedge after the strike is reached,
and selling only after "extremes" (oversold, then an up week).

Hedge: while a tranche's short put is in the hedge zone (spot <= strike x (1 + buffer)), short perp equal to the
put's Black-76 delta, re-hedged at the daily close; flat outside the zone. Perp cost PERP_COST of traded notional,
funding FUNDING/yr received on the short. Pricing/costs otherwise as combo_ladder.py. Daily mark-to-market.
Usage: python3 ladder_hedge_extremes.py
"""
import datetime as dt
import math
import statistics as st

import backtest as b
import rsi_filter as rf
from combo_ladder import BASE, END, START, TENOR, put_px
from ladder_martingale import episodes, stats
from pm_margin import ncdf

N = 4
PERP_COST = 0.0005
FUNDING = b.FUNDING


def put_delta(S, K, T, atm):
    if T <= 0:
        return -1.0 if S < K else 0.0
    iv = atm * b.smile_ratio(math.log(K / S))
    sd = iv * math.sqrt(T)
    return ncdf((math.log(S / K) + 0.5 * sd * sd) / sd) - 1


def simulate(phase, pred, size, hedge, px, dvol, ratio=1.0):
    """hedge: None, or buffer above strike at which hedging starts (0 = at strike), or 'full'; ratio = share of delta hedged."""
    days = [START + dt.timedelta(i) for i in range((END - START).days + 1)]
    mtm = {d: 0.0 for d in days}
    realized = {d: 0.0 for d in days}
    trades = []
    for k in range(N):
        d0 = START + dt.timedelta(phase + k * round(TENOR / N))
        while d0 + dt.timedelta(TENOR) <= END:
            d1 = d0 + dt.timedelta(TENOR)
            if d0 in px and d1 in px and d0 in dvol and pred(d0):
                S0 = px[d0]
                K = S0 * 0.80
                qty = size * BASE / N / S0
                atm = dvol[d0] / 100 * b.ATM_RATIO
                prem = put_px(S0, K, TENOR / 365, atm)
                cost = qty * (min(0.0003 * S0, 0.125 * prem) + 0.03 * prem) + 0.5
                hedge_pnl, h_prev, a = 0.0, 0.0, atm
                path = [d0 + dt.timedelta(i) for i in range(TENOR + 1)]
                for t, t1 in zip(path, path[1:]):
                    if t not in px or t1 not in px:
                        continue
                    S = px[t]
                    a = dvol[t] / 100 * b.ATM_RATIO if t in dvol else a
                    T = (d1 - t).days / 365
                    if t > d0:
                        mtm[t] += (prem - put_px(S, K, T, a)) * qty - cost + hedge_pnl
                    active = hedge == "full" or (hedge is not None and hedge != "full" and S <= K * (1 + hedge))
                    h = ratio * qty * put_delta(S, K, T, a) if active else 0.0   # short perp; ratio 0.5 = half hedge
                    hedge_pnl -= abs(h - h_prev) * S * PERP_COST
                    hedge_pnl += h * (px[t1] - S) - h * S * FUNDING * (t1 - t).days / 365
                    h_prev = h
                hedge_pnl -= abs(h_prev) * px[d1] * PERP_COST
                pnl = (prem - max(K - px[d1], 0)) * qty - cost + hedge_pnl
                realized[d1] += pnl
                trades.append(pnl)
            d0 = d1
    run, series = 0.0, []
    for d in days:
        run += realized[d]
        series.append((d, run + mtm[d]))
    return series, trades


def summary(name, pred, size, hedge, px, dvol):
    rs, lg, rec, ntr, worst_tr = [], [], [], [], []
    for ph in range(7):
        s, tr = simulate(ph, pred, size, hedge, px, dvol)
        r = stats(s)
        rs.append(r)
        lg.append(r["longest"])
        rec += [((e[2] or END) - e[0]).days for e in episodes(s, 10_000 * size / 3)]
        ntr.append(len(tr))
        worst_tr.append(min(tr) if tr else 0.0)
    print(f"{name:>46s} {st.mean(ntr):>6.0f} {st.mean(r['pm'] for r in rs):>+8,.0f} {st.mean(r['mdd'] for r in rs):>+10,.0f}"
          f" {min(r['mdd'] for r in rs):>+10,.0f} {min(r['wm'] for r in rs):>+9,.0f} {min(worst_tr):>+10,.0f}"
          f" {(st.median(rec) if rec else 0):>8.0f}d {max(lg):>8d}d")


def main():
    dvol, px, allpx = rf.load_all()
    R = rf.rsi_maps(allpx)
    up = lambda d: (d - dt.timedelta(7)) in allpx and allpx[d] > allpx[d - dt.timedelta(7)]
    wk_min = lambda d, n: min((v for k, v in R["weekly"].items() if d - dt.timedelta(7 * n) < k <= d), default=100)
    dy_min = lambda d, n: min((v for k, v in R["daily"].items() if d - dt.timedelta(n) < k <= d), default=100)
    off_high = lambda d: allpx[d] / max(allpx[d - dt.timedelta(i)] for i in range(90) if (d - dt.timedelta(i)) in allpx) - 1
    hdr = (f"{'':>46s} {'trades':>6s} {'avg/mo':>8s} {'max DD':>10s} {'max DD':>10s} {'worst':>9s} {'worst':>10s} {'median':>9s} {'longest':>9s}\n"
           f"{'':>46s} {'':>6s} {'':>8s} {'avg':>10s} {'worst st.':>10s} {'month':>9s} {'trade':>10s} {'recovery':>9s} {'under':>9s}")
    print("4 tranches, 20% OTM 28-day puts, $300k notional per $100k base unless noted. USD. 7 start days.\n")
    print("1) DELTA HEDGE after the strike is reached (sell after an up week)")
    print(hdr)
    for name, hedge in (("no hedge", None), ("hedge once ETH <= strike", 0.0), ("hedge once ETH <= strike + 5%", 0.05),
                        ("hedge once ETH <= strike + 10%", 0.10), ("full delta hedge from day 1", "full")):
        summary(name, up, 3, hedge, px, dvol)

    print("\n2) SELL ONLY AFTER EXTREMES (+ last week up), no hedge")
    print(hdr)
    variants = [
        ("every up week (reference)", up, 3),
        ("weekly RSI <= 35 in last 4 wks + week up", lambda d: up(d) and wk_min(d, 4) <= 35, 3),
        ("weekly RSI <= 40 in last 4 wks + week up", lambda d: up(d) and wk_min(d, 4) <= 40, 3),
        ("weekly RSI <= 30 in last 8 wks + week up", lambda d: up(d) and wk_min(d, 8) <= 30, 3),
        ("daily RSI <= 25 in last 14 days + week up", lambda d: up(d) and dy_min(d, 14) <= 25, 3),
        ("ETH >= 30% below 90-day high + week up", lambda d: up(d) and off_high(d) <= -0.30, 3),
        ("up week, NOT after weekly RSI <= 40", lambda d: up(d) and wk_min(d, 4) > 40, 3),
        ("weekly RSI <= 40 in 4 wks + week up, 9x size", lambda d: up(d) and wk_min(d, 4) <= 40, 9),
    ]
    for name, pred, size in variants:
        summary(name, pred, size, None, px, dvol)


if __name__ == "__main__":
    main()
