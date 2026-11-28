"""Stress-test the strategy at several leverage levels with the PM replica (live chain as the base).

For each stress, prints the maintenance-margin surplus as % of starting equity (< 0 = liquidated)
and the leverage at which that stress would exactly trigger liquidation.
Usage: python3 stress.py [expiry] [put_wing] [call_wing]
"""
import sys
import time

from derive_api import call, spot
from live_check import build, load_chain
from pm_margin import shocked, smile_from_chain

EXP = sys.argv[1] if len(sys.argv) > 1 else "20261225"
KP = float(sys.argv[2]) if len(sys.argv) > 2 else 1500
KC = float(sys.argv[3]) if len(sys.argv) > 3 else 1800
E = 10_000.0


def main():
    s, w = spot("ETH"), spot("WSTETH")
    perp = call("public/get_tickers", {"instrument_type": "perp", "currency": "ETH"})
    perp_mark = float(perp.get("tickers", perp)["ETH-PERP"]["M"])
    chain = load_chain(EXP)
    K = min({k for k, _ in chain}, key=lambda k: abs(k - s))
    inst = call("public/get_instrument", {"instrument_name": chain[(K, "C")]["name"]})
    T = (inst["option_details"]["expiry"] - time.time()) / (365 * 86400)
    F = chain[(K, "C")]["F"]
    smile = smile_from_chain({k: v["iv"] for (k, cp), v in chain.items() if cp == "C"}, F)
    days = T * 365

    fund7 = lambda p: abs(p.perp) * s * 0.00017123 * 24 * 7          # shorts pay the funding cap for 7 days
    borrow = lambda p, apr, d: max(0.0, -p.cash) * apr * d / 365      # USDC interest on the borrowed leg
    stresses = [
        ("Base (no move)", lambda p: shocked(p, smile=smile)),
        ("ETH -30% gap, IV +20", lambda p: shocked(p, spot_move=-0.30, iv_shift=0.20, smile=smile)),
        ("ETH +30% gap, IV +10", lambda p: shocked(p, spot_move=0.30, iv_shift=0.10, smile=smile)),
        ("ETH +50% gap, IV +20", lambda p: shocked(p, spot_move=0.50, iv_shift=0.20, smile=smile)),
        ("Fly max loss at expiry, ETH -15%", lambda p: shocked(p, spot_move=-0.15, days_passed=days, smile=smile)),
        ("Fly max loss at expiry, ETH +15%", lambda p: shocked(p, spot_move=0.15, days_passed=days, smile=smile)),
        ("wstETH depeg -3%", lambda p: shocked(p, rc_depeg=0.03, smile=smile)),
        ("wstETH depeg -6.5% (Jun-2022 low)", lambda p: shocked(p, rc_depeg=0.065, smile=smile)),
        ("wstETH depeg -10%", lambda p: shocked(p, rc_depeg=0.10, smile=smile)),
        ("Funding at -150% APR cap for 7d", lambda p: shocked(p, perp_funding_paid=fund7(p), smile=smile)),
        ("USDC borrow 50% APR for 30d", lambda p: shocked(p, perp_funding_paid=borrow(p, 0.5, 30), smile=smile)),
        ("CRASH: -40%, IV+30, depeg -6.5%, fund cap 7d, borrow 30%",
         lambda p: shocked(p, spot_move=-0.40, iv_shift=0.30, rc_depeg=0.065, days_passed=7, smile=smile,
                           perp_funding_paid=fund7(p) + borrow(p, 0.30, 30))),
        ("RALLY: +40% into expiry (fly max loss), IV+15, borrow 30%",
         lambda p: shocked(p, spot_move=0.40, iv_shift=0.15, days_passed=days, smile=smile,
                           perp_funding_paid=borrow(p, 0.30, 30))),
    ]
    apply = lambda p, st: st(p)

    levs = [2, 3, 4, 5, 6, 7.8]
    print(f"Base: ETH {s:.0f}, {EXP} {KP:.0f}/{K:.0f}/{KC:.0f} iron fly + wstETH/short-perp carry, equity ${E:,.0f}")
    print("Cells = maintenance-margin surplus after stress, % of starting equity (negative = LIQUIDATED);")
    print("'liq at' = leverage at which the stress exactly liquidates; PnL = equity change.\n")
    hdr = (f"{'stress':58s}" + "".join(f"{str(l)+'x':>8s}" for l in levs) + f"{'liq at':>9s}"
           + f"{'PnL@4x':>9s}{'PnL@6x':>9s}")
    print(hdr)
    print("-" * len(hdr))
    for label, st in stresses:
        cells = []
        for L in levs:
            N = L * E / s
            p, *_ = build(N, chain, s, w, perp_mark, K, KP, KC, T, E)
            cells.append(apply(p, st).margins()["mm"] / E * 100)
        # leverage at which this stress liquidates (binary search)
        lo, hi = 0.01, 15.0
        for _ in range(40):
            mid = (lo + hi) / 2
            p, *_ = build(mid * E / s, chain, s, w, perp_mark, K, KP, KC, T, E)
            if apply(p, st).margins()["mm"] > 0:
                lo = mid
            else:
                hi = mid
        pnl = []
        for L in (4, 6):
            p, *_ = build(L * E / s, chain, s, w, perp_mark, K, KP, KC, T, E)
            pnl.append((apply(p, st).mtm() - p.mtm()) / E * 100)
        print(f"{label[:58]:58s}" + "".join(f"{c:>7.0f}%" for c in cells) + f"{lo:>8.2f}x"
              + "".join(f"{x:>+8.1f}%" for x in pnl))


if __name__ == "__main__":
    main()
