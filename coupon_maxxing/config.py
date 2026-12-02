"""Paths, secrets (.env) and user settings (data/config.json)."""
import json
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
ENV_FILE = ROOT / ".env"
CONFIG_FILE = DATA / "config.json"
TOKENS_FILE = DATA / "tokens.json"
COUPONS_FILE = DATA / "coupons.json"
MANUAL_FILE = DATA / "manual_deals.json"

DEFAULT_CONFIG = {
    "location_id": None,          # Kroger store locationId (set via `km stores --set`)
    "store_name": None,
    "modality": "PICKUP",         # PICKUP | DELIVERY (cart API modality)
    "fuel": {
        "gallons_per_fill": 15,   # used to value fuel points
        "base_points_per_dollar": 1,
    },
    # Kroger digital coupon terms: digital and paper coupons may not be combined on one item.
    # Paper: at most one store + one manufacturer coupon per item.
    "allow_digital_with_paper": False,
    "has_boost": False,           # Kroger Boost membership (Boost-only coupons usable)
    # Kroger digital coupons are often "use up to 5 times", but the export doesn't say which.
    # Plan totals assume 1 use (safe); stock-up suggestions assume this many.
    "stockup_assumed_coupon_uses": 5,
}


def load_env():
    """Read KEY=VALUE lines from .env into a dict (process env wins)."""
    env = {}
    if ENV_FILE.exists():
        for line in ENV_FILE.read_text().splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            env[k.strip()] = v.strip().strip('"').strip("'")
    for k in ("KROGER_CLIENT_ID", "KROGER_CLIENT_SECRET", "KROGER_REDIRECT_URI"):
        if os.environ.get(k):
            env[k] = os.environ[k]
    env.setdefault("KROGER_REDIRECT_URI", "http://localhost:8000/callback")
    return env


def _deep_merge(base, override):
    out = dict(base)
    for k, v in (override or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _deep_merge(out[k], v)
        else:
            out[k] = v
    return out


def load_config():
    if CONFIG_FILE.exists():
        return _deep_merge(DEFAULT_CONFIG, json.loads(CONFIG_FILE.read_text()))
    return dict(DEFAULT_CONFIG)


def save_config(cfg):
    DATA.mkdir(exist_ok=True)
    CONFIG_FILE.write_text(json.dumps(cfg, indent=2))


def read_json(path, default=None):
    path = Path(path)
    if not path.exists():
        return default
    return json.loads(path.read_text())


def write_private_json(path, obj):
    path = Path(path)
    path.parent.mkdir(exist_ok=True)
    path.write_text(json.dumps(obj, indent=2))
    os.chmod(path, 0o600)


def fuel_point_value(cfg):
    """$ value of one fuel point: 100 pts = $0.10/gal off one fill."""
    gallons = cfg.get("fuel", {}).get("gallons_per_fill", 15)
    return 0.10 * gallons / 100.0
