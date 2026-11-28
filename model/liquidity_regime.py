"""US dollar liquidity regimes (Fed balance sheet - TGA - reverse repo) as a filter for the 20% put ladder, and
20% OTM call selling in liquidity-down regimes.

Net liquidity (US$ bn) = WALCL/1000 - WTREGEN/1000 - RRPONTSYD, weekly on Wednesdays (FRED, data/fred/*.csv).
A Friday entry uses the Wednesday two days earlier (H.4.1 is published Thursday), so there is no look-ahead.
Regimes, all on the 4-week moving average NLs of net liquidity:
  chg13 : NLs higher than 13 weeks earlier -> UP
  ma26  : NLs above its own 26-week average -> UP
  chg26 : NLs higher than 26 weeks earlier -> UP
Trades: 4 weekly tranches of 28-day 20% OTM options, $300k notional per $100k base, half delta hedge from day 1
(perp, 0.05% per trade, funding 8.35%/yr paid on a long perp, received on a short). Pricing: DVOL x 0.955 with the
monthly Derive smile (both wings). Daily mark-to-market; 7 start days.
Usage: python3 liquidity_regime.py
"""
import csv
import datetime as dt
import math
import os
import statistics as st

import backtest as b
import rsi_filter as rf
from combo_ladder import BASE, END, START, TENOR
from ladder_martingale import episodes, stats
from pm_margin import black76, ncdf

HERE = os.path.dirname(os.path.abspath(__file__))
N, SIZE, OTM, HEDGE = 4, 3, 0.20, 0.5
PERP_COST, FUNDING = 0.0005, b.FUNDING


def read_fred(name):
    out = {}
    with open(os.path.join(HERE, "..", "data", "fred", f"{name}.csv")) as f:
        for row in csv.DictReader(f):
            v = row[name]
            if v not in ("", "."):
                out[dt.date.fromisoformat(row["observation_date"])] = float(v)
    return out


def net_liquidity():
    walcl, tga, rrp = read_fred("WALCL"), read_fred("WTREGEN"), read_fred("RRPONTSYD")
    rrp_days = sorted(rrp)
    nl = {}
    for d in sorted(walcl):
        if d in tga:
            r = max((x for x in rrp_days if x <= d), default=None)
            nl[d] = walcl[d] / 1000 - tga[d] / 1000 - (rrp[r] if r else 0.0)
    weeks = sorted(nl)
    sm = {}
    for i in range(3, len(weeks)):
        sm[weeks[i]] = sum(nl[w] for w in weeks[i - 3:i + 1]) / 4
    return nl, sm


def regimes(sm):
    w = sorted(sm)
    out = {"chg13": {}, "ma26": {}, "chg26": {}}
    for i, d in enumerate(w):
        if i >= 13:
            out["chg13"][d] = sm[d] > sm[w[i - 13]]
        if i >= 26:
            out["chg26"][d] = sm[d] > sm[w[i - 26]]
            out["ma26"][d] = sm[d] > sum(sm[x] for x in w[i - 25:i + 1]) / 26
    return out


def regime_at(reg, d):
    """Regime known on Friday d: latest Wednesday at least 2 days earlier."""
    keys = [k for k in reg if k <= d - dt.timedelta(2)]
    return reg[max(keys)] if keys else None


def runs(reg, start=dt.date(2020, 1, 1)):
    out, cur, since = [], None, None
    for d in sorted(reg):
        if d < start:
            continue
        if reg[d] != cur:
            if cur is not None:
                out.append((cur, since, d))
            cur, since = reg[d], d
    out.append((cur, since, max(reg)))
    return out


def opt_delta(S, K, T, vol, cp):
    sd = vol * math.sqrt(T)
    d1 = (math.log(S / K) + 0.5 * sd * sd) / sd
    return ncdf(d1) if cp == "C" else ncdf(d1) - 1


