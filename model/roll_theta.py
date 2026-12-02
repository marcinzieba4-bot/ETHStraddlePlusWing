"""Managing the 20% OTM short put with its decayed time value: rolling rules and theta-funded protection.

Base: the main ladder - 4 tranches on 28-day slots; a tranche sells a 20% OTM put at the slot start if the last week
was up (else skips the slot). Rolls happen within the slot and keep the slot's expiry date.
$300k total notional per $100k base, optional delta hedge (share of the option position's Black-76 delta).
Rules:
  hold      - hold to expiry (reference)
  tp50/tp75 - buy back once 50% / 75% of the premium is earned, then re-sell a fresh 20% put (same expiry, 7+ days
              left) if the last week was up (else re-check weekly)
  rollup    - once ETH is 5%+ above the entry price (and 7+ days in), close and re-sell 20% below the new price
  rolldown  - once ETH is within 10% of the strike, close; re-sell only after an up week
  theta30/theta25 - hold, and every 7 days spend the premium decayed since the last check on long puts at
              70% / 75% of the entry price (same expiry), never more than the short quantity: protection paid by the
              time value already earned
Costs: open/close each option leg at 3% of its value + min(0.03% spot, 12.5% value) + $0.50 per order; expiry
settles free. Perp hedge 0.05% per trade, funding 8.35%/yr. Pricing DVOL x 0.955 + monthly Derive smile.
Usage: python3 roll_theta.py
"""
import datetime as dt
import math
import statistics as st

import backtest as b
import rsi_filter as rf
from combo_ladder import BASE, END, START, TENOR
from ladder_martingale import episodes, stats
from pm_margin import black76, ncdf

N, SIZE, OTM = 4, 3, 0.20
PERP_COST, FUNDING = 0.0005, b.FUNDING
ROLL_THR = 1.10          # roll-down trigger: ETH within 10% of the strike
ENTRY_FILTER = True      # sell at slot start only after an up week
SIZER = None             # optional f(state, premium_rate) -> size multiplier; state = tranche eq/peak/streak
MAX_MULT = [1.0]         # largest size multiplier used (for reporting)
DETAILS = None           # set to a list to record a breakdown of every closed short put
RESELL_FILTER = True     # after a stop / take-profit, re-sell only after an up week
DAY = dt.timedelta(1)


def vol(S, K, atm):
    return atm * b.smile_ratio(math.log(K / S))


def put(S, K, T, atm):
    return black76(S, K, T, vol(S, K, atm), 1, "P") if T > 0 else max(K - S, 0.0)


def pdelta(S, K, T, atm):
    if T <= 0:
        return -1.0 if S < K else 0.0
    sd = vol(S, K, atm) * math.sqrt(T)
    return ncdf((math.log(S / K) + 0.5 * sd * sd) / sd) - 1


def leg_cost(S, value, qty):
    return qty * (0.03 * value + min(0.0003 * S, 0.125 * value)) + 0.5


