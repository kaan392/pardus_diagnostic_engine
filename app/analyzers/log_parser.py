import re

from .classifier import classify_log

# Sadece gerçek unit adları kabul edilir. Eski systemd biçimindeki
# "Failed to start GNOME Display Manager." gibi açıklama metinleri
# yanlışlıkla unit sanılmasın diye (unit="GNOME" hatası).
_UNIT_RE = re.compile(
    r"Failed to start\s+"
    r"([A-Za-z0-9@:._\\-]+\."
    r"(?:service|socket|target|mount|automount|timer|path|slice|scope|swap|device))\b",
    re.IGNORECASE,
)

_NOISE_PREFIXES = ("-- ", "Hint:")


def _classified(parsed):
    parsed.update(classify_log(parsed))
    return parsed


def parse_log_line(line):
    line = (line or "").strip()

    if not line or line.startswith(_NOISE_PREFIXES):
        return None

    parts = line.split(None, 4)

    if len(parts) < 5:
        return _classified({
            "timestamp": None,
            "hostname": None,
            "service": None,
            "unit": None,
            "severity": "error",
            "message": line,
        })

    timestamp = " ".join(parts[:3])
    hostname = parts[3]
    source = parts[4]

    if ":" in source:
        source_name, message = source.split(":", 1)
    else:
        source_name = source
        message = ""

    source_name = source_name.strip()
    message = message.strip()

    # PID bilgisini temizle
    service = re.sub(r"\[\d+\]$", "", source_name)

    # GDM gibi [ ] hatalı ayrılmış durumları düzelt
    service = service.rstrip("]").strip()

    unit = None

    # Sadece systemd servis hatalarında unit kabul et
    if service == "systemd":
        match = _UNIT_RE.search(message)
        if match:
            unit = match.group(1).rstrip(".,:")

    return _classified({
        "timestamp": timestamp,
        "hostname": hostname,
        "service": service,
        "unit": unit,
        "severity": "error",
        "message": message,
    })
