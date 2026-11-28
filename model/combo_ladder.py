"""Put regime switch, laddered: after an up week SELL a 20% OTM put, after a down week BUY an ATM put.

Each tranche holds a ~28-day put and re-decides at its own entry. N tranches start STEP = 28/N days apart, each
sized 1/N, so the book is always N overlapping options (smoother path, less dependence on the start day).
Leg weights: sell notional = WS x $100k, buy notional = WB x $100k (split across tranches).
Pricing: Black-76 at DVOL x 0.955 with today's monthly Derive smile; costs as put_variants.py
(fee min(0.03% spot, 12.5% premium) + 3% of premium spread + $0.50 per order). Every open put is marked daily.
Every start day (phase) is simulated; results are reported as the average and the worst phase.
On Derive a 28-day option started on any Friday exists (weekly expiries run 4 weeks out); 3 tranches (9-10 day
steps) would use the nearest Friday expiry in practice.
Usage: python3 combo_ladder.py
"""
import datetime as dt
import math
import statistics as st

import backtest as b
import rsi_filter as rf
from pm_margin import black76

BASE = 100_000
TENOR = 28
START = dt.date(2021, 3, 26)
END = dt.date(2026, 11, 27)


def put_px(S, K, T, atm):
    return black76(S, K, T, atm * b.smile_ratio(math.log(K / S)), 1, "P")


def simulate(N, ws, wb, phase, px, dvol, allpx, down_mode="buy"):
    step = round(TENOR / N)
    days = [START + dt.timedelta(i) for i in range((END - START).days + 1)]
    mtm = {d: 0.0 for d in days}      # open-position mark-to-market per day
    realized = {d: 0.0 for d in days}  # P&L realized on that day
    for k in range(N):
        d0 = START + dt.timedelta(phase + k * step)
        while d0 + dt.timedelta(TENOR) <= END:
            d1 = d0 + dt.timedelta(TENOR)
            if d0 in px and d1 in px and d0 in dvol and (d0 - dt.timedelta(7)) in allpx:
                S0 = px[d0]
                up = S0 > allpx[d0 - dt.timedelta(7)]
                if up:
                    side, K, w = -1, S0 * 0.80, ws
                elif down_mode == "sell":          # baseline: sell the 20% put regardless of the candle
                    side, K, w = -1, S0 * 0.80, ws
                else:
                    side, K, w = +1, S0, wb
                if w > 0:
                    qty = w * BASE / N / S0
                    atm = dvol[d0] / 100 * b.ATM_RATIO
                    prem = put_px(S0, K, TENOR / 365, atm)
                    cost = qty * (min(0.0003 * S0, 0.125 * prem) + 0.03 * prem) + 0.5
                    for i in range(1, TENOR):
                        t = d0 + dt.timedelta(i)
                        if t in px:
                            atm = dvol[t] / 100 * b.ATM_RATIO if t in dvol else atm
                            v = put_px(px[t], K, (d1 - t).days / 365, atm)
                            mtm[t] += side * (v - prem) * qty - cost
                    realized[d1] += side * (max(K - px[d1], 0) - prem) * qty - cost
            d0 = d1
    eq, run, series = 0.0, 0.0, []
    for d in days:
        run += realized[d]
        series.append((d, run + mtm[d]))
    return series


def metrics(series):
    peak, mdd = 0.0, 0.0
    for _, v in series:
        peak = max(peak, v)
        mdd = min(mdd, v - peak)
    month_end = {}
    for d, v in series:
        month_end[(d.year, d.month)] = v
    vals = [v for _, v in sorted(month_end.items())]
    chg = [b_ - a for a, b_ in zip([0.0] + vals[:-1], vals)]
    months = len(chg)
    return dict(total=series[-1][1], per_month=series[-1][1] / months, mdd=mdd, worst_m=min(chg),
                sd_m=st.pstdev(chg), pos=sum(c > 0 for c in chg) / months)


def run_all(N, ws, wb, px, dvol, allpx, down_mode="buy"):
    step = round(TENOR / N)
    res = [metrics(simulate(N, ws, wb, ph, px, dvol, allpx, down_mode)) for ph in range(step)]
    return dict(
        per_month=st.mean(r["per_month"] for r in res), per_month_min=min(r["per_month"] for r in res),
        mdd=st.mean(r["mdd"] for r in res), mdd_worst=min(r["mdd"] for r in res),
        worst_m=min(r["worst_m"] for r in res), sd_m=st.mean(r["sd_m"] for r in res),
        pos=st.mean(r["pos"] for r in res), phases=len(res))


def row(label, r):
    print(f"{label:>22s} {r['per_month']:>+9,.0f} {r['per_month_min']:>+9,.0f} {r['mdd']:>+10,.0f} {r['mdd_worst']:>+11,.0f}"
          f" {r['worst_m']:>+10,.0f} {r['sd_m']:>9,.0f} {r['pos']:>6.0%} {r['per_month']*12/abs(r['mdd_worst']) if r['mdd_worst'] else 0:>8.2f}")


def main():
    dvol, px, allpx = rf.load_all()
    hdr = (f"{'':>22s} {'avg/mo':>9s} {'worst':>9s} {'max DD':>10s} {'max DD':>11s} {'worst':>10s} {'monthly':>9s} {'months':>6s} {'yearly /':>8s}\n"
           f"{'':>22s} {'(avg)':>9s} {'start':>9s} {'(avg)':>10s} {'worst start':>11s} {'month':>10s} {'stdev':>9s} {'up':>6s} {'worst DD':>8s}")
    print("USD, base $100k. Daily mark-to-market. Averages over every possible start day; 'worst start' = unluckiest.\n")
    print("1) WEIGHTINGS (sell 20% put : buy ATM put), single tranche")
    print(hdr)
    for ws, wb in ((1, 0), (0, 1), (1, 0.5), (1, 1), (2, 1), (3, 1), (2, 0.5), (4, 1)):
        row(f"sell {ws} : buy {wb}", run_all(1, ws, wb, px, dvol, allpx))
    for ws, wb in ((1, 1), (2, 1), (3, 1)):
        print(f"\n2) TRANCHES for sell {ws} : buy {wb} (total size unchanged, split into N parts)")
        print(hdr)
        for N in (1, 2, 3, 4):
            row(f"{N} tranche{'s' if N > 1 else ''} (every {round(TENOR / N)}d)", run_all(N, ws, wb, px, dvol, allpx))
    print("\n3) 4 TRANCHES: does the buy leg earn its place? (sell-only and unfiltered baselines)")
    print(hdr)
    row("always sell 20%, 1x", run_all(4, 1, 0, px, dvol, allpx, "sell"))
    for ws, wb in ((1, 0), (2, 0), (3, 0), (4, 0), (2, 0.5), (3, 0.5), (4, 0.5), (2, 1), (3, 1), (4, 1)):
        row(f"sell {ws} : buy {wb}", run_all(4, ws, wb, px, dvol, allpx))


if __name__ == "__main__":
    main()
