"""Recovery times and martingale sizing for the laddered put switch (combo_ladder.py rules).

Rules per tranche: every 28 days roll a 28-day put; after an up week sell a 20% OTM put, after a down week buy
an ATM put. N tranches start STEP days apart. Each tranche is its own P&L stream and sizes its SELL leg by:
  fixed       - WS x $100k / N
  double      - fixed x 2^(losing trades in a row in this tranche)
  recover R   - fixed + (this tranche's loss since its own high) / R / premium rate of this put,
                i.e. if the put expires worthless it repays 1/R of the deficit (R=1: all at once, R=3: over 3 wins)
The buy leg is always WB x $100k / N. Pricing/costs as combo_ladder.py; daily mark-to-market.
Usage: python3 ladder_martingale.py
"""
import datetime as dt
import statistics as st

import backtest as b
import rsi_filter as rf
from combo_ladder import BASE, END, START, TENOR, put_px

WS, WB, N = 3, 1, 4


def simulate(phase, scheme, R, px, dvol, allpx, n=N, ws=WS, wb=WB, count="all"):
    step = round(TENOR / n)
    days = [START + dt.timedelta(i) for i in range((END - START).days + 1)]
    mtm = {d: 0.0 for d in days}
    realized = {d: 0.0 for d in days}
    short_n = {d: 0.0 for d in days}
    for k in range(n):
        eq = peak = 0.0
        streak = 0
        d0 = START + dt.timedelta(phase + k * step)
        while d0 + dt.timedelta(TENOR) <= END:
            d1 = d0 + dt.timedelta(TENOR)
            if d0 in px and d1 in px and d0 in dvol and (d0 - dt.timedelta(7)) in allpx:
                S0 = px[d0]
                atm = dvol[d0] / 100 * b.ATM_RATIO
                up = S0 > allpx[d0 - dt.timedelta(7)]
                if up:
                    side, K = -1, S0 * 0.80
                    prem = put_px(S0, K, TENOR / 365, atm)
                    rate = (prem - min(0.0003 * S0, 0.125 * prem) - 0.03 * prem) / S0
                    notional = ws * BASE / n
                    if scheme == "double":
                        notional *= 2 ** streak
                    elif scheme == "recover":
                        notional += max(peak - eq, 0.0) / R / max(rate, 1e-6)
                else:
                    side, K, notional = +1, S0, wb * BASE / n
                    prem = put_px(S0, K, TENOR / 365, atm)
                if notional > 0:
                    qty = notional / S0
                    cost = qty * (min(0.0003 * S0, 0.125 * prem) + 0.03 * prem) + 0.5
                    a = atm
                    for i in range(0, TENOR):
                        t = d0 + dt.timedelta(i)
                        if side < 0:
                            short_n[t] += notional
                        if i and t in px:
                            a = dvol[t] / 100 * b.ATM_RATIO if t in dvol else a
                            mtm[t] += side * (put_px(px[t], K, (d1 - t).days / 365, a) - prem) * qty - cost
                    pnl = side * (max(K - px[d1], 0) - prem) * qty - cost
                    realized[d1] += pnl
                    if count == "all" or side < 0:      # count="sell": only the sell leg's own losses are "to recover"
                        eq += pnl
                        peak = max(peak, eq)
                        streak = 0 if pnl > 0 else streak + 1
            d0 = d1
    run, series = 0.0, []
    for d in days:
        run += realized[d]
        series.append((d, run + mtm[d]))
    return series, max(short_n.values())


def episodes(series, min_depth=10_000):
    """Underwater episodes: (peak date, trough date, recovery date or None, depth)."""
    out, peak_v, peak_d, trough_v, trough_d, under = [], 0.0, series[0][0], 0.0, None, False
    for d, v in series:
        if v >= peak_v:
            if under and peak_v - trough_v >= min_depth:
                out.append((peak_d, trough_d, d, trough_v - peak_v))
            peak_v, peak_d, under = v, d, False
        elif not under:
            under, trough_v, trough_d = True, v, d
        elif v < trough_v:
            trough_v, trough_d = v, d
    if under and peak_v - trough_v >= min_depth:
        out.append((peak_d, trough_d, None, trough_v - peak_v))
    return out


