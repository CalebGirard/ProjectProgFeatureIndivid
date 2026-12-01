import json
import os

CONFIG_LIMITS = {
    "num_stocks": (1, 587),
    "num_users": (0, 5000),
    "chaos": (0.0, 10.0),
    "difficulty": (0.1, 10.0),
    "starting_cash": (1, 1_000_000_000),
}
AUTO_KEYS = ("enabled", "amount", "buy_price", "sell_price")

def get_settings_path():
    base = os.environ.get("APPDATA")
    folder = os.path.join(base, "Pynance") if base else os.path.join(
        os.path.expanduser("~"), ".pynance"
    )
    return os.path.join(folder, "settings.json")

def sanitize_config(raw, fallback):
    raw = raw if isinstance(raw, dict) else {}
    clean = {}
    for key, (low, high) in CONFIG_LIMITS.items():
        try:
            value = raw.get(key, fallback[key])
            if isinstance(value, bool):
                raise ValueError
            value = float(value)
            
            if not low <= value <= high: 
                raise ValueError
        except (TypeError, ValueError):
            value = fallback[key]
        clean[key] = int(value) if key in ("num_stocks", "num_users") else value
    return clean


def sanitize_auto(raw):
    raw = raw if isinstance(raw, dict) else {}
    return {
        "enabled": raw.get("enabled") is True,
        "amount": str(raw.get("amount", "")),
        "buy_price": str(raw.get("buy_price", "")),
        "sell_price": str(raw.get("sell_price", "")),
    }

class SettingsStore:
    def __init__(self, path=None):
        self.path = path or get_settings_path()

    def load(self, fallback_config):
        try:
            with open(self.path, "r", encoding="utf-8") as f:
                data = json.load(f)
        except (OSError, ValueError):
            data = {}
        if not isinstance(data, dict):
            data = {}
        return (
            sanitize_config(data.get("config"), fallback_config),
            sanitize_auto(data.get("autotrade")),
        )

    def save(self, config, auto):
        tmp = self.path + ".tmp"
        try:
            os.makedirs(os.path.dirname(self.path), exist_ok=True)
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump({"config": config, "autotrade": auto}, f, indent=2)
            os.replace(tmp, self.path)
            return True
        except OSError:
            return False
