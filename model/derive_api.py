"""Thin client for Derive v3 public JSON-RPC endpoints (no auth needed)."""
import json
import subprocess

API = "https://api.derive.xyz/v3"


def call(method: str, params: dict) -> dict:
    raw = subprocess.run(
        ["curl", "-s", "-m", "30", "-X", "POST", f"{API}/{method}",
         "-H", "Content-Type: application/json", "-d", json.dumps(params)],
        check=True, capture_output=True, text=True,
    ).stdout
    out = json.loads(raw)
    if "error" in out:
        raise RuntimeError(f"{method}: {out['error']}")
    return out["result"]


def get_margin(collaterals: dict, positions: dict, margin_type="PM2", market="ETH") -> dict:
    """Net margin (MtM - requirement, positive = healthy) for a simulated portfolio."""
    return call("public/get_margin", {
        "margin_type": margin_type,
        "market": market if margin_type == "PM2" else None,
        "simulated_collaterals": [{"asset_name": k, "amount": str(v)} for k, v in collaterals.items()],
        "simulated_positions": [{"instrument_name": k, "amount": str(v)} for k, v in positions.items()],
    })


def option_tickers(expiry: str, currency="ETH") -> dict:
    r = call("public/get_tickers", {"instrument_type": "option", "currency": currency, "expiry_date": expiry})
    return r.get("tickers", r)


def spot(currency: str) -> float:
    return float(call("public/get_currency", {"currency": currency})["spot_price"])
