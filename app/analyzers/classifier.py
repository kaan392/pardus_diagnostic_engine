import json
import re
from functools import lru_cache
from pathlib import Path


KNOWLEDGE_BASE = Path(__file__).parent.parent / "knowledge_base"

# Aynı uzunlukta iki pattern eşleştiğinde hangi kategorinin kazanacağı.
# (glob sırası işletim sistemine bağlı olduğu için sabit bir öncelik gerekir.)
CATEGORY_PRIORITY = [
    "desktop",
    "storage",
    "kernel",
    "graphics",
    "network",
    "packages",
    "permissions",
    "systemd",
]


def _priority(category):
    if category in CATEGORY_PRIORITY:
        return CATEGORY_PRIORITY.index(category)
    return len(CATEGORY_PRIORITY)


@lru_cache(maxsize=1)
def _load_rules_cached():
    rules = []

    files = sorted(
        KNOWLEDGE_BASE.glob("*.json"),
        key=lambda path: (_priority(path.stem), path.stem),
    )

    for file in files:
        try:
            with open(file, "r", encoding="utf-8") as f:
                data = json.load(f)
        except (json.JSONDecodeError, OSError):
            continue

        for rule in data:
            pattern = (rule.get("pattern") or "").lower()
            if not pattern:
                continue

            # Çok kısa tek kelimelik pattern'ler ("oops") kelime sınırı ister;
            # aksi halde başka kelimelerin içinde de eşleşir.
            if pattern.isalnum() and len(pattern) <= 6:
                matcher = re.compile(r"\b" + re.escape(pattern) + r"\b")
            else:
                matcher = None

            rules.append({
                "category": file.stem,
                "pattern": pattern,
                "matcher": matcher,
                "rule": rule,
            })

    return tuple(rules)


def load_rules():
    """Bilgi tabanı kurallarını döndürür (kategori eklenmiş kopyalar)."""
    return [
        {**item["rule"], "category": item["category"]}
        for item in _load_rules_cached()
    ]


def clear_cache():
    """Bilgi tabanı dosyaları değiştiğinde (ör. testlerde) önbelleği temizler."""
    _load_rules_cached.cache_clear()


def classify_log(log):
    message = (log.get("message") or "").lower()

    best_item = None
    best_score = 0

    for item in _load_rules_cached():
        pattern = item["pattern"]

        if item["matcher"] is not None:
            matched = item["matcher"].search(message) is not None
        else:
            matched = pattern in message

        if matched and len(pattern) > best_score:
            best_score = len(pattern)
            best_item = item

    if best_item is None:
        return {
            "category": "unknown",
            "problem": "unknown",
            "severity": "low",
            "solution": "manual_review",
            "confidence": 0.30
        }

    rule = best_item["rule"]

    return {
        "category": best_item["category"],
        "problem": rule["problem"],
        "severity": rule["severity"],
        "solution": rule["solution"],
        "confidence": min(0.95, 0.50 + (best_score / 100))
    }
