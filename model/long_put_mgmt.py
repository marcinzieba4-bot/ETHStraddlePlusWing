"""Long ATM puts in liquidity-DOWN regimes after a down week, with a stop-loss and an optional delta hedge;
alone and combined with the best sell leg.

Long leg: 4 tranches on 28-day slots. At the slot start buy a 28-day put (strike = spot x (1 - OTM)) if net
liquidity is in a DOWN regime (26-week change, liquidity_regime.py) and the last week was down; else skip the slot.
Stop-loss: if ETH closes SL above the entry price, sell the put back; re-buy (same expiry, 7+ days left) at a weekly
check if still DOWN regime + down week. Hedge: hr x the put's delta with a LONG perp (pays funding 8.35%/yr).
Costs: 3% of option value + min(0.03% spot, 12.5% value) + $0.50 per open/close; expiry settles free.
Sell leg (for the combination): roll_theta.py with every-week entry, 15% stop, re-sell after an up week, hedge HR_SELL.
Usage: python3 long_put_mgmt.py
"""
import datetime as dt
import math
import statistics as st

import backtest as b
import liquidity_regime as lr
import roll_theta as rt
import rsi_filter as rf
from combo_ladder import BASE, END, START, TENOR
from ladder_martingale import episodes, stats
from roll_theta import DAY, leg_cost, pdelta, put

N = 4
PERP_COST, FUNDING = 0.0005, b.FUNDING
HR_SELL = 0.75


def run_tranche(start, sl, hr, otm, notional, rule, px, dvol, mtm, realized, log):
    atm = None
    d0 = start
    while d0 + TENOR * DAY <= END:
        d1 = d0 + TENOR * DAY
        pos, flat_ck = None, None
        for i in range(TENOR + 1):
            t = d0 + i * DAY
            if t not in px:
                continue
            S = px[t]
            atm = dvol[t] / 100 * b.ATM_RATIO if t in dvol else atm
            if atm is None:
                continue
            T = (d1 - t).days / 365

            def close(at_expiry, pos=pos, S=S, T=T, t=t):
                v = put(S, pos["K"], T, atm)
                pnl = (v - pos["prem"]) * pos["qty"] - pos["cost"] - (0 if at_expiry else leg_cost(S, v, pos["qty"]))
                pnl += pos["hp"] - abs(pos["h"]) * S * PERP_COST
                realized[t] += pnl
                log.append(pnl)

            def open_new(S=S, T=T, t=t):
                K = S * (1 - otm)
                qty = notional / N / S
                p = put(S, K, T, atm)
                return dict(K=K, S0=S, open=t, qty=qty, prem=p, cost=leg_cost(S, p, qty), hp=0.0, h=0.0)

            if i == TENOR:
                if pos:
                    close(True)
                break
            if i == 0:
                if rule(t):
                    pos = open_new()
                else:
                    break
                continue
            if pos and sl and S >= pos["S0"] * (1 + sl) and T * 365 >= 2:
                close(False)
                pos, flat_ck = None, t
            if pos is None and flat_ck is not None and (t - flat_ck).days % 7 == 0 and T * 365 >= 7 and rule(t):
                pos = open_new()
            if pos:
                v = put(S, pos["K"], T, atm)
                if t > pos["open"]:
                    mtm[t] += (v - pos["prem"]) * pos["qty"] - pos["cost"] + pos["hp"]
                if hr and (t + DAY) in px:
                    h = -hr * pos["qty"] * pdelta(S, pos["K"], T, atm)      # long put has negative delta -> long perp
                    pos["hp"] += -abs(h - pos["h"]) * S * PERP_COST + h * (px[t + DAY] - S) - h * S * FUNDING / 365
                    pos["h"] = h
        d0 = d1


def long_series(phase, sl, hr, otm, notional, rule, px, dvol):
    days = [START + i * DAY for i in range((END - START).days + 1)]
    mtm = {d: 0.0 for d in days}
    realized = {d: 0.0 for d in days}
    log = []
    for k in range(N):
        run_tranche(START + (phase + 7 * k) * DAY, sl, hr, otm, notional, rule, px, dvol, mtm, realized, log)
    run, series = 0.0, []
    for d in days:
        run += realized[d]
        series.append((d, run + mtm[d]))
    return series, log


