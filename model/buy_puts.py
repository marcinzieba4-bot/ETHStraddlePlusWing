"""Buy OTM puts (default 5%, or argv[1]) monthly or weekly after a down candle or in oversold RSI. USD per $100k notional.

Pricing as put_variants.py (monthly: DVOL x 0.955 + monthly smile; weekly: DVOL x 0.98 + weekly smile).
The buyer pays premium + min(0.03% spot, 12.5% premium) fee + 3% of premium half-spread + $0.50 per order.
RSI as rsi_filter.py. Also tests a regime switch: sell the monthly 20% put after an up month, buy the 5% put
after a down month.
Usage: python3 buy_puts.py [otm=0.05]
"""
import datetime as dt
import math
import sys

import backtest as b
import put_variants as pv
import rsi_filter as rf
from pm_margin import black76

OTM = float(sys.argv[1]) if len(sys.argv) > 1 else 0.05


def put_trade(kind, otm, d0, d1, px, dvol, side):
    smile, aratio = (pv.MONTHLY_SMILE, b.ATM_RATIO) if kind == "monthly" else (pv.WEEKLY_SMILE, pv.WEEKLY_ATM_RATIO)
    S0, T = px[d0], (d1 - d0).days / 365
    K = S0 * (1 - otm)
    prem = black76(S0, K, T, dvol[d0] / 100 * aratio * pv.ratio(smile, math.log(K / S0)), 1, "P")
    cost = min(0.0003 * S0, 0.125 * prem) + 0.03 * prem
    pay = max(K - px[d1], 0)
    r = (pay - prem - cost) if side == "buy" else (prem - cost - pay)
    return pv.BASE * r / S0 - 0.5


def run(kind, pred, px, dvol, otm=OTM):
    return [put_trade(kind, otm, d0, d1, px, dvol, "buy") if pred(d0) else 0.0 for d0, d1 in pv.cycles(kind, px, dvol)]


def show(name, pnl, months):
    m = pv.metrics(pnl, months)
    traded = [x for x in pnl if x != 0.0]
    print(f"{name:>30s} {m['n']:>7d} {m['win']:>5.0%} {m['per_month']:>+10,.0f} {(m['total']/m['n'] if m['n'] else 0):>+10,.0f}"
          f" {(max(traded) if traded else 0):>+11,.0f} {m['worst']:>+11,.0f} {m['total']:>+10,.0f} {m['mdd']:>+10,.0f}")


def main():
    dvol, px, allpx = rf.load_all()
    R = rf.rsi_maps(allpx)
    months = len(pv.cycles("monthly", px, dvol))
    down = lambda days: (lambda d: (d - dt.timedelta(days)) in allpx and allpx[d] < allpx[d - dt.timedelta(days)])
    rs = lambda tf, f: (lambda d: (rf.latest(R[tf], d) is not None) and f(rf.latest(R[tf], d)))
    filters = [
        ("always", lambda d: True),
        ("last week down", down(7)),
        ("last month down", down(30)),
        ("weekly RSI < 40", rs("weekly", lambda x: x < 40)),
        ("monthly RSI < 50", rs("monthly", lambda x: x < 50)),
        ("daily RSI < 30", rs("daily", lambda x: x < 30)),
        ("weekly RSI < 40 + week down", lambda d: rs("weekly", lambda x: x < 40)(d) and down(7)(d)),
        ("weekly RSI < 40 + week up", lambda d: rs("weekly", lambda x: x < 40)(d) and not down(7)(d)),
    ]
    hdr = f"{'filter':>30s} {'trades':>7s} {'win%':>5s} {'avg/month':>10s} {'avg/trade':>10s} {'best trade':>11s} {'worst':>11s} {'total':>10s} {'max DD':>10s}"
    for kind in ("monthly", "weekly"):
        print(f"\nBUY {kind.upper()} {OTM:.0%} OTM put, $100k notional, {months} months. USD; avg/month = total / {months}.")
        print(hdr)
        for name, f in filters:
            show(name, run(kind, f, px, dvol), months)

    print(f"\nREGIME SWITCH (monthly): sell 20% OTM put after an up candle, buy {OTM:.0%} OTM put after a down candle")
    print(hdr)
    for lbd in (7, 30):
        legs_sell, legs_buy, combo = [], [], []
        for d0, d1 in pv.cycles("monthly", px, dvol):
            is_up = not down(lbd)(d0)
            s_ = put_trade("monthly", 0.20, d0, d1, px, dvol, "sell") if is_up else 0.0
            b_ = put_trade("monthly", OTM, d0, d1, px, dvol, "buy") if not is_up else 0.0
            legs_sell.append(s_)
            legs_buy.append(b_)
            combo.append(s_ + b_)
        show(f"sell-20% leg only ({lbd}d)", legs_sell, months)
        show(f"buy-{OTM:.0%} leg only ({lbd}d)", legs_buy, months)
        show(f"combined ({lbd}d candle)", combo, months)

    print("\nSensitivity of the buyer to the vol level paid (avg/month, max DD):")
    for kind, ratios in (("monthly", (0.90, 0.955, 1.0, 1.05)), ("weekly", (0.90, 0.98, 1.05))):
        for name, f in (("last month down", down(30)), ("last week down", down(7))):
            line = f"  {kind} {name}:"
            for ratio in ratios:
                if kind == "monthly":
                    b.ATM_RATIO = ratio
                else:
                    pv.WEEKLY_ATM_RATIO = ratio
                m = pv.metrics(run(kind, f, px, dvol), months)
                line += f"  x{ratio:.3f}: {m['per_month']:+,.0f} / {m['mdd']:+,.0f}"
            b.ATM_RATIO, pv.WEEKLY_ATM_RATIO = 0.955, 0.98
            print(line)


if __name__ == "__main__":
    main()