def run_tranche(start, rule, hr, px, dvol, allpx, mtm, realized, log):
    """Same 28-day slots as the main ladder: the tranche decides at the start of each slot (last week up -> sell).
    Within a slot, rules may close and re-sell a fresh 20% OTM put with the SAME expiry (the slot end)."""
    up = lambda d: (d - 7 * DAY) in allpx and allpx[d] > allpx[d - 7 * DAY]
    atm = None
    tst = dict(eq=0.0, peak=0.0, streak=0)              # this tranche's own P&L, for martingale sizing
    d0 = start
    while d0 + TENOR * DAY <= END:
        d1 = d0 + TENOR * DAY
        pos = None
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
                pnl = (pos["prem"] - v) * pos["qty"] - pos["cost"] - (0 if at_expiry else leg_cost(S, v, pos["qty"]))
                for K2, q2, p2, c2 in pos["longs"]:
                    v2 = put(S, K2, T, atm)
                    pnl += (v2 - p2) * q2 - c2 - (0 if at_expiry else leg_cost(S, v2, q2))
                pnl += pos["hp"] - abs(pos["h"]) * S * PERP_COST
                realized[t] += pnl
                log.append(pnl)
                if DETAILS is not None:
                    exit_c = 0 if at_expiry else leg_cost(S, v, pos["qty"])
                    s_end = px.get(d1)
                    DETAILS.append(dict(
                        open=pos["open"], close=t, stopped=not at_expiry, S0=pos["S0"], S=S, K=pos["K"], qty=pos["qty"],
                        notional=pos["qty"] * pos["S0"], prem=pos["prem"] * pos["qty"], buyback=v * pos["qty"],
                        option=(pos["prem"] - v) * pos["qty"], costs=pos["cost"] + exit_c,
                        hedge_px=pos.get("hpx", 0.0), funding=pos.get("hfund", 0.0),
                        hedge_cost=pos.get("hcost", 0.0) + abs(pos["h"]) * S * PERP_COST, total=pnl,
                        hold_option=((pos["prem"] - max(pos["K"] - s_end, 0)) * pos["qty"] - pos["cost"]) if s_end else None,
                        s_end=s_end))
                tst["eq"] += pnl
                tst["peak"] = max(tst["peak"], tst["eq"])
                tst["streak"] = 0 if pnl > 0 else tst["streak"] + 1

            def open_new(S=S, T=T, t=t):
                K = S * (1 - OTM)
                p = put(S, K, T, atm)
                mult = SIZER(tst, (p - 0.03 * p - min(0.0003 * S, 0.125 * p)) / S) if SIZER else 1.0
                MAX_MULT[0] = max(MAX_MULT[0], mult)
                qty = mult * SIZE * BASE / N / S
                return dict(K=K, S0=S, open=t, qty=qty, prem=p, cost=leg_cost(S, p, qty), longs=[], hp=0.0, h=0.0, v_ck=p, ck=t)

            if i == TENOR:                                   # slot end: settle
                if pos:
                    close(True)
                break
            if i == 0:
                if up(t) or not ENTRY_FILTER:
                    pos = open_new()
                    flat_ck = None
                else:
                    break                                    # skip this slot, as in the main ladder
                continue
            if pos:
                v = put(S, pos["K"], T, atm)
                trig = ((rule == "tp50" and v <= 0.5 * pos["prem"]) or (rule == "tp75" and v <= 0.25 * pos["prem"]) or
                        (rule == "rollup" and S >= 1.05 * pos["S0"] and (t - pos["open"]).days >= 7) or
                        (rule == "rolldown" and S <= ROLL_THR * pos["K"]))
                if trig and T * 365 >= 7:
                    close(False)
                    pos = None
                    flat_ck = t
            if pos is None and flat_ck is not None and (t - flat_ck).days % 7 == 0 and T * 365 >= 7 and (up(t) or not RESELL_FILTER):
                pos = open_new()                             # re-sell a fresh 20% put, same expiry
            if pos:
                v = put(S, pos["K"], T, atm)
                if rule.startswith("theta") and (t - pos["ck"]).days >= 7:
                    decay = (pos["v_ck"] - v) * pos["qty"]
                    room = pos["qty"] - sum(q for _, q, _, _ in pos["longs"])
                    if decay > 0 and room > 0:
                        K2 = pos["S0"] * (0.70 if rule == "theta30" else 0.75)
                        p2 = put(S, K2, T, atm)
                        if p2 > 0.01:
                            q2 = min(decay / (p2 * 1.03 + min(0.0003 * S, 0.125 * p2)), room)   # never more than the short qty
                            pos["longs"].append((K2, q2, p2, leg_cost(S, p2, q2)))
                    pos["v_ck"], pos["ck"] = v, t
                if t > pos["open"]:
                    m = (pos["prem"] - v) * pos["qty"] - pos["cost"] + pos["hp"]
                    for K2, q2, p2, c2 in pos["longs"]:
                        m += (put(S, K2, T, atm) - p2) * q2 - c2
                    mtm[t] += m
                if hr and (t + DAY) in px:
                    delta = pos["qty"] * pdelta(S, pos["K"], T, atm) - sum(q2 * pdelta(S, K2, T, atm) for K2, q2, _, _ in pos["longs"])
                    h = hr * delta
                    pos["hp"] += -abs(h - pos["h"]) * S * PERP_COST + h * (px[t + DAY] - S) - h * S * FUNDING / 365
                    pos["hpx"] = pos.get("hpx", 0.0) + h * (px[t + DAY] - S)
                    pos["hfund"] = pos.get("hfund", 0.0) - h * S * FUNDING / 365
                    pos["hcost"] = pos.get("hcost", 0.0) + abs(h - pos["h"]) * S * PERP_COST
                    pos["h"] = h
        d0 = d1


