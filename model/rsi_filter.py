"""RSI-oversold vs last-candle-up filters for selling monthly 20% OTM and weekly 10% OTM puts (USD, $100k notional).

Pricing, costs and cycles as put_variants.py. RSI = Wilder RSI(14) on closes sampled at the strategy's own candles
(monthly: last-Friday closes; weekly: Friday closes; daily: daily closes), using only candles completed at entry.
Price history from Mar-2019 (data/eth_px_daily_2019_2020.json) is used to warm up the RSI.
Usage: python3 rsi_filter.py
"""
import datetime as dt
import json
import math
import os

import backtest as b
import put_variants as pv
from pm_margin import black76

HERE = os.path.dirname(os.path.abspath(__file__))


def load_all():
    dvol, px = b.load()
    pre = json.load(open(os.path.join(HERE, "..", "data", "eth_px_daily_2019_2020.json")))
    allpx = {dt.datetime.fromtimestamp(int(k) / 1000, dt.timezone.utc).date(): v for k, v in pre.items()}
    allpx.update(px)
    return dvol, px, allpx


def rsi_series(dates, closes, n=14):
    out, gains, losses = {}, [], []
    ag = al = None
    for i in range(1, len(closes)):
        ch = closes[i] - closes[i - 1]
        g, l = max(ch, 0), max(-ch, 0)
        if ag is None:
            gains.append(g)
            losses.append(l)
            if len(gains) == n:
                ag, al = sum(gains) / n, sum(losses) / n
            else:
                continue
        else:
            ag, al = (ag * (n - 1) + g) / n, (al * (n - 1) + l) / n
        out[dates[i]] = 100.0 if al == 0 else 100 - 100 / (1 + ag / al)
    return out


def rsi_maps(allpx):
    days = sorted(allpx)
    first, last = days[0], days[-1]
    fridays = [d for d in days if d.weekday() == 4]
    lastfri = [d for d in b.last_fridays(first, last) if d in allpx]
    return {
        "daily": rsi_series(days, [allpx[d] for d in days]),
        "weekly": rsi_series(fridays, [allpx[d] for d in fridays]),
        "monthly": rsi_series(lastfri, [allpx[d] for d in lastfri]),
    }


def latest(rmap, d):
    """RSI of the last completed candle at or before d."""
    keys = [k for k in rmap if k <= d]
    return rmap[max(keys)] if keys else None


def run(kind, otm, pred, px, dvol):
    smile, aratio = (pv.MONTHLY_SMILE, b.ATM_RATIO) if kind == "monthly" else (pv.WEEKLY_SMILE, pv.WEEKLY_ATM_RATIO)
    pnl = []
    for d0, d1 in pv.cycles(kind, px, dvol):
        if not pred(d0):
            pnl.append(0.0)
            continue
        S0, T = px[d0], (d1 - d0).days / 365
        K = S0 * (1 - otm)
        prem = black76(S0, K, T, dvol[d0] / 100 * aratio * pv.ratio(smile, math.log(K / S0)), 1, "P")
        cost = min(0.0003 * S0, 0.125 * prem) + 0.03 * prem
        pnl.append(pv.BASE * (prem - cost - max(K - px[d1], 0)) / S0 - 0.5)
    return pnl


def main():
    dvol, px, allpx = load_all()
    R = rsi_maps(allpx)
    months = len(pv.cycles("monthly", px, dvol))
    up = lambda days: (lambda d: (d - dt.timedelta(days)) in allpx and allpx[d] > allpx[d - dt.timedelta(days)])
    rs = lambda tf, f: (lambda d: (latest(R[tf], d) is not None) and f(latest(R[tf], d)))
    filters = [
        ("always", lambda d: True),
        ("last week up", up(7)),
        ("last month up", up(30)),
        ("monthly RSI < 40", rs("monthly", lambda x: x < 40)),
        ("monthly RSI < 50", rs("monthly", lambda x: x < 50)),
        ("monthly RSI >= 50", rs("monthly", lambda x: x >= 50)),
        ("weekly RSI < 30", rs("weekly", lambda x: x < 30)),
        ("weekly RSI < 40", rs("weekly", lambda x: x < 40)),
        ("weekly RSI >= 50", rs("weekly", lambda x: x >= 50)),
        ("daily RSI < 30", rs("daily", lambda x: x < 30)),
        ("weekly RSI < 40 + week up", lambda d: rs("weekly", lambda x: x < 40)(d) and up(7)(d)),
        ("weekly RSI >= 50 + week up", lambda d: rs("weekly", lambda x: x >= 50)(d) and up(7)(d)),
    ]
    for kind, otm in (("monthly", 0.20), ("weekly", 0.10)):
        print(f"\n{kind.upper()} {otm:.0%} OTM put, $100k notional, {months} months. USD; avg/month = total / {months}.")
        print(f"{'filter':>28s} {'trades':>7s} {'win%':>5s} {'avg/month':>10s} {'avg/trade':>10s} {'worst trade':>12s} {'total':>10s} {'max DD':>10s}")
        for name, f in filters:
            pnl = run(kind, otm, f, px, dvol)
            m = pv.metrics(pnl, months)
            per_trade = m["total"] / m["n"] if m["n"] else 0
            print(f"{name:>28s} {m['n']:>7d} {m['win']:>5.0%} {m['per_month']:>+10,.0f} {per_trade:>+10,.0f}"
                  f" {m['worst']:>+12,.0f} {m['total']:>+10,.0f} {m['mdd']:>+10,.0f}")
    today = max(allpx)
    print(f"\nToday ({today}): monthly RSI {latest(R['monthly'], today):.0f}, weekly RSI {latest(R['weekly'], today):.0f}, "
          f"daily RSI {latest(R['daily'], today):.0f}; ETH vs 7d ago {allpx[today]/allpx[today-dt.timedelta(7)]-1:+.1%}, "
          f"vs 30d ago {allpx[today]/allpx[today-dt.timedelta(30)]-1:+.1%}")


if __name__ == "__main__":
    main()
