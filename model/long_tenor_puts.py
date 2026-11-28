"""Far-OTM puts with longer expiries: 20/25/30% OTM, 28/56/84-day tenors, laddered weekly (a new put every Friday,
tenor/7 overlapping tranches), sold after an up week (or always), with an optional half delta hedge from day 1.

Each tenor is priced with its own live Derive smile and ATM level (28d: Dec-25-2026 chain, ATM = DVOL x 0.965;
56d: Jan-29-2027 chain, DVOL x 0.937; 84d: Feb-26-2027 chain, DVOL x 0.94; smiles from 28-Nov-2026, held fixed).
Total short notional $300k per $100k base, split across the overlapping tranches. Costs, hedge and funding as
ladder_hedge_extremes.py. Daily mark-to-market. Also shows each result scaled to the baseline's worst drawdown.
Usage: python3 long_tenor_puts.py
"""
import datetime as dt
import math
import statistics as st

import backtest as b
import rsi_filter as rf
from combo_ladder import BASE, END, START
from ladder_martingale import episodes, stats
from pm_margin import black76, ncdf

PERP_COST, FUNDING, TOTAL = 0.0005, b.FUNDING, 3
SMILES = {  # tenor: (ATM / DVOL, [(log-moneyness, IV / ATM IV)])  from live Derive chains, 28-Nov-2026
    28: (0.965, [(-0.503, 1.597), (-0.408, 1.459), (-0.321, 1.337), (-0.241, 1.230), (-0.167, 1.142), (-0.098, 1.071),
                 (-0.033, 1.019), (0.0, 1.0)]),
    56: (0.937, [(-0.500, 1.330), (-0.318, 1.190), (-0.240, 1.130), (-0.160, 1.080), (-0.100, 1.045), (-0.031, 1.012), (0.0, 1.0)]),
    84: (0.940, [(-0.503, 1.240), (-0.321, 1.130), (-0.170, 1.050), (-0.100, 1.028), (-0.033, 1.008), (0.0, 1.0)]),
}


def ratio(smile, k):
    if k <= smile[0][0]:
        return smile[0][1]
    for (k0, v0), (k1, v1) in zip(smile, smile[1:]):
        if k0 <= k <= k1:
            return v0 + (v1 - v0) * (k - k0) / (k1 - k0)
    return smile[-1][1]


def simulate(phase, pred, otm, tenor, hedge_ratio, px, dvol):
    a_ratio, smile = SMILES[tenor]
    iv = lambda S, K, atm: atm * ratio(smile, math.log(K / S))
    n = tenor // 7
    days = [START + dt.timedelta(i) for i in range((END - START).days + 1)]
    mtm = {d: 0.0 for d in days}
    realized = {d: 0.0 for d in days}
    trades = []
    for k in range(n):
        d0 = START + dt.timedelta(phase + 7 * k)
        while d0 + dt.timedelta(tenor) <= END:
            d1 = d0 + dt.timedelta(tenor)
            if d0 in px and d1 in px and d0 in dvol and pred(d0):
                S0 = px[d0]
                K = S0 * (1 - otm)
                qty = TOTAL * BASE / n / S0
                atm = dvol[d0] / 100 * a_ratio
                prem = black76(S0, K, tenor / 365, iv(S0, K, atm), 1, "P")
                cost = qty * (min(0.0003 * S0, 0.125 * prem) + 0.03 * prem) + 0.5
                hp, h_prev, a = 0.0, 0.0, atm
                for i in range(tenor):
                    t, t1 = d0 + dt.timedelta(i), d0 + dt.timedelta(i + 1)
                    if t not in px or t1 not in px:
                        continue
                    S = px[t]
                    a = dvol[t] / 100 * a_ratio if t in dvol else a
                    T = (d1 - t).days / 365
                    vol = iv(S, K, a)
                    if i:
                        mtm[t] += (prem - black76(S, K, T, vol, 1, "P")) * qty - cost + hp
                    if hedge_ratio:
                        sd = vol * math.sqrt(T)
                        h = hedge_ratio * qty * (ncdf((math.log(S / K) + 0.5 * sd * sd) / sd) - 1)
                        hp -= abs(h - h_prev) * S * PERP_COST
                        hp += h * (px[t1] - S) - h * S * FUNDING / 365
                        h_prev = h
                hp -= abs(h_prev) * px[d1] * PERP_COST
                pnl = (prem - max(K - px[d1], 0)) * qty - cost + hp
                realized[d1] += pnl
                trades.append((pnl, prem / S0))
            d0 = d1
    run, series = 0.0, []
    for d in days:
        run += realized[d]
        series.append((d, run + mtm[d]))
    return series, trades


