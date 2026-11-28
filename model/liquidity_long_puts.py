"""Buy ATM (or otm% OTM) 28-day puts in net-liquidity DOWN regimes (4 weekly tranches), alone and added to the main strategy
(sell 20% puts after up weeks, half delta hedge, $300k per $100k base).

Long puts: $100k notional per $100k base (x WB), bought at the ask (fee min(0.03% spot, 12.5% premium) + 3% half-spread
+ $0.50), held to expiry, no hedge. Pricing DVOL x 0.955 with the monthly Derive smile. Regimes from liquidity_regime.py.
Usage: python3 liquidity_long_puts.py   (strike comparison: python3 liquidity_long_puts.py strikes)
"""
import datetime as dt
import math
import statistics as st

import backtest as b
import liquidity_regime as lr
import rsi_filter as rf
from combo_ladder import BASE, END, START, TENOR
from ladder_martingale import stats
from pm_margin import black76

N = 4


def long_puts(phase, buy, px, dvol, notional=BASE, otm=0.0):
    days = [START + dt.timedelta(i) for i in range((END - START).days + 1)]
    mtm = {d: 0.0 for d in days}
    realized = {d: 0.0 for d in days}
    trades = []
    for k in range(N):
        d0 = START + dt.timedelta(phase + 7 * k)
        while d0 + dt.timedelta(TENOR) <= END:
            d1 = d0 + dt.timedelta(TENOR)
            if d0 in px and d1 in px and d0 in dvol and buy(d0):
                S0 = px[d0]
                K = S0 * (1 - otm)
                qty = notional / N / S0
                a = dvol[d0] / 100 * b.ATM_RATIO
                prem = black76(S0, K, TENOR / 365, a * b.smile_ratio(math.log(K / S0)), 1, "P")
                cost = qty * (min(0.0003 * S0, 0.125 * prem) + 0.03 * prem) + 0.5
                for i in range(1, TENOR):
                    t = d0 + dt.timedelta(i)
                    if t in px:
                        a = dvol[t] / 100 * b.ATM_RATIO if t in dvol else a
                        v = black76(px[t], K, (d1 - t).days / 365, a * b.smile_ratio(math.log(K / px[t])), 1, "P")
                        mtm[t] += (v - prem) * qty - cost
                pnl = (max(K - px[d1], 0) - prem) * qty - cost
                realized[d1] += pnl
                trades.append(pnl)
            d0 = d1
    run, series = 0.0, []
    for d in days:
        run += realized[d]
        series.append((d, run + mtm[d]))
    return series, trades


def metr(series, trades=None):
    r = stats(series)
    me = {}
    for d, v in series:
        me[(d.year, d.month)] = v
    vals = [v for _, v in sorted(me.items())]
    chg = [y - x for x, y in zip([0.0] + vals[:-1], vals)]
    sd = st.pstdev(chg)
    out = dict(pm=r["pm"], mdd=r["mdd"], wm=r["wm"], bm=max(chg), sharpe=st.mean(chg) * 12 / (sd * math.sqrt(12)) if sd else 0,
               longest=r["longest"])
    if trades is not None:
        out.update(n=len(trades), win=sum(t > 0 for t in trades) / max(len(trades), 1), best=max(trades, default=0))
    return out


def show(name, rs):
    m = lambda k: st.mean(r[k] for r in rs)
    extra = f"{m('n'):>6.0f} {m('win'):>5.0%} {max(r['best'] for r in rs):>+9,.0f}" if "n" in rs[0] else f"{'':>6s} {'':>5s} {'':>9s}"
    print(f"{name:>50s} {extra} {m('pm'):>+8,.0f} {m('mdd'):>+9,.0f} {min(r['mdd'] for r in rs):>+9,.0f} {min(r['wm'] for r in rs):>+9,.0f}"
          f" {max(r['bm'] for r in rs):>+9,.0f} {m('sharpe'):>6.2f} {max(r['longest'] for r in rs):>7d}d")


