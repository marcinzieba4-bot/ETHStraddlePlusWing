"""Offline replica of Derive v3 Portfolio Margin (PM2) for the ETH bucket of the Prime universe.

Implements the formulas from docs.derive.xyz/portfolio-margin and portfolio-margin-parameters
(ETH column). Used to stress-test portfolios the live `public/get_margin` endpoint cannot shock
(spot gaps, wstETH depeg, time passing). `live_check.py` validates it against the live endpoint.

Sign convention follows Derive: margin values are *net* (MtM minus requirement); >= 0 is healthy.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field, replace

# ---- ETH / Prime parameters ------------------------------------------------------------------
GRID = [(+0.16, "up")] + [(s, v) for s in (+0.12, +0.08, +0.04, 0.0, -0.04, -0.08, -0.12)
                          for v in ("up", "static", "down")] + [(-0.16, "up")]
TAIL = [(-0.66, 0.14), (-0.33, 0.28), (0.50, 0.1848), (1.00, 0.0924),
        (2.00, 0.0231), (3.00, 0.010267), (4.00, 0.005775), (5.00, 0.003696)]
VOL_UP, VOL_DOWN, PWR_SHORT, PWR_LONG, DTE_FLOOR, MIN_VOL = 0.40, 0.25, 0.3, 0.13, 1 / 365, 0.50
STATIC_POS, STATIC_NEG, RATE_ADD = 0.98, 1.02, 0.10
FWD_SHOCK, FWD_ADD, FWD_MULT = 0.04, 0.5, 2.0
SKEW_CAP, SKEW_CBASE, MIN_KSTAR, WIDTH_SCALE, VOL_EST = 0.25, -0.1, 0.01, 4.0, 0.60
PERP_IM, PERP_MM = 0.015, 0.0075
OPT_IM, OPT_MM = 0.0025, 0.0015
IM_FACTOR, MM_FACTOR = 1.0, 0.8
# Risk-cancelling collateral haircuts (IM, MM) in Prime
HAIRCUT = {"WSTETH": (0.10, 0.086), "ETH": (0.07, 0.06), "WEETH": (0.235, 0.156)}


def ncdf(x: float) -> float:
    return 0.5 * (1.0 + math.erf(x / math.sqrt(2.0)))


def black76(F: float, K: float, T: float, sig: float, df: float, cp: str) -> float:
    if T <= 0 or sig <= 0:
        intrinsic = max(F - K, 0.0) if cp == "C" else max(K - F, 0.0)
        return df * intrinsic
    sd = sig * math.sqrt(T)
    d1 = (math.log(F / K) + 0.5 * sd * sd) / sd
    d2 = d1 - sd
    if cp == "C":
        return df * (F * ncdf(d1) - K * ncdf(d2))
    return df * (K * ncdf(-d2) - F * ncdf(-d1))


@dataclass
class Option:
    K: float
    cp: str          # "C" or "P"
    qty: float       # + long, - short
    iv: float        # current implied vol of this strike


@dataclass
class Expiry:
    T: float                       # years to expiry
    F: float                       # forward
    df: float                      # discount factor to expiry
    options: list[Option] = field(default_factory=list)

    @property
    def r(self) -> float:
        return max(0.0, -math.log(self.df) / self.T) if self.T > 0 else 0.0

    def value(self, F=None, vol_mult=1.0, iv_fn=None) -> float:
        F = self.F if F is None else F
        tot = 0.0
        for o in self.options:
            iv = iv_fn(o) if iv_fn else o.iv
            if vol_mult != 1.0:
                iv = max(iv * vol_mult, MIN_VOL)
            tot += o.qty * black76(F, o.K, self.T, iv, self.df, o.cp)
        return tot

    def discount(self, v: float) -> float:
        tau = self.T
        if v > 0:
            return STATIC_POS * math.exp(-RATE_ADD * tau)
        return min(math.exp(self.r * tau), STATIC_NEG * math.exp(RATE_ADD * tau))

    def vol_mult(self, mode: str) -> float:
        if mode == "static":
            return 1.0
        p = PWR_SHORT if self.T <= 30 / 365 else PWR_LONG
        scale = ((30 / 365) / max(DTE_FLOOR, self.T)) ** p
        return 1 + VOL_UP * scale if mode == "up" else 1 - VOL_DOWN * scale


@dataclass
class Portfolio:
    spot: float                    # ETH spot
    cash: float = 0.0              # USDC (negative = borrowed)
    rc_amount: float = 0.0         # risk-cancelling collateral units (e.g. wstETH)
    rc_price: float = 0.0          # its USD price
    rc_name: str = "WSTETH"
    perp: float = 0.0              # perp contracts (negative = short)
    perp_mark: float | None = None
    perp_upnl: float = 0.0         # unrealised perp PnL + accrued funding already earned
    expiries: list[Expiry] = field(default_factory=list)

    # -- valuation --------------------------------------------------------------------------
    def mtm(self) -> float:
        return (self.cash + self.rc_amount * self.rc_price + self.perp_upnl
                + sum(e.value() for e in self.expiries))

    def _pm(self) -> float:
        return self.perp_mark if self.perp_mark is not None else self.spot

    def _shock_pnl(self, s: float, mode: str) -> float:
        pnl = self.rc_amount * self.rc_price * s + self.perp * self._pm() * s
        for e in self.expiries:
            base = e.value()
            shocked = e.value(F=e.F * (1 + s), vol_mult=e.vol_mult(mode))
            pnl += e.discount(shocked) * shocked - base
        return pnl

    def regular_loss(self) -> float:
        return min(self._shock_pnl(s, v) for s, v in GRID)

    def tail_loss(self) -> float:
        return min(d * self._shock_pnl(s, "up") for s, d in TAIL)

    def skew_loss(self) -> float:
        tot = 0.0
        for e in self.expiries:
            cap = SKEW_CAP + SKEW_CBASE * math.sqrt(e.T)
            kstar = max(MIN_KSTAR, WIDTH_SCALE * math.sqrt(e.T) * VOL_EST)
            base = e.value()
            worst = 0.0
            for shape in ("lin", "abs"):
                for direction in (+1, -1):
                    def iv_fn(o, shape=shape, direction=direction):
                        k = math.log(o.K / e.F)
                        if shape == "lin":
                            b = min(cap * k / kstar, cap) if k > 0 else max(cap * k / kstar, -cap)
                        else:
                            b = min(cap * abs(k) / kstar, cap)
                        return o.iv * (1 + direction * b)
                    v = e.value(iv_fn=iv_fn)
                    worst = min(worst, e.discount(v) * v - base)
            tot += min(0.0, worst)
        return tot

    def forward_loss(self) -> float:
        tot = 0.0
        for e in self.expiries:
            base = e.value()
            up, dn = e.value(F=e.F * (1 + FWD_SHOCK)), e.value(F=e.F * (1 - FWD_SHOCK))
            basis = min(min(0.0, up - base), min(0.0, dn - base))
            tot += (FWD_ADD + FWD_MULT * e.T) * basis
        return tot

    def max_loss(self) -> float:
        return min(self.regular_loss(), self.tail_loss(), self.skew_loss(), self.forward_loss())

    def contingencies(self, im: bool) -> float:
        c = -abs(self.perp) * (PERP_IM if im else PERP_MM) * self.spot
        f = OPT_IM if im else OPT_MM
        for e in self.expiries:
            net: dict[float, float] = {}
            for o in e.options:
                net[o.K] = net.get(o.K, 0.0) + o.qty
            c += sum(min(0.0, q) for q in net.values()) * f * self.spot
        h_im, h_mm = HAIRCUT[self.rc_name]
        c -= self.rc_amount * self.rc_price * (h_im if im else h_mm)
        return c

    def margins(self) -> dict:
        ml, mtm = self.max_loss(), self.mtm()
        return {
            "mtm": mtm,
            "max_loss": ml,
            "im": mtm + IM_FACTOR * ml + self.contingencies(True),
            "mm": mtm + MM_FACTOR * ml + self.contingencies(False),
        }


# ---- helpers ---------------------------------------------------------------------------------
def smile_from_chain(strike_iv: dict[float, float], F: float):
    """Sticky-moneyness smile: returns iv(K, F_new) interpolated in log-moneyness."""
    pts = sorted((math.log(K / F), iv) for K, iv in strike_iv.items())

    def iv(K: float, F_new: float, shift: float = 0.0) -> float:
        k = math.log(K / F_new)
        if k <= pts[0][0]:
            v = pts[0][1]
        elif k >= pts[-1][0]:
            v = pts[-1][1]
        else:
            for (k0, v0), (k1, v1) in zip(pts, pts[1:]):
                if k0 <= k <= k1:
                    v = v0 + (v1 - v0) * (k - k0) / (k1 - k0)
                    break
        return v + shift
    return iv


def shocked(p: Portfolio, spot_move: float = 0.0, rc_depeg: float = 0.0, iv_shift: float = 0.0,
            days_passed: float = 0.0, smile=None, perp_funding_paid: float = 0.0) -> Portfolio:
    """Return a copy of `p` after an instantaneous market move.

    spot_move: fractional ETH move; rc_depeg: fractional drop of wstETH vs ETH;
    iv_shift: absolute vol points added (0.10 = +10 vols); days_passed: time decay;
    perp_funding_paid: USD of funding paid by the short (negative = received).
    """
    s1 = p.spot * (1 + spot_move)
    exps = []
    for e in p.expiries:
        T1 = max(e.T - days_passed / 365, 0.0)
        F1 = e.F * (1 + spot_move)
        opts = [replace(o, iv=(smile(o.K, F1, iv_shift) if smile else o.iv + iv_shift)) for o in e.options]
        exps.append(Expiry(T=T1, F=F1, df=e.df if T1 > 0 else 1.0, options=opts))
    pm0 = p._pm()
    return replace(
        p, spot=s1, rc_price=p.rc_price * (1 + spot_move) * (1 - rc_depeg),
        perp_mark=pm0 * (1 + spot_move),
        perp_upnl=p.perp_upnl + p.perp * pm0 * spot_move - perp_funding_paid,
        expiries=exps,
    )
