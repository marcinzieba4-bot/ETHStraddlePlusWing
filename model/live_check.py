"""Pull the live Derive ETH chain, size the strategy, and validate pm_margin.py against public/get_margin.

Usage: python3 live_check.py [expiry=20261225] [put_wing=1500] [call_wing=1800] [equity=10000]
"""
import sys
import time

from derive_api import get_margin, option_tickers, spot, call
from pm_margin import Expiry, Option, Portfolio

EXP = sys.argv[1] if len(sys.argv) > 1 else "20261225"
KP = float(sys.argv[2]) if len(sys.argv) > 2 else 1500
KC = float(sys.argv[3]) if len(sys.argv) > 3 else 1800
E = float(sys.argv[4]) if len(sys.argv) > 4 else 10_000


def load_chain(exp):
    t = option_tickers(exp)
    chain = {}
    for name, x in t.items():
        _, _, K, cp = name.split("-")
        op = x["option_pricing"]
        chain[(float(K), cp)] = dict(name=name, mark=float(x["M"]), iv=float(op["i"]),
                                     bid=float(x["b"] or 0), ask=float(x["a"] or 0),
                                     F=float(op["f"]), df=float(op["df"]), exp_ts=None)
    return chain


def build(N, chain, s, w, perp_mark, K, kp, kc, T, equity, use_fill=False):
    legs = [(K, "C", -1), (K, "P", -1), (kc, "C", 1), (kp, "P", 1)]
    any_leg = chain[(K, "C")]
    px = lambda k, cp, q: (chain[(k, cp)]["bid"] if q < 0 else chain[(k, cp)]["ask"]) if use_fill else chain[(k, cp)]["mark"]
    credit = -sum(q * px(k, cp, q) for k, cp, q in legs)
    exp = Expiry(T=T, F=any_leg["F"], df=any_leg["df"],
                 options=[Option(k, cp, q * N, chain[(k, cp)]["iv"]) for k, cp, q in legs])
    p = Portfolio(spot=s, cash=equity - N * s + N * credit, rc_amount=N * s / w, rc_price=w,
                  perp=-N, perp_mark=perp_mark, expiries=[exp] if N else [])
    api_pos = {"ETH-PERP": -N, **{chain[(k, cp)]["name"]: q * N for k, cp, q in legs}}
    api_col = {"USDC": round(p.cash, 2), "WSTETH": round(p.rc_amount, 6)}
    return p, api_col, api_pos, credit


def main():
    s, w = spot("ETH"), spot("WSTETH")
    perp = call("public/get_tickers", {"instrument_type": "perp", "currency": "ETH"})
    perp = perp.get("tickers", perp)["ETH-PERP"]
    perp_mark, funding = float(perp["M"]), float(perp["f"])
    chain = load_chain(EXP)
    K = min({k for k, _ in chain}, key=lambda k: abs(k - s))
    inst = call("public/get_instrument", {"instrument_name": chain[(K, "C")]["name"]})
    T = (inst["option_details"]["expiry"] - time.time()) / (365 * 86400)
    print(f"ETH {s:.2f}  wstETH {w:.2f} (x{w/s:.4f})  perp mark {perp_mark:.2f}  funding {funding*100:.5f}%/h "
          f"= {funding*24*365*100:.2f}% APR   expiry {EXP}  T={T*365:.1f}d  ATM {K:.0f}")
    _, _, _, credit_mid = build(1, chain, s, w, perp_mark, K, KP, KC, T, E)
    _, _, _, credit_fill = build(1, chain, s, w, perp_mark, K, KP, KC, T, E, use_fill=True)
    width = max(K - KP, KC - K)
    print(f"Iron fly {KP:.0f}P/{K:.0f}C+P/{KC:.0f}C: credit mid {credit_mid:.2f}, at bid/ask {credit_fill:.2f}; "
          f"max loss at expiry {width - credit_mid:.2f}; breakevens {K - credit_mid:.0f} / {K + credit_mid:.0f}")

    print("\nReplica vs live engine (net margin, USD):")
    print(f"{'N':>4} {'lev':>6} | {'IM api':>9} {'IM model':>9} | {'MM api':>9} {'MM model':>9}")
    rows = []
    for N in (1, 10, 25, 40):
        p, col, pos, _ = build(N, chain, s, w, perp_mark, K, KP, KC, T, E)
        r = get_margin(col, pos)
        m = p.margins()
        rows.append((N, float(r["pre_initial_margin"]), float(r["pre_maintenance_margin"])))
        print(f"{N:>4} {N*s/E:>5.2f}x | {float(r['pre_initial_margin']):>9.1f} {m['im']:>9.1f} | "
              f"{float(r['pre_maintenance_margin']):>9.1f} {m['mm']:>9.1f}")
    (n1, im1, mm1), (n2, im2, mm2) = rows[0], rows[-1]
    im_u, mm_u = (im1 - im2) / (n2 - n1), (mm1 - mm2) / (n2 - n1)
    n_im, n_mm = im1 / im_u + n1, mm1 / mm_u + n1
    print(f"\nPer 1-ETH unit: IM ${im_u:.1f}  MM ${mm_u:.1f}")
    print(f"Max size by IM : {n_im:.1f} units = {n_im*s/E:.2f}x notional / equity")
    print(f"Liquidation at : {n_mm:.1f} units = {n_mm*s/E:.2f}x")


if __name__ == "__main__":
    main()
