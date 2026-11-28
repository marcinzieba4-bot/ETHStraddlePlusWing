"""Long +/-10% iron fly with early management: close early, or re-centre, on a trigger.

Same assumptions as backtest.py: ATM IV = DVOL x ATM_RATIO each day, today's Derive smile (sticky moneyness),
monthly last-Friday cycles Mar-2021 -> Nov-2026, triggers checked on daily closes, the fly marked daily with Black-76.
Costs: ENTRY of spot each time a fly is opened, EXIT each time one is closed before expiry (expiry settles free).
Triggers: touchN = spot N% away from the fly's centre; tpN = fly profit >= N% of spot.
Actions: close (flat until next month) or recentre (open a new +/-10% fly at spot, same expiry).
No action in the last MIN_DAYS days (the fly is left to settle).
Usage: python3 fly_management.py
"""
import datetime as dt
import math
import statistics as st

import backtest as b
import strangle_hedge as sh
from pm_margin import black76

WING = 0.10
ENTRY = 0.003
EXIT = 0.003
MIN_DAYS = 5


def fly_value(S, K, T, atm, w=WING):
    Kc, Kp = K * (1 + w), K * (1 - w)
    iv = lambda k: sh.iv_at(atm, k, S)
    return (black76(S, K, T, iv(K), 1, "C") + black76(S, K, T, iv(K), 1, "P")
            - black76(S, Kc, T, iv(Kc), 1, "C") - black76(S, Kp, T, iv(Kp), 1, "P"))


def payoff(S, K, w=WING):
    return min(abs(S - K), w * K)


def run_cycle(d0, d1, px, dvol, trig=None, action=None):
    """Returns (P&L % of initial spot, number of early actions)."""
    S0 = px[d0]
    atm = dvol[d0] / 100 * b.ATM_RATIO
    T = (d1 - d0).days / 365
    K = S0
    paid = fly_value(S0, K, T, atm)
    pnl = -paid - ENTRY * S0
    actions, open_ = 0, True
    days = [d for d in (d0 + dt.timedelta(i) for i in range(1, (d1 - d0).days)) if d in px]
    for t in days:
        if trig is None or not open_:
            break
        S = px[t]
        atm = dvol[t] / 100 * b.ATM_RATIO if t in dvol else atm
        T = (d1 - t).days / 365
        if T * 365 < MIN_DAYS:
            break
        V = fly_value(S, K, T, atm)
        kind, x = trig
        hit = abs(S / K - 1) >= x if kind == "touch" else (V - paid) >= x * K
        if not hit:
            continue
        pnl += V - EXIT * S
        actions += 1
        if action == "close":
            open_ = False
        else:  # recentre
            K = S
            paid = fly_value(S, K, T, atm)
            pnl -= paid + ENTRY * S
    if open_:
        pnl += payoff(px[d1], K)
    return pnl / S0, actions


def stats(p):
    n = len(p)
    cum = peak = mdd = 0.0
    for x in p:
        cum += x
        peak = max(peak, cum)
        mdd = min(mdd, cum - peak)
    se = st.pstdev(p) / math.sqrt(n)
    return dict(avg=st.mean(p), t=st.mean(p) / se if se else 0, win=sum(x > 0 for x in p) / n,
                worst=min(p), best=max(p), total=cum, mdd=mdd)


def main():
    global EXIT
    dvol, px = b.load()
    dates = b.last_fridays(dt.date(2021, 3, 26), dt.date(2026, 11, 27))
    cyc = [(d0, d1) for d0, d1 in zip(dates, dates[1:]) if d0 in dvol and d0 in px and d1 in px]
    rules = [("hold to expiry", None, None)]
    for trig, name in ((("touch", 0.10), "ETH at wing (10%)"), (("touch", 0.075), "ETH at 7.5%"),
                       (("tp", 0.01), "profit +1.0%"), (("tp", 0.015), "profit +1.5%")):
        rules.append((f"close: {name}", trig, "close"))
        rules.append((f"re-centre: {name}", trig, "recentre"))
    for exit_cost in (0.003, 0.0015):
        EXIT = exit_cost
        print(f"\nLong +/-10% fly, {len(cyc)} cycles. Entry cost {ENTRY:.2%}, early-exit cost {EXIT:.2%} of spot. % of spot per month.")
        print(f"{'rule':>34s} {'avg':>7s} {'t':>5s} {'win%':>5s} {'worst':>7s} {'best':>7s} {'total':>7s} {'maxDD':>7s} {'acts/mo':>8s}")
        res = {}
        for name, trig, action in rules:
            out = [run_cycle(d0, d1, px, dvol, trig, action) for d0, d1 in cyc]
            p = [o[0] for o in out]
            res[name] = p
            s = stats(p)
            print(f"{name:>34s} {s['avg']:>+7.2%} {s['t']:>5.2f} {s['win']:>5.0%} {s['worst']:>+7.2%} {s['best']:>+7.2%}"
                  f" {s['total']:>+7.1%} {s['mdd']:>+7.1%} {st.mean(o[1] for o in out):>8.2f}")
        if exit_cost == 0.003:
            keep = res
    EXIT = 0.003
    print("\nBy year (exit cost 0.30%), average per month:")
    print(f"{'':>34s}" + "".join(f"{y:>8d}" for y in range(2021, 2027)))
    for name in ("hold to expiry", "close: ETH at wing (10%)", "re-centre: ETH at wing (10%)", "re-centre: ETH at 7.5%"):
        p = keep[name]
        print(f"{name:>34s}" + "".join(f"{st.mean(x for (d0, _), x in zip(cyc, p) if d0.year == y):>+8.2%}" for y in range(2021, 2027)))

    print("\nSensitivity to vol level paid (exit cost 0.30%):")
    for ratio in (0.90, 0.955, 1.0, 1.05):
        b.ATM_RATIO = ratio
        row = [st.mean(run_cycle(d0, d1, px, dvol, trig, act)[0] for d0, d1 in cyc)
               for trig, act in ((None, None), (("touch", 0.10), "close"), (("touch", 0.10), "recentre"), (("touch", 0.075), "recentre"))]
        print(f"  ATM/DVOL {ratio:.3f}: hold {row[0]:+.2%}  close@wing {row[1]:+.2%}  re-centre@wing {row[2]:+.2%}  re-centre@7.5% {row[3]:+.2%}")
    b.ATM_RATIO = 0.955


if __name__ == "__main__":
    main()