def stats(series):
    peak, mdd, longest, cur, under_days = 0.0, 0.0, 0, 0, 0
    for _, v in series:
        if v >= peak:
            peak, cur = v, 0
        else:
            cur += 1
            under_days += 1
            longest = max(longest, cur)
        mdd = min(mdd, v - peak)
    me = {}
    for d, v in series:
        me[(d.year, d.month)] = v
    vals = [v for _, v in sorted(me.items())]
    chg = [y - x for x, y in zip([0.0] + vals[:-1], vals)]
    return dict(pm=series[-1][1] / len(chg), mdd=mdd, wm=min(chg), longest=longest, under=under_days / len(series))


def main():
    dvol, px, allpx = rf.load_all()
    print(f"Laddered put switch, sell {WS} : buy {WB} per $100k base, daily mark-to-market, Apr 2021 - Nov 2026.\n")

    print("1) RECOVERY TIMES, fixed size, 4 tranches (start 26-Mar-2021). Drawdowns deeper than $10k:")
    s, _ = simulate(0, "fixed", 1, px, dvol, allpx)
    print(f"   {'high on':>11s} {'bottom on':>11s} {'back to high':>13s} {'depth':>9s} {'days down':>10s} {'days back up':>13s} {'total':>7s}")
    for pk, tr, rec, depth in episodes(s):
        down = (tr - pk).days
        up_ = (rec - tr).days if rec else None
        tot = (rec - pk).days if rec else (END - pk).days
        print(f"   {pk:%d %b %Y} {tr:%d %b %Y} {(f'{rec:%d %b %Y}' if rec else 'not yet'):>13s} {depth:>+9,.0f} {down:>10d}"
              f" {(str(up_) if up_ is not None else '-'):>13s} {tot:>6d}d")

    print("\n   Longest time below a previous high, across start days (days):")
    for n in (1, 4):
        step = round(TENOR / n)
        lg = sorted(stats(simulate(ph, "fixed", 1, px, dvol, allpx, n=n)[0])["longest"] for ph in range(step))
        print(f"   {n} tranche{'s' if n > 1 else ' '}: shortest {lg[0]}d, median {lg[len(lg)//2]}d, longest {lg[-1]}d  ({step} start days)")

    print("\n2) MARTINGALE on the sell leg, 4 tranches (each tranche recovers its own losses). Avg over 7 start days / worst start.")
    print(f"   {'sizing':>22s} {'avg/mo':>8s} {'max DD avg':>11s} {'max DD worst':>13s} {'worst month':>12s} {'longest under':>14s} {'peak short notional':>20s}")
    for name, scheme, R, cnt in (("fixed", "fixed", 1, "all"), ("double after loss", "double", 1, "all"),
                                 ("recover in 1 win", "recover", 1, "all"), ("recover over 3 wins", "recover", 3, "all"),
                                 ("recover over 5 wins", "recover", 5, "all"),
                                 ("double, sell losses only", "double", 1, "sell"), ("recover/3, sell losses", "recover", 3, "sell"),
                                 ("recover/5, sell losses", "recover", 5, "sell")):
        rs, pks = [], []
        for ph in range(round(TENOR / N)):
            ser, pk = simulate(ph, scheme, R, px, dvol, allpx, count=cnt)
            rs.append(stats(ser))
            pks.append(pk)
        print(f"   {name:>22s} {st.mean(r['pm'] for r in rs):>+8,.0f} {st.mean(r['mdd'] for r in rs):>+11,.0f} {min(r['mdd'] for r in rs):>+13,.0f}"
              f" {min(r['wm'] for r in rs):>+12,.0f} {max(r['longest'] for r in rs):>12d}d {max(pks):>20,.0f}")


if __name__ == "__main__":
    main()