def main():
    dvol, px, allpx = rf.load_all()
    _, sm = lr.net_liquidity()
    REG = lr.regimes(sm)
    up = lambda d: (d - dt.timedelta(7)) in allpx and allpx[d] > allpx[d - dt.timedelta(7)]
    hdr = (f"{'':>50s} {'trades':>6s} {'win%':>5s} {'best':>9s} {'avg/mo':>8s} {'max DD':>9s} {'max DD':>9s} {'worst':>9s} {'best':>9s} {'Sharpe':>6s} {'longest':>8s}\n"
           f"{'':>50s} {'':>6s} {'':>5s} {'trade':>9s} {'':>8s} {'avg':>9s} {'worst st':>9s} {'month':>9s} {'month':>9s} {'':>6s} {'under':>8s}")
    print("1) BUY ATM 28-day puts, $100k notional per $100k base, 4 weekly tranches, Apr 2021 - Nov 2026, 7 start days.\n")
    print(hdr)
    show("every week (reference)", [metr(*long_puts(ph, lambda d: True, px, dvol)) for ph in range(7)])
    show("after a down week (reference)", [metr(*long_puts(ph, lambda d: not up(d), px, dvol)) for ph in range(7)])
    for name in ("chg26", "ma26", "chg13"):
        R = REG[name]
        dn = lambda d, R=R: lr.regime_at(R, d) is False
        print(f"-- regime {name}")
        show("liquidity DOWN, any week", [metr(*long_puts(ph, dn, px, dvol)) for ph in range(7)])
        show("liquidity DOWN + down week", [metr(*long_puts(ph, lambda d: dn(d) and not up(d), px, dvol)) for ph in range(7)])
        show("liquidity UP, any week (contrast)", [metr(*long_puts(ph, lambda d, R=R: lr.regime_at(R, d) is True, px, dvol)) for ph in range(7)])

    print("\n2) ADDED TO THE MAIN STRATEGY (sell 20% put after up week, half hedge, $300k) - regime chg26\n")
    print(hdr)
    R = REG["chg26"]
    dn = lambda d: lr.regime_at(R, d) is False
    main_s = [lr.simulate(ph, lambda d: "P" if up(d) else None, px, dvol)[0] for ph in range(7)]
    show("main strategy alone", [metr(s) for s in main_s])
    for label, rule in (("DOWN any week", dn), ("DOWN + down week", lambda d: dn(d) and not up(d))):
        lp = [long_puts(ph, rule, px, dvol)[0] for ph in range(7)]
        for w in (0.5, 1.0, 2.0):
            show(f"main + {w:g}x ATM puts bought, {label}",
                 [metr([(d, a + w * c) for (d, a), (_, c) in zip(main_s[ph], lp[ph])]) for ph in range(7)])


def strikes(px, dvol, allpx, REG):
    up = lambda d: (d - dt.timedelta(7)) in allpx and allpx[d] > allpx[d - dt.timedelta(7)]
    R = REG["chg26"]
    dn = lambda d: lr.regime_at(R, d) is False
    rule = lambda d: dn(d) and not up(d)
    hdr = (f"{'':>50s} {'trades':>6s} {'win%':>5s} {'best':>9s} {'avg/mo':>8s} {'max DD':>9s} {'max DD':>9s} {'worst':>9s} {'best':>9s} {'Sharpe':>6s} {'longest':>8s}\n"
           f"{'':>50s} {'':>6s} {'':>5s} {'trade':>9s} {'':>8s} {'avg':>9s} {'worst st':>9s} {'month':>9s} {'month':>9s} {'':>6s} {'under':>8s}")
    print("STRIKE COMPARISON - buy puts in liquidity DOWN (26-wk regime) after a down week; $100k notional per 1x\n")
    print(hdr)
    for otm in (0.0, 0.05, 0.10):
        show(f"{'ATM' if otm == 0 else f'{otm:.0%} OTM'} put alone, 1x", [metr(*long_puts(ph, rule, px, dvol, otm=otm)) for ph in range(7)])
    print("\nADDED TO MAIN STRATEGY (sell 20% put after up week, half hedge, $300k)\n")
    print(hdr)
    main_s = [lr.simulate(ph, lambda d: "P" if up(d) else None, px, dvol)[0] for ph in range(7)]
    show("main strategy alone", [metr(s) for s in main_s])
    for otm in (0.0, 0.05, 0.10):
        lp = [long_puts(ph, rule, px, dvol, otm=otm)[0] for ph in range(7)]
        for w in (0.5, 1.0, 2.0, 3.0):
            show(f"main + {w:g}x {'ATM' if otm == 0 else f'{otm:.0%} OTM'} puts (DOWN + down wk)",
                 [metr([(d, a + w * c) for (d, a), (_, c) in zip(main_s[ph], lp[ph])]) for ph in range(7)])


if __name__ == "__main__":
    import sys
    if len(sys.argv) > 1 and sys.argv[1] == "strikes":
        _dvol, _px, _allpx = rf.load_all()
        strikes(_px, _dvol, _allpx, lr.regimes(lr.net_liquidity()[1]))
    else:
        main()
