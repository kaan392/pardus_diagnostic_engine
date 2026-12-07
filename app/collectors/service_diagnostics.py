import os
import re
import subprocess

_UNIT_NAME = re.compile(r"[A-Za-z0-9@:._-]{1,128}")


def _plain_env():
    env = dict(os.environ)
    env["LC_ALL"] = "C"
    env["LANG"] = "C"
    return env


def _empty(error, code=None, returncode=None):
    return {
        "success": False,
        "status": "",
        "logs": "",
        "error": error,
        "error_code": code,
        "returncode": returncode,
    }


def get_service_diagnostics(unit):
    if not unit:
        return _empty("Unit belirtilmedi.", "no_unit")

    if unit.endswith(".scope"):
        return _empty("Geçici scope unit'i artık mevcut değil.", "temporary_scope")

    # Seçenek enjeksiyonunu (örn. "--help", "-H host") önle
    if unit.startswith("-") or not _UNIT_NAME.fullmatch(unit):
        return _empty("Geçersiz unit adı.", "invalid_unit")

    try:
        status_result = subprocess.run(
            ["systemctl", "status", unit, "--no-pager"],
            capture_output=True,
            text=True,
            timeout=10,
            env=_plain_env(),
        )

        log_result = subprocess.run(
            ["journalctl", "-u", unit, "-b", "--no-pager", "-n", "30"],
            capture_output=True,
            text=True,
            timeout=10,
            env=_plain_env(),
        )
    except subprocess.TimeoutExpired:
        return _empty("Servis bilgisi alınırken zaman aşımı.", "timeout")
    except OSError as exc:
        return _empty(f"Komut çalıştırılamadı: {exc}", "os_error")

    return {
        "success": status_result.returncode == 0,
        "status": status_result.stdout.strip(),
        "logs": log_result.stdout.strip(),
        "error": status_result.stderr.strip() or None,
        "error_code": None,
        # systemctl status: 4 = unit bulunamadı
        "returncode": status_result.returncode,
    }