def summarize(series_list, logs=None):
    rs = []
    for i, s in enumerate(series_list):
        r = stats(s)
        me = {}
        for d, v in s:
            me[(d.year, d.month)] = v
        vals = [v for _, v in sorted(me.items())]
        chg = [y - x for x, y in zip([0.0] + vals[:-1], vals)]
        sd = st.pstdev(chg)
        rec = [((e[2] or END) - e[0]).days for e in episodes(s, 5_000)]
        d = dict(pm=r["pm"], mdd=r["mdd"], wm=r["wm"], bm=max(chg), longest=r["longest"],
                 sh=st.mean(chg) * 12 / (sd * math.sqrt(12)) if sd else 0, rec=st.median(rec) if rec else 0)
        if logs:
            d.update(n=len(logs[i]), win=sum(x > 0 for x in logs[i]) / max(len(logs[i]), 1))
        rs.append(d)
    m = lambda k: st.mean(r[k] for r in rs)
    out = dict(pm=m("pm"), mdd=m("mdd"), mddw=min(r["mdd"] for r in rs), wm=min(r["wm"] for r in rs), bm=max(r["bm"] for r in rs),
               sh=m("sh"), rec=m("rec"), longest=max(r["longest"] for r in rs))
    if logs:
        out.update(n=m("n"), win=m("win"))
    return out


def line(name, r):
    tw = f"{r['n']:>6.0f} {r['win']:>5.0%}" if "n" in r else f"{'':>6s} {'':>5s}"
    print(f"{name:>46s} {tw} {r['pm']:>+8,.0f} {r['mdd']:>+9,.0f} {r['mddw']:>+9,.0f} {r['wm']:>+9,.0f} {r['bm']:>+9,.0f}"
          f" {r['sh']:>6.2f} {r['rec']:>5.0f}d {r['longest']:>7d}d")


def main():
    dvol, px, allpx = rf.load_all()
    R = lr.regimes(lr.net_liquidity()[1])["chg26"]
    up = lambda d: (d - 7 * DAY) in allpx and allpx[d] > allpx[d - 7 * DAY]
    rule = lambda d: lr.regime_at(R, d) is False and not up(d)
    hdr = (f"{'':>46s} {'trades':>6s} {'win%':>5s} {'avg/mo':>8s} {'max DD':>9s} {'max DD':>9s} {'worst':>9s} {'best':>9s} {'Sharpe':>6s} {'med':>6s} {'longest':>8s}\n"
           f"{'':>46s} {'':>6s} {'':>5s} {'':>8s} {'avg':>9s} {'worst st':>9s} {'month':>9s} {'month':>9s} {'':>6s} {'rec.':>6s} {'under':>8s}")
    print("1) LONG ATM 28-day puts alone: liquidity DOWN (26-wk) + down week, $100k notional, 4 tranches, 7 start days.\n")
    print(hdr)
    for sl in (None, 0.05, 0.10):
        for hr in (0.0, 0.25, 0.5):
            res = [long_series(ph, sl, hr, 0.0, BASE, rule, px, dvol) for ph in range(7)]
            name = f"{'no stop' if sl is None else f'stop ETH +{sl:.0%}'}, hedge {hr:g}"
            line(name, summarize([r[0] for r in res], [r[1] for r in res]))

    print("\n2) COMBINED with the best sell leg (every week, 15% stop, re-sell after up week, hedge 0.75, $300k)\n")
    print(hdr)
    rt.ENTRY_FILTER, rt.RESELL_FILTER, rt.ROLL_THR = False, True, 1.15
    sell = [rt.simulate(ph, "rolldown", HR_SELL, px, dvol, allpx)[0] for ph in range(7)]
    line("sell leg alone", summarize(sell))
    for sl in (None, 0.05, 0.10):
        for hr in (0.0, 0.25):
            lp = [long_series(ph, sl, hr, 0.0, BASE, rule, px, dvol)[0] for ph in range(7)]
            for w in (0.5, 1.0):
                comb = [[(d, a + w * c) for (d, a), (_, c) in zip(sell[ph], lp[ph])] for ph in range(7)]
                name = f"+ {w:g}x ATM puts, {'no stop' if sl is None else f'stop +{sl:.0%}'}, hedge {hr:g}"
                line(name, summarize(comb))
    rt.ENTRY_FILTER, rt.RESELL_FILTER, rt.ROLL_THR = True, True, 1.10


if __name__ == "__main__":
    main()
