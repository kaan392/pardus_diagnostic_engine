import re

from . import kernel_repairs
from . import graphics_repairs
from . import storage_repairs
from . import network_repairs
from . import packages_repairs
from . import permissions_repairs
from . import desktop_repairs
from . import systemd_repairs


REPAIR_MODULES = {
    "kernel": kernel_repairs,
    "graphics": graphics_repairs,
    "storage": storage_repairs,
    "network": network_repairs,
    "packages": packages_repairs,
    "permissions": permissions_repairs,
    "desktop": desktop_repairs,
    "systemd": systemd_repairs,
}


# ------------------------------------------------------------------
# Placeholder (${SERVICE} vb.) doldurma
# ------------------------------------------------------------------
# Değerler log metninden geldiği için komuta girmeden önce katı bir
# beyaz liste ile doğrulanır. Doğrulamayı geçemeyen değer ASLA komuta
# yazılmaz (komut enjeksiyonu önlemi).

_PLACEHOLDER = re.compile(
    r"\$\{(SERVICE|SERVICE_PATH|PACKAGE|MODULE|PATH|DEVICE|MOUNT_POINT)\}"
)

_PATH_VALUE = r"/[A-Za-z0-9_@%+=:,./-]{0,255}"

_VALIDATORS = {
    "SERVICE": r"[A-Za-z0-9@:._-]{1,128}",
    "PACKAGE": r"[a-z0-9][a-z0-9+.-]{0,100}",
    "MODULE": r"[A-Za-z0-9_-]{1,64}",
    "DEVICE": r"/dev/[A-Za-z0-9_/-]{1,60}",
    "PATH": _PATH_VALUE,
    "SERVICE_PATH": _PATH_VALUE,
    "MOUNT_POINT": _PATH_VALUE,
}


def _is_valid(name, value):
    if not isinstance(value, str):
        return False
    if not re.fullmatch(_VALIDATORS[name], value):
        return False
    if value.startswith("-") or ".." in value:
        return False
    return True


def _fill(text, context):
    """(doldurulmuş_metin, eksik_parametreler)"""
    missing = []

    def replace(match):
        name = match.group(1)
        value = context.get(name)

        if value is None or not _is_valid(name, value):
            missing.append(name)
            return match.group(0)

        return value

    return _PLACEHOLDER.sub(replace, text), missing


def build_context(analysis):
    """Analiz sonucundan (unit, mesaj) güvenli bağlam değerleri çıkarır."""
    context = {}

    unit = analysis.get("unit")
    if unit and _is_valid("SERVICE", unit):
        context["SERVICE"] = unit

    message = analysis.get("message") or ""

    patterns = {
        "PACKAGE": [
            r"Unable to locate package\s+([A-Za-z0-9+.\-]+)",
            r"[Pp]ackage '?([a-z0-9][a-z0-9+.\-]+)'? has no installation candidate",
        ],
        "MODULE": [
            r"^([A-Za-z0-9_\-]+): module (?:verification|signature)",
            r"[Mm]odule ([A-Za-z0-9_\-]+) not found",
            r"could not insert '([A-Za-z0-9_\-]+)'",
        ],
        "PATH": [
            r"'(/[^'\s]+)'",
            r"\"(/[^\"\s]+)\"",
        ],
    }

    for name, regexes in patterns.items():
        for regex in regexes:
            match = re.search(regex, message)
            if match and _is_valid(name, match.group(1)):
                context[name] = match.group(1)
                break

    device = re.search(
        r"\b((?:sd[a-z]+|vd[a-z]+|xvd[a-z]+|hd[a-z]+)\d*"
        r"|nvme\d+n\d+(?:p\d+)?|mmcblk\d+(?:p\d+)?)\b",
        message,
    )
    if device:
        context["DEVICE"] = "/dev/" + device.group(1)

    return context


# Parametre eksik olduğunda gösterilecek genel (parametresiz) tanı komutları
_FALLBACK_COMMANDS = {
    "systemd": ["systemctl --failed --no-pager"],
    "storage": ["lsblk -f", "findmnt"],
    "kernel": ["uname -r", "lsmod"],
    "permissions": ["id", "groups"],
    "packages": ["dpkg --audit", "apt-get check"],
}


def get_repair(category, solution, context=None):
    """
    Bir çözümü döndürür.

    context: ``build_context`` çıktısı (placeholder değerleri). Verilmezse
    placeholder içeren bilgi komutları atlanır, placeholder içeren
    onarım komutları ise reddedilir.
    """
    context = context or {}
    module = REPAIR_MODULES.get(category)

    if module is None:
        return {
            "success": False,
            "error": f"Repair modülü bulunamadı: {category}"
        }

    if not solution or str(solution).startswith("_"):
        return {
            "success": False,
            "error": f"Repair fonksiyonu bulunamadı: {solution}"
        }

    function = getattr(module, solution, None)

    if function is None or not callable(function):
        return {
            "success": False,
            "error": f"Repair fonksiyonu bulunamadı: {solution}"
        }

    try:
        result = dict(function())
    except Exception as e:
        return {
            "success": False,
            "error": f"Repair çalıştırılırken hata oluştu: {e}"
        }

    if "commands" in result:
        resolved, skipped = [], []

        for command in result["commands"]:
            filled, missing = _fill(command, context)
            if missing:
                skipped.append(command)
            else:
                resolved.append(filled)

        if not resolved:
            resolved = list(_FALLBACK_COMMANDS.get(category, []))

        result["commands"] = resolved
        result["skipped_commands"] = skipped

    if "command" in result:
        filled, missing = _fill(result["command"], context)

        if missing:
            names = ", ".join(sorted(set(missing)))
            return {
                "success": False,
                "error": (
                    f"Komut güvenli şekilde oluşturulamadı; eksik parametre: {names}"
                )
            }

        result["command"] = filled

    return {
        "success": True,
        "solution": result
    }
