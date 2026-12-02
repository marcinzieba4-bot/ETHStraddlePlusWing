"""What a stop-out costs in the best setup's sell leg, and what the delta hedge contributes.
Sell leg: every week, 20% OTM 28-day put, stop when ETH is within 15% of the strike (about -8% from entry),
re-sell after an up week, hedge 0.75 of delta. One tranche = $75k notional (1/4 of $300k per $100k base).
Usage: python3 stop_breakdown.py
"""
import statistics as st

import roll_theta as rt
import rsi_filter as rf


def main():
    dvol, px, allpx = rf.load_all()
    rt.ENTRY_FILTER, rt.RESELL_FILTER, rt.ROLL_THR = False, True, 1.15
    rows = []
    for hr in (0.75, 0.0):
        rt.DETAILS = []
        for ph in range(7):
            rt.simulate(ph, "rolldown", hr, px, dvol, allpx)
        rows.append((hr, rt.DETAILS))
    rt.DETAILS = None
    rt.ENTRY_FILTER, rt.RESELL_FILTER, rt.ROLL_THR = True, True, 1.10

    for hr, det in rows:
        stp = [d for d in det if d["stopped"]]
        exp = [d for d in det if not d["stopped"]]
        per = lambda xs, k: st.mean(x[k] for x in xs) * 75_000 / st.mean(x["notional"] for x in xs)
        print(f"\n=== hedge {hr:g}: {len(det)/7:.0f} trades per start day, {len(stp)/len(det):.0%} stopped out ===")
        print("Average per trade, scaled to one $75k tranche (US$):")
        print(f"{'':>28s} {'premium':>8s} {'buyback':>8s} {'option':>8s} {'costs':>7s} {'hedge px':>9s} {'funding':>8s} {'hedge fee':>9s} {'TOTAL':>8s} {'days':>5s} {'ETH move':>9s}")
        for name, xs in (("stopped out", stp), ("held to expiry", exp)):
            days = st.mean((x["close"] - x["open"]).days for x in xs)
            mv = st.mean(x["S"] / x["S0"] - 1 for x in xs)
            print(f"{name:>28s} {per(xs,'prem'):>+8,.0f} {-per(xs,'buyback'):>+8,.0f} {per(xs,'option'):>+8,.0f} {-per(xs,'costs'):>+7,.0f}"
                  f" {per(xs,'hedge_px'):>+9,.0f} {per(xs,'funding'):>+8,.0f} {-per(xs,'hedge_cost'):>+9,.0f} {per(xs,'total'):>+8,.0f} {days:>5.0f} {mv:>+9.1%}")
        if stp:
            tot = sorted(x["total"] * 75_000 / x["notional"] for x in stp)
            opt = sorted((x["option"] - x["costs"]) * 75_000 / x["notional"] for x in stp)
            print(f"Stopped trades, per $75k tranche: option+costs median {st.median(opt):+,.0f}, worst {opt[0]:+,.0f};"
                  f" net incl. hedge median {st.median(tot):+,.0f}, worst {tot[0]:+,.0f}")
            hold = [x for x in stp if x["hold_option"] is not None]
            h = sorted(x["hold_option"] * 75_000 / x["notional"] for x in hold)
            itm = sum(1 for x in hold if x["s_end"] < x["K"])
            print(f"If the stopped puts had been held to expiry (option only, no hedge): avg {st.mean(h):+,.0f}, median {st.median(h):+,.0f},"
                  f" worst {h[0]:+,.0f}; {itm/len(hold):.0%} would have expired in the money, {sum(1 for v in h if v > 0)/len(hold):.0%} would have ended profitable")
        allt = lambda k: sum(x[k] for x in det) / 7
        months = 68
        print(f"Whole history per $100k base (avg over start days), per month: option {allt('option')/months:+,.0f}, costs {-allt('costs')/months:+,.0f},"
              f" hedge price {allt('hedge_px')/months:+,.0f}, funding {allt('funding')/months:+,.0f}, hedge fees {-allt('hedge_cost')/months:+,.0f}"
              f"  = {allt('total')/months:+,.0f}")


if __name__ == "__main__":
    main()