def summarize(pred, otm, tenor, hr, px, dvol):
    rs = []
    for ph in range(7):
        s, tr = simulate(ph, pred, otm, tenor, hr, px, dvol)
        r = stats(s)
        me = {}
        for d, v in s:
            me[(d.year, d.month)] = v
        vals = [v for _, v in sorted(me.items())]
        chg = [y - x for x, y in zip([0.0] + vals[:-1], vals)]
        sd = st.pstdev(chg)
        rec = [((e[2] or END) - e[0]).days for e in episodes(s, 5_000)]
        rs.append(dict(pm=r["pm"], mdd=r["mdd"], wm=r["wm"], longest=r["longest"], sharpe=st.mean(chg) * 12 / (sd * math.sqrt(12)),
                       n=len(tr), win=sum(p > 0 for p, _ in tr) / max(len(tr), 1), wt=min((p for p, _ in tr), default=0),
                       prem=st.mean(c for _, c in tr) if tr else 0, rec=st.median(rec) if rec else 0))
    m = lambda k: st.mean(r[k] for r in rs)
    return dict(pm=m("pm"), mdd=m("mdd"), mddw=min(r["mdd"] for r in rs), wm=min(r["wm"] for r in rs), wt=min(r["wt"] for r in rs),
                sharpe=m("sharpe"), n=m("n"), win=m("win"), prem=m("prem"), rec=m("rec"), longest=max(r["longest"] for r in rs))


def main():
    dvol, px, allpx = rf.load_all()
    up = lambda d: (d - dt.timedelta(7)) in allpx and allpx[d] > allpx[d - dt.timedelta(7)]
    always = lambda d: True
    print("Short puts laddered weekly, $300k total per $100k base, Apr 2021 - Nov 2026, daily marks, 7 start days.\n")
    hdr = (f"{'':>38s} {'premium':>8s} {'trades':>6s} {'win%':>5s} {'avg/mo':>8s} {'max DD':>9s} {'max DD':>9s} {'worst':>8s} {'worst':>8s}"
           f" {'Sharpe':>6s} {'med':>5s} {'longest':>8s} {'avg/mo @ same':>14s}\n"
           f"{'':>38s} {'per put':>8s} {'':>6s} {'':>5s} {'':>8s} {'avg':>9s} {'worst st':>9s} {'month':>8s} {'trade':>8s}"
           f" {'':>6s} {'rec.':>5s} {'under':>8s} {'worst DD':>14s}")
    print(hdr)
    base = None
    for hr in (0.5, 0.0):
        for name, otm, tenor, pred in (("20% OTM, 1 month, up week", 0.20, 28, up),
                                       ("25% OTM, 2 months, up week", 0.25, 56, up), ("30% OTM, 2 months, up week", 0.30, 56, up),
                                       ("25% OTM, 3 months, up week", 0.25, 84, up), ("30% OTM, 3 months, up week", 0.30, 84, up),
                                       ("30% OTM, 2 months, always", 0.30, 56, always), ("30% OTM, 3 months, always", 0.30, 84, always)):
            r = summarize(pred, otm, tenor, hr, px, dvol)
            if base is None:
                base = r["mddw"]
            scaled = r["pm"] * base / r["mddw"] if r["mddw"] else 0
            label = f"{name}, {'half hedge' if hr else 'no hedge'}"
            print(f"{label:>38s} {r['prem']:>8.2%} {r['n']:>6.0f} {r['win']:>5.0%} {r['pm']:>+8,.0f} {r['mdd']:>+9,.0f} {r['mddw']:>+9,.0f}"
                  f" {r['wm']:>+8,.0f} {r['wt']:>+8,.0f} {r['sharpe']:>6.2f} {r['rec']:>4.0f}d {r['longest']:>7d}d {scaled:>+14,.0f}")
        print()
    print(f"'avg/mo @ same worst DD' rescales the notional so the worst-start drawdown equals the first row's ({base:+,.0f}).")


if __name__ == "__main__":
    main()