def simulate(phase, decide, px, dvol):
    """decide(d0) -> 'P', 'C' or None for each tranche entry."""
    iv = lambda S, K, atm: atm * b.smile_ratio(math.log(K / S))
    days = [START + dt.timedelta(i) for i in range((END - START).days + 1)]
    mtm = {d: 0.0 for d in days}
    realized = {d: 0.0 for d in days}
    trades = []
    for k in range(N):
        d0 = START + dt.timedelta(phase + 7 * k)
        while d0 + dt.timedelta(TENOR) <= END:
            d1 = d0 + dt.timedelta(TENOR)
            cp = decide(d0) if (d0 in px and d1 in px and d0 in dvol) else None
            if cp:
                S0 = px[d0]
                K = S0 * (1 - OTM) if cp == "P" else S0 * (1 + OTM)
                qty = SIZE * BASE / N / S0
                atm = dvol[d0] / 100 * b.ATM_RATIO
                prem = black76(S0, K, TENOR / 365, iv(S0, K, atm), 1, cp)
                cost = qty * (min(0.0003 * S0, 0.125 * prem) + 0.03 * prem) + 0.5
                hp, h_prev, a = 0.0, 0.0, atm
                for i in range(TENOR):
                    t, t1 = d0 + dt.timedelta(i), d0 + dt.timedelta(i + 1)
                    if t not in px or t1 not in px:
                        continue
                    S, T = px[t], (d1 - t).days / 365
                    a = dvol[t] / 100 * b.ATM_RATIO if t in dvol else a
                    vol = iv(S, K, a)
                    if i:
                        mtm[t] += (prem - black76(S, K, T, vol, 1, cp)) * qty - cost + hp
                    h = HEDGE * qty * opt_delta(S, K, T, vol, cp)   # short option -> hedge = +delta x qty in perp
                    hp -= abs(h - h_prev) * S * PERP_COST
                    hp += h * (px[t1] - S) - h * S * FUNDING / 365
                    h_prev = h
                hp -= abs(h_prev) * px[d1] * PERP_COST
                pay = max(K - px[d1], 0) if cp == "P" else max(px[d1] - K, 0)
                pnl = (prem - pay) * qty - cost + hp
                realized[d1] += pnl
                trades.append(pnl)
            d0 = d1
    run, series = 0.0, []
    for d in days:
        run += realized[d]
        series.append((d, run + mtm[d]))
    return series, trades


def summarize(decide, px, dvol):
    rs = []
    for ph in range(7):
        s, tr = simulate(ph, decide, px, dvol)
        r = stats(s)
        me = {}
        for d, v in s:
            me[(d.year, d.month)] = v
        vals = [v for _, v in sorted(me.items())]
        chg = [y - x for x, y in zip([0.0] + vals[:-1], vals)]
        sd = st.pstdev(chg)
        rs.append(dict(pm=r["pm"], mdd=r["mdd"], wm=r["wm"], longest=r["longest"], n=len(tr),
                       win=sum(p > 0 for p in tr) / max(len(tr), 1), wt=min(tr, default=0),
                       sharpe=st.mean(chg) * 12 / (sd * math.sqrt(12)) if sd else 0))
    m = lambda k: st.mean(r[k] for r in rs)
    return dict(pm=m("pm"), mdd=m("mdd"), mddw=min(r["mdd"] for r in rs), wm=min(r["wm"] for r in rs),
                wt=min(r["wt"] for r in rs), sharpe=m("sharpe"), n=m("n"), win=m("win"), longest=max(r["longest"] for r in rs))


def row(name, r):
    print(f"{name:>52s} {r['n']:>6.0f} {r['win']:>5.0%} {r['pm']:>+8,.0f} {r['mdd']:>+9,.0f} {r['mddw']:>+9,.0f}"
          f" {r['wm']:>+8,.0f} {r['wt']:>+8,.0f} {r['sharpe']:>6.2f} {r['longest']:>7d}d")