def simulate(phase, rule, hr, px, dvol, allpx):
    days = [START + i * DAY for i in range((END - START).days + 1)]
    mtm = {d: 0.0 for d in days}
    realized = {d: 0.0 for d in days}
    log = []
    for k in range(N):
        run_tranche(START + (phase + 7 * k) * DAY, rule, hr, px, dvol, allpx, mtm, realized, log)
    run, series = 0.0, []
    for d in days:
        run += realized[d]
        series.append((d, run + mtm[d]))
    return series, log


def main():
    dvol, px, allpx = rf.load_all()
    print("20% OTM 28-day short puts after up weeks, 4 tranches, $300k per $100k base. 7 start days, daily marks.\n")
    print(f"{'rule':>40s} {'trades':>6s} {'win%':>5s} {'avg/mo':>8s} {'max DD':>9s} {'max DD':>9s} {'worst':>8s} {'worst':>8s} {'Sharpe':>6s} {'med':>5s} {'longest':>8s}")
    print(f"{'':>40s} {'':>6s} {'':>5s} {'':>8s} {'avg':>9s} {'worst st':>9s} {'month':>8s} {'trade':>8s} {'':>6s} {'rec.':>5s} {'under':>8s}")
    names = {"hold": "hold to expiry", "tp50": "take profit 50%, re-sell", "tp75": "take profit 75%, re-sell",
             "rollup": "roll up once ETH +5%", "rolldown": "roll down within 10% of strike",
             "theta30": "theta buys 30% OTM puts", "theta25": "theta buys 25% OTM puts"}
    for hr in (0.0, 0.5):
        for rule in ("hold", "tp50", "tp75", "rollup", "rolldown", "theta30", "theta25"):
            rs = []
            for ph in range(7):
                s, log = simulate(ph, rule, hr, px, dvol, allpx)
                r = stats(s)
                me = {}
                for d, v in s:
                    me[(d.year, d.month)] = v
                vals = [v for _, v in sorted(me.items())]
                chg = [y - x for x, y in zip([0.0] + vals[:-1], vals)]
                sd = st.pstdev(chg)
                rec = [((e[2] or END) - e[0]).days for e in episodes(s, 5_000)]
                rs.append(dict(pm=r["pm"], mdd=r["mdd"], wm=r["wm"], longest=r["longest"], n=len(log),
                               win=sum(x > 0 for x in log) / max(len(log), 1), wt=min(log, default=0),
                               sh=st.mean(chg) * 12 / (sd * math.sqrt(12)), rec=st.median(rec) if rec else 0))
            m = lambda k: st.mean(r[k] for r in rs)
            label = f"{names[rule]}, {'half hedge' if hr else 'no hedge'}"
            print(f"{label:>40s} {m('n'):>6.0f} {m('win'):>5.0%} {m('pm'):>+8,.0f} {m('mdd'):>+9,.0f} {min(r['mdd'] for r in rs):>+9,.0f}"
                  f" {min(r['wm'] for r in rs):>+8,.0f} {min(r['wt'] for r in rs):>+8,.0f} {m('sh'):>6.2f} {m('rec'):>4.0f}d {max(r['longest'] for r in rs):>7d}d")
        print()


if __name__ == "__main__":
    main()
