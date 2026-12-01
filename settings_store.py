import json
import os

# configurations de base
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
            # on s'assure que les valeurs soit du bon type, ainsi que dans le bon range
            value = raw.get(key, fallback[key])

            if isinstance(value, bool):
                # pas le bon type, on emet une erreur
                print(f"ERREUR CONFIGURATION: {key} devrait etre un chiffe")
                raise ValueError

            value = float(value)
            
            if not low <= value <= high: 
                # pas dans le bon range, on emet une erreur
                print(f"ERREUR CONFIGURATION: {key} n'est pas dans le range de [{low},{high}]")
                raise ValueError
        except (TypeError, ValueError):
            # si il y a erreur de type ou de valeur, on remplace par une valeur par default
            value = fallback[key]

        # on update les keys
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
            # on ouvre le fichier et si il y a une erreur durant le loading, on le remplace par {}
            with open(self.path, "r", encoding="utf-8") as f:
                data = json.load(f)
        except (OSError, ValueError):
            data = {}
        if not isinstance(data, dict):
            data = {}
        
        # on s'assure que tout les parametres soit correcte et sinon on remplace par la configuration par defaut
        return (sanitize_config(data.get("config"), fallback_config),sanitize_auto(data.get("autotrade")),)

    def save(self, config, auto):
        # on obtient la path du dosiser temporaire
        tmp = self.path + ".tmp"

        try:
            # on s'assure que le dossier existe
            os.makedirs(os.path.dirname(self.path), exist_ok=True)

            # on ouvre le fichier temporaire 
            with open(tmp, "w", encoding="utf-8") as f:
                # on ecrit la configuration dans le fichier
                json.dump({"config": config, "autotrade": auto}, f, indent=2)

            # on met le fichier dans le dossier
            os.replace(tmp, self.path)

            return True
        except OSError:
            return False