def main():
    dvol, px, allpx = rf.load_all()
    nl, sm = net_liquidity()
    REG = regimes(sm)
    print("Net liquidity = Fed balance sheet - TGA - reverse repo (US$ bn), 4-week average.")
    last = max(sm)
    print(f"Latest ({last}): {sm[last]:,.0f}bn; 13w ago {sm[sorted(sm)[-14]]:,.0f}bn; 26w ago {sm[sorted(sm)[-27]]:,.0f}bn\n")
    for name in ("chg13", "ma26", "chg26"):
        rr = runs(REG[name])
        lens = [(e - s).days / 7 for _, s, e in rr]
        ups = sum(l for (u, _, _), l in zip(rr, lens) if u)
        print(f"Regime {name}: {len(rr)} runs since 2020, median run {st.median(lens):.0f} weeks, mean {st.mean(lens):.0f} weeks, "
              f"UP {ups / sum(lens):.0%} of the time; now {'UP' if rr[-1][0] else 'DOWN'} since {rr[-1][1]}")
    print("\nchg13 regime runs (2021 onwards):")
    for u, s, e in runs(REG["chg13"], dt.date(2021, 1, 1)):
        print(f"   {'UP  ' if u else 'DOWN'} {s} -> {e}  ({(e - s).days / 7:.0f} weeks)")

    up = lambda d: (d - dt.timedelta(7)) in allpx and allpx[d] > allpx[d - dt.timedelta(7)]
    hdr = (f"{'':>52s} {'trades':>6s} {'win%':>5s} {'avg/mo':>8s} {'max DD':>9s} {'max DD':>9s} {'worst':>8s} {'worst':>8s} {'Sharpe':>6s} {'longest':>8s}\n"
           f"{'':>52s} {'':>6s} {'':>5s} {'':>8s} {'avg':>9s} {'worst st':>9s} {'month':>8s} {'trade':>8s} {'':>6s} {'under':>8s}")
    print("\n4 tranches, 20% OTM 28-day options, $300k per $100k base, half delta hedge, Apr 2021 - Nov 2026.\n")
    print(hdr)
    row("PUTS after up week, all regimes (reference)", summarize(lambda d: "P" if up(d) else None, px, dvol))
    for name in ("chg13", "ma26", "chg26"):
        R = REG[name]
        lu = lambda d, R=R: regime_at(R, d) is True
        ld = lambda d, R=R: regime_at(R, d) is False
        print(f"-- regime {name}")
        row("PUTS after up week, liquidity UP only", summarize(lambda d: "P" if up(d) and lu(d) else None, px, dvol))
        row("PUTS after up week, liquidity DOWN only", summarize(lambda d: "P" if up(d) and ld(d) else None, px, dvol))
        row("CALLS, liquidity DOWN, any week", summarize(lambda d: "C" if ld(d) else None, px, dvol))
        row("CALLS, liquidity DOWN, after down week", summarize(lambda d: "C" if ld(d) and not up(d) else None, px, dvol))
        row("COMBO: puts (UP, up wk) + calls (DOWN, down wk)",
            summarize(lambda d: "P" if lu(d) and up(d) else ("C" if ld(d) and not up(d) else None), px, dvol))
        row("COMBO: puts (UP, up wk) + calls (DOWN, any wk)",
            summarize(lambda d: "P" if lu(d) and up(d) else ("C" if ld(d) else None), px, dvol))
    print("-- calls without any regime filter (reference)")
    row("CALLS every week", summarize(lambda d: "C", px, dvol))
    row("CALLS after down week", summarize(lambda d: "C" if not up(d) else None, px, dvol))
    today = max(allpx)
    print(f"\nToday {today}: " + ", ".join(f"{n} {'UP' if regime_at(REG[n], today) else 'DOWN'}" for n in REG)
          + f"; last week {'up' if up(today) else 'down'}")
    tilt(px, dvol, allpx, REG)


def tilt(px, dvol, allpx, REG):
    """Puts after up weeks sized by regime: UP x wu, DOWN x wd (of the $300k base). P&L is linear in size."""
    up = lambda d: (d - dt.timedelta(7)) in allpx and allpx[d] > allpx[d - dt.timedelta(7)]

    def metr(series):
        r = stats(series)
        me = {}
        for d, v in series:
            me[(d.year, d.month)] = v
        vals = [v for _, v in sorted(me.items())]
        chg = [y - x for x, y in zip([0.0] + vals[:-1], vals)]
        sd = st.pstdev(chg)
        return r["pm"], r["mdd"], r["wm"], st.mean(chg) * 12 / (sd * math.sqrt(12))

    print("\nPUTS after up week, SIZED by regime (UP x / DOWN x of the $300k base). Worst start for DD and worst month.")
    print(f"{'regime':>7s} {'UP x':>5s} {'DOWN x':>6s} {'avg/mo':>8s} {'max DD':>9s} {'worst mo':>9s} {'Sharpe':>6s} {'avg/mo @ base DD':>17s}")
    for name in ("chg26", "ma26", "chg13"):
        R = REG[name]
        s_up = [simulate(ph, lambda d: "P" if up(d) and regime_at(R, d) is True else None, px, dvol)[0] for ph in range(7)]
        s_dn = [simulate(ph, lambda d: "P" if up(d) and regime_at(R, d) is False else None, px, dvol)[0] for ph in range(7)]
        base_dd = None
        for wu, wd in ((1, 1), (1.33, 0.67), (1.5, 0.5), (2, 0.5)):
            res = [metr([(d, wu * a + wd * c) for (d, a), (_, c) in zip(s_up[ph], s_dn[ph])]) for ph in range(7)]
            pm, dd = st.mean(r[0] for r in res), min(r[1] for r in res)
            base_dd = base_dd or dd
            print(f"{name:>7s} {wu:>5.2f} {wd:>6.2f} {pm:>+8,.0f} {dd:>+9,.0f} {min(r[2] for r in res):>+9,.0f}"
                  f" {st.mean(r[3] for r in res):>6.2f} {pm * base_dd / dd:>+17,.0f}")


if __name__ == "__main__":
    main()
